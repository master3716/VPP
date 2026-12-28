"""Open words: ask the AI once, check the answer, lock it."""
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import colors, library, race
from .parser import VppError

DEFAULT_MODEL = "claude-opus-5-6"
RETRIES = 3


class Request:
    """One question for the AI. Its id changes whenever the question changes."""

    def __init__(self, kind, word, loc, prompt, schema, context=""):
        self.kind, self.word, self.loc, self.prompt, self.schema = kind, word, loc, prompt, schema
        h = hashlib.sha256(json.dumps([kind, word, context]).encode()).hexdigest()[:12]
        self.id = f"{kind}:{h}"

    def as_dict(self):
        return {"id": self.id, "kind": self.kind, "word": self.word, "line": str(self.loc),
                "prompt": self.prompt, "schema": self.schema}


def _schema(fields):
    return {"type": "object", "additionalProperties": False, "required": list(fields),
            "properties": {k: {"type": "integer" if isinstance(v[0], int) else "string", "enum": v}
                           for k, v in fields.items()}}


STYLE_PROMPT = """You are part of the compiler of V++, a programming language. Turn a style name into exact values.
Style name: {word}
Style controls shape and type only. Colors come from the palette, so ignore color.
Choose the most literal, typical reading of the name: what most designers would pick, not a creative one.
Decide each field alone, in the order of the schema. If two values fit equally, take the one listed first.
"fill" is how buttons are filled. "radius" 999 is a full pill. "pixel" is an 8-bit game font."""

PALETTE_PROMPT = """You are part of the compiler of V++, a programming language. Turn a palette name into a recipe.
Palette name: {word}
Hues are OKLCH degrees: 30 red-orange, 60 orange, 90 yellow, 135 green, 195 cyan, 255 blue, 300 purple, 345 pink.
Choose the most literal, typical reading of the name: what most designers would pick, not a creative one.
Decide each field alone, in the order of the schema. primary_hue is the color people name first when they hear the
name, accent_hue the one they name second. mode is dark only if the name implies night, darkness or a screen glow.
background_hue is the hue that tints the background; if background is neutral, repeat primary_hue.
vividness "none" is only for names that mean grayscale. If two values fit equally, take the one listed first."""


def style_request(word, loc):
    return Request("style", word, loc, STYLE_PROMPT.format(word=json.dumps(word)), _schema(library.STYLE_FIELDS))


def palette_request(word, loc):
    return Request("palette", word, loc, PALETTE_PROMPT.format(word=json.dumps(word)), _schema(library.PALETTE_FIELDS))


CODE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["code", "notes"],
               "properties": {"code": {"type": "string"}, "notes": {"type": "string"}}}

RUST_PROMPT = """You are part of the compiler of V++, a programming language. Write the body of one Rust function.

The V++ line: {line}
What it must do: {word}

    pub async fn {fn}(app: &App, input: serde_json::Value, user_id: Option<i64>) -> Result<serde_json::Value, AppError> {{
        // your code goes here
    }}

{io}
Available:
- app.db is an sqlx::PgPool (PostgreSQL). Use sqlx::query("...").bind(x).fetch_one(&app.db).await? and
  sqlx::query_as::<_, (i64, String)>(...). COUNT(*) is i64. SUM of a double precision column is Option<f64>.
- chrono::Utc, serde_json::json!, tracing::info!
- Bad input: return Err(AppError::bad("message for the user"))
{publish}
Tables:
{tables}

Rules:
- Return only the statements inside the function body, ending in Ok(serde_json::json!(...)).
- Pass every value with .bind(). Never build SQL from strings.
- Tables with an owner_id column belong to users. {scope}
- No unsafe, no files, no processes, no environment variables, no unwrap or expect on input.
- Write what the line asks for and nothing more. Put any decision you had to make in "notes", in one or two sentences."""

