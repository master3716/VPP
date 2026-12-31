"""The V++ language server: what editors talk to. Run by 'vpp lsp', over standard input and output."""
import json
import os
import re
import sys
import traceback
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from . import __version__, compiler, gaps, keywords, library, resolve, review
from .app import App, walk
from .icons import ICONS
from .parser import Loc, Name, VppError, parse_file
from .plan import WORDS, Plan, is_plan
from .project import includes, main_of

TOP = {
    "app": ('app("$1")', "Names the app."),
    "data": ("data ${1:Task}:\n    ${2:title}: text", "Describes something the app stores."),
    "include": ('include("$1.vpp")', "Adds another file."),
    "UI": ("UI.", "A rule for the whole app."),
}
WITH = {"people": "Who uses the app, in a plan.", "rules": "Who may do what, in a plan. vpp check tries to break every one.", "pages": "What people see and do, in a plan.",
        "backend": "A server.", "web-ui": "A web app or a website.", "helm": "A Helm chart for Kubernetes.", "tui": "A terminal app.", "host": "Puts the app online on one server, with HTTPS and backups.", "tests": "What must be true of the app. Every build checks it."}
KIND = {"keyword": 14, "snippet": 15, "method": 2, "class": 7, "field": 5, "value": 12, "file": 17, "color": 16}
DUMMY = {"style": library.STYLES["plain"], "rust": {"code": "Ok(json!(null))", "notes": ""},
         "widget": {"code": "export default function Widget() { return null; }", "notes": ""},
         "extra": {"code": "export const css = ``;", "notes": ""}, "edit": {"code": "", "notes": ""}, "tui-does": {"code": "", "notes": ""}, "tui-edit": {"code": "", "notes": ""}, "tui-widget": {"code": "", "notes": ""}, "test": {"code": "", "notes": ""},
         "compute": {"language": "rust", "code": "", "notes": "", "race": {"inputs": 0, "times_ns": {}, "out": {}}}}


def to_path(uri):
    return Path(url2pathname(unquote(urlparse(uri).path)))


def place(line, start=0, end=0):
    return {"start": {"line": line, "character": start}, "end": {"line": line, "character": end}}


