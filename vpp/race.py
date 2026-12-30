"""The race: the same calculation in C, C++ and Rust. Wrong versions are thrown out, and the fastest one left wins.

Every version runs on the same inputs. A version loses its place if it crashes, hangs, reads or writes memory it should
not, or is outvoted on an answer. Times are compared after that. The winner is locked, so every computer builds the same code."""
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from . import deps
from .parser import VppError

LANGS = {"c": "C", "cpp": "C++", "rust": "Rust"}
IN = {  # V++ type -> (C parameters, Rust parameter)
    "int": ("int64_t {n}", "{n}: i64"), "number": ("double {n}", "{n}: f64"), "bool": ("bool {n}", "{n}: bool"),
    "text": ("const char *{n}, size_t {n}_len", "{n}: &str"),
    "ints": ("const int64_t *{n}, size_t {n}_len", "{n}: &[i64]"),
    "numbers": ("const double *{n}, size_t {n}_len", "{n}: &[f64]"),
}
OUT = {"int": ("int64_t", "i64"), "number": ("double", "f64"), "bool": ("bool", "bool")}
MAX_ITEMS = 100_000
CLOSE = 0.05  # closer than this is a tie. Rust wins ties, because it checks its own memory use, and then C, which is simpler
C_INCLUDES = {"stdint.h", "stddef.h", "stdbool.h", "math.h", "string.h", "stdlib.h", "float.h", "limits.h"}
CPP_INCLUDES = C_INCLUDES | {"algorithm", "array", "bit", "cfloat", "climits", "cmath", "cstddef", "cstdint", "cstdlib", "cstring",
                             "functional", "iterator", "limits", "map", "memory", "new", "numeric", "optional", "queue", "set", "string", "string_view", "tuple", "type_traits",
                             "unordered_map", "unordered_set", "utility", "vector"}
BANNED_C = r"\b(system|popen|exec\w*|fork|getenv|setenv|exit|abort|_Exit|quick_exit|atexit|asm|__asm\w*|extern|dlopen|syscall|signal|raise|main|pragma|import|define|undef)\b"
BANNED_RUST = r"\bunsafe\b|\bextern\b|\bstatic\s+mut\b|std::(process|fs|env|net|thread|io|os)|include(_str|_bytes)?!|env!|\basm!|#!?\[|\bmain\b|panic!|unwrap\(|expect\("

PROMPT = """You are part of the compiler of V++, a programming language. Write one calculation three times: in C, in C++ and in Rust.
The versions race. Each must give the same answers, and the fastest one is used, so make every version as fast as you can.

The V++ line: compute({path}) ... .does(...)
What it must do: {word}

C (C11):
    {c}
C++ (C++17):
    {cpp}
Rust (2021):
    {rust}

In C and C++, return 0 after writing every out_ value, or return 1 if there is no answer for these inputs. In Rust, return
Some((...)) or None. There is no answer when the question makes no sense for the inputs, when a whole number would
overflow, or when the work would take more than about a second.

Rules:
- "c", "cpp" and "rust" each hold a complete source file with the function exactly as shown. Helper functions are fine.
  Mark helpers static in C, and put them in an unnamed namespace in C++.
- Lists have at most {limit} items and can be empty. Text is UTF-8 and is not zero-terminated. Numbers are always finite.
- Never read or write outside the inputs. Free everything you allocate. Keep no state between calls: the function runs on
  many threads at once. No input or output, no threads, no assembly, no #define or #pragma.
- C may include only: {c_inc}.
  C++ may also include the usual standard headers such as <algorithm>, <vector> and <cmath>. Let no exception out.
  Rust uses only std, with no unsafe, no unwrap or expect, and no attributes.
- Answers count as the same within a relative or absolute 1e-9. Compilers run with -O3 and never join a multiply and an add.
- Results must not depend on the computer. Do not use long double or float.
- Write what the line asks for and nothing more. Put any decision you had to make in "notes", in one or two sentences."""


def signature(lang, fn, takes, returns):
    if lang == "rust":
        a = ", ".join(IN[t][1].format(n="in_" + n) for n, t in takes)
        return f"pub fn {fn}({a}) -> Option<({', '.join(OUT[t][1] for _, t in returns)},)>"
    a = ", ".join([IN[t][0].format(n="in_" + n) for n, t in takes] + [f"{OUT[t][0]} *out_{n}" for n, t in returns])
    return ('extern "C" ' if lang == "cpp" else "") + f"int32_t {fn}({a})" + (" noexcept" if lang == "cpp" else "")