WIDGET_PROMPT = """You are part of the compiler of V++, a programming language. Write one React component in TypeScript.

The V++ line: {line}
What it must be: {word}

Rules:
- A complete .tsx module with: export default function Widget() {{ ... }}
- Import only from "react". No network calls, no eval, no dangerouslySetInnerHTML, no document.cookie.
- It must pass strict TypeScript.
- Style with inline styles that use only these variables for color: var(--background) var(--surface) var(--raised)
  var(--border) var(--text) var(--muted) var(--primary) var(--on-primary) var(--accent) var(--danger) var(--success).
  Use var(--radius) for corners. Buttons use className="btn", and text inputs className="input".
- Label every control for screen readers. It must work at 320px wide.
- Write what the line asks for and nothing more. Put any decision you had to make in "notes", in one or two sentences."""

COMPUTE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["c", "cpp", "rust", "notes"],
                  "properties": {k: {"type": "string"} for k in ("c", "cpp", "rust", "notes")}}


def compute_request(path, word, fn, takes, returns, loc):
    r = Request("compute", word, loc, race.prompt(path, word, fn, takes, returns), COMPUTE_SCHEMA, json.dumps([fn, takes, returns]))
    r.race = (fn, takes, returns)
    return r


BANNED_RUST = r"\bunsafe\b|std::(process|fs|env|net)|include(_str|_bytes)?!|env!|\bextern\b|tokio::(fs|process|net)|#!?\["
BANNED_TSX = r"dangerouslySetInnerHTML|\beval\b|\bFunction\(|\bfetch\(|XMLHttpRequest|WebSocket|document\.cookie|localStorage|import\("


EXTRA_PROMPT = """You are part of the compiler of V++, a programming language. Someone added a wish to one part of a web page.
Write a small TypeScript module that makes the wish true.

The V++ line: {line}
The wish: {word}

The compiler draws the part itself. Your module can export these, and only the ones the wish needs:

1. export const css = `...`;
   Styles for this part only. The compiler nests them inside the element around it, so start each rule with &, such as
   "& .btn {{ ... }}" or "@media (max-width: 40rem) {{ & h2 {{ ... }} }}". A plain declaration styles the element around it.
   No ${{}}, @import, @keyframes or url(). In this part you find: {inside}
2. export default function Extra({{ children, rows, user }}: ExtraProps) {{ ... }}
   Adds things around the part. children is the part, and must be shown exactly once. {rows}
   {user} Hooks from React work.
{change}
Rules:
- A complete .tsx module. Import only from "react", and types with: import type {{ ExtraProps, Change, Row }} from "../lib";
- No network calls, no eval, no dangerouslySetInnerHTML, no cookies or browser storage.
- It must pass strict TypeScript. The type of a value in a row is unknown, so check or convert it, and expect null.
- Colors only from these variables: var(--background) var(--surface) var(--raised) var(--border) var(--text) var(--muted)
  var(--primary) var(--on-primary) var(--accent) var(--danger) var(--success). Use var(--radius) for corners.
- Text must stay easy to read. Never let color alone carry a meaning: add a word or a sign too. It must work at 320px wide.
- Do what the wish asks for and nothing more. Put any decision you had to make in "notes", in one or two sentences.
- If these exports cannot do all of the wish, do not do a part of it. Answer with an empty code, and notes that start with
  "CANNOT:" and say what is not possible."""

CHANGE_PROMPT = """3. export function change(row: Row, now: Date): Change {{ ... }}
   Runs for every row. It returns {{}} for no change, or any of: hide: true leaves the row out, className: "late" is a class
   for your css, badge: "Late" shows a small label next to the title{text}.
   A row has id (number), created_at (ISO text) and: {fields}
"""


def extra_request(line, word, inside, fields, text, user, loc):
    """A wish for a part of a page. fields describes the rows, for the parts that show rows."""
    change = CHANGE_PROMPT.format(fields=fields, text=', and text: { field: "words" } shows other words in a cell' if text else "") if fields else ""
    return Request("extra", word, loc, EXTRA_PROMPT.format(
        line=line, word=word, inside=inside, change=change,
        user=f"user is the signed-in person as {{ {user} }}, or null." if user else "user is always null, because this app has no accounts.",
        rows="rows holds the rows now on the screen, which can be one page of them." if fields else "rows is always empty here."),
        CODE_SCHEMA, json.dumps([line, inside, fields, user]))