class Doc:
    """One open script, checked again after every change."""

    def __init__(self, uri, text, others):
        self.uri, self.text, self.path = uri, text, to_path(uri)
        self.lines = text.replace("\r\n", "\n").split("\n")
        self.prog = self.app = None
        self.label = self.path.name  # what a Loc calls this file
        self.problems = []  # (line from 1, severity, message, hint)
        self.check(others)

    def add(self, e, severity=1):
        line = e.loc.line if e.loc and e.loc.file == self.label else 1
        where = f"{e.loc}: " if e.loc and e.loc.file != self.label else ""
        if (line, severity, where + e.msg, e.hint) not in self.problems:
            self.problems.append((line, severity, where + e.msg, e.hint))

    def check(self, others):
        texts = {**others, self.path: self.text}
        main = main_of(self.path, {p.resolve(): t for p, t in texts.items()})
        if main != self.path:  # one file of a project: check the whole project, and show this file's part
            here = self.path.resolve()
            self.label = os.path.relpath(here, main.parent.resolve()).replace(os.sep, "/")
        try:
            self.prog = parse_file(main, texts)
        except VppError as e:
            return self.add(e)
        prog = self.prog
        self.label = next((n for n, (p, _) in prog.files.items() if p.resolve() == self.path.resolve()), self.label)
        for target, block in [(None, prog.ui)] + [(t, b) for t, (_, b) in prog.targets.items()]:
            for s in block:
                if main == self.path or s.loc.file == self.label:
                    self.check_line(s, target)
        if is_plan(prog) and not self.problems:
            try:
                for q in gaps.questions(Plan(prog)):
                    self.add(VppError(q.ask, q.loc, "The plan does not say this yet. Run vpp plan."), 3)
            except VppError as e:
                self.add(e)
            return
        if self.problems or not prog.targets:
            return  # a file that is only included by others has no targets
        try:
            app = App(prog)
            for w in app.warnings:
                self.add(w, 2)
            lock = resolve.Lock(compiler.lock_path(main))
            app.lock = lock
            app.values, app.pending = resolve.resolve(app.requests, lock, pending_ok=True)
            for r in app.pending:
                app.values[r.id] = DUMMY.get(r.kind) or {**library.PALETTES["plain"], "colors": _colors()}
            compiler.generate(app)
            self.app = app
            for r in app.pending:
                if r.kind != "palette" and r.kind != "style":
                    self.add(VppError("The AI has not written this yet.", r.loc, "It is written when you build."), 3)
            waiting = {r.id for r in app.pending}
            for r, _ in review.unsealed_of(app, waiting):
                self.add(VppError(f"{review.REVIEWERS} agents have to approve this code before it can ship.", r.loc, "Run vpp review, or vpp build."), 3)
        except VppError as e:
            self.add(e)

    def check_line(self, s, target):
        """Checks each line on its own, so that one mistake does not hide the next."""
        block, s.block = s.block, []
        try:
            keywords.check_stmt(s, target, self.prog)
        except VppError as e:
            self.add(e)
        s.block = block
        for c in block:
            self.check_line(c, target)

    def project_text(self):
        """This file and the others of its project. While this one is half typed, the others come from the disk."""
        texts = [self.text]
        main = main_of(self.path)
        for p in {main, *includes(main)}:
            if p.resolve() != self.path.resolve() and p.is_file():
                texts.append(p.read_text(encoding="utf-8-sig", errors="replace"))
        return "\n".join(texts)

    # ---- where the cursor is ----
    def enclosing(self, line):
        """(target, heads of the blocks around this line)."""
        now = self.lines[line] if line < len(self.lines) else ""
        depth = len(now) - len(now.lstrip()) if now.strip() else 10**6
        if not now.strip():
            depth = max(len(now), 0)
        heads, i = [], line - 1
        while i >= 0 and depth > 0:
            t = self.lines[i]
            ind = len(t) - len(t.lstrip())
            if t.strip() and not t.lstrip().startswith("#") and ind < depth:
                m = re.match(r"\s*([\w-]+)(?:\s+([\w-]+))?", t)
                if m:
                    heads.append((m[1], m[2]))
                depth = ind
            i -= 1
        for h, x in heads:
            if h == "with":
                return x, heads
            if h == "data":
                return "data", heads
        return None, heads

    def word(self, line, col):
        t = self.lines[line] if line < len(self.lines) else ""
        for m in re.finditer(r'"(?:\\.|[^"\\])*"|\.?[\w-]+', t):
            if m.start() <= col <= m.end():
                return m[0], m.start(), m.end()
        return "", col, col


def _colors():
    from . import colors
    return colors.derive(library.PALETTES["plain"])


def item(label, kind, detail="", doc="", insert=None, sort="5"):
    out = {"label": label, "kind": KIND[kind], "detail": detail, "sortText": sort + label}
    if doc:
        out["documentation"] = {"kind": "markdown", "value": doc}
    if insert is not None:
        out["insertText"], out["insertTextFormat"] = insert, 2
    return out


def call(name, sig, block=False):
    """A snippet with a stop for each value: page("$1", "$2"):"""
    parts, n = [], 0
    for p in sig.split():
        what, t = p.split(":", 1)
        if t.endswith("?"):
            continue
        n += 1
        parts.append(f'"${{{n}:{what.strip("*")}}}"' if t == "str" else f"${{{n}:{what.strip('*')}}}")
    return f"{name}({', '.join(parts)})" + (":\n    $0" if block else "$0")


