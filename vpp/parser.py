"""Turns V++ source into a tree. No AI is involved here."""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path


class VppError(Exception):
    def __init__(self, msg, loc=None, hint=None):
        self.msg, self.loc, self.hint = msg, loc, hint
        super().__init__(msg)

    def __str__(self):
        where = f"{self.loc}: " if self.loc else ""
        return f"{where}{self.msg}" + (f"\n    hint: {self.hint}" if self.hint else "")


@dataclass(frozen=True, order=True)
class Loc:
    file: str
    line: int

    def __str__(self):
        return f"{self.file}:{self.line}"


@dataclass(frozen=True)
class Name:
    """A bare word such as Task, login or signed-in. desc is True for -created."""
    text: str
    desc: bool = False

    def __str__(self):
        return self.text


@dataclass(frozen=True)
class Quantity:
    """5 per minute, 7 days, 2 to 10, 10gb, 70%."""
    kind: str  # rate | duration | range | size | percent
    value: float
    unit: str = ""
    upper: float = 0


@dataclass
class Call:
    name: str
    args: list
    kwargs: dict
    loc: Loc


@dataclass
class Stmt:
    head: str
    args: list
    kwargs: dict
    mods: list  # list[Call]
    block: list  # list[Stmt]
    loc: Loc
    has_block: bool = False

    def mod(self, name):
        return next((m for m in self.mods if m.name == name and not (name == "edit" and m.args)), None)

    def said(self, name):
        """.does("...") or .edit("..."). On a table, .edit() without a sentence is something else: it lets people change rows."""
        return next((m for m in self.mods if m.name == name and m.args), None)


@dataclass
class Field:
    name: str
    type: str
    options: list
    optional: bool
    default: object
    loc: Loc
    was: str = ""
    item: str = ""  # of a list: the type of what is in it
    choices: list = field(default_factory=list)  # of a list of choices

    @property
    def kind(self):
        """The type in words, for the AI."""
        return self.type if self.type != "list" else "list of " + ("any of " + ", ".join(self.choices) if self.choices else self.item)


class ListOf(list):
    """list("a", "b"), or list(text) where a type is meant."""

    def __str__(self):
        return f"list({', '.join(map(str, self))})"


@dataclass
class Data:
    name: str
    fields: list
    loc: Loc
    was: str = ""


@dataclass
class Program:
    path: Path
    name: str = "app"
    name_loc: Loc | None = None
    about: str = ""
    data: dict = field(default_factory=dict)
    targets: dict = field(default_factory=dict)  # name -> (Loc, [Stmt])
    ui: list = field(default_factory=list)  # top-level UI.* rules
    open_files: dict = field(default_factory=dict)
    links: list = field(default_factory=list)  # (Loc, path) of every include
    files: dict = field(default_factory=dict)  # name in a Loc -> (path, text) of every file


TOKEN = re.compile(
    r'''(?P<s3>"""(?:.|\n)*?""")|(?P<str>"(?:\\.|[^"\\\n])*")'''
    r"""|(?P<num>\d+(?:\.\d+)?)|(?P<name>[A-Za-z_](?:[\w-]*\w)?)|(?P<p>[()\[\]:,.=?|%\-])"""
)
SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800}
SIZES = {"kb", "mb", "gb", "tb"}
PLAN = ("people", "rules", "pages")  # what an app must do. Any agent can write it, in any language
TARGETS = (*PLAN, "backend", "web-ui", "helm", "host", "tui", "tests")


def unescape(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), s)