def extra_problems(code):
    """What a wish may not do, found without running it."""
    bad = []
    m = re.search(BANNED_TSX, code)
    if m:
        bad.append(f"the code may not use {m[0]!r}")
    others = [x for x in re.findall(r"""(?:from|import)\s+["']([^"']+)["']""", code) if x not in ("react", "../lib")]
    if others or re.search(r"""import\s+(?!type\b)[^;]*?from\s+["']\.\./lib["']""", code):
        bad.append('the code may only import from react, and types from "../lib"')
    names = re.findall(r"^export (?:default )?(?:async )?(?:const|let|var|function|class|type|interface) (\w+)", code, re.M)
    if not names or set(names) - {"css", "change", "Extra"} or len(names) != len(re.findall(r"^\s*export\b", code, re.M)):
        bad.append("export only css, change and Extra, and at least one of them")
    if "css" in names:
        css = re.search(r"^export const css = `([^`]*)`;", code, re.M)
        if not css:
            bad.append("css must be written as: export const css = `...`;")
        else:
            depth, low = 0, 0
            for c in css[1]:
                depth += (c == "{") - (c == "}")
                low = min(low, depth)
            if depth or low:
                bad.append("the braces in the css do not match")
            m = re.search(r"\$\{|@import|@keyframes|url\(|\\", css[1])
            if m:
                bad.append(f"the css may not use {m[0]!r}")
    if "Extra" in names and "children" not in code:
        bad.append("Extra must show children")
    return bad


def check(req, value):
    """Return a list of problems with the AI's answer."""
    s = req.schema
    if not isinstance(value, dict):
        return ["the answer must be a JSON object"]
    bad = [f"missing {k}" for k in s["required"] if k not in value]
    bad += [f"unknown field {k}" for k in value if k not in s["properties"]]
    for k, p in s["properties"].items():
        if k in value:
            want = int if p["type"] == "integer" else str
            if type(value[k]) is not want:
                bad.append(f"{k} must be {p['type']}")
            elif "enum" in p and value[k] not in p["enum"]:
                bad.append(f"{k} must be one of {p['enum']}")
    if bad:
        return bad
    if req.kind == "compute":
        bad = [p for lang in race.LANGS for p in race.problems(lang, value[lang], req.race[0])]
    if req.kind == "rust":
        m = re.search(BANNED_RUST, value["code"])
        if m:
            bad.append(f"the code may not use {m[0]!r}")
        if value["code"].count("{") != value["code"].count("}"):
            bad.append("the braces in the code do not match")
    if req.kind == "extra":
        bad = extra_problems(value["code"])
    if req.kind == "widget":
        m = re.search(BANNED_TSX, value["code"])
        if m:
            bad.append(f"the code may not use {m[0]!r}")
        if "export default function Widget(" not in value["code"]:
            bad.append("the code must contain 'export default function Widget()'")
        others = [x for x in re.findall(r"""(?:from|import)\s+["']([^"']+)["']""", value["code"]) if x != "react"]
        if others:
            bad.append(f"the code may only import from react, not {others}")
    return bad


def settle(req, answer, say=None):
    """Checks an answer. Returns (what to lock, None) or (None, problems). Calculations have to win their race first."""
    if req.kind == "extra" and isinstance(answer, dict) and str(answer.get("notes", "")).startswith("CANNOT:"):
        raise VppError(f"this is not possible with .does(): {answer['notes'][7:].strip()}", req.loc, "ask for something else, or describe a part of your own with widget(...)")
    bad = check(req, answer)
    if bad or req.kind != "compute":
        return (None, bad) if bad else (answer, None)
    if say:
        say(f"Racing C, C++ and Rust for {req.word!r}")
    try:
        won = race.race(answer, *req.race, req.loc, say)
    except VppError as e:
        if "no majority" in e.msg:
            raise
        return None, [e.msg]
    return {**won, "notes": answer["notes"]}, None


def check_locked(req, value):
    """Problems with a lockfile entry."""
    if req.kind != "compute":
        return check(req, {k: v for k, v in value.items() if k != "colors"})
    if value.get("language") not in race.LANGS or not all(isinstance(value.get(k), str) for k in ("code", "notes")):
        return ["it needs language, code and notes"]
    return race.problems(value["language"], value["code"], req.race[0])


