"""Generates the React frontend."""
import json
import re

from . import app as A
from . import backend, library, parts
from .icons import ICONS
from .parser import ListOf, Name, VppError

SHADOW = {"none": "none", "soft": "0 1px 2px rgb(0 0 0 / .08), 0 4px 14px rgb(0 0 0 / .07)",
          "lifted": "0 6px 0 rgb(0 0 0 / .12)", "hard": "4px 4px 0 var(--text)",
          "glow": "0 0 18px color-mix(in srgb, var(--primary) 45%, transparent)"}
DENSITY = {"compact": (".4rem .8rem", ".75rem"), "cozy": (".6rem 1.2rem", "1.1rem"), "roomy": (".8rem 1.6rem", "1.6rem")}
FILL = {"solid": ("var(--primary)", "var(--on-primary)", "var(--primary)"),
        "soft": ("var(--raised)", "var(--primary)", "var(--raised)"),
        "outline": ("transparent", "var(--primary)", "var(--primary)")}
CASE = {"normal": "none", "upper": "uppercase", "lower": "lowercase"}
TRACK = {"tight": "-.015em", "normal": "0", "wide": ".04em"}


def js(v):
    return json.dumps(v, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def shape(v):
    pad, gap = DENSITY[v["density"]]
    bg, fg, edge = FILL[v["fill"]]
    font, _, kind = library.FONTS[v["font"]]
    hard = "var(--text)" if v["shadow"] == "hard" else "var(--border)"
    if v["shadow"] == "hard":
        edge = "var(--text)"
    return [f"--radius: {v['radius']}px;", f'--font: "{font}", {kind};', f"--weight: {v['weight']};", f"--pad: {pad};",
            f"--gap: {gap};", f"--line: {v['border']}px;", f"--edge: {hard};", f"--shadow: {SHADOW[v['shadow']]};",
            f"--btn: {bg};", f"--btn-text: {fg};", f"--btn-edge: {edge};", f"--case: {CASE[v['case']]};",
            f"--tracking: {TRACK[v['tracking']]};"]


class Web:
    def __init__(self, app):
        self.app, self.out, self.start = app, app.out, app.loc("web-ui")
        self.ui = app.ui["web-ui"]
        self.icons = {}
        self.has_backend = "backend" in app.prog.targets
        self.pages = [s for s in app.block("web-ui") if s.head != "UI"]
        for s in self.pages:
            if s.head != "page":
                raise VppError(f"{s.head} must be inside a page", s.loc, 'start with page("Home", "/"):')
        if not self.pages:
            raise VppError("web-ui needs at least one page", self.start)
        self.paths = {}
        for s in self.pages:
            p = s.args[1]
            if not re.fullmatch(r"/|(/[a-z0-9-]+)+", p) or p.startswith("/api") or "--" in p:
                raise VppError(f"{p!r} is not a page path", s.loc, 'such as "/about"')
            if p in self.paths:
                raise VppError(f"two pages use the path {p}", s.loc, f"the other is at {self.paths[p].loc}")
            if s.mod("private") and not app.login:
                raise VppError(".private() needs login in the backend", s.loc)
            if s.mod("private") and s.mod("private").args and not app.admins:
                raise VppError(".private(admin) needs login(...).admins() in the backend", s.loc)
            self.paths[p] = s
        self.docs = "layout" in self.ui and self.ui["layout"][0].text == "docs"
        self.slugs = {w: f"s-{i}-{A.slug(w)}" for i, w in enumerate(sorted(app.styles))}
        self.check_fields()

    def check_fields(self):
        """Links, routes and columns must exist before any code is written."""
        self.forms = {}
        self.outline, self.ids = {}, {}
        for page in self.pages:
            found, taken = [], {}
            for s in A.walk(page.block):
                if (s.head == "section" and s.args) or s.head == "heading":
                    base = A.slug(s.args[0])
                    taken[base] = taken.get(base, 0) + 1
                    self.ids[id(s)] = base if taken[base] == 1 else f"{base}-{taken[base]}"
                    found.append({"id": self.ids[id(s)], "title": s.args[0], "stmt": s})
            self.outline[page.args[1]] = found
        for page in self.pages:
            for s in A.walk(page.block):
                if s.head == "form" and isinstance(s.args[0], Name) and s.args[0].text in ("login", "register"):
                    self.forms.setdefault(s.args[0].text, page.args[1])
                texts = [a for a in s.args if isinstance(a, str)] if s.head in ("text", "list", "steps", "note", "line", "quote", "hero") else []
                targets = [m for t in texts for m in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", t)]
                if s.mod("to"):
                    targets.append(s.mod("to").args[0])
                for t in targets:
                    path, _, part = t.partition("#")
                    if t.startswith("/") and path not in self.paths:
                        raise VppError(f"there is no page at {path}", s.loc, A.keywords.suggest(path, self.paths))
                    if t.startswith("/") and part and part not in [x["id"] for x in self.outline[path]]:
                        raise VppError(f"the page {path} has no section {part!r}", s.loc,
                                       A.keywords.suggest(part, [x["id"] for x in self.outline[path]]))
                    if not re.match(r"/|https?://|mailto:", t):
                        raise VppError(f"{t!r} is not an address", s.loc, "use /path or https://…")

    def generate(self):
        app, out, start = self.app, self.out, self.start
        solo = not self.has_backend
        why = "the frontend project"
        out.runtime("web/package.json", "web/package.json", [start], why)
        out.runtime("web/package-lock.json", "web/package-lock.json", [start], "exact versions of the libraries")
        out.runtime("web/tsconfig.json", "web/tsconfig.json", [start], why)
        out.runtime("web/vite.config.ts", "web/vite.config.ts", [start], why, BASE="./" if solo else "/",
                    INLINE="10_000_000" if solo else "4096", PORT=str(app.port))
        out.runtime("web/src/lib.tsx", "web/src/lib.tsx", [start], "components for every page")
        out.runtime("web/src/base.css", "web/src/base.css", [start], "styles for the components")
        d = self.ui.get("direction")
        f = out.file("web/index.html")
        f.w("<!doctype html>", start)
        f.w(f'<html lang="{"he" if d and d[0].text == "rtl" else "en"}" dir="{d[0].text if d else "ltr"}">', d[1] if d else start)
        esc = app.prog.name.replace("&", "&amp;").replace("<", "&lt;")
        f.w(f'<head>\n  <meta charset="utf-8" />\n  <meta name="viewport" content="width=device-width, initial-scale=1" />\n'
            f'  <link rel="icon" href="{self.ui["logo"][0] if "logo" in self.ui else "data:,"}" />\n  <title>{esc}</title>\n</head>\n<body>\n  <div id="root"></div>\n'
            f'  <script type="module" src="/src/main.tsx"></script>\n</body>\n</html>', start)
        self.theme()
        self.models()
        if self.docs:
            self.search()
        for i, s in enumerate(self.pages):
            self.page(i, s)
        for i, (s, rid) in enumerate(app.widgets, 1):
            f = out.file(f"web/src/widgets/Widget{i}.tsx")
            f.w(f"// @vpp {s.loc} widget({js(s.args[0])}). Written by the AI and kept by the lockfile.", s.loc)
            f.w(app.values[rid]["code"].strip("\n"), s.loc, "written by the AI")
            if app.values[rid]["notes"]:
                out.decide(s.loc, f"The AI's note: {app.values[rid]['notes']}")
        for i, (s, rid) in enumerate(app.extras, 1):
            f, m = out.file(f"web/src/extras/Extra{i}.tsx"), s.mod("does")
            f.w(f"// @vpp {m.loc} {s.head} .does({js(m.args[0])}). Written by the AI and kept by the lockfile.", m.loc)
            f.w(app.values[rid]["code"].strip("\n"), m.loc, "written by the AI")
            if app.values[rid]["notes"]:
                out.decide(m.loc, f"The AI's note: {app.values[rid]['notes']}")
        for i, (s, rid) in enumerate(app.edits, 1):
            f, m = out.file(f"web/src/edits/Edit{i}.tsx"), s.said("edit")
            f.w(f"// @vpp {m.loc} {s.head} .edit({js(m.args[0])}). Changed by the AI and kept by the lockfile.", m.loc)
            f.w(app.values[rid]["code"].strip("\n"), m.loc, "written by the AI")
            if app.values[rid]["notes"]:
                out.decide(m.loc, f"The AI's note: {app.values[rid]['notes']}")
        self.main()
        if self.icons:
            self.icon_file()

    def theme(self):
        app, f = self.app, self.out.file("web/src/theme.css")
        (pid, ploc), (sid, sloc) = self.ui["palette"], self.ui["style"]
        fonts = {"mono": self.start}
        fonts.setdefault(app.values[sid]["font"], sloc)
        for w, (rid, locs) in sorted(app.styles.items()):
            fonts.setdefault(app.values[rid]["font"], locs[0])
        for name in sorted(fonts):
            f.w(f'@import "{library.FONTS[name][1]}";', fonts[name], "fonts are bundled, so text looks the same everywhere")
        def paint(rule, value, extra=""):
            f.w(f"{rule} {{\n  --mode: {value['mode']};", ploc)
            for k, v in value["colors"].items():
                f.w(f"  --{k.replace('_', '-')}: {v};", ploc)
            f.w(extra + "}", ploc)
        f.w(f"\n/* @vpp {ploc} palette */", ploc)
        paint(":root", app.values[pid], "  --field: color-mix(in srgb, var(--muted) 75%, var(--surface));\n")
        if "other" in self.ui:
            other, mode = app.values[self.ui["other"][0]], self.ui["other-mode"][0]
            if mode == "dark":  # follows the visitor's system until they use the switch
                f.w("@media (prefers-color-scheme: dark) {", ploc)
                paint(':root:not([data-theme="light"])', other)
                f.w("}", ploc)
            paint(f':root[data-theme="{mode}"]', other)
        f.w(f"\n/* @vpp {sloc} style */\n:root {{", sloc)
        for ln in shape(app.values[sid]):
            f.w("  " + ln, sloc)
        f.w("}", sloc)
        for w, (rid, locs) in sorted(app.styles.items()):
            f.w(f"\n/* @vpp {locs[0]} .style({js(w)}) */\n.{self.slugs[w]} {{".replace("*/ */", "*/"), locs)
            for ln in shape(app.values[rid]):
                f.w("  " + ln, locs)
            f.w("}", locs)

    def field(self, x):
        app = self.app
        o = {"name": x.name, "label": A.label(x.name), "type": "link" if x.type in app.models else x.type,
             "required": not x.optional}
        if x.options:
            o["options"] = x.options
        if x.type == "list":
            o |= {"item": x.item, "required": False, **({"choices": x.choices} if x.choices else {})}
        if x.default is not None:
            o["initial"] = x.default
        if x.type in app.models:
            r = app.models[x.type]
            o["link"] = {"api": r.api, "label": r.title_field().name}
        return o

    def models(self):
        app, f = self.app, self.out.file("web/src/models.ts")
        f.w("// Data types, the same ones the backend uses.\nimport type { Model } from \"./lib\";", self.start)
        ts = {"int": "number", "number": "number", "bool": "boolean"}
        for m in app.models.values():
            if not m.crud:
                continue
            f.w(f"\n// @vpp {m.loc} data {m.name}\nexport interface {m.name} {{\n  id: number;", m.loc)
            for x in m.fields:
                t = " | ".join(js(o) for o in x.options) or (f"({' | '.join(js(o) for o in x.choices)})[]" if x.choices else ts.get(x.item, "string") + "[]" if x.type == "list" else "number" if x.type in app.models else ts.get(x.type, "string"))
                f.w(f"  {x.name}: {t}{' | null' if x.optional else ''};", x.loc)
            f.w("  created_at: string;\n}", m.loc)
            f.w(f"\nexport const {m.snake}Model: Model = {{\n  name: {js(A.label(m.snake))},\n  api: {js(m.api)},\n  title: {js(m.title_field().name)},\n"
                f"  searchable: {js(bool(m.crud.mod('search')))},\n  fields: [", m.crud.loc)
            for x in m.fields:
                f.w(f"    {js(self.field(x))},", x.loc)
            f.w("  ],", m.crud.loc)
            g = m.guard
            if g:
                rule = {"kind": g.name}
                if g.name == "follows":
                    link = m.field(g.args[0].text, g.loc, "follows")
                    rule |= {"field": link.name, "api": app.models[link.type].api}
                f.w(f"  guard: {js(rule)},", g.loc)
            f.w("};", m.crud.loc)

    def page(self, i, s):
        f = self.out.file(f"web/src/pages/Page{i}.tsx")
        self.page_file, self.used = f, set()
        body = []
        if s.mod("does"):
            self.wish(s, 3, body, lambda: [self.element(c, 4, body) for c in s.block])
        else:
            for c in s.block:
                self.element(c, 3, body)
        names = sorted(self.used)
        libs = [n for n in names if ":" not in n]
        ms = [n[6:] for n in names if n.startswith("model:")]
        f.w(f"// @vpp {s.loc} page({js(s.args[0])}, {js(s.args[1])})", s.loc)
        if libs:
            f.w(f'import {{ {", ".join(libs)} }} from "../lib";', s.loc)
        if ms:
            f.w(f'import {{ {", ".join(ms)} }} from "../models";', s.loc)
        if "icon:" in names:
            f.w('import { icons } from "../icons";', s.loc)
        for n in names:
            if n.startswith("widget:"):
                f.w(f'import {n[7:]} from "../widgets/{n[7:]}";', s.loc)
            if n.startswith("extra:"):
                f.w(f'import * as {n[6:]} from "../extras/{n[6:]}";', s.loc)
            if n.startswith("edit:"):
                _, number, tag, css = n.split(":")
                f.w(f'import {{ {tag} as Edit{number}{f", css as css{number}" if css else ""} }} from "../edits/Edit{number}";', s.loc)
        f.w(f"\nexport default function Page{i}() {{\n  return (\n    <>", s.loc)
        for text, loc in body:
            f.w(text, loc)
        f.w("    </>\n  );\n}", s.loc)

    def look(self, s):
        c = []
        if s.mod("style"):
            c += ["styled", self.slugs[s.mod("style").args[0]]]
        if s.mod("align"):
            c.append(s.mod("align").args[0].text)
        return f' look="{" ".join(c)}"' if c else ""

    def model(self, name, s, need="list"):
        m = self.app.models[name]
        if m is self.app.user:
            raise VppError(f"{s.head} cannot show accounts", s.loc)
        if not m.crud:
            raise VppError(f"{s.head}({name}) needs crud({name}) in the backend", s.loc)
        if need not in backend.actions(m):
            raise VppError(f"{s.head}({name}) needs the {need} action, which .only() leaves out", s.loc)
        self.used.add(f"model:{m.snake}Model")
        return m, f"model={{{m.snake}Model}}"

    def filter(self, s, m):
        f = s.mod("filter")
        if not f:
            return ""
        if not f.kwargs:
            raise VppError(".filter needs a field and a value", f.loc, ".filter(done: false)")
        v = {}
        for k, x in f.kwargs.items():
            fd = m.field(k, f.loc, "filter")
            if fd.type == "bool" and isinstance(x, bool):
                v[k] = x
            elif fd.type == "choice" and str(x) in fd.options:
                v[k] = str(x)
            else:
                raise VppError(f"filter: {k} cannot be {str(x)!r}", f.loc,
                               f"choices are {', '.join(fd.options)}" if fd.options else "only choice and bool fields work")
        return f" filter={{{js(v)}}}"

    def by(self, s, m):
        if "by" not in s.kwargs:
            raise VppError(f"{s.head} needs by", s.loc, f"{s.head}({m.name}, by: field)")
        x = m.field(str(s.kwargs["by"]), s.loc, s.head)
        if x.type != "choice" and not (s.head == "chart" and x.type == "bool"):
            raise VppError(f"{s.head} needs a field with choices", s.loc)
        return x.name

    def route_for(self, path, s):
        r = next((r for r in self.app.routes if r.args[0] == path), None)
        if not r:
            raise VppError(f"there is no route {path!r} in the backend", s.loc,
                           A.keywords.suggest(path, [r.args[0] for r in self.app.routes]))
        return r

    def wish(self, s, depth, out, inner):
        """Puts what .does() asks for around a part of the page."""
        i = 1 + next(i for i, (e, _) in enumerate(self.app.extras) if e is s)
        self.used |= {"Extra", f"extra:Extra{i}"}
        loc = s.mod("does").loc
        out.append((f'{"  " * depth}<Extra by={{Extra{i}}} name="x-{i}"{" rows" if s.head in A.ROWS_INSIDE else ""}>', loc))
        inner()
        out.append((f'{"  " * depth}</Extra>', loc))

    def element(self, s, depth, out):
        """Writes one element, and everything in it, as TSX."""
        if s.said("edit"):
            i = 1 + next(i for i, (e, _) in enumerate(self.app.edits) if e is s)
            if "export const css" in self.app.values[self.app.edits[i - 1][1]]["code"]:
                self.used.add("Extra")
                loc, pad = s.said("edit").loc, "  " * depth
                out.append((f'{pad}<Extra by={{{{ css: css{i} }}}} name="e-{i}">', loc))
                self.parted(s, depth + 1, out)
                return out.append((f"{pad}</Extra>", loc))
        self.parted(s, depth, out)

    def tag(self, s, name):
        """The component that draws an element: the library's, or this element's changed copy."""
        if not s.said("edit"):
            self.used.add(name)
            return name
        if name != parts.component(s):
            raise VppError(f"compiler bug: {s.head} is drawn by {name}", s.loc)
        i = 1 + next(i for i, (e, _) in enumerate(self.app.edits) if e is s)
        self.used.add(f"edit:{i}:{name}:{'css' if 'export const css' in self.app.values[self.app.edits[i - 1][1]]['code'] else ''}")
        return f"Edit{i}"

    def parted(self, s, depth, out):
        if s.mod("does"):
            self.wish(s, depth, out, lambda: self.draw(s, depth + 1, out))
        else:
            self.draw(s, depth, out)

    def draw(self, s, depth, out):
        pad, h, app = "  " * depth, s.head, self.app
        at = f'{self.look(s)} line="{s.loc}"'

        def one(tag, props=""):
            out.append((f"{pad}<{self.tag(s, tag)}{' ' + props if props else ''}{at} />", s.loc))

        def box(tag, props="", mark=True):
            if mark:
                tag = self.tag(s, tag)
            else:
                self.used.add(tag)
            out.append((f"{pad}<{tag}{' ' + props if props else ''}{at if mark else ''}>", s.loc))
            for c in s.block:
                self.element(c, depth + 1, out)
            out.append((f"{pad}</{tag}>", s.loc))
        t = f"title={{{js(s.args[0])}}}" if s.args and isinstance(s.args[0], str) else ""
        x = f"text={{{js(s.args[0])}}}" if s.args and isinstance(s.args[0], str) else ""
        if h == "page":
            raise VppError("a page cannot be inside another page", s.loc)
        if h in ("section", "card", "details"):
            extra = f' id="{self.ids[id(s)]}"' if id(s) in self.ids else ""
            if h == "card" and s.mod("to"):
                extra += f" to={{{js(s.mod('to').args[0])}}}"
            box({"section": "Section", "card": "Card", "details": "Details"}[h], (t + extra).strip())
        elif h in ("row", "column"):
            box({"row": "RowBox", "column": "Column"}[h])
        elif h == "grid":
            if s.args[0] > 6:
                raise VppError("grid goes up to 6 columns", s.loc)
            box("Grid", f"columns={{{s.args[0]}}}")
        elif h == "hero":
            p = t + (f" text={{{js(s.args[1])}}}" if len(s.args) > 1 else "")
            if s.mod("picture"):
                src, words = s.mod("picture").args
                p += f" picture={{{js(src)}}} alt={{{js(words)}}}"
            box("Hero", p) if s.has_block else one("Hero", p)
        elif h == "show":
            if not app.login:
                raise VppError("show needs login in the backend", s.loc)
            if s.args[0].text == "admin" and not app.admins:
                raise VppError("show(admin) needs login(...).admins() in the backend", s.loc)
            box("Show", f'who="{s.args[0].text}"', mark=False)
        elif h == "tabs":
            out.append((f"{pad}<{self.tag(s, 'Tabs')}{at} tabs={{[", s.loc))
            for c in s.block:
                if c.head != "tab":
                    raise VppError("tabs can only hold tab lines", c.loc)
                out.append((f"{pad}  {{ title: {js(c.args[0])}, view: <>", c.loc))
                for e in c.block:
                    self.element(e, depth + 2, out)
                out.append((f"{pad}  </> }},", c.loc))
            out.append((f"{pad}]}} />", s.loc))
        elif h in ("tab", "line"):
            raise VppError(f"{h} only works inside {'tabs' if h == 'tab' else 'static-table'}", s.loc)
        elif h in ("heading", "subheading"):
            one("Heading", x + (" small" if h == "subheading" else f' id="{self.ids[id(s)]}"'))
        elif h in ("text", "badge"):
            one(h.title(), x)
        elif h in ("list", "steps"):
            one("List", f"items={{{js(s.args)}}}" + (" steps" if h == "steps" else ""))
        elif h == "code":
            title = s.mod("title").args[0] if s.mod("title") else ""
            one("Code", f"code={{{js(s.args[0])}}} title={{{js(title)}}}" + (f' lang="{s.mod("lang").args[0].text}"' if s.mod("lang") else ""))
        elif h == "note":
            one("Note", f'{x} kind="{s.mod("kind").args[0].text if s.mod("kind") else "info"}"')
        elif h == "quote":
            one("Quote", x + (f" by={{{js(s.mod('by').args[0])}}}" if s.mod("by") else ""))
        elif h == "image":
            one("Picture", f"src={{{js(s.args[0])}}} alt={{{js(s.args[1])}}}" + (f" width={{{s.mod('size').args[0]}}}" if s.mod("size") else ""))
        elif h == "link":
            if not s.mod("to"):
                raise VppError("link needs .to()", s.loc)
            one("Link", f"{x} to={{{js(s.mod('to').args[0])}}}")
        elif h == "divider":
            out.append((f"{pad}<hr />", s.loc))
        elif h == "static-table":
            out.append((f"{pad}<{self.tag(s, 'StaticTable')} head={{{js(s.args)}}}{at} rows={{[", s.loc))
            for c in s.block:
                if c.head != "line":
                    raise VppError("static-table can only hold line", c.loc)
                if len(c.args) != len(s.args):
                    raise VppError(f"this line has {len(c.args)} values, but the table has {len(s.args)} columns", c.loc)
                out.append((f"{pad}  {js(c.args)},", c.loc))
            out.append((f"{pad}]}} />", s.loc))
        elif h == "button":
            self.button(s, one, x)
        elif h == "icon-button":
            self.used.add("icon:")
            self.press(s, one, f"icon={{{self.icon(s.args[0].text, s.loc)}}} text={{{js(s.args[1])}}}")
        elif h == "form":
            self.form(s, one)
        elif h in ("table", "cards"):
            m, p = self.model(s.args[0].text, s)
            if s.mod("columns"):
                p += f" columns={{{js([m.field(a.text, s.loc, 'columns').name for a in s.mod('columns').args])}}}"
            for mod, act, prop in (("edit", "update", "canEdit"), ("delete", "delete", "canDelete")):
                if s.mod(mod):
                    self.model(m.name, s, act)
                    p += f" {prop}"
            if s.mod("search"):
                if s.mod("search").args:
                    raise VppError("name the search fields in crud, not here", s.loc)
                if not m.crud.mod("search"):
                    raise VppError(f".search() needs crud({m.name}).search(...) in the backend", s.loc)
                p += " search"
            one("Rows", p + self.filter(s, m) + (" live" if s.mod("live") else "") + (" cards" if h == "cards" else ""))
        elif h in ("board", "chart"):
            m, p = self.model(s.args[0].text, s)
            if h == "board":
                self.model(m.name, s, "update")
            one(h.title(), f'{p} by="{self.by(s, m)}"' + (self.filter(s, m) if h == "board" else "") + (" live" if s.mod("live") else ""))
        elif h == "ranking":
            m, p = self.model(s.args[0].text, s)
            self.model(m.name, s, "update")
            if set(s.kwargs) != {"by", "of"}:
                raise VppError("ranking needs by and of", s.loc, "ranking(Score, by: points, of: table)")
            by, of = (m.field(str(s.kwargs[k]), s.loc, "ranking") for k in ("by", "of"))
            if by.type != "int":
                raise VppError(f"ranking counts whole numbers, and {by.name} is not one", s.loc, f"write {by.name}: int = 0")
            if of.type not in app.models:
                raise VppError(f"ranking needs a link to other data, and {of.name} is not one", s.loc)
            groups = self.model(of.type, s)[1].replace("model=", "groups=")
            one("Ranking", f'{p} {groups} by="{by.name}" of="{of.name}"' + (" live" if s.mod("live") else ""))
        elif h == "progress":
            m, p = self.model(s.args[1].text, s)
            if not s.mod("filter"):
                raise VppError("progress needs .filter() to know which rows count", s.loc, 'progress("Done", Task).filter(done: true)')
            one("Progress", f"label={{{js(s.args[0])}}} {p}{self.filter(s, m)}" + (" live" if s.mod("live") else ""))
        elif h == "calendar":
            m, p = self.model(s.args[0].text, s)
            if "by" not in s.kwargs:
                raise VppError("calendar needs by", s.loc, f"calendar({m.name}, by: due)")
            x = m.field(str(s.kwargs["by"]), s.loc, "calendar")
            if x.type not in ("date", "time"):
                raise VppError(f"calendar needs a date or a time, and {x.name} is not one", s.loc)
            one("Calendar", f'{p} by="{x.name}"{self.filter(s, m)}' + (" live" if s.mod("live") else ""))
        elif h == "people":
            if not app.admins:
                raise VppError("people needs login(...).admins() in the backend", s.loc)
            one("People")
        elif h == "stat":
            live = " live" if s.mod("live") else ""
            if isinstance(s.args[1], str):
                r = self.route_for(s.args[1], s)
                if backend.verb(r) != "get" or r.mod("takes"):
                    raise VppError("stat needs a get route that takes nothing", s.loc)
                keys = list(r.mod("returns").kwargs)
                key = str(s.args[2]) if len(s.args) > 2 else keys[0]
                if key not in keys:
                    raise VppError(f"{s.args[1]} does not return {key!r}", s.loc, f"it returns {', '.join(keys)}")
                if s.mod("filter"):
                    raise VppError("a stat from a route has no filter", s.loc)
                one("Stat", f"label={{{js(s.args[0])}}} route={{{js(s.args[1])}}} value={{{js(key)}}}{live}")
            elif isinstance(s.args[1], Name) and s.args[1].text in app.models:
                m, p = self.model(s.args[1].text, s)
                one("Stat", f"label={{{js(s.args[0])}}} {p}{self.filter(s, m)}{live}")
            else:
                raise VppError("stat needs data or a route", s.loc, 'stat("Open", Task) or stat("Open", "/api/stats", open)')
        elif h == "widget":
            i = 1 + next(i for i, (w, _) in enumerate(app.widgets) if w is s)
            self.used |= {"Holder", f"widget:Widget{i}"}
            out.append((f"{pad}<Holder{at}><Widget{i} /></Holder>", s.loc))
        else:
            raise VppError(f"{h} cannot be used here", s.loc)

    def button(self, s, one, x):
        w = s.args[0]
        if isinstance(w, Name):
            if w.text not in ("login", "logout"):
                raise VppError(f"button does not know {w.text!r}", s.loc, 'use login, logout, or text in quotes with .to("/page")')
            if not self.app.login:
                raise VppError(f"button({w.text}) needs login in the backend", s.loc)
            if s.mod("to") or s.mod("calls"):
                raise VppError(f"button({w.text}) already knows where to go", s.loc)
            if w.text == "logout":
                return one("SignOut")
            if "login" not in self.forms:
                raise VppError("button(login) needs a page with form(login)", s.loc)
            return one("SignInButton", f"to={{{js(self.forms['login'])}}}")
        if not isinstance(w, str):
            raise VppError("button needs text in quotes", s.loc)
        self.press(s, one, x)

    def icon(self, name, loc):
        """The code for an icon. icons.tsx gets only the ones that the site uses."""
        self.icons.setdefault(name, loc)
        return f"icons[{js(name)}]"

    def icon_file(self):
        f, start = self.out.file("web/src/icons.tsx"), next(iter(self.icons.values()))
        f.w("// Icons from Lucide (https://lucide.dev, ISC License, Copyright (c) Lucide Icons and Contributors)\n"
            "// and Simple Icons (https://simpleicons.org, CC0). Only the ones this site uses.\n"
            'const line = { fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round" } as const;\n\n'
            "export const icons = {", start)
        for name in sorted(self.icons):
            logo, shapes = ICONS[name]
            f.w(f'  {js(name)}: <svg viewBox="0 0 24 24" aria-hidden="true" {"fill=" + js("currentColor") if logo else "{...line}"}>{shapes}</svg>,', self.icons[name])
        f.w("};", start)

    def press(self, s, one, x):
        if s.mod("to") and s.mod("calls"):
            raise VppError(f"{s.head} cannot have both .to() and .calls()", s.loc)
        if not s.mod("to") and not s.mod("calls"):
            self.out.decide(s.loc, "This button does nothing yet. Add .to() to open a page, or .calls() to call a route.")
            return one("Button", x)
        if s.mod("to"):
            return one("Button", f"{x} to={{{js(s.mod('to').args[0])}}}")
        r = self.route_for(s.mod("calls").args[0], s)
        if backend.verb(r) != "post" or r.mod("takes"):
            raise VppError("a button can only call a post route that takes nothing", s.loc, "add .method(post) to the route")
        one("Button", f"{x} calls={{{js(r.args[0])}}}")

    def form(self, s, one):
        w, app = s.args[0], self.app
        if isinstance(w, str):
            r = self.route_for(w, s)
            if not r.mod("takes"):
                raise VppError(f"{w} takes nothing, so there is nothing to fill in", s.loc, "use a button with .calls()")
            fs = [{"name": k, "label": A.label(k), **({"type": "list", "item": v[0].text, "required": False} if isinstance(v, ListOf) else {"type": v.text, "required": v.text != "bool"})} for k, v in r.mod("takes").kwargs.items()]
            return one("RouteForm", f"path={{{js(w)}}} method=\"{backend.verb(r).upper()}\" fields={{{js(fs)}}} returns={{{js(list(r.mod('returns').kwargs))}}}")
        if not isinstance(w, Name):
            raise VppError("form needs login, register, your data or a route", s.loc)
        if w.text in ("login", "register"):
            if not app.login:
                raise VppError(f"form({w.text}) needs login in the backend", s.loc)
            if w.text == "register" and app.login.mod("closed"):
                raise VppError("registration is turned off by .closed()", s.loc)
            other = self.forms.get("register" if w.text == "login" else "login")
            after = next((p.args[1] for p in self.pages if p.mod("private") and not p.mod("private").args), None)
            if not after and app.admins:  # everyone has the first page, and admins see more of it
                after = self.pages[0].args[1]
            p = f'mode="{w.text}"'
            if w.text == "register":
                p += f" extra={{{js([self.field(x) for x in app.user.fields])}}}"
            if after:
                p += f" after={{{js(after)}}}"
                app.out.decide(s.loc, f"After signing in, people go to {after}.")
            here = next(p.args[1] for p in self.pages if s in list(A.walk(p.block)))
            if other and other != here:
                p += f" other={{{js(other)}}}"
            return one("AuthForm", p)
        if w.text not in app.models:
            raise VppError(f"form does not know {w.text!r}", s.loc, A.keywords.suggest(w.text, list(app.models) + ["login", "register"]))
        one("DataForm", self.model(w.text, s, "create")[1])

    def search(self):
        """What the search box looks through: one entry for each page and each section."""
        f, loc = self.out.file("web/src/search.ts"), self.ui["layout"][1]
        f.w('import type { Entry } from "./lib";\n\nexport const index: Entry[] = [', loc)
        for page in self.pages:
            if page.mod("hidden") or page.mod("private"):
                continue
            path = page.args[1]

            def words(stmts):
                out = []
                for s in stmts:
                    if id(s) in self.ids:
                        continue  # has its own entry
                    out += [a for a in s.args if isinstance(a, str) and not a.startswith("data:image/")] + words(s.block)
                return out
            clean = lambda ws: re.sub(r"\s+", " ", re.sub(r"\*\*|`|\[([^\]]+)\]\([^)]*\)", lambda m: m[1] or "", " ".join(ws)))
            f.w(f"  {{ path: {js(path)}, id: \"\", title: {js(page.args[0])}, text: {js(clean(words(page.block)))} }},", page.loc)
            for x in self.outline[path]:
                f.w(f"  {{ path: {js(path)}, id: {js(x['id'])}, title: {js(x['title'])}, text: {js(clean(words(x['stmt'].block)))} }},", x["stmt"].loc)
        f.w("];", loc)

    def open_to_all(self, block):
        """Elements outside show blocks. A page whose own form signs people in leaves the menu once they are in."""
        for s in block:
            if s.head != "show":
                yield s
                yield from self.open_to_all(s.block)

    def main(self):
        app, out, f, start = self.app, self.out, self.out.file("web/src/main.tsx"), self.start
        f.w(f"// {app.prog.name}, generated by V++ from {app.prog.path.name}. Change the script, not this file.", app.start)
        f.w('import { createRoot } from "react-dom/client";\n\nimport { Site } from "./lib";', start)
        for i, s in enumerate(self.pages):
            f.w(f'import Page{i} from "./pages/Page{i}";', s.loc)
        if self.docs:
            f.w('import { index } from "./search";', self.ui["layout"][1])
        if "logo" in self.ui:
            f.w('import { logo } from "./logo";', self.ui["logo"][1])
            out.file("web/src/logo.ts").w(f"export const logo = {js(self.ui['logo'][0])};", self.ui["logo"][1])
        if "source" in self.ui or "other" in self.ui:
            f.w('import { icons } from "./icons";', self.ui["source" if "source" in self.ui else "other"][1])
        account = (["ConfirmEmail"] if app.mail and app.mail.mod("confirm") else []) + (["GoogleProblem"] if app.google else []) + (["ResetPassword"] if app.mail else []) if app.login else []
        if account:
            at = [x.loc for x in (app.mail, app.google) if x]
            out.runtime("web/src/account.tsx", "web/src/account.tsx", at, "pages for links in emails, and other ways to sign in", MAIL=js(bool(app.mail)), GOOGLE=js(bool(app.google)))
            f.w(f'import {{ {", ".join(account)}, signIn }} from "./account";', at)
        f.w('import "./theme.css";\nimport "./base.css";\n\nconst pages = [', start)
        for i, s in enumerate(self.pages):
            g = s.mod("group")
            f.w(f"  {{ path: {js(s.args[1])}, title: {js(s.args[0])}, " + (f"group: {js(g.args[0])}, " if g else "")
                + ("hidden: true, " if s.mod("hidden") else "") + ("isPrivate: true, " if s.mod("private") else "") + ("forAdmins: true, " if s.mod("private") and s.mod("private").args else "")
                + ("guest: true, " if any(c.head == "form" and str(c.args[0]) in ("login", "register") for c in self.open_to_all(s.block)) else "") + f"view: Page{i} }},", s.loc)
        for name in account:
            path = "/" + {"ConfirmEmail": "confirm-email", "GoogleProblem": "google-problem", "ResetPassword": "reset-password"}[name]
            if path in self.paths:
                raise VppError(f"the page {path} is made for you", self.paths[path].loc, "give your page another path")
            f.w(f"  {{ path: {js(path)}, title: {js(A.label(path[1:].replace('-', '_')))}, hidden: true, view: {name} }},", at)
        side = self.ui.get("layout")
        f.w("];\n\ncreateRoot(document.getElementById(\"root\")!).render(", start)
        props = [f"name={{{js(app.prog.name)}}}", "pages={pages}", f"hash={{{js(not self.has_backend)}}}", f"auth={{{js(bool(app.login))}}}", *["roles"] * bool(app.admins),
                 f'layout="{side[0].text if side else "top"}"'] + ["index={index}"] * self.docs + ([f'themes="{self.ui["other-mode"][0]}"'] if "other" in self.ui else []) + ["logo={logo}"] * ("logo" in self.ui) + ["signIn={signIn}"] * bool(account)
        if "other" in self.ui:
            props.append("themeIcons={[" + ", ".join(self.icon(x, self.ui["other"][1]) for x in ("sun", "moon")) + "]}")
        if "source" in self.ui:
            address, loc = self.ui["source"]
            site = {"github.com": "GitHub", "gitlab.com": "GitLab", "bitbucket.org": "Bitbucket", "codeberg.org": "Codeberg"}.get(
                re.match(r"https?://(?:www\.)?([^/:?#]+)", address)[1])
            props.append(f"source={{{{ to: {js(address)}, label: {js(site or 'Source code')}, icon: {self.icon(site.lower() if site else 'code', loc)} }}}}")
        f.w(f"  <Site {' '.join(props)} />,", side[1] if side else start)
        f.w(");", start)
        if not self.has_backend:
            app.out.decide(start, "There is no backend, so the site is plain files that any web host can serve.")