def logical_lines(text, file):
    """Yield (indent, loc, tokens). A line continues while brackets are open, and when the next one starts with a dot."""
    text = text.replace("\r\n", "\n")
    pos, line, depth, out = 0, 1, 0, []
    cur, indent, start = [], 0, None
    n = len(text)
    fresh = True
    while pos < n:
        if fresh and depth == 0:
            m = re.compile(r"[ \t]*").match(text, pos)
            if "\t" in m[0]:
                raise VppError("use spaces, not tabs, to indent", Loc(file, line))
            indent, pos, fresh = len(m[0]), m.end(), False
            continue
        c = text[pos]
        if c == "\n":
            if depth == 0:
                if cur:
                    out.append((indent, start, cur))
                cur, fresh = [], True
            pos += 1
            line += 1
        elif c in " \t":
            pos += 1
        elif c == "#":
            e = text.find("\n", pos)
            pos = n if e < 0 else e
        else:
            m = TOKEN.match(text, pos)
            if not m:
                what = "this text is missing its closing quote" if c == '"' else f"unexpected character {c!r}"
                raise VppError(what, Loc(file, line))
            loc = Loc(file, line)
            if not cur and c == "." and out:
                before, first, toks = out[-1]
                if indent <= before:
                    raise VppError("a line that starts with a dot belongs to the line above, so indent it more", loc)
                if toks[-1][1] != ":" or toks[-1][0] != "p":
                    out.pop()
                    cur, indent, start = toks, before, first
            if not cur:
                start = loc
            kind, v = m.lastgroup, m[0]
            if kind == "s3":
                body = v[3:-3]
                cur.append(("str", textwrap.dedent(body.lstrip("\n")).rstrip(), loc))
            elif kind == "str":
                cur.append(("str", unescape(v[1:-1]), loc))
            else:
                if v in "([":
                    depth += 1
                elif v in ")]":
                    depth -= 1
                    if depth < 0:
                        raise VppError(f"unmatched {v!r}", loc)
                cur.append((kind, v, loc))
            line += v.count("\n")
            pos = m.end()
    if depth:
        raise VppError("a bracket is never closed", start)
    if cur:
        out.append((indent, start, cur))
    return out


def source(text, line):
    """The text of the statement on this line, with the lines below that belong to it because they start with a dot."""
    lines = text.splitlines()
    out = [lines[line - 1]]
    for ln in lines[line:]:
        if not ln.lstrip().startswith("."):
            break
        out.append(ln)
    return textwrap.dedent("\n".join(out))


class Tokens:
    def __init__(self, toks, loc):
        self.t, self.i, self.loc = toks, 0, loc

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None, self.loc)

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def at(self, v):
        k, x, _ = self.peek()
        return x == v and k in ("p", "name")

    def eat(self, v):
        if self.at(v):
            self.i += 1
            return True
        return False

    def need(self, v, why=""):
        if not self.eat(v):
            got = self.peek()[1]
            raise VppError(f"expected {v!r}{why}, found {got!r}" if got else f"expected {v!r}{why}", self.peek()[2])

    def done(self):
        return self.i >= len(self.t)


def singular(u):
    return u[:-1] if u.endswith("s") else u


def parse_value(t: Tokens):
    kind, v, loc = t.next()
    if kind == "str":
        return v
    if kind == "p" and v == "-":
        k, v2, l2 = t.next()
        if k == "num":
            return -num(v2)
        if k == "name":
            return Name(v2, True)
        raise VppError("expected a name or number after '-'", l2)
    if kind == "num":
        x = num(v)
        if t.eat("%"):
            return Quantity("percent", x)
        k, u, l2 = t.peek()
        if k == "name":
            if u == "per":
                t.next()
                unit = singular(str(t.next()[1]))
                if unit not in SECONDS:
                    raise VppError(f"unknown time unit {unit!r}", l2, "use second, minute, hour, day or week")
                return Quantity("rate", x, unit)
            if u == "to":
                t.next()
                k3, hi, l3 = t.next()
                if k3 != "num":
                    raise VppError("expected a number after 'to'", l3)
                return Quantity("range", x, upper=num(hi))
            if singular(u) in SECONDS:
                t.next()
                return Quantity("duration", -x if t.eat("ago") else x, singular(u))
            if u.lower() in SIZES:
                t.next()
                return Quantity("size", x, u.lower())
            raise VppError(f"unknown unit {u!r}", l2)
        return x
    if kind == "name":
        if v in ("true", "yes"):
            return True
        if v in ("false", "no"):
            return False
        if v == "list" and t.eat("("):
            out = ListOf()
            while not t.eat(")"):
                out.append(parse_value(t))
                if not t.eat(",") and not t.at(")"):
                    raise VppError("expected ',' or ')' in the list", t.peek()[2])
            return out
        return Name(v)
    raise VppError(f"expected a value, found {v!r}" if v else "expected a value", loc)