def complete(doc, line, col):
    now = doc.lines[line][:col] if line < len(doc.lines) else ""
    first = line
    while first and doc.lines[first].lstrip().startswith("."):  # a line that continues the one above
        first -= 1
    if first != line:
        now = "".join(x.strip() if i else x for i, x in enumerate([*doc.lines[first:line], now]))
    target, heads = doc.enclosing(first)
    data = dict(doc.prog.data) if doc.prog else {n: None for n in re.findall(r"^data (\w+)", doc.project_text(), re.M)}
    quote = re.search(r'([\w.-]*)\(\s*(?:[^()"]|"[^"]*")*"([^"]*)$', now)
    if now.count('"') % 2:
        what = quote[1].split(".")[-1] if quote else ""
        names = {"style": library.STYLES, "palette": library.PALETTES}.get(what)
        if "dark:" in now or "light:" in now:
            names = library.PALETTES
        if names:
            return [item(n, "color", "built in", "Needs no AI.") for n in names]
        if what == "to":
            return [item(p, "value", "page") for p in re.findall(r'\bpage\("[^"]*",\s*"([^"]*)"', doc.project_text())]
        if what in ("calls", "stat", "form"):
            return [item(p, "value", "route") for p in re.findall(r'\b(?:route|compute)\("([^"]*)"', doc.project_text())]
        if what == "include":
            return [item(p.name, "file") for p in sorted(doc.path.parent.glob("*.vpp")) if p != doc.path]
        return []
    if re.match(r"\s*#", now):
        return []
    if re.match(r"with\s+[\w-]*$", now):
        return [item(t, "keyword", d, insert=t + ":\n    $0") for t, d in WITH.items()]
    if re.search(r"\bUI\.\w*$", now):
        return [item(n, "method", m.summary, insert=call(n, m.sig)) for n, m in keywords.UI_RULES.items()]
    m = re.match(r"\s*([\w-]+)(?:\(|\.)", now)
    if m and re.search(r"[)\w]\.\w*$", now) and re.sub(r'"[^"]*"', "", now).count("(") == re.sub(r'"[^"]*"', "", now).count(")"):
        k = keywords.KEYWORDS.get((target, m[1]))
        used = re.findall(r"\)\.(\w+)", now)
        return [item(x, "method", keywords.mod(target, x).summary, insert=call(x, keywords.mod(target, x).sig)) for x in (k.mods if k else ()) if x not in used]
    if target == "data" or re.match(r"data\s+\w+\s*:", now):
        if re.search(r":\s*\w*$", now):
            return [item(t, "class", d) for t, d in {**keywords.TYPES, "list(text)": "Many values. Also list(int), list(date) or choices such as list(red | green)."}.items()] + [item(n, "class", "a link to a row") for n in data]
        return []
    if now.strip() and "(" in now:  # inside the brackets
        out = [item(n, "class", "data", sort="1") for n in data]
        inside = re.search(r"\b(?:takes|returns)\([^)]*:\s*\w*$", now)
        if inside:
            return [item(t, "class", d) for t, d in {**keywords.TYPES, **keywords.LIST_TYPES}.items()]
        used = re.search(r"\b([A-Z]\w*)", now)
        if doc.prog and used and used[1] in doc.prog.data:
            out += [item(f.name, "field", f"{used[1]}, {f.type}", sort="0") for f in doc.prog.data[used[1]].fields]
        sig = keywords.KEYWORDS.get((target, m[1])) if m else None
        if sig and sig.name in ("form", "button"):
            out += [item(x, "value", sort="0") for x in (("login", "register") if sig.name == "form" else ("login", "logout"))]
        last = re.search(r"([\w]+)\([^()]*$", now)
        if target == "rules" and last and last[1] == "by":
            roles = re.findall(r"^\s+role\((\w[\w-]*)\)", doc.project_text(), re.M)
            return [item(x, "value", sort="0") for x in (*WORDS, *roles)] + out
        spec = keywords.MODS.get(last[1]).sig if last and last[1] in keywords.MODS else sig.sig if sig else ""
        if spec.startswith("icon:icon") and "," not in now:
            out = [item(x, "value", "icon", sort="0") for x in ICONS]
        for t in re.findall(r":([\w-]+(?:\|[\w-]+)+)", spec):
            out += [item(x, "value", sort="0") for x in t.split("|")]
        return out
    if re.match(r"\s*[\w-]*$", now):
        if not target:
            out = [item(n, "keyword", d, insert=i) for n, (i, d) in TOP.items()]
            return out + [item("with " + t, "keyword", d, insert=f"with {t}:\n    $0") for t, d in WITH.items()]
        around = heads[0][0] if heads else ""
        here = [k for (t, _), k in keywords.KEYWORDS.items() if t == target]
        first = {"web-ui": "page", "tui": "screen", "tests": "test"}.get(target)
        if first:
            here = [k for k in here if (k.name == first) == (around == "with")]
        special = {"tabs": "tab", "static-table": "line"}
        here = [k for k in here if (k.name == special[around] if around in special else k.name not in special.values())]
        out = [item(k.name, "keyword", k.summary, f"{k.summary}\n```vpp\n{k.example}\n```", call(k.name, k.sig, k.block == "required")) for k in here]
        return out + ([item("UI", "keyword", "A rule for the whole app.", insert="UI.")] if around == "with" and first and target != "tests" else [])
    return []


