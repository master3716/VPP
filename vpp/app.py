"""Checks that a whole script makes sense and prepares it for the generators."""
import base64
import json
import re
from types import SimpleNamespace

from . import keywords, parts, race, resolve
from .emit import Output
from .parser import ListOf, Name, Quantity, SECONDS, VppError

RESERVED = {"is_admin", "id", "created_at", "owner_id", "password_hash", "page", "size", "q"}
RUST_WORDS = set("as async await box break const continue dyn else enum extern false final fn for if impl in let loop "
                 "macro match mod move mut override priv pub ref return static struct trait true try type typeof union "
                 "unsafe unsized use virtual where while yield abstract become do gen".split())
RUST_NO = {"self", "super", "crate"}


def snake(s):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", s).lower()


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "app"


def plural(s):
    if re.search(r"[^aeiou]y$", s):
        return s[:-1] + "ies"
    return s + ("es" if re.search(r"(s|x|z|ch|sh)$", s) else "s")


def label(s):
    s = s.replace("_", " ").replace("-", " ")
    return s[:1].upper() + s[1:]


def seconds(q):
    return int(q.value * SECONDS[q.unit])


def walk(stmts):
    for s in stmts:
        yield s
        yield from walk(s.block)


class Model:
    def __init__(self, data, prog):
        self.name, self.loc, self.fields = data.name, data.loc, data.fields
        self.snake = snake(data.name)
        self.table = plural(self.snake)
        self.api = "/api/" + self.table.replace("_", "-")
        self.crud = None
        self.was = plural(snake(data.was)) if data.was else ""

    def field(self, name, loc, why):
        for f in self.fields:
            if f.name == name:
                return f
        raise VppError(f"{why}: {self.name} has no field {name!r}", loc,
                       keywords.suggest(name, [f.name for f in self.fields]))

    @property
    def guard(self):
        """The rule about admins, if this data has one."""
        return next((self.crud.mod(x) for x in ("write", "admins", "follows") if self.crud and self.crud.mod(x)), None)

    def title_field(self):
        """The field that stands for the row in menus and headings."""
        for want in ("title", "name", "label", "email"):
            for f in self.fields:
                if f.name == want:
                    return f
        return next((f for f in self.fields if f.type == "text"), self.fields[0])


INSIDE = {  # what the AI is told about the HTML of a part
    "page": "the parts of the page, with h1, h2, h3, p, .card, .btn, .btn.quiet, .badge, .input, .muted, .number, table",
    "form": "form.form, label, .input, .btn, .muted",
    "stat": ".stat, .number, .muted",
    "chart": ".card, dl, dt, dd, .bar",
    "progress": ".progress, progress, .muted",
}
ITEMS = ("text", "int", "number", "email", "url", "date")  # what a list can hold
LOOKS = ("style", "align", "size", "live")  # what a line looks like, and not what it does
STILL = ("page", "screen", "tabs", "tab", "details", "show", "text", "heading", "subheading", "divider", "list", "steps", "code", "note", "quote", "badge", "image", "static-table", "line", "section", "row", "column", "grid", "card", "mail", "cors", "port")
TWINS = ("form", "table", "cards", "board", "ranking", "people", "stat", "chart", "progress", "calendar", "gauge", "widget")
ROWS_INSIDE = {
    "table": 'table, thead th[data-field="name"], tbody tr, td[data-field="name"], .badge, .btn',
    "cards": '.card, .card h3, dl > div[data-field="name"], dt, dd, .badge, .btn',
    "board": ".lane, .lane h3, .lane .card, .card p, .badge, .input",
    "calendar": ".month, .day, .day time, .event, .btn",
    "ranking": ".podium .card, .standings li, .place, .who, .score, .stepper, .badge, .btn",
}
PROSE = {"text", "list", "steps", "line", "note", "quote", "hero", "details"}


def fold(text, loc):
    """Text in three quotes may be wrapped over many lines of the script. On the page it is one paragraph."""
    if "\n" not in text:
        return text
    if re.search(r"\n[ ]*\n", text.strip()):
        raise VppError("this text has an empty line in it", loc, "write each paragraph as its own text")
    return " ".join(text.split())


