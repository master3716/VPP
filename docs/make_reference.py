"""Writes reference.vpp from the compiler's own keyword table, so the docs cannot fall behind."""
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from vpp.keywords import KEYWORDS, MODS, TYPES, UI_RULES  # noqa: E402
from vpp.library import PALETTES, STYLES  # noqa: E402

INTRO = {
    "backend": ("Backend words", "/backend", "Everything under `with backend:` becomes a Rust server."),
    "web-ui": ("Web words", "/web-ui", "Everything under `with web-ui:` becomes a React app. Elements go inside a page."),
    "helm": ("Helm words", "/helm", "Everything under `with helm:` becomes a Helm chart for Kubernetes."),
    "tui": ("Terminal words", "/tui", "Everything under `with tui:` becomes a terminal app. Elements go inside a screen."),
}


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


out = ["# Written by make_reference.py. Do not edit.", "", "with web-ui:"]
for target, (title, path, intro) in INTRO.items():
    ks = [k for (t, _), k in KEYWORDS.items() if t == target]
    out += [f'    page({q(title)}, {q(path)}).group("Reference"):', f"        hero({q(title)}, {q(intro)})"]
    for k in ks:
        out += [f"        section({q(k.name)}):", f"            text({q(k.summary)})", f"            code({q(k.example)})"]
        if k.mods:
            own = [m for m in k.mods if m not in ("style", "align")]
            if own:
                out.append('            static-table("Add", "What it does"):')
                out += [f"                line({q('`.' + m + '()`')}, {q(MODS[m].summary)})" for m in own]
out += ['    page("Shared words", "/shared").group("Reference"):',
        '        hero("Shared words", "Words that work in more than one place.")',
        '        section("Rules for the whole app"):', '            static-table("Rule", "What it does"):']
out += [f"                line({q(f'`UI.{n}()`')}, {q(m.summary)})" for n, m in UI_RULES.items()]
out += ['        section("Looks for one element"):', '            static-table("Add", "What it does"):']
out += [f"                line({q(f'`.{n}()`')}, {q(MODS[n].summary)})" for n in ("style", "align")]
out += ['        section("Field types"):', '            static-table("Type", "What it holds"):']
out += [f"                line({q(f'`{n}`')}, {q(t)})" for n, t in TYPES.items()]
out += ['        section("Built-in names"):',
        '            text("These need no AI and mean the same thing in every script.")',
        '            static-table("Kind", "Names"):',
        f"                line(\"Styles\", {q(', '.join(f'`{s}`' for s in STYLES))})",
        f"                line(\"Palettes\", {q(', '.join(f'`{s}`' for s in PALETTES))})"]
(HERE / "reference.vpp").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