def sign(k, name):
    return f"**{name}**\n\n{k.summary}"


def hover(doc, line, col):
    word, a, b = doc.word(line, col)
    target, _ = doc.enclosing(line)
    bare = word.lstrip(".").strip('"')
    text = doc.lines[line] if line < len(doc.lines) else ""
    parts = []
    if word.startswith("."):
        rule = keywords.UI_RULES.get(bare) if text.strip().startswith("UI") else keywords.MODS.get(f"{target}/{bare}") or keywords.MODS.get(bare)
        if rule:
            parts.append(f"**.{bare}()**\n\n{rule.summary}")
    elif word.startswith('"'):
        made = {"style": library.STYLES, "palette": library.PALETTES}
        for kind, names in made.items():
            if re.search(rf"{kind}\([^)]*{re.escape(word)}", text):
                value = names.get(bare)
                who = "built in"
                if not value and doc.app:
                    e = next((e for e in doc.app.lock.words.values() if e["kind"] == kind and e["word"] == bare), None)
                    value, who = (e["value"], "by " + e["by"]) if e else (None, "")
                parts.append(f"**{bare}**, a {kind} ({who})\n\n" + ", ".join(f"{k} {v}" for k, v in value.items() if k != "colors")
                             if value else f"**{bare}**, a {kind}. The AI works out what it means when you build.")
    else:
        k = keywords.KEYWORDS.get((target, bare))
        if k and re.match(rf"\s*{re.escape(bare)}\b", text):
            parts.append(f"{sign(k, k.name)}\n```vpp\n{k.example}\n```")
            if k.mods:
                parts.append("Add: " + ", ".join(f"`.{m}()`" for m in k.mods))
        elif doc.prog and bare in doc.prog.data:
            d = doc.prog.data[bare]
            parts.append(f"```vpp\ndata {bare}:\n" + "\n".join(f"    {f.name}: {' | '.join(f.options) or f.type}{'?' if f.optional else ''}" for f in d.fields) + "\n```")
        elif bare in {**keywords.TYPES, **keywords.LIST_TYPES} and ":" in text:
            parts.append(f"**{bare}**\n\n{ {**keywords.TYPES, **keywords.LIST_TYPES}[bare]}")
        elif bare in WITH and "with" in text:
            parts.append(f"**{bare}**\n\n{WITH[bare]}")
        elif bare in TOP and a == 0:
            parts.append(f"**{bare}**\n\n{TOP[bare][1]}")
    if doc.app and parts:
        said = [t for loc, t in doc.app.out.decisions if loc == Loc(doc.label, line + 1)]
        if said:
            parts.append("Decided for you:\n" + "\n".join(f"- {t}" for t in said))
    return {"contents": {"kind": "markdown", "value": "\n\n".join(parts)}, "range": place(line, a, b)} if parts else None