def call_claude(path, key, body=None):
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    r = urllib.request.Request(base + path, json.dumps(body).encode() if body else None, {
        "content-type": "application/json", "x-api-key": key, "anthropic-version": "2026-10-21"})
    try:
        with urllib.request.urlopen(r, timeout=600) as f:
            return json.load(f)
    except urllib.error.HTTPError as e:
        raise VppError(f"the Claude API answered {e.code}: {e.read().decode(errors='replace')[:400]}",
                       hint="run 'vpp compiler login' to use another key" if e.code == 401 else None)
    except (urllib.error.URLError, TimeoutError) as e:
        raise VppError(f"could not reach the Claude API: {getattr(e, 'reason', e)}")


def ask_claude(prompt, schema, model, key):
    res = call_claude("/v1/messages", key, {
        "model": model, "max_tokens": 16000, "messages": [{"role": "user", "content": prompt}],
        "output_config": {"format": {"type": "json_schema", "schema": schema}}})
    if res.get("stop_reason") != "end_turn":
        raise VppError(f"the AI stopped early ({res.get('stop_reason')})")
    texts = [b["text"] for b in res["content"] if b.get("type") == "text"]
    try:
        return json.loads(texts[-1])
    except (IndexError, ValueError):
        return None


def tidy(value):
    """Fixed key order, so a fresh answer and one read back from the lockfile give the same bytes."""
    return json.loads(json.dumps(value, sort_keys=True))


class Lock:
    """The lockfile. Everything the AI ever decided for this script."""

    def __init__(self, path: Path):
        self.path = path
        self.words = {}
        if path.exists():
            try:
                self.words = json.loads(path.read_text(encoding="utf-8"))["words"]
            except (ValueError, KeyError):
                raise VppError(f"{path.name} is damaged", hint="restore it from git, or delete it to start over")
        self.used = set()

    def get(self, req):
        e = self.words.get(req.id)
        if not e:
            return None
        self.used.add(req.id)
        problems = check_locked(req, e["value"])
        if problems:
            raise VppError(f"{self.path.name}: the entry for {req.word!r} is not valid: {'; '.join(problems)}", req.loc)
        return tidy(e["value"])

    def put(self, req, value, by):
        if req.kind == "palette":
            value = {**value, "colors": colors.derive(value)}
        value = tidy(value)
        # A new answer starts without a seal: agents have to review it.
        self.words[req.id] = {"kind": req.kind, "word": req.word, "by": by, "value": value}
        self.used.add(req.id)
        return value

    def save(self):
        """Only words the script still uses are kept, in a fixed order."""
        kept = {k: self.words[k] for k in sorted(self.used)}
        text = json.dumps({"vpp-lock": 1, "words": kept}, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        if not self.path.exists() or self.path.read_text(encoding="utf-8") != text:
            self.path.write_text(text, encoding="utf-8", newline="\n")


def resolve(reqs, lock, ask=None, pending_ok=False):
    """Fill in every request. Returns (values, still pending). ask is an agents.Asker."""
    values, pending = {}, []
    for r in reqs:
        if r.id in values:
            continue
        v = lock.get(r)
        if v is None:
            lib = {"style": library.STYLES, "palette": library.PALETTES}.get(r.kind, {})
            if r.word in lib:
                v = lock.put(r, lib[r.word], "V++ library")
            elif pending_ok:
                if r.id not in [p.id for p in pending]:
                    pending.append(r)
                continue
            elif ask is None:
                raise VppError(f"{r.word!r} needs the AI, and no agent is set", r.loc,
                               "choose one with 'vpp compiler agent', or let an agent answer with 'vpp ask' and 'vpp answer'")
            else:
                problems = None
                for _ in range(RETRIES):
                    ans, problems = settle(r, ask(r, problems), print)
                    if not problems:
                        break
                else:
                    raise VppError(f"the AI's answers for {r.word!r} failed the checks: {'; '.join(problems)}", r.loc)
                v = lock.put(r, ans, ask.label)
                lock.save()
        values[r.id] = v
    return values, pending
