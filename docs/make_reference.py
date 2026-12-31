"""Writes pages/reference/ from the compiler's own keyword table, so the docs cannot fall behind.

"What it becomes" is real compiler output, taken from the scripts in examples/."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "tools")]
from wrap import wrap  # noqa: E402

from vpp import compiler  # noqa: E402
from vpp.app import walk  # noqa: E402
from vpp.icons import GROUPS as ICON_GROUPS  # noqa: E402
from vpp.keywords import KEYWORDS, LIST_TYPES, MODS, TYPES, UI_RULES, WANT, mod  # noqa: E402
from vpp.parser import PLAN  # noqa: E402
from vpp.parser import source  # noqa: E402
from vpp.library import PALETTES, STYLES  # noqa: E402

EXAMPLES = ["login.vpp", "tasks.vpp", "shop.vpp", "todo-tui.vpp", "calculator.vpp"]
PAGES = {
    "backend": ("Backend", "/backend", "Words under `with backend:`. They become a compiled server.", [
        ("Services", ["postgres", "rabbitmq", "mail", "port", "cors"]), ("Accounts and data", ["login", "crud"]),
        ("Your own logic", ["route", "compute", "every"]), ("Messages", ["publish", "consume"])]),
    "web-ui": ("Web", "/web-ui", "Words under `with web-ui:`. They become a web app. Elements go inside a page.", [
        ("Pages and layout", ["page", "hero", "section", "card", "row", "column", "grid", "tabs", "tab", "details", "show"]),
        ("Text and pictures", ["heading", "subheading", "text", "list", "steps", "code", "note", "quote", "badge", "image",
                               "link", "divider", "static-table", "line"]),
        ("Actions and data", ["button", "icon-button", "form", "table", "cards", "board", "ranking", "calendar", "stat", "progress", "chart", "people", "widget"])]),
    "helm": ("Helm", "/helm", "Words under `with helm:`. They become a Helm chart for Kubernetes.", [
        ("Chart", ["chart", "service", "cronjob", "postgres", "rabbitmq"])]),
    "tui": ("Terminal", "/tui", "Words under `with tui:`. They become a terminal app. Elements go inside a screen.", [
        ("Screens and layout", ["screen", "server", "hero", "card", "row", "column", "grid", "tabs", "tab", "details"]),
        ("Text", ["heading", "subheading", "text", "list", "steps", "code", "note", "quote", "badge", "divider", "static-table", "line"]),
        ("Actions and data", ["button", "link", "form", "table", "cards", "board", "ranking", "stat", "gauge", "chart", "command", "widget"])]),
    "host": ("Host", "/host", "Words under `with host:`. They put the app online on one server. [How to do it](/online)", [("One server", ["domain", "backup"])]),
    "tests": ("Tests", "/tests", "Words under `with tests:`. Every build runs them on the real server. [How to write one](/testing)", [
        ("Tests", ["test"]), ("Who does it", ["as", "sign-out"]), ("Do something", ["add", "change", "remove", "call", "jobs", "wait"]), ("Look", ["expect", "expect-mail"])]),
}
# Elements that can be shown for real on a page without a backend.
LIVE = {
    "card": ['card("New task"):', '    text("A card holds anything.")'],
    "row": ["row:", '    badge("One")', '    badge("Two")', '    badge("Three")'],
    "column": ["column:", '    badge("One")', '    badge("Two")'],
    "grid": ["grid(3):", '    card("One"):', '        text("First")', '    card("Two"):', '        text("Second")', '    card("Three"):', '        text("Third")'],
    "tabs": ["tabs:", '    tab("Board"):', '        text("The first tab.")', '    tab("Table"):', '        text("The second tab.")'],
    "details": ['details("More options"):', '    text("Now you see it.")'],
    "subheading": ['subheading("Done")'],
    "text": ['text("Bold is **bold**, code is `code`, and this is [a link](/start).")'],
    "list": ['list("Fast", "Simple")'], "steps": ['steps("Install it", "Run it")'],
    "code": ['code("vpp build app.vpp").lang(shell)'], "note": ['note("Save your work").kind(warning)'],
    "quote": ['quote("Simple things should be simple.").by("Alan Kay")'], "badge": ['badge("New")'],
    "link": ['link("Build your first app").to("/start")'], "divider": ["divider()"],
    "static-table": ['static-table("Plan", "Price"):', '    line("Basic", "Free")', '    line("Team", "5 a month")'],
    "icon-button": ['icon-button(settings, "Settings").to("/start")', 'icon-button(heart, "Like").to("/start").style("friendly")', 'icon-button(github, "GitHub").to("https://github.com")'],
    "button": ['button("Start").to("/start")', 'button("Start").to("/start").style("friendly")', 'button("Start").to("/start").style("brutalist")'],
}
ARGS = {"field": "The values, by the names of their fields.", "class": "Ingress class. Default nginx.", "tls": "yes to use HTTPS.", "cpu": "For example 250m, or 70% in autoscale.",
        "memory": "For example 256Mi.", "by": "The field to go by: one with choices, or the points of a ranking.", "of": "The link to the rows that each get a leaderboard.", "light": "A palette for light mode.", "dark": "A palette for dark mode."}
LANG = {".c": "c", ".cpp": "c", ".rs": "rust", ".tsx": "tsx", ".ts": "tsx", ".sql": "sql", ".yaml": "yaml", ".toml": "text"}


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def sample(code):
    """A long sample gets each of its extras on its own line."""
    return code if len(code) <= 90 or "\n" in code else re.sub(r"(?<=\))(?=\.[a-z]+\()", "\n    ", code)


def wants(t):
    t = t.rstrip("?")
    return {"data": "the name of your data", "any": "text in quotes, or a name", **WANT, "icon": "the name of [an icon](/shared#icons)"}.get(t) or " or ".join(f"`{x}`" for x in t.split("|"))


def becomes():
    """(target, word) -> (script line, path, language, code), from the examples."""
    found = {}
    for name in EXAMPLES:
        src = HERE.parent / "examples" / name
        app = compiler.load(src)
        out, script = compiler.generate(app), src.read_text(encoding="utf-8")
        for target, (_, block) in app.prog.targets.items():
            for s in walk(block):
                key = (target, s.head)
                if key in found or key not in KEYWORDS:
                    continue
                best = []
                for path, f in out.files.items():
                    if path in ("Dockerfile", "compose.yaml") or Path(path).suffix not in LANG:
                        continue
                    run = []
                    for text, locs, why in f.lines + [("", [], "")]:
                        if s.loc in locs and why in ("", "written by the AI"):
                            run.append(text)
                        else:
                            if len("".join(run)) > len("".join(best[1] if best else [])):
                                best = (path, run)
                            run = []
                if best:
                    path, code = best
                    code = [c for c in code if "@vpp" not in c]
                    while code and not code[0].strip():
                        code.pop(0)
                    cut = min((len(c) - len(c.lstrip()) for c in code if c.strip()), default=0)
                    more = len(code) - 18
                    code = [c[cut:] for c in code[:18]]
                    if more > 0:
                        code.append(f"… {more} more lines")
                    line = sample(source(script, s.loc.line).strip())
                    found[key] = (line, path, LANG[Path(path).suffix], "\n".join(code).rstrip(), name)
    return found


def write(name, lines):
    text = wrap("\n".join(["# Written by make_reference.py. Do not edit.", "", "with web-ui:", *lines]) + "\n")
    path = HERE / "pages" / "reference" / f"{name}.vpp"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


real = becomes()
for target, (title, path, intro, groups) in PAGES.items():
    names = [n for _, g in groups for n in g]
    assert sorted(names) == sorted(n for t, n in KEYWORDS if t == target), f"{target}: a word is missing from the groups"
    out = [f'    page({q(title)}, {q(path)}).group("Reference"):', f"        hero({q(title + ' words')}, {q(intro)})"]
    out.append(f"        static-table({q('Group')}, {q('Words')}):")
    for g, ns in groups:
        out.append(f"            line({q(g)}, {q(' '.join(f'[{n}]({path}#{n})' for n in ns))})")
    for g, ns in groups:
        for n in ns:
            k = KEYWORDS[target, n]
            out += [f"        section({q(n)}):", f"            text({q(k.summary)})"]
            live = LIVE.get(n) if target == "web-ui" else None
            out.append(f"            code({q(chr(10).join(live) if live else sample(k.example))}).lang(vpp)")
            if live:
                box = ["row:"] + ["    " + x for x in live] if n in ("button", "icon-button") else live
                out += ['            card("Result"):'] + ["                " + x for x in box]
            rows = []
            for p in k.sig.split():
                a, t = p.split(":", 1)
                rows.append((a.strip("*"), wants(t) + (", one or more" if a[0] == "*" else "") + (" (optional)" if t.endswith("?") else "")))
            rows += [(f"{x}:", ARGS[x]) for x in k.kwargs.replace("*", "field").split()]
            if rows:
                out.append('            static-table("Value", "What to write"):')
                out += [f"                line({q(f'`{a}`')}, {q(w[:1].upper() + w[1:])})" for a, w in rows]
            own = [m for m in k.mods if m not in ("style", "align") and not (m in ("does", "edit") and target != "backend" and n not in ("page", "screen", "table", "cards"))]
            if own:
                out.append('            static-table("Add", "What it does"):')
                for m in own:
                    s = mod(target, m)
                    extra = "".join(f" `{x}:` {ARGS[x]}" for x in s.kwargs.split() if x in ARGS and s.kwargs != "*")
                    out.append(f"                line({q('`.' + m + '()`')}, {q(s.summary + extra)})")
            if (target, n) in real and n not in ("line", "tab"):
                line, where, lang, code, ex = real[target, n]
                out += ['            details("What it becomes"):', f"                text({q(f'This line from `examples/{ex}`:')})",
                        f"                code({q(line)}).lang(vpp)", f"                code({q(code)}).lang({lang}).title({q(where)})"]
    write(title.lower(), out)

out = ['    page("Plan words", "/plan-words").group("Reference"):', '        hero("Plan words", "Every word of a plan. [How to use them](/plan)")']
for t in PLAN:
    out.append(f"        section({q('with ' + t)}):")
    for (target, n), k in KEYWORDS.items():
        if target == t:
            out += [f"            subheading({q(n)})", f"            text({q(k.summary)})", f"            code({q(k.example)}).lang(vpp)"]
            out += ['            static-table("Add", "What it means"):'] * bool(k.mods) + [f"                line({q('`.' + m + '()`')}, {q(mod(t, m).summary)})" for m in k.mods]
write("plan", out)

out = ['    page("Shared", "/shared").group("Reference"):',
        '        hero("Shared words", "Words that work in more than one place.")',
        '        section("Top level"):', '            static-table("Word", "What it does"):',
        '                line("`app(\\"My app\\")`", "Names the app.")', '                line("`data Task:`", "Describes something the app stores.")',
        '                line("`title: text was name`", "This field was called name before. Its rows are kept. Also works as `data Todo was Task:`.")',
        '                line("`with backend:`", "Starts a block for one target.")', '                line("`include(\\"more.vpp\\")`", "Adds another file.")',
        '        section("Field types"):', '            code("data Task:\\n    title: text\\n    status: todo | doing | done = todo\\n    due: date?").lang(vpp)',
        '            static-table("Type", "What it holds"):']
out += [f"                line({q(f'`{n}`')}, {q(t)})" for n, t in TYPES.items()]
out += ['                line("`list(text)`", "Many values, in the order they were added. It can hold text, int, number, date, email and url.")',
        '                line("`list(a | b | c)`", "Any of these choices. Each can be picked once.")']
out += [f"                line({q(f'`{n}`')}, {q(t)})" for n, t in LIST_TYPES.items()]
out += ['                line("`a | b | c`", "One of these choices.")', '                line("`Project`", "A link to a row of other data.")',
        '        section("Rules for the whole app"):', '            code("UI.palette(\\"ocean\\", dark: \\"midnight\\")\\nUI.style(\\"apple\\")").lang(vpp)',
        '            static-table("Rule", "What it does"):']
out += [f"                line({q(f'`UI.{n}()`')}, {q(m.summary)})" for n, m in UI_RULES.items()]
out += ['        section("Looks for one element"):', '            text("Most web elements take these.")', '            static-table("Add", "What it does"):']
out += [f"                line({q(f'`.{n}()`')}, {q(MODS[n].summary)})" for n in ("style", "align", "does", "edit")]
out += ['        section("Built-in styles"):', '            text("These need no AI and mean the same thing in every script. Each button below wears its own.")', "            row:"]
out += [f'                button({q(s)}).to("/shared#built-in-styles").style({q(s)})' for s in STYLES]
out += ['        section("Icons"):', '            text("Use these names in `icon-button`. The names are in the same order as the icons.")']
for g, names in ICON_GROUPS.items():
    out += [f"            subheading({q(g)})", "            row:"]
    out += [f'                icon-button({n}, {q(n)}).to("/shared#icons").style("quiet outline")' for n in names]
    out.append(f"            text({q(', '.join(f'`{n}`' for n in names))})")
out += ['        section("Built-in palettes"):', f"            text({q(', '.join(f'`{s}`' for s in PALETTES))})"]
write("shared", out)
