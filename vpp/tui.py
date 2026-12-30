"""Generates a terminal app in Rust."""
import re

from . import app as A
from . import backend, resolve
from .backend import rs
from .parser import VppError

KIND = {"text": "Text", "long": "Long", "int": "Int", "number": "Number", "bool": "Bool", "date": "Date", "time": "Time",
        "email": "Email", "url": "Url", "file": "File", "image": "File", "choice": "Choice"}


def color(h):
    return f"Color::Rgb({int(h[1:3], 16)}, {int(h[3:5], 16)}, {int(h[5:7], 16)})"


HAS_ID = {"tabs", "details", "button", "link", "form", "table", "cards", "board", "ranking", "widget"}


def shape(v):
    return (f"Shape {{ round: {str(v['radius'] > 0).lower()}, thick: {str(v['border'] > 1).lower()}, upper: {str(v['case'] == 'upper').lower()}, "
            f"lower: {str(v['case'] == 'lower').lower()}, roomy: {str(v['density'] == 'roomy').lower()} }}")


def theme(f, value, look, loc, close):
    for k in ("text", "muted", "primary", "on_primary", "accent", "danger", "border", "background"):
        f.w(f"        {k}: {color(value['colors'][k])},", loc)
    f.w(f"        shape: {look},", loc)
    f.w(close, loc)