class App:
    def __init__(self, prog):
        self.prog, self.out = prog, Output()
        self.requests, self.assets = [], set()
        self.values = {}
        self.models = {n: Model(d, prog) for n, d in prog.data.items()}
        self.start = prog.name_loc or (min(loc for loc, _ in prog.targets.values()) if prog.targets else None)
        if not prog.targets:
            raise VppError(f"{prog.path.name} builds nothing yet", hint="add a block such as 'with web-ui:'")
        for s in prog.ui:
            keywords.check_stmt(s, None, prog)
        for t, (_, block) in prog.targets.items():
            for s in block:
                keywords.check_stmt(s, t, prog)
        self.login = None
        self.check_data()
        self.collect_backend()
        self.ui = {}
        for t in ("web-ui", "tui"):
            rules = {}
            for s in prog.ui + [s for s in self.block(t) if s.head == "UI"]:
                for m in s.mods:
                    rules[m.name] = (m.args[0], m.loc)
                    if len(m.kwargs) > 1:
                        raise VppError("UI.palette takes dark: or light:, not both", m.loc)
                    for other, word in m.kwargs.items():
                        if not isinstance(word, str):
                            raise VppError(f"UI.palette: put the {other} palette in quotes", m.loc)
                        rules["other"], rules["other-mode"] = (word, m.loc), (other, m.loc)
            self.ui[t] = rules
        self.ask_words()
        for s in walk(self.block("tui")):
            if s.head in PROSE - {"text"}:  # a terminal keeps the lines of a text
                s.args = [fold(x, s.loc) if isinstance(x, str) else x for x in s.args]
        for s in walk(self.block("web-ui")):
            if s.head in PROSE:
                s.args = [fold(x, s.loc) if isinstance(x, str) else x for x in s.args]
            if s.head == "image" and not re.match(r"https?://", s.args[0]):
                s.args[0] = self.asset(s.args[0], s.loc)
            if s.mod("picture"):
                s.mod("picture").args[0] = self.asset(s.mod("picture").args[0], s.loc)
        if "logo" in self.ui["web-ui"]:
            name, loc = self.ui["web-ui"]["logo"]
            self.ui["web-ui"]["logo"] = (self.asset(name, loc), loc)
        if "source" in self.ui["web-ui"]:
            address, loc = self.ui["web-ui"]["source"]
            if not re.fullmatch(r"https?://[\w.-]+(:\d+)?([/?#]\S*)?", address):
                raise VppError(f"{address!r} is not a web address", loc, 'write it like UI.source("https://github.com/you/app")')

    def block(self, target):
        return self.prog.targets.get(target, (None, []))[1]

    def loc(self, target):
        return self.prog.targets[target][0]

    def asset(self, name, loc):
        """A picture next to the script, as a data: address, so the program needs no other files."""
        kinds = {".svg": "svg+xml", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}
        root = self.prog.path.resolve().parent
        path = (root / name).resolve()
        if path.suffix.lower() not in kinds:
            raise VppError(f"{name!r} is not a picture", loc, "use " + ", ".join(kinds))
        if root not in path.parents:
            raise VppError(f"{name} is outside the script's folder", loc, "move it next to the script")
        try:
            data = path.read_bytes()
        except OSError:
            raise VppError(f"cannot find the picture {name}", loc)
        if len(data) > 2_000_000:
            raise VppError(f"{name} is over 2 MB", loc, "make it smaller")
        if path.suffix.lower() == ".svg":
            data = data.replace(b"\r\n", b"\n")
        self.assets.add(name.replace("\\", "/"))
        return f"data:image/{kinds[path.suffix.lower()]};base64," + base64.b64encode(data).decode()

    def request(self, r):
        if r.id not in [x.id for x in self.requests]:
            self.requests.append(r)
        return r.id

    # ---- the same thing twice ----
    def written_line(self, s):
        """A line the way another agent needs to see it: what it makes, not how it looks."""
        def say(v):
            return v.text if isinstance(v, Name) else str(v) if isinstance(v, (ListOf, Quantity)) else json.dumps(v, ensure_ascii=False, default=str)

        def call(name, args, kwargs):
            return f"{name}({', '.join([*map(say, args), *(f'{k}: {say(v)}' for k, v in kwargs.items())])})"
        return call(s.head, s.args, s.kwargs) + "".join("." + call(m.name, m.args, m.kwargs) for m in s.mods if m.name not in LOOKS)

    def show_neighbors(self):
        """Tells the author and the reviewers of each piece of AI code what the other lines make, so that nothing is made twice.

        It is not part of the question's id. An answer stays, and only its approval is looked at again when a new line comes next to it."""
        asked = [(s, i, "web-ui", "page") for s, i in self.widgets + self.extras + self.edits]
        asked += [(s, i, "tui", "screen") for s, i in self.tui.widgets + self.tui.extras + self.tui.edits]
        asked += [(s, self.code[id(s)][0], "backend", None) for s in self.block("backend") if id(s) in self.code and s.head != "compute"]
        seen = {}
        for s, rid, target, unit in asked:
            tops = self.block(target)
            if unit:
                tops = [t for t in tops if t.head not in (unit, "UI", "server")] + [t for t in tops if t.head == unit and any(x is s for x in walk([t]))]
            lines, beside = seen.setdefault(rid, ([], set()))

            def add(stmts, depth):
                for x in stmts:
                    text = self.written_line(x)
                    if x is s:
                        text += "   <- the line you work on"
                    elif x.head not in STILL or x.said("does") or x.said("edit"):
                        beside.add(text)
                    line = f"{x.loc}: {'  ' * depth}{text}"
                    if line not in lines:
                        lines.append(line)
                    add(x.block, depth + 1)
            add(tops, 0)
        for r in self.requests:
            if r.id in seen:
                lines, beside = seen[r.id]
                r.beside = sorted(beside)
                if beside:
                    r.prompt += resolve.NEIGHBORS.format(where="in this backend" if r.kind == "rust" else "on this page or screen", lines="\n".join(lines))

    def find_twins(self):
        """The same line twice in one place is nearly always a mistake. It is a warning, because scripts that work must keep working."""
        def look(stmts, where, seen):
            for s in stmts:
                key = (where, self.written_line(s))
                if s.head in TWINS:
                    if key in seen:
                        self.warnings.append(VppError(f"{seen[key]} already makes this {s.head}, so it is here twice", s.loc, "take one of the two lines out"))
                    seen.setdefault(key, s.loc)
                inside = s.head in ("show", "tab", "details")  # people do not see all of these at once
                look(s.block, (*where, self.written_line(s), str(s.loc)) if inside else where, seen)
        for target, unit in (("web-ui", "page"), ("tui", "screen")):
            for top in self.block(target):
                if top.head == unit:
                    look(top.block, (), {})

    # ---- data ----
    def check_data(self):
        tables = {}
        for m in self.models.values():
            if m.table in tables or (m.table in ("sessions", "login_attempts", "job_runs", "files", "links", "outbox") or m.table.startswith("vpp_")):
                raise VppError(f"{m.name} would use the table name {m.table!r}, which is taken", m.loc, "rename it")
            tables[m.table] = m
            seen = set()
            if m.was in [x.table for x in self.models.values()]:
                raise VppError(f"{m.name}: the old name is still used by other data", m.loc, "remove was, or give the other data another name")
            for f in m.fields:
                if f.was and (f.was in [x.name for x in m.fields] or f.type == "password"):
                    raise VppError(f"{f.name}: was {f.was} is not possible here", f.loc, "was names a field that is no longer there")
                if f.name in RESERVED or f.name in RUST_NO:
                    raise VppError(f"the field name {f.name!r} is reserved", f.loc)
                if f.name in seen:
                    raise VppError(f"{m.name} has two fields called {f.name!r}", f.loc)
                seen.add(f.name)
                if f.type == "list":
                    if f.optional:
                        raise VppError("a list needs no ?, because it may be empty already", f.loc)
                    if f.item in self.models:
                        raise VppError(f"a list cannot hold links to {f.item}", f.loc, "use crud(...).owned() to give each user their own rows" if f.item == "User" else f"make other data for it, such as data {m.name}{f.item}: {m.snake}: {m.name}, {self.models[f.item].snake}: {f.item}")
                    if not f.choices and f.item not in ITEMS:
                        raise VppError(f"a list cannot hold {f.item!r}", f.loc, "it can hold " + ", ".join(ITEMS) + ", or choices such as list(red | green)")
                    if len(set(f.choices)) != len(f.choices):
                        raise VppError("two choices are the same", f.loc)
                    self.check_list(f)
                    continue
                if f.type not in keywords.TYPES and f.type != "choice" and f.type not in self.models:
                    raise VppError(f"unknown type {f.type!r}", f.loc,
                                   keywords.suggest(f.type, list(keywords.TYPES) + list(self.models)))
                if f.type == m.name:
                    raise VppError(f"{m.name} cannot link to itself yet", f.loc)
                if len(set(f.options)) != len(f.options):
                    raise VppError("two choices are the same", f.loc)
                self.check_default(f)
        self.files = None

    def check_list(self, f):
        d = f.default
        if d is None:
            return
        good = {"int": lambda v: type(v) is int, "number": lambda v: type(v) in (int, float), "choice": lambda v: isinstance(v, Name) and v.text in f.choices,
                "date": lambda v: False}.get(f.item, lambda v: isinstance(v, str))
        if not isinstance(d, ListOf) or not all(good(v) for v in d):
            raise VppError(f"{f.name} cannot have that default", f.loc, f'such as {f.name}: list(text) = list("home", "work")')
        f.default = ListOf(v.text if isinstance(v, Name) else v for v in d)

    def check_default(self, f):
        d = f.default
        if d is None:
            return
        ok = {"text": isinstance(d, str), "long": isinstance(d, str), "email": isinstance(d, str),
              "url": isinstance(d, str), "bool": isinstance(d, bool),
              "int": type(d) is int, "number": type(d) in (int, float),
              "choice": isinstance(d, Name) and d.text in f.options}.get(f.type, False)
        if not ok:
            raise VppError(f"{f.name} cannot have that default", f.loc,
                           "use one of its choices" if f.type == "choice" else None)
        if f.type == "choice":
            f.default = d.text

    # ---- backend ----
    def one(self, block, head):
        found = [s for s in block if s.head == head]
        if len(found) > 1:
            raise VppError(f"{head} can be used once", found[1].loc, f"it is already at {found[0].loc}")
        return found[0] if found else None

    def collect_backend(self):
        b, out = self.block("backend"), self.out
        self.pg, self.mq = self.one(b, "postgres"), self.one(b, "rabbitmq")
        self.port_s, self.login = self.one(b, "port"), self.one(b, "login")
        self.port = self.port_s.args[0] if self.port_s else 8080
        if self.port > 65535:
            raise VppError("ports go up to 65535", self.port_s.loc)
        self.routes, self.publishes, self.consumes, self.jobs = [], [], [], []
        self.user = None
        self.admins = self.login and self.login.mod("admins")
        self.mail, self.google = self.one(b, "mail"), self.login and self.login.mod("google")
        self.accounts_need_email = bool(self.google or self.login and self.mail and self.mail.mod("confirm"))
        if self.login:
            self.user = u = self.models[self.login.args[0].text]
            types = {f.name: f.type for f in u.fields}
            if types.get("email") != "email" or types.get("password") != "password":
                raise VppError(f"login needs {u.name} to have the fields email and password", self.login.loc)
            for f in u.fields:
                if f.type in self.models:
                    raise VppError("login data cannot link to other data yet", f.loc)
            out.decide(self.login.loc, "Passwords are hashed with Argon2id and must have at least 8 characters.")
            if not self.login.mod("limit"):
                out.decide(self.login.loc, "At most 5 sign-in attempts per minute for one account. Change it with .limit().")
            if not self.login.mod("session"):
                out.decide(self.login.loc, "A sign-in lasts 7 days. Change it with .session().")
            if not self.login.mod("closed"):
                out.decide(self.login.loc, "Anyone can register. Turn that off with .closed().")
            if self.admins:
                out.decide(self.admins.loc, "The first account that registers becomes the admin, so register yourself right after the first start.")
                if self.login.mod("closed"):
                    raise VppError(".admins() needs people to be able to register", self.admins.loc, "remove .closed()")
        for m in self.models.values():
            for f in m.fields:
                if f.type == "password" and m is not self.user and "backend" in self.prog.targets:
                    raise VppError("only the data used by login can hold a password", f.loc)
                if self.user and f.type == self.user.name:
                    raise VppError(f"fields cannot link to {self.user.name} yet", f.loc,
                                   "use crud(...).owned() to give each user their own rows")
        if self.mail:
            if not re.fullmatch(r"(?:[^<>@\r\n]*<[^<>@\s]+@[^<>@\s]+\.[^<>@\s]+>|[^<>@\s]+@[^<>@\s]+\.[^<>@\s]+)", self.mail.args[0]):
                raise VppError(f"{self.mail.args[0]!r} is not a sender", self.mail.loc, 'write it like "Tasks <hello@example.com>"')
            if self.mail.mod("confirm") and not self.login:
                raise VppError(".confirm() needs login", self.mail.loc)
            out.decide(self.mail.loc, "The server needs SMTP_URL, the address of your mail server, and APP_URL, the address that people open. 'vpp run' prints emails instead of sending them.")
            if self.login:
                out.decide(self.mail.loc, "People can ask for a link to choose a new password. It works once, for an hour.")
        if self.google:
            for f in self.user.fields:
                if f.type != "password" and f.name != "email" and f is not self.google_name() and not f.optional and f.default is None and f.type not in ("bool", "list"):
                    raise VppError(f"Google does not tell us {f.name!r}", f.loc, "add ? or a default to it, or remove .google()")
            out.decide(self.google.loc, "The server needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET from console.cloud.google.com, and APP_URL, the address that people open.")
        for m in self.models.values():
            for f in m.fields:
                if f.type in ("file", "image"):
                    if m is self.user:
                        raise VppError("accounts cannot hold files yet", f.loc, f"make other data for it, such as data Profile: {f.name}: {f.type}")
                    self.files = self.files or f
        need_pg = need_mq = None
        for s in b:
            if s.head in ("crud", "login", "every") or (s.head == "consume" and s.mod("does")):
                need_pg = need_pg or s
            if s.head in ("publish", "consume"):
                need_mq = need_mq or s
            if s.head == "crud":
                m = self.models[s.args[0].text]
                if m is self.user:
                    raise VppError(f"crud({m.name}) would let people edit accounts", s.loc,
                                   "accounts are handled by login")
                if m.crud:
                    raise VppError(f"crud({m.name}) is already at {m.crud.loc}", s.loc)
                if s.mod("owned") and not self.login:
                    raise VppError(".owned() needs login", s.mod("owned").loc)
                m.crud = s
                for a in s.mod("search").args if s.mod("search") else []:
                    if m.field(a.text, s.loc, "search").type not in ("text", "long", "email", "url"):
                        raise VppError(f"cannot search in {a.text!r}, which is not text", s.loc)
                if s.mod("search") and not s.mod("search").args:
                    raise VppError(".search needs the fields to search in", s.loc)
                if s.mod("sort"):
                    self.sort_column(m, s.mod("sort"))
                for a in s.mod("unique").args if s.mod("unique") else []:
                    m.field(a.text, s.mod("unique").loc, "unique")
                if s.mod("page") and s.mod("page").args[0] > 100:
                    raise VppError("pages hold at most 100 rows", s.loc)
                if m.guard:
                    self.check_guard(m)
                elif not self.login:
                    out.decide(s.loc, f"There is no login, so anyone who reaches the server can change {m.table}.")
                elif s.mod("public"):
                    w = "read and change" if s.mod("public").args else "read"
                    out.decide(s.loc, f"Anyone can {w} {m.table}, because of .public().")
                elif not s.mod("owned"):
                    out.decide(s.loc, f"Every signed-in user can read and change all {m.table}. Use .owned() to keep them apart.")
                if not s.mod("sort"):
                    out.decide(s.loc, "Newest rows come first. Change it with .sort().")
            elif s.head in ("route", "compute"):
                p = s.args[0]
                if not re.fullmatch(r"/api(/[a-z0-9-]+)+", p):
                    raise VppError("a route starts with /api/ and uses lowercase words", s.loc, 'such as "/api/stats"')
                if p in [r.args[0] for r in self.routes]:
                    raise VppError(f"the route {p} already exists", s.loc)
                if p.startswith("/api/auth"):
                    raise VppError("/api/auth belongs to login", s.loc)
                if not s.mod("does"):
                    raise VppError(f"{s.head} needs .does() to say what it does", s.loc)
                if not s.mod("returns"):
                    raise VppError(f"{s.head} needs .returns() to say what it answers with", s.loc, ".returns(total: int)")
                if s.head == "compute":
                    for k, v in (s.mod("takes").kwargs if s.mod("takes") else {}).items():
                        if isinstance(v, ListOf) and [str(x) for x in v] in (["int"], ["number"]):
                            s.mod("takes").kwargs[k] = Name(f"{v[0]}s")
                    if any(isinstance(v, ListOf) for m in ("takes", "returns") if s.mod(m) for v in s.mod(m).kwargs.values()):
                        raise VppError("compute only takes lists of int or number, and returns no lists", s.loc)
                    self.check_compute(s)
                for m in ("takes", "returns"):
                    for k, v in (s.mod(m).kwargs if s.mod(m) else {}).items():
                        if isinstance(v, ListOf):
                            what = str(v[0]) if len(v) == 1 and isinstance(v[0], Name) else ""
                            if what not in ITEMS or not re.fullmatch("[a-z][a-z0-9_]*", k):
                                raise VppError(f".{m}: say what is in the list {k!r}", s.loc, f"such as {k}: list(text)")
                            if m == "takes" and s.mod("method") and s.mod("method").args[0].text == "get":
                                raise VppError("a get route cannot take a list", s.loc, "use .method(post)")
                            continue
                        if s.head == "compute" and m == "takes" and isinstance(v, Name) and v.text in keywords.LIST_TYPES:
                            continue
                        if isinstance(v, Name) and v.text in ("file", "image"):
                            raise VppError(f".{m}: files only work in data", s.loc)
                        if isinstance(v, Name) and v.text in keywords.LIST_TYPES:
                            raise VppError(f".{m}: {v.text} only works in what compute takes", s.loc)
                        if not isinstance(v, Name) or v.text not in keywords.TYPES or not re.fullmatch("[a-z][a-z0-9_]*", k):
                            raise VppError(f".{m}: {k!r} needs a lowercase name and a type", s.loc,
                                           "types are " + ", ".join(keywords.TYPES))
                self.routes.append(s)
            elif s.head == "publish":
                if not s.mod("on"):
                    raise VppError("publish needs .on()", s.loc, ".on(create, Task)")
                m = self.models[s.mod("on").args[1].text]
                self.publishes.append((s, s.mod("on").args[0].text, m))
            elif s.head == "consume":
                if bool(s.mod("log")) == bool(s.mod("does")):
                    raise VppError("consume needs .log() or .does()", s.loc)
                if s.args[0] in [c.args[0] for c in self.consumes]:
                    raise VppError(f"the queue {s.args[0]!r} is already consumed", s.loc)
                self.consumes.append(s)
            elif s.head == "every":
                if not s.mod("does"):
                    raise VppError("every needs .does()", s.loc)
                self.jobs.append(s)
            elif s.head == "cors":
                for o in s.args:
                    if not re.fullmatch(r"https?://[^/\s]+", o):
                        raise VppError(f"{o!r} is not a site address", s.loc, 'such as "https://example.com"')
        for m in self.models.values():
            if m.guard and m.guard.name == "follows":
                r = self.models[m.field(m.guard.args[0].text, m.guard.loc, "follows").type]
                if not (r.guard and r.guard.name == "admins"):
                    raise VppError(f".follows() needs crud({r.name}).admins()", m.guard.loc)
        for s, _, m in self.publishes:
            if not m.crud:
                raise VppError(f"publish needs crud({m.name})", s.loc)
        for m in self.models.values():
            for f in m.fields:
                if m.crud and f.type in self.models and not self.models[f.type].crud:
                    raise VppError(f"{m.name}.{f.name} links to {f.type}, which has no crud", f.loc)
            for r in self.routes:
                if m.crud and (r.args[0] == m.api or r.args[0].startswith(m.api + "/")):
                    raise VppError(f"{r.args[0]} clashes with crud({m.name})", r.loc)
        if self.pg:
            need_pg = self.pg
        elif any(r.head == "route" for r in self.routes) or need_pg:
            need_pg = need_pg or next(r for r in self.routes if r.head == "route")
            out.decide(need_pg.loc, "Added a PostgreSQL database, because this line needs one.")
        if need_mq and not self.mq:
            out.decide(need_mq.loc, "Added RabbitMQ, because this line needs it.")
        self.mq = self.mq or need_mq
        self.pg = self.pg or need_pg

    def google_name(self):
        """The field that gets the name from someone's Google account."""
        return next((f for f in self.user.fields if f.type == "text" and f.name in ("name", "full_name", "nickname", "username", "title")), None)

    def check_guard(self, m):
        g, s = m.guard, m.crud
        if not self.admins:
            raise VppError(f".{g.name}() needs admins", g.loc, f"write login({self.user.name if self.user else 'User'}).admins()")
        if sum(bool(s.mod(x)) for x in ("write", "admins", "follows", "owned")) > 1:
            raise VppError("use one of .write(), .admins(), .follows() and .owned()", g.loc)
        if s.mod("public") and s.mod("public").args:
            raise VppError(f".{g.name}() and .public(write) cannot be used together", g.loc)
        who = {"write": "Only admins can change", "admins": "Admins add and delete, and each row's own admins can change,",
               "follows": "Whoever can change the linked row can change"}[g.name]
        self.out.decide(g.loc, f"{who} {m.table}. {'Anyone' if s.mod('public') else 'Every signed-in user'} can read them.")
        if g.name == "follows":
            f = m.field(g.args[0].text, g.loc, "follows")
            if f.type not in self.models or f.optional:
                raise VppError(f".follows needs a link that is always there, and {f.name} is not one", g.loc)

    def check_compute(self, s):
        if not s.mod("takes"):
            raise VppError("compute needs .takes(), because it only works with what it is given", s.loc,
                           "use route to read from the database")
        for m, allowed in (("takes", race.IN), ("returns", race.OUT)):
            for k, v in s.mod(m).kwargs.items():
                if not isinstance(v, Name) or v.text not in allowed:
                    raise VppError(f"compute cannot use {str(v)!r} in .{m}", s.loc, "it can use " + ", ".join(allowed))
                if not re.fullmatch("[a-z][a-z0-9_]*", k):
                    raise VppError(f".{m}: {k!r} must be lowercase letters, digits and _", s.loc)

    def compute_types(self, s):
        return [[(k, v.text) for k, v in s.mod(m).kwargs.items()] for m in ("takes", "returns")]

    def sort_column(self, m, mod):
        a = mod.args[0]
        if a.text in ("created", "created_at"):
            return "created_at", a.desc
        f = m.field(a.text, mod.loc, "sort")
        return f.name, a.desc

    # ---- open words ----
    def ask_words(self):
        for t in ("web-ui", "tui"):
            if t not in self.prog.targets:
                continue
            for rule, make in (("palette", resolve.palette_request), ("style", resolve.style_request)):
                word, loc = self.ui[t].get(rule, ("plain", self.loc(t)))
                self.ui[t][rule] = (self.request(make(word, loc)), loc)
                if word == "plain":
                    self.out.decide(loc, f"Uses the built-in 'plain' {rule}. Change it with UI.{rule}().")
            if "other" in self.ui[t]:
                word, loc = self.ui[t]["other"]
                self.ui[t]["other"] = (self.request(resolve.palette_request(word, loc)), loc)
        self.styles = {}
        for s in walk(self.block("web-ui")):
            m = s.mod("style")
            if m and s.head != "UI":
                self.styles.setdefault(m.args[0], (self.request(resolve.style_request(m.args[0], m.loc)), []))[1].append(m.loc)
        self.code = {}  # id(stmt) -> (request id, fn name)
        for s in self.routes:
            t, r = s.mod("takes"), s.mod("returns")
            if s.head == "compute":
                fn = "compute_" + s.args[0][5:].replace("/", "_").replace("-", "_")
                self.code[id(s)] = (self.request(resolve.compute_request(s.args[0], s.mod("does").args[0], fn, *self.compute_types(s), s.loc)), fn)
                continue
            io = ""
            if t:
                io += "input is an object with these values, already checked: " + ", ".join(
                    f"{k} ({v})" for k, v in t.kwargs.items()) + "\n"
            else:
                io += "input is null.\n"
            io += "The answer must be an object with: " + ", ".join(f"{k} ({v})" for k, v in r.kwargs.items())
            private = self.login and not s.mod("public")
            scope = ("user_id is always Some: count, read and change only the rows this user owns."
                     if private else "user_id is always None here.")
            self.ask_rust(s, "route_" + s.args[0][5:].replace("/", "_").replace("-", "_"), io, scope)
        for s in self.consumes:
            if s.mod("does"):
                self.ask_rust(s, "on_" + re.sub(r"\W", "_", s.args[0].lower()),
                              "input is the message, as JSON. Return json!(null).", "user_id is always None here.")
        for i, s in enumerate(self.jobs, 1):
            self.ask_rust(s, f"job_{i}", "input is null. Return json!(null).",
                          "This job works for all users. user_id is always None here.")
        self.widgets, self.extras, self.edits = [], [], []
        for s in walk(self.block("web-ui")):
            if s.head == "widget":
                r = resolve.Request("widget", s.args[0], s.loc, resolve.WIDGET_PROMPT.format(
                    line=f"widget({json.dumps(s.args[0], ensure_ascii=False)})", word=s.args[0]), resolve.CODE_SCHEMA)
                self.request(r)
                self.widgets.append((s, r.id))
            if s.mod("does") and s.head != "widget":
                self.ask_extra(s)
            if s.said("edit"):
                self.ask_edit(s)

        self.ask_terminal()
        self.ask_tests()
        self.show_neighbors()
        self.warnings = []
        self.find_twins()

    def ask_tests(self):
        from . import testing
        self.tests, names = [], set()  # tests that the AI writes: (stmt, request id)
        for s in self.block("tests"):
            if s.head != "test":
                raise VppError(f"{s.head} belongs inside a test", s.loc, 'write test("what must be true"): above it')
            if not self.pg and not self.routes:
                raise VppError("tests need a backend with something in it", s.loc)
            if s.args[0] in names:
                raise VppError("two tests have the same name", s.loc)
            names.add(s.args[0])
            for step in s.block:
                testing.check(self, step)
            if not s.block:
                self.tests.append((s, self.request(testing.request(self, s))))

    def ask_terminal(self):
        from . import terminal
        self.tui = t = SimpleNamespace(styles={}, widgets=[], extras=[], edits=[])
        for s in walk(self.block("tui")):
            if s.head in ("UI", "server"):
                continue
            m = s.mod("style")
            if m:
                t.styles[m.args[0]] = self.request(resolve.style_request(m.args[0], m.loc))
            line = self.about(s)[0]
            asks = ((t.widgets, s.head == "widget" and (lambda: terminal.widget(self, s))), (t.extras, s.said("does") and (lambda: terminal.does(self, s, line))),
                    (t.edits, s.said("edit") and (lambda: terminal.edit(self, s, line))))
            for found, make in asks:
                if make:
                    r = make()
                    self.request(r)
                    found.append((s, r.id))

    def about(self, s, always=False):
        """(the line as the AI sees it, the fields of its rows). It holds only what an answer may depend on, so moving the line changes nothing."""
        args = ", ".join(a.text if isinstance(a, Name) else json.dumps(a, ensure_ascii=False) for a in s.args)
        args += "".join(f", {k}: {v}" for k, v in s.kwargs.items())
        m = self.models.get(s.args[-1 if s.head in ("stat", "progress") else 0].text) if (always or s.head in ROWS_INSIDE) and s.args and isinstance(s.args[-1 if s.head in ("stat", "progress") else 0], Name) else None
        fields = "; ".join(f"{x.name} ({'one of ' + ', '.join(x.options) if x.options else 'id of a ' + x.type if x.type in self.models else 'date, such as 2026-12-31' if x.type == 'date' else x.kind}"
                           f"{', or null' if x.optional else ''})" for x in m.fields) if m else ""
        return f"{s.head}({args})", fields

    def user_fields(self):
        return ", ".join(["id", *(x.name for x in self.user.fields if x.name != "password")]) if self.user else ""

    def ask_edit(self, s):
        line, fields = self.about(s, always=True)
        about = f"A row has id (number), created_at (ISO text) and: {fields}\n" if fields else ""
        if s.head == "form" and str(s.args[0]) == "register":
            about = f"The form asks for: {', '.join(x.name for x in self.user.fields)}. They come in the prop extra.\n" if self.user else ""
        r = resolve.edit_request(line + ".edit(...)", s.said("edit").args[0], parts.component(s), about, s.said("edit").loc)
        self.request(r)
        self.edits.append((s, r.id))

    def ask_extra(self, s):
        """A wish for a part of a page."""
        line, fields = self.about(s)
        r = resolve.extra_request(f"{line}.does(...)", s.mod("does").args[0], ROWS_INSIDE.get(s.head) or INSIDE.get(s.head, INSIDE["page"]), fields, s.head in ("table", "cards"),
                                  self.user_fields(), s.mod("does").loc)
        self.request(r)
        self.extras.append((s, r.id))

    def message(self, s):
        """What the author of a consume line can expect in input. It is only help, so it is not a part of the question's id."""
        sent = sorted({m.name for p, _, m in self.publishes if s.head == "consume" and p.args[0] == s.args[0]})
        return "".join(f"\n- The message is one {n} row as flat JSON, after the change: {{\"id\": 1, " + ", ".join(f'"{f.name}": ...' for f in self.models[n].fields) + ", \"created_at\": ...}" for n in sent) + (
            "\n- A message whose handler returns an error goes to a separate queue, and is not tried again." if s.head == "consume" else "")

    def ask_rust(self, s, fn, io, scope):
        from .backend import schema_sql
        tables = schema_sql(self)
        publish = ('- app.mq.publish("queue.name", &json).await? sends a message' if self.mq else "")
        if self.mail:
            publish += ("\n" if publish else "") + '- app.mail.send("to@example.com", "Subject", "Text").await? sends an email in plain text. app.mail.link("/page") is the full address of a page'
        word = s.mod("does").args[0]
        line = f"{s.head}({json.dumps(s.args[0]) if isinstance(s.args[0], str) else '...'}) ... .does(...)"
        r = resolve.Request("rust", word, s.loc, resolve.RUST_PROMPT.format(
            line=line, word=word, fn=fn, io=io, publish=publish, tables=tables, scope=scope, more=self.message(s)),
            resolve.CODE_SCHEMA, context=json.dumps([io, scope, tables, publish]))
        self.code[id(s)] = (self.request(r), fn)