def prompt(path, word, fn, takes, returns):
    return PROMPT.format(path=json.dumps(path), word=word, limit=f"{MAX_ITEMS:,}", c_inc=", ".join(f"<{x}>" for x in sorted(C_INCLUDES)),
                         **{k: signature(k, fn, takes, returns) for k in LANGS})


def problems(lang, code, fn):
    """Reasons to refuse a version before it ever runs."""
    bare = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"', lambda m: m[0] if m[0] == '"C"' else " ", code, flags=re.S)
    if lang == "rust":
        m = re.search(BANNED_RUST, bare)
        bad = [f"rust may not use {m[0]!r}"] if m else []
        return bad + ([] if re.search(rf"pub fn {fn}\(", code) else [f"rust must define pub fn {fn}"])
    bad = [f"{lang} may not include {x!r}" for x in re.findall(r"#\s*include\s*(\S+)", bare + "\n".join(re.findall(r'#\s*include\s*"[^"]*"', code)))
           if x.strip('<>"') not in (C_INCLUDES if lang == "c" else CPP_INCLUDES)]
    rest = bare.replace('extern "C"', "", 1) if lang == "cpp" else bare
    m = re.search(BANNED_C, rest)
    if m:
        bad.append(f"{lang} may not use {m[0]!r}")
    if lang == "cpp" and 'extern "C"' not in code:
        bad.append('cpp must declare the function extern "C"')
    if not re.search(rf"\b{fn}\s*\(", code):
        bad.append(f"{lang} must define {fn}")
    return bad


# ---- inputs ----
def _value(r, t, kind):
    if kind == "wild":
        num = [0.0, -0.0, 1e-300, 1e300, -1e300, 1e15 + 0.5, 5e-324]
        whole = [0, -1, 2**63 - 1, -2**63, 10**12, 2**31, -2**31 - 1]
        size = r.choice([0, 1, 2, 3, 50])
        return {"int": lambda: r.choice(whole), "number": lambda: r.choice(num), "bool": lambda: r.random() < .5,
                "text": lambda: r.choice(["\0", "🐒" * 40, " " * 80, "é\n\t", "a" * 500]),
                "ints": lambda: [r.choice(whole) for _ in range(size)], "numbers": lambda: [r.choice(num) for _ in range(size)]}[t]()
    big = kind == "big"
    n = 20_000 if big else r.choice([0, 1, 2, 3, 4, 5, 8, 17, 64, 257, 1000])
    few = r.random() < .3  # many equal values find other mistakes than random ones
    whole = lambda: r.randint(-3, 3) if few else r.randint(-1000, 1000)
    num = lambda: float(r.randint(-3, 3)) if few else round(r.uniform(-1000, 1000), r.choice([0, 2, 6]))
    words = "the quick brown fox jumps over a lazy vervet Level noon 42 é ש 🐒 , . !".split()
    return {"int": lambda: r.randint(50_000, 100_000) if big else r.choice([0, 1, 2, 3, 7, 10, whole(), abs(whole()), r.randint(0, 100_000)]),
            "number": lambda: r.choice([0.0, 1.0, 0.5, num(), abs(num()), abs(num())]), "bool": lambda: r.random() < .5,
            "text": lambda: " ".join(r.choice(words) for _ in range(90 if big else r.choice([1, 1, 2, 6, 30]))),
            "ints": lambda: [whole() for _ in range(n)], "numbers": lambda: [num() for _ in range(n)]}[t]()


def cases(takes, seed=1):
    """[(kind, values)]. The same every time, so every race asks the same questions."""
    r = random.Random(seed)
    return [(k, [_value(r, t, k) for _, t in takes]) for k, n in (("plain", 300), ("wild", 60), ("big", 6)) for _ in range(n)]


def pack(rows, takes):
    out = [struct.pack("<Q", len(rows))]
    for row in rows:
        for v, (_, t) in zip(row, takes):
            if t in ("int", "bool"):
                out.append(struct.pack("<q", int(v)))
            elif t == "number":
                out.append(struct.pack("<d", v))
            else:
                b = v.encode() if t == "text" else struct.pack(f"<{len(v)}{'q' if t == 'ints' else 'd'}", *v)
                out += [struct.pack("<Q", len(b) if t == "text" else len(v)), b]
    return b"".join(out)