def num(s):
    return float(s) if "." in s else int(s)


def parse_args(t: Tokens):
    args, kwargs = [], {}
    if not t.eat("("):
        return args, kwargs
    while not t.eat(")"):
        k, v, loc = t.peek()
        if k == "name" and t.peek(1)[1] == ":" and t.peek(1)[0] == "p":
            t.i += 2
            if v in kwargs:
                raise VppError(f"{v!r} is given twice", loc)
            kwargs[v] = parse_value(t)
        else:
            args.append(parse_value(t))
        if not t.at(")"):
            t.need(",", " between values")
    return args, kwargs


def parse_was(t, pattern):
    """The name that something had before: title: text was name"""
    if not (t.at("was") and t.peek()[0] == "name"):
        return ""
    t.next()
    k, name, loc = t.next()
    if k != "name" or not re.fullmatch(pattern, name or ""):
        raise VppError("was needs the old name", loc, "title: text was name")
    return name


def parse_field(t: Tokens):
    k, name, loc = t.next()
    if k != "name":
        raise VppError("expected a field name", loc)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise VppError(f"field name {name!r} must be lowercase letters, digits and _", loc)
    ftype, options, optional, default = None, [], False, None
    item, choices = "", []
    if t.eat(":"):
        k, ftype, l2 = t.next()
        if k != "name":
            raise VppError("expected a type", l2)
        if ftype == "list":
            if not t.eat("("):
                raise VppError("say what is in the list", l2, f"such as {name}: list(text)")
            while True:
                k, o, l3 = t.next()
                if k != "name":
                    raise VppError("expected a type, or choices with | between them", l3, "such as list(text) or list(red | green)")
                choices.append(o)
                if not t.eat("|"):
                    break
            if not t.eat(")"):
                raise VppError("expected ')' after what is in the list", t.peek()[2])
            item, choices = ("choice", choices) if len(choices) > 1 else (choices[0], [])
        if t.at("|"):
            options = [ftype]
            while t.eat("|"):
                k, o, l3 = t.next()
                if k != "name":
                    raise VppError("expected a choice after '|'", l3)
                options.append(o)
            ftype = "choice"
    if t.eat("?"):
        optional = True
    was = parse_was(t, r"[a-z][a-z0-9_]*")
    if t.eat("="):
        default = parse_value(t)
    if ftype is None:
        ftype = {"email": "email", "password": "password"}.get(name, "text")
    return Field(name, ftype, options, optional, default, loc, was, item, choices)


def parse_stmt(toks, loc):
    t = Tokens(toks, loc)
    k, head, _ = t.next()
    if k != "name":
        raise VppError(f"a line must start with a keyword, found {head!r}", loc)
    args, kwargs = parse_args(t)
    mods = []
    while t.eat("."):
        k, m, l2 = t.next()
        if k != "name":
            raise VppError("expected a word after '.'", l2)
        a, kw = parse_args(t)
        mods.append(Call(m, a, kw, l2))
    has_block = t.eat(":")
    if not t.done():
        raise VppError(f"unexpected {t.peek()[1]!r}", t.peek()[2])
    return Stmt(head, args, kwargs, mods, [], loc, has_block)


def parse_block(lines, i, indent):
    out = []
    while i < len(lines):
        ind, loc, toks = lines[i]
        if ind < indent:
            break
        if ind > indent:
            raise VppError("this line is indented more than the lines around it", loc)
        s = parse_stmt(toks, loc)
        i += 1
        if s.has_block:
            if i >= len(lines) or lines[i][0] <= indent:
                raise VppError(f"'{s.head}' ends with ':' but has nothing under it", loc)
            s.block, i = parse_block(lines, i, lines[i][0])
        out.append(s)
    return out, i