def definition(doc, line, col):
    word, _, _ = doc.word(line, col)
    if not doc.prog or not word:
        return None
    bare, loc = word.strip('"').lstrip("."), None
    if word.startswith('"'):
        path = bare.split("#")[0]
        for t, (_, block) in doc.prog.targets.items():
            for s in walk(block):
                if (s.head == "page" and s.args[1] == path) or (s.head in ("route", "compute") and s.args[0] == path):
                    loc = s.loc
        for at, p in doc.prog.links:
            if at == Loc(doc.label, line + 1) and p.name == Path(bare).name:
                return {"uri": p.resolve().as_uri(), "range": place(0)}
    elif bare in doc.prog.data:
        loc = doc.prog.data[bare].loc
    if not loc:
        return None
    file = doc.path if loc.file == doc.label else doc.prog.files.get(loc.file, (None,))[0]
    return {"uri": file.resolve().as_uri() if file != doc.path else doc.uri, "range": place(loc.line - 1)} if file else None


def symbols(doc):
    if not doc.prog:
        return []
    mine = lambda x: x.loc.file == doc.label

    def one(name, kind, loc, children=(), detail=""):
        r = place(loc.line - 1, 0, len(doc.lines[loc.line - 1]))
        for c in children:
            r["end"] = max(r["end"], c["range"]["end"], key=lambda e: (e["line"], e["character"]))
        return {"name": name, "kind": kind, "detail": detail, "range": r, "selectionRange": place(loc.line - 1, 0, len(doc.lines[loc.line - 1])), "children": list(children)}

    def tree(block):
        out = []
        for s in block:
            if mine(s) and s.head != "UI":
                arg = next((str(a) for a in s.args if isinstance(a, (str, Name))), "")
                out.append(one(f"{s.head} {arg[:50]}".strip(), 12 if s.head in ("route", "compute", "every", "consume") else 19, s.loc, tree(s.block)))
        return out
    out = [one(d.name, 5, d.loc, [one(f.name, 8, f.loc, detail=f.type) for f in d.fields], "data") for d in doc.prog.data.values() if mine(d)]
    return out + [one("with " + t, 3, loc, tree(block)) for t, (loc, block) in doc.prog.targets.items() if loc.file == doc.label]


def diagnostics(doc):
    out = []
    for line, severity, message, hint in doc.problems:
        t = doc.lines[line - 1] if line <= len(doc.lines) else ""
        a, b = len(t) - len(t.lstrip()), len(t.rstrip())
        m = re.search(r"'([^']+)'", message)
        if m and severity == 1:
            hit = re.search(rf"(?<![\w-]){re.escape(m[1])}(?![\w-])", t)
            a, b = (hit.start(), hit.end()) if hit else (a, b)
        out.append({"range": place(line - 1, a, max(b, a + 1)), "severity": severity, "source": "V++",
                    "message": message + (f"\n{hint}" if hint else ""), "data": hint})
    return out


def fixes(doc, wanted):
    """'did you mean' becomes one click."""
    out = []
    for d in wanted.get("context", {}).get("diagnostics", []):
        m = re.search(r"did you mean '([^']+)'", d.get("message", ""))
        r = d["range"]
        old = doc.lines[r["start"]["line"]][r["start"]["character"]:r["end"]["character"]] if r["start"]["line"] < len(doc.lines) else ""
        if m and re.fullmatch(r"[\w/.#-]+", old):
            out.append({"title": f"Change to '{m[1]}'", "kind": "quickfix", "diagnostics": [d], "isPreferred": True,
                        "edit": {"changes": {doc.uri: [{"range": r, "newText": m[1]}]}}})
        if "use spaces, not tabs" in d.get("message", ""):
            out.append({"title": "Change all tabs to spaces", "kind": "quickfix", "diagnostics": [d], "isPreferred": True,
                        "edit": {"changes": {doc.uri: tidy(doc)}}})
    return out