# ---- programs that run one version on a file of inputs ----
def runner_c(lang, fn, takes, returns):
    L = ["#include <inttypes.h>", "#include <math.h>", "#include <stdbool.h>", "#include <stdint.h>", "#include <stdio.h>", "#include <stdlib.h>", "#include <string.h>", "#include <time.h>",
         signature(lang, fn, takes, returns) + ";",
         "static FILE *f;",
         "static void get(void *p, size_t n) { if (n && fread(p, 1, n, f) != n) exit(90); }",
         "#ifdef _WIN32", "#define WIN32_LEAN_AND_MEAN", "#define NOMINMAX", "#include <windows.h>",
         "static double now(void) { LARGE_INTEGER t, f; QueryPerformanceCounter(&t); QueryPerformanceFrequency(&f); return (double)t.QuadPart * 1e9 / (double)f.QuadPart; }", "#else",
         "static double now(void) { struct timespec t; timespec_get(&t, TIME_UTC); return (double)t.tv_sec * 1e9 + (double)t.tv_nsec; }", "#endif",
         "typedef struct {"]
    ctype = {"int": "int64_t", "number": "double", "bool": "bool", "text": "char", "ints": "int64_t", "numbers": "double"}
    lists = ("text", "ints", "numbers")
    L += [f"  {ctype[t]} *{n}; size_t {n}_len;" if t in lists else f"  {ctype[t]} {n};" for n, t in ((f"in_{n}", t) for n, t in takes)]
    L += ["} Row;", "int main(int argc, char **argv) {", "  if (argc < 2 || !(f = fopen(argv[1], \"rb\"))) return 91;", "  uint64_t n; get(&n, 8);",
          "  Row *rows = (Row *)calloc(n + 1, sizeof(Row)); if (!rows) return 92;", "  for (uint64_t i = 0; i < n; i++) { int64_t x = 0; uint64_t k = 0; (void)x; (void)k;"]
    for n, t in takes:
        n = "in_" + n
        if t in lists:  # each list gets memory of exactly its size, so a read past the end is caught
            L.append(f"    get(&k, 8); rows[i].{n} = ({ctype[t]} *)malloc(k * sizeof({ctype[t]})); rows[i].{n}_len = k; get(rows[i].{n}, k * sizeof({ctype[t]}));")
        elif t == "number":
            L.append(f"    get(&rows[i].{n}, 8);")
        else:
            L.append(f"    get(&x, 8); rows[i].{n} = ({ctype[t]})x;")
    outs = " ".join(f"{OUT[t][0]} out_{n} = 0;" for n, t in returns)
    args = ", ".join([f"rows[i].in_{n}, rows[i].in_{n}_len" if t in lists else f"rows[i].in_{n}" for n, t in takes] + [f"&out_{n}" for n, _ in returns])
    show = " ".join({"int": f'printf(" %" PRId64, out_{n});', "bool": f'printf(" %d", (int)out_{n});', "number": f'printf(" %.17g", out_{n});'}[t] for n, t in returns)
    keep = " ".join(f"sink += (double)out_{n};" for n, _ in returns)
    L += ["  }", "  if (argc == 2) {", f"    for (uint64_t i = 0; i < n; i++) {{ {outs} int32_t s = {fn}({args}); if (s) printf(\"none\"); else {{ printf(\"ok\"); {show} }} printf(\"\\n\"); fflush(stdout); }}",
          "    for (uint64_t i = 0; i < n; i++) {" + " ".join(f"free(rows[i].in_{n});" for n, t in takes if t in lists) + "}", "    free(rows); fclose(f); return 0;", "  }",
          "  volatile double sink = 0; double best = 1e300, began = now();", "  for (int round = 0; round < 1000 && (round < 3 || now() - began < 1.5e8); round++) {", "    double t = now(); long loops = 0;",
          f"    do {{ for (uint64_t i = 0; i < n; i++) {{ {outs} if (!{fn}({args})) {{ {keep} }} }} loops++; }} while (now() - t < 2e6);",
          "    t = (now() - t) / (double)loops / (double)n; if (t < best) best = t;", "  }", "  printf(\"%.3f\\n\", best); return 0;", "}"]
    return "\n".join(L) + "\n"