def parse_file(path, open_files=None) -> Program:
    """open_files holds text that an editor has not saved yet: {path: text}."""
    path = Path(path)
    prog = Program(path)
    prog.open_files = {Path(p).resolve(): t for p, t in (open_files or {}).items()}
    _parse_into(prog, path, path.name, set())
    return prog


def _parse_into(prog, path, label, seen):
    real = path.resolve()
    if real in seen:
        raise VppError(f"{label} includes itself")
    seen = seen | {real}
    try:
        text = prog.open_files[real] if real in prog.open_files else path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise VppError(f"cannot find {label}")
    prog.files[label] = (path, text)
    lines = logical_lines(text, label)
    i = 0
    while i < len(lines):
        ind, loc, toks = lines[i]
        if ind:
            raise VppError("this line should not be indented", loc)
        word = toks[0][1]
        t = Tokens(toks, loc)
        if word == "data":
            t.next()
            k, name, l2 = t.next()
            if k != "name" or not re.fullmatch(r"[A-Z][A-Za-z0-9]*", name or ""):
                raise VppError("data needs a name that starts with a capital letter", l2)
            if name in prog.data:
                raise VppError(f"data {name} already exists", l2, f"first defined at {prog.data[name].loc}")
            was = parse_was(t, r"[A-Z][A-Za-z0-9]*")
            t.need(":", " after the data name")
            fields = []
            i += 1
            if t.done():
                if i >= len(lines) or lines[i][0] == 0:
                    raise VppError(f"data {name} has no fields", loc)
                fi = lines[i][0]
                while i < len(lines) and lines[i][0] > 0:
                    if lines[i][0] != fi:
                        raise VppError("fields must line up", lines[i][1])
                    ft = Tokens(lines[i][2], lines[i][1])
                    fields.append(parse_field(ft))
                    if not ft.done():
                        raise VppError(f"unexpected {ft.peek()[1]!r}", ft.peek()[2])
                    i += 1
            else:
                fields.append(parse_field(t))
                while t.eat(","):
                    fields.append(parse_field(t))
                if not t.done():
                    raise VppError(f"unexpected {t.peek()[1]!r}", t.peek()[2])
            prog.data[name] = Data(name, fields, loc, was)
        elif word == "with":
            t.next()
            k, target, l2 = t.next()
            if target not in TARGETS:
                raise VppError(f"unknown target {target!r}", l2, "targets are " + ", ".join(TARGETS))
            t.need(":", " after the target")
            if not t.done():
                raise VppError("put the contents of 'with' on the next lines", loc)
            i += 1
            if i >= len(lines) or lines[i][0] == 0:
                raise VppError(f"'with {target}:' has nothing under it", loc)
            block, i = parse_block(lines, i, lines[i][0])
            if i < len(lines) and lines[i][0] != 0:
                raise VppError("this line does not line up with the lines above", lines[i][1])
            if target in prog.targets:
                prog.targets[target][1].extend(block)
            else:
                prog.targets[target] = (loc, block)
        elif word == "app":
            s = parse_stmt(toks, loc)
            if len(s.args) not in (1, 2) or not all(isinstance(a, str) for a in s.args) or s.mods or s.has_block:
                raise VppError('write app("Your app name"), or app("Your app name", "what it is for")', loc)
            prog.name, prog.name_loc, prog.about = s.args[0], loc, s.args[1] if len(s.args) > 1 else ""
            i += 1
        elif word == "include":
            s = parse_stmt(toks, loc)
            if len(s.args) != 1 or not isinstance(s.args[0], str):
                raise VppError('write include("other.vpp")', loc)
            prog.links.append((loc, path.parent / s.args[0]))
            _parse_into(prog, path.parent / s.args[0], s.args[0], seen)
            i += 1
        elif word == "UI":
            prog.ui.append(parse_stmt(toks, loc))
            i += 1
        else:
            raise VppError(f"{word!r} cannot be used here", loc,
                           "the top level holds app, data, UI, include and with")