def tidy(doc):
    """Tabs become four spaces, spaces at line ends go, and the file ends with one empty line. Text in quotes is left alone."""
    keep, inside = [], False
    for ln in doc.lines:
        if not inside:
            lead = re.match(r"\s*", ln)[0]
            ln2 = lead.replace("\t", "    ") + ln[len(lead):]
            keep.append(ln2 if ln.count('"""') % 2 else ln2.rstrip())
        else:
            keep.append(ln)
        if ln.count('"""') % 2:
            inside = not inside
    new = "\n".join(keep).rstrip("\n") + "\n"
    return [] if new == doc.text else [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": len(doc.lines), "character": 0}}, "newText": new}]


class Server:
    def __init__(self, source, sink):
        self.source, self.sink, self.docs, self.stopping = source, sink, {}, False

    def send(self, message):
        body = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode()
        self.sink.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.sink.flush()

    def read(self):
        size = None
        while True:
            ln = self.source.readline()
            if not ln:
                return None
            if ln in (b"\r\n", b"\n"):
                break
            if ln.lower().startswith(b"content-length:"):
                size = int(ln.split(b":")[1])
        return json.loads(self.source.read(size)) if size else {}

    def open(self, uri, text):
        others = {d.path: d.text for u, d in self.docs.items() if u != uri}
        self.docs[uri] = doc = Doc(uri, text, others)
        self.send({"method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": diagnostics(doc)}})

    def handle(self, method, p):
        uri = p.get("textDocument", {}).get("uri")
        doc = self.docs.get(uri)
        at = (p["position"]["line"], p["position"]["character"]) if "position" in p else (0, 0)
        if method == "initialize":
            return {"serverInfo": {"name": "V++", "version": __version__}, "capabilities": {
                "textDocumentSync": {"openClose": True, "change": 1, "save": True}, "hoverProvider": True, "definitionProvider": True,
                "documentSymbolProvider": True, "documentFormattingProvider": True, "codeActionProvider": {"codeActionKinds": ["quickfix"]},
                "completionProvider": {"triggerCharacters": [".", "(", '"', ":", " "]}}}
        if method == "shutdown":
            self.stopping = True
        elif method == "exit":
            raise SystemExit(0 if self.stopping else 1)
        elif method == "textDocument/didOpen":
            self.open(uri, p["textDocument"]["text"])
        elif method == "textDocument/didChange":
            self.open(uri, p["contentChanges"][-1]["text"])
        elif method == "textDocument/didSave":  # a build may have changed the lockfile, and other files may use this one
            for u, d in list(self.docs.items()):
                self.open(u, d.text)
        elif method == "textDocument/didClose":
            self.docs.pop(uri, None)
            self.send({"method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": []}})
        elif doc:
            if method == "textDocument/completion":
                return {"isIncomplete": False, "items": complete(doc, *at)}
            if method == "textDocument/hover":
                return hover(doc, *at)
            if method == "textDocument/definition":
                return definition(doc, *at)
            if method == "textDocument/documentSymbol":
                return symbols(doc)
            if method == "textDocument/codeAction":
                return fixes(doc, p)
            if method == "textDocument/formatting":
                return tidy(doc)
        return None

    def run(self):
        known = {"initialize", "shutdown"} | {f"textDocument/{x}" for x in ("completion", "hover", "definition", "documentSymbol", "codeAction", "formatting")}
        while (m := self.read()) is not None:
            if "method" not in m:
                continue
            try:
                result = self.handle(m["method"], m.get("params") or {})
            except SystemExit:
                raise
            except Exception:  # a broken half-typed line must never take the editor's help away
                traceback.print_exc(file=sys.stderr)
                result = None
            if "id" in m:
                if m["method"] in known:
                    self.send({"id": m["id"], "result": result})
                else:
                    self.send({"id": m["id"], "error": {"code": -32601, "message": f"{m['method']} is not supported"}})


def main():
    out = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    sys.stdout = sys.stderr  # nothing else may write into the conversation
    Server(sys.stdin.buffer, out).run()