def runner_rust(fn, takes, returns):
    get = {"int": "q(&mut f)", "number": "f64::from_bits(q(&mut f) as u64)", "bool": "q(&mut f) != 0",
           "ints": "(0..q(&mut f)).map(|_| q(&mut f)).collect::<Vec<i64>>()", "numbers": "(0..q(&mut f)).map(|_| f64::from_bits(q(&mut f) as u64)).collect::<Vec<f64>>()",
           "text": "{ let n = q(&mut f) as usize; let (a, b) = f.split_at(n); let s = String::from_utf8(a.to_vec()).unwrap(); f = b; s }"}
    row = ", ".join(get[t] for _, t in takes)
    names = ", ".join(f"in_{n}" for n, _ in takes)
    args = ", ".join(f"black_box(&in_{n}[..])" if t in ("text", "ints", "numbers") else f"black_box(*in_{n})" for n, t in takes)
    show = "".join({"int": f'print!(" {{}}", r.{i});', "bool": f'print!(" {{}}", r.{i} as i32);', "number": f'print!(" {{:e}}", r.{i});'}[t] for i, (_, t) in enumerate(returns))
    return f'''use std::hint::black_box;
mod v;
fn q(f: &mut &[u8]) -> i64 {{ let (a, b) = f.split_at(8); *f = b; i64::from_le_bytes(a.try_into().unwrap()) }}
fn main() {{
    let a: Vec<String> = std::env::args().collect();
    let file = std::fs::read(&a[1]).unwrap();
    let mut f = &file[..];
    let n = q(&mut f);
    let rows: Vec<_> = (0..n).map(|_| ({row},)).collect();
    if a.len() == 2 {{
        for ({names},) in &rows {{ match v::{fn}({args}) {{ None => print!("none"), Some(r) => {{ print!("ok"); {show} }} }} println!(); }}
        return;
    }}
    let (mut best, began) = (f64::MAX, std::time::Instant::now());
    let mut round = 0;
    while round < 1000 && (round < 3 || began.elapsed().as_millis() < 150) {{
        let (t, mut loops) = (std::time::Instant::now(), 0u32);
        loop {{
            for ({names},) in &rows {{ black_box(v::{fn}({args})); }}
            loops += 1;
            if t.elapsed().as_nanos() >= 2_000_000 {{ break; }}
        }}
        best = best.min(t.elapsed().as_nanos() as f64 / loops as f64 / n as f64);
        round += 1;
    }}
    println!("{{best:.3}}");
}}
'''


def tool(lang):
    if lang == "rust":
        return shutil.which("rustc")
    return deps.c_names(lang)


