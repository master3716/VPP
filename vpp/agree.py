"""Many agents compile one script, and this checks that they all got the same program.

Two questions, two modes:
  locked  Does the lockfile keep the program the same?       Every generated file must be identical.
  fresh   How much do the AI's own answers vary without it?  Reports which open words the agents agree on.

The agents can be plain processes, the Claude API, any command line agent, or agents you start yourself.
Nothing an agent says is trusted: the results are read from its folder and compared here.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import compiler, resolve
from .parser import VppError

PLAN = "agree.json"
PACKAGE = str(Path(__file__).resolve().parent.parent)
# Each agent works under different conditions, because a result that depends on them is a bug.
CONDITIONS = [{"TZ": "UTC", "LC_ALL": "C"}, {"TZ": "Asia/Tokyo"}, {"TZ": "America/New_York", "LANG": "de_DE.UTF-8"},
              {"TZ": "Asia/Jerusalem", "LANG": "he_IL.UTF-8"}]
FOLDERS = ["agent-{}", "agent {} with spaces", "Agent_{}_UPPER", "agent-{}/deeper/folder"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(path):
    """Windows and Unix line endings count as the same text."""
    return sha(path.read_bytes().replace(b"\r\n", b"\n"))


def sources(src):
    """The script and every file it includes, as paths relative to the script."""
    from .parser import logical_lines
    root, out, todo = Path(src).resolve().parent, [], [Path(src).name]
    while todo:
        name = todo.pop()
        if name in out:
            continue
        out.append(name)
        for indent, _, toks in logical_lines((root / name).read_text(encoding="utf-8-sig"), name):
            if indent == 0 and toks[0][1] == "include" and len(toks) > 2:
                todo.append(os.path.relpath((root / name).parent / toks[2][1], root).replace("\\", "/"))
    for n in out:
        if n.startswith(".."):
            raise VppError(f"{n} is outside the script's folder, so it cannot be copied for each agent")
    return sorted(out)


def prepare(src, folder, agents, fresh, model):
    """One folder for each agent, holding the script and a TASK.md that says what to do."""
    src, folder = Path(src), Path(folder)
    if not 2 <= agents <= 50:
        raise VppError("use between 2 and 50 agents")
    if folder.exists() and any(folder.iterdir()):
        raise VppError(f"{folder} is not empty")
    app = compiler.load(src, model, pending_ok=True)
    if app.pending and not fresh:
        words = ", ".join(repr(r.word) for r in app.pending[:3])
        raise VppError(f"{len(app.pending)} open word(s) have no locked answer yet: {words}",
                       hint="run 'vpp build' first, or use --fresh to see how agents answer on their own")
    files, plan = sources(src), {"script": src.name, "fresh": fresh, "agents": []}
    plan["inputs"] = {}
    files = sorted({*files, *app.assets})
    for n in files:
        plan["inputs"][n] = sha_text(src.parent / n)
    lock = compiler.lock_path(src)
    if not fresh:
        app.lock.save() if not lock.exists() else None
        plan["inputs"][lock.name] = sha_text(lock)
    for i in range(agents):
        rel = FOLDERS[i % len(FOLDERS)].format(i + 1)
        d = folder / rel
        for n in plan["inputs"]:
            (d / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src.parent / n, d / n)
        env = {**CONDITIONS[i % len(CONDITIONS)], "PYTHONHASHSEED": str(i * 7919 + 1)}
        (d / "TASK.md").write_text(task(src.name, fresh, env), encoding="utf-8", newline="\n")
        plan["agents"].append({"folder": rel, "env": env})
    (folder / PLAN).write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8", newline="\n")
    return plan


def task(name, fresh, env):
    vpp = f"PYTHONPATH={json.dumps(PACKAGE)} " + " ".join(f"{k}={v}" for k, v in env.items()) + " python3 -m vpp"
    steps = ["Work only in this folder. Do not read the folders of other agents, and do not change the script."]
    if fresh:
        steps += [f"Run `{vpp} ask {name} > questions.json`.",
                  "Read questions.json. Answer every question yourself by following its prompt exactly.",
                  "Write answers.json: one JSON object that maps each `id` to its answer.",
                  f"Run `{vpp} answer {name} answers.json --by agent`. If an answer is refused, fix it and run this again."]
    steps += [f"Run `{vpp} compile {name} --out out`.", "Report the fingerprint and any error, and nothing else."]
    return "# Task\n\nYou are one of several agents that compile the same V++ script. Commands are for a Unix shell.\n\n" + "\n".join(
        f"{i}. {s}" for i, s in enumerate(steps, 1)) + "\n"


def parse_answer(text):
    a, b = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[a:b + 1])
    except ValueError:
        return None


def ask_command(command, req, problems):
    prompt = req.prompt + "\n\nAnswer with one JSON object and nothing else. It must fit this JSON schema:\n" + json.dumps(req.schema)
    if problems:
        prompt += "\n\nYour last answer was rejected:\n- " + "\n- ".join(problems)
    r = subprocess.run(command, shell=True, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=900)
    if r.returncode:
        raise VppError(f"the agent command failed: {(r.stderr or r.stdout).strip()[:300]}")
    return parse_answer(r.stdout)


def work(folder, plan, agent, command, model):
    """Does what TASK.md says, for one agent. Returns an error message or None."""
    d, name = Path(folder) / agent["folder"], plan["script"]
    try:
        if plan["fresh"]:
            app = compiler.load(d / name, model, pending_ok=True)
            for r in app.pending:  # each question is its own conversation, so no agent sees another's answer
                problems = None
                for _ in range(resolve.RETRIES):
                    ans = ask_command(command, r, problems) if command else resolve.ask_claude(r, model, problems)
                    problems = resolve.check(r, ans)
                    if not problems:
                        break
                else:
                    raise VppError(f"the answers for {r.word!r} failed the checks: {'; '.join(problems)}")
                app.lock.put(r, ans, "agent")
            app.lock.save()
        env = {**os.environ, **agent["env"], "PYTHONPATH": PACKAGE, "PYTHONIOENCODING": "utf-8"}
        env.pop("ANTHROPIC_API_KEY", None)  # compiling must not need the AI any more
        r = subprocess.run([sys.executable, "-m", "vpp", "compile", name, "--out", "out"], cwd=d, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        return r.stderr.strip() if r.returncode else None
    except (VppError, subprocess.TimeoutExpired) as e:
        return str(e)


def tree(folder):
    skip = {"node_modules", "target"}
    return {p.relative_to(folder).as_posix(): sha(p.read_bytes()) for p in sorted(folder.rglob("*"))
            if p.is_file() and not skip & set(p.relative_to(folder).parts)}


def compare(folder, build=False, run=None):
    """Reads every agent's folder and says how they differ."""
    folder = Path(folder)
    try:
        plan = json.loads((folder / PLAN).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise VppError(f"{folder} was not set up by 'vpp agree'")
    rows, bad, trees, locks, outputs = [], [], [], [], []
    for a in plan["agents"]:
        d, problem = folder / a["folder"], None
        for n, want in plan["inputs"].items():
            if not (d / n).exists() or sha_text(d / n) != want:
                problem = f"changed {n}, so its result does not count"
        out = d / "out"
        if not problem and not (out / compiler.MAP).exists():
            problem = "did not finish"
        t = {}
        if not problem:
            app = compiler.load(d / plan["script"], pending_ok=True)
            if app.pending:
                problem = "left open words without an answer"
            else:
                # Compile once more here. An agent cannot pass by writing files of its own.
                mine = {p: sha(f.text().encode()) for p, f in compiler.generate(app).files.items()}
                t = {p: h for p, h in tree(out).items() if p in mine}
                if t != mine:
                    problem = "has files that its script and lockfile do not produce"
                locks.append({(r.kind, r.word): app.values[r.id] for r in app.requests})
        if not problem and build:
            try:
                compiler.build(app, out)
                if (out / "web" / "dist").exists():
                    t.update({"web/dist/" + p: h for p, h in tree(out / "web" / "dist").items()})
            except VppError as e:
                problem = f"does not build: {e.msg}"
        if not problem and run:
            r = subprocess.run(run, shell=True, cwd=out, capture_output=True, text=True, encoding="utf-8")
            outputs.append((r.returncode, r.stdout))
            if r.returncode:
                problem = f"failed the test command: {(r.stderr or r.stdout).strip()[-300:]}"
        rows.append((a["folder"], sha(json.dumps(t, sort_keys=True).encode())[:16] if t else "-", len(t), problem))
        if problem:
            bad.append(f"{a['folder']}: {problem}")
        else:
            trees.append((a["folder"], t))
    differ = {}
    for p in sorted({p for _, t in trees for p in t}):
        kinds = Counter(t.get(p) for _, t in trees)
        if len(kinds) > 1:
            differ[p] = sorted(kinds.values(), reverse=True)
    return {"plan": plan, "rows": rows, "bad": bad, "differ": differ, "locks": locks,
            "tests_agree": len(set(outputs)) <= 1 if run else None}


def report(r, show=print):
    """Prints the result. Returns True when the test passed."""
    n, fresh = len(r["rows"]), r["plan"]["fresh"]
    show(f"{n} agents, {'no lockfile' if fresh else 'the same lockfile'}\n")
    for folder, fp, files, problem in r["rows"]:
        show(f"  {folder:<26} {problem or f'{files} files  {fp}'}")
    show("")
    if r["bad"]:
        show(f"FAILED: {len(r['bad'])} of {n} agents have no valid result.")
        return False
    if r["tests_agree"] is False:
        show("FAILED: the test command printed different things for different agents.")
        return False
    if not r["differ"]:
        show(f"PASSED: all {n} agents made the same program, byte for byte.")
        return True
    show("Different files:")
    for p, kinds in r["differ"].items():
        show(f"  {p:<40} {len(kinds)} versions")
    if not fresh:
        show("\nFAILED: the same script and lockfile gave different programs. That is a compiler bug.")
        return False
    show("\nOpen words:")
    words = {k for l in r["locks"] for k in l}
    for kind, word in sorted(words):
        vals = [l.get((kind, word)) or {} for l in r["locks"]]
        keys = sorted({k for v in vals for k in v if k not in ("colors", "notes")})
        if "code" in keys:
            c = len({v.get("code") for v in vals})
            note = "same code" if c == 1 else f"{c} versions of the code"
        else:
            split = [k for k in keys if len({v.get(k) for v in vals}) > 1]
            note = "all agree" if not split else f"{len(keys) - len(split)} of {len(keys)} values agree, not " + ", ".join(split)
        show(f"  {kind:<8} {word[:48]!r:<52} {note}")
    if r["tests_agree"]:
        show("\nPASSED: the programs differ, and all of them passed the test command with the same output.")
    else:
        show("\nThis is expected without a lockfile. Every program is valid. Commit the lockfile to keep one of them.")
    return True


def locked(src, agents, model):
    """The test that every build must pass: separate compiles with one lockfile."""
    with tempfile.TemporaryDirectory(prefix="vpp-agree-") as t:
        folder = Path(t) / "run"
        plan = prepare(src, folder, agents, False, model)
        with ThreadPoolExecutor(min(agents, 8)) as pool:
            errors = list(pool.map(lambda x: work(folder, plan, x, None, model), plan["agents"]))
        r = compare(folder)
        r["bad"] += [f"{a['folder']}: {e}" for a, e in zip(plan["agents"], errors) if e]
        return r


def main(a):
    if a.check:
        return report(compare(a.check, a.build, a.run))
    if a.prepare:
        plan = prepare(a.file, a.prepare, a.agents, a.fresh, a.model)
        print(f"Made {a.agents} folders. Start one agent in each, and tell it to follow TASK.md:\n")
        for x in plan["agents"]:
            print(f"  {Path(a.prepare) / x['folder']}")
        print(f"\nThen run: vpp agree {a.file} --check {a.prepare}")
        return True
    if a.fresh and not a.agent_command and not os.environ.get("ANTHROPIC_API_KEY"):
        raise VppError("--fresh needs agents that can answer",
                       hint="set ANTHROPIC_API_KEY, name a command with --with, or use --prepare to start your own agents")
    with tempfile.TemporaryDirectory(prefix="vpp-agree-") as t:
        folder = Path(t) / "run"
        plan = prepare(a.file, folder, a.agents, a.fresh, a.model)
        with ThreadPoolExecutor(min(a.agents, 8)) as pool:
            errors = list(pool.map(lambda x: work(folder, plan, x, a.agent_command, a.model), plan["agents"]))
        for x, e in zip(plan["agents"], errors):
            if e:
                print(f"{x['folder']}: {e}", file=sys.stderr)
        return report(compare(folder, a.build, a.run))