class Tui:
    def __init__(self, app):
        self.app, self.out, self.start = app, app.out, app.loc("tui")
        self.ui, self.used, self.body, self.ids = app.ui["tui"], [], [], 0
        self.server = app.one(app.block("tui"), "server")
        self.screens = [s for s in app.block("tui") if s.head not in ("UI", "server")]
        for s in self.screens:
            if s.head != "screen":
                raise VppError(f"{s.head} must be inside a screen", s.loc, 'start with screen("Home"):')
        if not self.screens:
            raise VppError("tui needs at least one screen", self.start)
        self.titles = [s.args[0] for s in self.screens]
        for i, s in enumerate(self.screens):
            if s.args[0] in self.titles[:i]:
                raise VppError(f"two screens are called {s.args[0]!r}", s.loc)

    def data(self, name, s):
        m = self.app.models[name]
        for f in m.fields:
            if f.type in ("file", "image") and not self.server:
                raise VppError("a terminal app cannot keep files", f.loc, "add server(...) to with tui, and the app's server keeps them")
            if f.type == "password":
                raise VppError(f"a terminal app cannot show {name}, which holds a password", s.loc)
        if self.server and (not m.crud or "list" not in backend.actions(m)):
            raise VppError(f"the server does not offer {name}", s.loc, f"add crud({name}) under with backend")
        if name not in self.used:
            self.used.append(name)
            for f in m.fields:
                if f.type in self.app.models:
                    self.data(f.type, s)
        return self.used.index(name)

    def filter(self, s, m):
        f, v = s.mod("filter"), []
        for k, x in (f.kwargs if f else {}).items():
            fd = m.field(k, f.loc, "filter")
            t = str(x).lower() if isinstance(x, bool) else str(x)
            if t not in (["true", "false"] if fd.type == "bool" else fd.options):
                raise VppError(f"filter: {k} cannot be {t!r}", f.loc,
                               f"choices are {', '.join(fd.options)}" if fd.options else "only choice and bool fields work")
            v.append(f"({rs(k)}, {rs(t)})")
        return f"&[{', '.join(v)}]"

    def go(self, s):
        """Where a button or a link leads."""
        to, runs = s.mod("to"), s.mod("runs")
        if s.head == "button" and not to and not runs:
            self.out.decide(s.loc, "This button does nothing yet. Add .to() to open a screen or an address, or .runs() to run a command.")
            return "Go::Nowhere"
        if bool(to) == bool(runs):
            raise VppError(f"{s.head} needs .to()" + (" or .runs()" if s.head == "button" else ""), s.loc, f'{s.head}("Overview").to("Overview")')
        if runs:
            self.out.decide(s.loc, f"Runs the command {runs.args[0]!r} on the user's computer when they press the button.")
            return f"Go::Run({rs(runs.args[0])})"
        t = to.args[0]
        if re.match(r"https?://", t):
            if not re.fullmatch(r"https?://[\w.-]+(:\d+)?([/?#][^\s\"'<>\\]*)?", t):
                raise VppError(f"{t!r} is not a web address", to.loc)
            return f"Go::Open({rs(t)})"
        if t not in self.titles:
            raise VppError(f"there is no screen called {t!r}", to.loc, A.keywords.suggest(t, self.titles) or "use the title of a screen, or an address with https://")
        return f"Go::Screen({self.titles.index(t)})"

    def extras(self, s):
        """The parts of Item::With, when a line has them."""
        app, w = self.app, []
        if s.mod("style"):
            w.append(f"shape: Some({shape(app.values[app.tui.styles[s.mod('style').args[0]]])})")
        if s.mod("align"):
            w.append(f"align: Some(Alignment::{ {'start': 'Left', 'center': 'Center', 'end': 'Right'}[s.mod('align').args[0].text]})")
        for name, found, kind in (("does", app.tui.extras, "wish"), ("edit", app.tui.edits, "edit")):
            if s.said(name) and s.head != "widget":
                i = 1 + next(i for i, (e, _) in enumerate(found) if e is s)
                w.append(f"{kind}: Some(&{kind}{i}::{kind.upper()})")
        if not w:
            return None
        return ", ".join(next((x for x in w if x.startswith(k + ":")), f"{k}: None") for k in ("shape", "align", "wish", "edit"))

    def items(self, stmts, d):
        for s in stmts:
            self.item(s, d)

    def item(self, s, d):
        pad, more = "    " * d, self.extras(s)
        if more:
            self.body.append((f"{pad}Item::With {{ {more}, item: &", s.loc))
            n = len(self.body)
            self.draw(s, d + 1)
            text, loc = self.body[-1]
            self.body[-1] = (text.removesuffix(","), loc)
            assert len(self.body) > n
            return self.body.append((f"{pad}}},", s.loc))
        self.draw(s, d)

    def draw(self, s, d):
        app, pad, h, w = self.app, "    " * d, s.head, lambda t: self.body.append(("    " * d + t, s.loc))
        texts = [rs(a) for a in s.args if isinstance(a, str)]

        def box(start, end="]),"):
            w(start)
            self.items(s.block, d + 1)
            w(end)
        i = ""
        if h in HAS_ID:
            i, self.ids = f"id: {self.ids}, ", self.ids + 1
        if h == "screen":
            raise VppError("a screen cannot be inside another screen", s.loc)
        if h in ("tab", "line"):
            raise VppError(f"{h} only works inside {'tabs' if h == 'tab' else 'static-table'}", s.loc)
        if h in ("row", "column"):
            return box(f"Item::{h.title()}(&[")
        if h == "grid":
            if s.args[0] > 6:
                raise VppError("grid goes up to 6 columns", s.loc)
            return box(f"Item::Grid({s.args[0]}, &[")
        if h == "card":
            return box(f"Item::Card({texts[0] if texts else rs('')}, &[")
        if h == "details":
            return box(f"Item::Details {{ {i}title: {texts[0]}, items: &[", "] },")
        if h == "hero":
            return box(f"Item::Hero {{ title: {texts[0]}, text: {texts[1] if len(texts) > 1 else rs('')}, items: &[", "] },")
        if h == "tabs":
            w(f"Item::Tabs {{ {i}tabs: &[")
            for c in s.block:
                if c.head != "tab":
                    raise VppError("tabs can only hold tab lines", c.loc)
                self.body.append((f"{pad}    ({rs(c.args[0])}, &[", c.loc))
                self.items(c.block, d + 2)
                self.body.append((f"{pad}    ]),", c.loc))
            return w("] },")
        if h in ("heading", "subheading", "text", "badge"):
            return w(f"Item::{h.title()}({texts[0]}),")
        if h == "divider":
            return w("Item::Divider,")
        if h in ("list", "steps"):
            return w(f"Item::List {{ items: &[{', '.join(texts)}], steps: {str(h == 'steps').lower()} }},")
        if h == "code":
            return w(f"Item::Code {{ code: {texts[0]}, title: {rs(s.mod('title').args[0] if s.mod('title') else '')} }},")
        if h == "note":
            return w(f"Item::Note {{ text: {texts[0]}, kind: {rs(s.mod('kind').args[0].text if s.mod('kind') else 'info')} }},")
        if h == "quote":
            return w(f"Item::Quote {{ text: {texts[0]}, by: {rs(s.mod('by').args[0] if s.mod('by') else '')} }},")
        if h == "static-table":
            w(f"Item::Lines {{ head: &[{', '.join(texts)}], rows: &[")
            for c in s.block:
                if c.head != "line":
                    raise VppError("static-table can only hold line", c.loc)
                if len(c.args) != len(s.args):
                    raise VppError(f"this line has {len(c.args)} values, but the table has {len(s.args)} columns", c.loc)
                self.body.append((f"{pad}    &[{', '.join(map(rs, c.args))}],", c.loc))
            return w("] },")
        if h in ("button", "link"):
            return w(f"Item::{h.title()} {{ {i}text: {texts[0]}, go: {self.go(s)} }},")
        if h == "widget":
            n = 1 + next(n for n, (x, _) in enumerate(app.tui.widgets) if x is s)
            return w(f"Item::Widget {{ {i}make: || Box::new(widget{n}::Widget::new()) }},")
        if h == "command":
            title = s.mod("title").args[0] if s.mod("title") else s.args[0]
            sec = A.seconds(s.mod("every").args[0]) if s.mod("every") else 5
            self.out.decide(s.loc, f"Runs the command {s.args[0]!r} on the user's computer every {sec} seconds.")
            return w(f"Item::Command {{ title: {rs(title)}, run: {rs(s.args[0])}, seconds: {max(1, sec)} }},")
        name = s.args[1 if h in ("stat", "gauge") else 0].text
        m, n = app.models[name], self.data(name, s)
        if h == "form":
            return w(f"Item::Form {{ {i}data: {n} }},")
        if h in ("table", "cards"):
            c = s.mod("columns")
            cols = [m.field(a.text, s.loc, "columns").name for a in c.args] if c else [f.name for f in m.fields]
            sort, desc = ("", True) if not s.mod("sort") else app.sort_column(m, s.mod("sort"))
            return w(f"Item::{h.title()} {{ {i}data: {n}, columns: &[{', '.join(map(rs, cols))}], sort: {rs('' if sort == 'created_at' else sort)}, desc: {str(desc).lower()}, filter: {self.filter(s, m)} }},")
        if h in ("stat", "gauge"):
            return w(f"Item::{h.title()} {{ label: {rs(s.args[0])}, data: {n}, filter: {self.filter(s, m)} }},")
        if h == "ranking":
            if set(s.kwargs) != {"by", "of"}:
                raise VppError("ranking needs by and of", s.loc, "ranking(Score, by: points, of: table)")
            by, of = (m.field(str(s.kwargs[k]), s.loc, "ranking") for k in ("by", "of"))
            if by.type != "int":
                raise VppError(f"ranking counts whole numbers, and {by.name} is not one", s.loc, f"write {by.name}: int = 0")
            if of.type not in app.models:
                raise VppError(f"ranking needs a link to other data, and {of.name} is not one", s.loc)
            return w(f"Item::Ranking {{ {i}data: {n}, by: {rs(by.name)}, of: {rs(of.name)} }},")
        if "by" not in s.kwargs:
            raise VppError(f"{h} needs by", s.loc, f"{h}({name}, by: field)")
        x = m.field(str(s.kwargs["by"]), s.loc, h)
        if x.type != "choice" and not (h == "chart" and x.type == "bool"):
            raise VppError(f"{h} needs a field with choices", s.loc)
        if h == "board":
            return w(f"Item::Board {{ {i}data: {n}, by: {rs(x.name)}, filter: {self.filter(s, m)} }},")
        w(f"Item::Chart {{ data: {n}, by: {rs(x.name)} }},")

    def written(self, name, s, mod, rid, end=""):
        """A module that the AI wrote, and the table of what is in it."""
        value, loc = self.app.values[rid], mod.loc if mod else s.loc
        f = self.out.file(f"tui/src/{name}.rs")
        f.w(f"// @vpp {loc} {s.head}{f' .{mod.name}' if mod else ''}({rs(mod.args[0] if mod else s.args[0])}). Written by the AI and kept by the lockfile.", loc)
        f.w("#![allow(unused_imports)]", loc)
        f.w(value["code"].strip("\n"), loc, "written by the AI")
        if end:
            f.w("\n" + end, loc)
        if value["notes"]:
            self.out.decide(loc, f"The AI's note: {value['notes']}")

    def generate(self):
        app, out, start = self.app, self.out, self.start
        if app.tui.widgets or app.tui.extras or app.tui.edits:  # the AI was told about all of the data, in this order
            self.used = [n for n, m in app.models.items() if not any(f.type == "password" for f in m.fields)]
            for n in self.used if self.server else []:
                self.data(n, self.server)
        for s in self.screens:
            self.body.append((f"        Screen {{ title: {rs(s.args[0])}, items: &[", s.loc))
            more = self.extras(s)
            if more:
                self.body.append((f"            Item::With {{ {more}, item: &Item::Column(&[", s.loc))
            self.items(s.block, 3)
            self.body.append(("            ]) }] }," if more else "        ] },", s.loc))
        why = "the libraries the app needs"
        at = self.server.loc if self.server else start
        out.runtime("tui/Cargo.toml", "tui/Cargo.toml", [start, at], why, FEATURES='"server"' if self.server else "")
        out.runtime("tui/src/remote.rs" if self.server else "tui/src/remote_none.rs", "tui/src/remote.rs", [at], "keeps the rows on the server" if self.server else "support code for every terminal app")
        out.runtime("tui/Cargo.lock", "tui/Cargo.lock", [start], "exact versions of the libraries")
        out.runtime("tui/src/engine.rs", "tui/src/engine.rs", [start], "support code for every terminal app")
        out.runtime("tui/src/parts.rs", "tui/src/parts.rs", [start], "draws the ready-made parts")
        mods = []
        for i, (s, rid) in enumerate(app.tui.widgets, 1):
            mods.append((f"widget{i}", s))
            self.written(f"widget{i}", s, None, rid)
        for i, (s, rid) in enumerate(app.tui.extras, 1):
            mods.append((f"wish{i}", s))
            has = resolve.rust_names(app.values[rid]["code"])
            self.written(f"wish{i}", s, s.said("does"), rid, "pub static WISH: Wish = Wish { " + ", ".join(
                f"{k}: {'Some(' + k + ')' if k in has else 'None'}" for k in ("theme", "above", "below", "change", "key")) + f", keys: {'KEYS' if 'KEYS' in has else rs('')} }};")
        for i, (s, rid) in enumerate(app.tui.edits, 1):
            mods.append((f"edit{i}", s))
            has = resolve.rust_names(app.values[rid]["code"])
            self.written(f"edit{i}", s, s.said("edit"), rid, f"pub static EDIT: Edit = Edit {{ draw, height: {'Some(height)' if 'height' in has else 'None'} }};")
        f = out.file("tui/src/main.rs")
        f.w(f"//! {app.prog.name}, generated by V++ from {app.prog.path.name}. Change the script, not this file.", app.start)
        for name, s in sorted(mods):
            f.w(f"mod {name};", s.loc)
        f.w("mod engine;\nmod parts;\nmod remote;\n\nuse engine::*;\n\nstatic SPEC: Spec = Spec {", start)
        name = A.slug(app.prog.name)
        f.w(f"    name: {rs(app.prog.name)},\n    file: {rs(name + '.json')},", app.start)
        if self.server:
            address, local = self.server.args[0].rstrip("/"), r"http://(localhost|127\.0\.0\.1)(:\d+)?"
            if "backend" not in app.prog.targets:
                raise VppError("server needs a backend in this script", self.server.loc)
            if not re.fullmatch(r"https://[\w.-]+(:\d+)?|" + local, address):
                raise VppError(f"{address!r} is not the address of a server", self.server.loc, "write it like https://tasks.example.com. Passwords never go over plain http")
            f.w(f"    server: Some(Server {{ address: {rs(address)}, login: {str(bool(app.login)).lower()}, apis: &[{', '.join(rs(app.models[n].api) for n in self.used)}] }}),", self.server.loc)
            out.decide(self.server.loc, "The terminal app shows the newest 5000 rows of each kind, and looks for changes every 5 seconds.")
        else:
            f.w("    server: None,", start)
        (pid, ploc), (sid, _) = self.ui["palette"], self.ui["style"]
        side = self.ui.get("layout")
        f.w(f"    side: {str(bool(side) and side[0].text == 'side').lower()},\n    parts: {self.ids},", side[1] if side else start)
        look = shape(app.values[sid])
        f.w("    theme: Theme {", ploc)
        theme(f, app.values[pid], look, ploc, "    },")
        if "other" in self.ui:
            f.w("    other: Some(Theme {", ploc)
            theme(f, app.values[self.ui["other"][0]], look, ploc, "    }),")
        else:
            f.w("    other: None,", start)
        f.w("    data: &[", start)
        for n in self.used:
            m = app.models[n]
            f.w(f"        Data {{ name: {rs(n)}, title: {rs(m.title_field().name)}, fields: &[", m.loc)
            for x in m.fields:
                k = f"Kind::Link({self.used.index(x.type)})" if x.type in app.models else f"Kind::List({rs(x.item)})" if x.type == "list" else "Kind::" + KIND[x.type]
                d = x.default if x.default is not None else ("false" if x.type == "bool" else "")
                if x.type == "list":
                    d = ", ".join('"' + str(v).replace('"', '""') + '"' if isinstance(v, str) and re.search('[,"]', v) else str(v) for v in x.default or [])
                d = str(d).lower() if isinstance(d, bool) else str(d)
                f.w(f"            Field {{ name: {rs(x.name)}, label: {rs(A.label(x.name))}, kind: {k}, optional: {str(x.optional).lower()}, "
                    f"choices: &[{', '.join(map(rs, x.options or x.choices))}], initial: {rs(d)} }},", x.loc)
            f.w("        ] },", m.loc)
        f.w("    ],\n    screens: &[", start)
        for t, loc in self.body:
            f.w(t, loc)
        f.w("    ],\n};\n\nfn main() -> std::io::Result<()> {\n    engine::run(&SPEC)\n}", start)
        if self.used and not self.server:
            out.decide(start, f"Rows are saved on the user's computer, in {name}.json in their data folder.")


def generate(app):
    Tui(app).generate()