def compile_version(d, lang, code, fn, takes, returns, careful=False):
    """Returns (program, None) or (None, why not)."""
    exe = d / (f"{lang}{'-careful' if careful else ''}" + (".exe" if os.name == "nt" else ""))
    if lang == "rust":
        (d / "v.rs").write_text(code, encoding="utf-8")
        (d / "main.rs").write_text(runner_rust(fn, takes, returns), encoding="utf-8")
        cmd = [tool(lang), "--edition", "2021", "-C", "opt-level=3", "-C", "codegen-units=1", "-A", "warnings", str(d / "main.rs"), "-o", str(exe)]
    else:
        (d / f"v.{lang}").write_text(code, encoding="utf-8")
        (d / f"main.{lang}").write_text(runner_c(lang, fn, takes, returns), encoding="utf-8")
        cmd = [tool(lang), "-std=c11" if lang == "c" else "-std=c++17", "-O3", "-ffp-contract=off", "-Wall", "-Wextra",
               *(["-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if careful else []),
               *(["-static"] if os.name == "nt" else []), str(d / f"v.{lang}"), str(d / f"main.{lang}"), "-lm", "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return (exe, None) if r.returncode == 0 else (None, (r.stderr or r.stdout).strip()[:500])


def answers(exe, file):
    try:
        r = subprocess.run([str(exe), str(file)], capture_output=True, text=True, timeout=60, errors="replace")
    except subprocess.TimeoutExpired:
        return None, "it did not finish in a minute"
    if r.returncode:
        m = re.search(r"(?:ERROR: AddressSanitizer: |runtime error: |ERROR: LeakSanitizer: )([^\n]{0,120})", r.stderr)
        return None, "it uses memory or numbers wrongly: " + m[1] if m else f"it crashed (code {r.returncode})"
    out = []
    for ln in r.stdout.splitlines():
        got = [float(x) if re.search(r"[.eEnN]", x) else int(x) for x in ln.split()[1:]]
        out.append(None if ln.startswith("none") or any(isinstance(x, float) and not math.isfinite(x) for x in got) else got)
    return out, None


def same(a, b, kind):
    if a is None or b is None:
        return a is b or kind == "wild"  # versions may give up at different points on absurd inputs
    return all(x == y or (isinstance(x, float) or isinstance(y, float)) and math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-9) for x, y in zip(a, b))


def shown(row, takes):
    def one(v):
        s = json.dumps(v, ensure_ascii=False)
        return s if len(s) < 90 else s[:70] + f"… ({len(v)} items)"
    return ", ".join(f"{n}: {one(v)}" for (n, _), v in zip(takes, row))


def race(versions, fn, takes, returns, loc=None, say=None):
    """versions: {"c": code, ...}. Returns {"language", "code", "race"}."""
    say = say or (lambda *_: None)
    deps.rust()
    deps.c()
    asked = cases(takes)
    out, got, lanes = {}, {}, {}
    with tempfile.TemporaryDirectory(prefix="vpp-race-") as t:
        d = Path(t)
        (d / "all.bin").write_bytes(pack([v for _, v in asked], takes))
        (d / "big.bin").write_bytes(pack([v for k, v in asked if k == "big"], takes))
        for lang in LANGS:
            if not tool(lang):
                out[lang] = "no compiler for it here"
                continue
            exe, why = compile_version(d, lang, versions[lang], fn, takes, returns)
            if why:
                out[lang] = "it does not compile: " + why.split("\n")[0][:200]
                continue
            if lang != "rust":  # the careful build watches every memory access. Not every system has it.
                watched, why = compile_version(d, lang, versions[lang], fn, takes, returns, careful=True)
                if watched:
                    _, why = answers(watched, d / "all.bin")
                    if why:
                        out[lang] = why
                        continue
            res, why = answers(exe, d / "all.bin")
            if why or len(res) != len(asked):
                out[lang] = why or "it lost some answers"
                continue
            got[lang], lanes[lang] = res, exe
        # Answers: a version that is alone against two others is wrong. Without a majority, nobody can tell who is right.
        for i, (kind, row) in enumerate(asked):
            live = list(got)
            split = [(a, b) for n, a in enumerate(live) for b in live[n + 1:] if not same(got[a][i], got[b][i], kind)]
            if not split:
                continue
            alone = [x for x in live if len(live) == 3 and sum(x in p for p in split) == 2]
            if len(alone) != 1:
                raise VppError("the versions give different answers, and there is no majority\n    "
                               + f"input {shown(row, takes)}\n    " + "\n    ".join(f"{LANGS[x]} says {got[x][i]}" for x in live), loc,
                               "say more exactly what you want, so that only one answer is right")
            out[alone[0]] = f"it gave a wrong answer for {shown(row, takes)}"
            del got[alone[0]], lanes[alone[0]]
        if not lanes:
            raise VppError("no version is usable\n    " + "\n    ".join(f"{LANGS[k]}: {v}" for k, v in out.items()), loc,
                           "build again for new versions, or install Rust from https://rustup.rs")
        if len(got) == 1 and any("no compiler" not in v for v in out.values()):
            raise VppError("only one version is left, so there is nothing to check its answers against\n    "
                           + "\n    ".join(f"{LANGS[k]}: {v}" for k, v in out.items()), loc, "build again for new versions")
        best = {x: math.inf for x in lanes}
        for _ in range(3):  # taking turns, so a busy moment does not hit only one of them
            for x, exe in lanes.items():
                r = subprocess.run([str(exe), str(d / "big.bin"), "bench"], capture_output=True, text=True, timeout=300)
                best[x] = min(best[x], float(r.stdout))
    win = next(x for x in ("rust", "c", "cpp") if x in best and min(best.values()) >= best[x] * (1 - CLOSE))
    for x in LANGS:
        say(f"  {LANGS[x]:<5}" + (f"{fmt(best[x]):>12}" + ("   wins" if x == win else "") if x in best else f"  out: {out[x]}"))
    return {"language": win, "code": versions[win],
            "race": {"inputs": len(asked), "times_ns": {x: round(v, 1) for x, v in best.items()}, "out": {k: v for k, v in out.items()}}}


def fmt(ns):
    return f"{ns / 1e6:.2f} ms" if ns >= 1e6 else f"{ns / 1e3:.2f} µs" if ns >= 1e3 else f"{ns:.1f} ns"
