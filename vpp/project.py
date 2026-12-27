"""Projects: what vpp init makes, and how a script finds the main.vpp it belongs to."""
import os
import re
import sys
from pathlib import Path

from .parser import VppError

MAIN = "main.vpp"
INCLUDE = re.compile(r'^include\(\s*"((?:\\.|[^"\\])*)"', re.M)


def includes(script, texts=None, seen=None):
    """Every file that a script includes. It reads scripts that are half typed too."""
    seen, real = seen if seen is not None else set(), Path(script).resolve()
    try:
        text = (texts or {}).get(real) or real.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return seen
    for name in INCLUDE.findall(text):
        p = (real.parent / name).resolve()
        if p not in seen:
            seen.add(p)
            includes(p, texts, seen)
    return seen


def main_of(script, texts=None):
    """The main.vpp that includes this script, or the script itself."""
    real = Path(script).resolve()
    for d in real.parents:
        m = d / MAIN
        if m != real and m.is_file() and real in includes(m, texts):
            return m
    return Path(script)


def find(file=None):
    """The script to work on. Without a name it is the project's main.vpp, from any folder inside the project."""
    if file is None:
        here = Path.cwd()
        for d in (here, *here.parents):
            if (d / MAIN).is_file():
                return os.path.relpath(d / MAIN)
        only = sorted(here.glob("*.vpp"))
        if len(only) == 1:
            return only[0].name
        raise VppError("there is no main.vpp here", hint="start a project with 'vpp init', or name a script, such as vpp run app.vpp")
    if Path(file).is_dir() and (Path(file) / MAIN).is_file():
        return str(Path(file) / MAIN)
    m = main_of(file)
    if m == Path(file):
        return file
    print(f"{Path(file).name} is part of {m.name}, so that is what vpp uses.", file=sys.stderr)
    return os.path.relpath(m)


IGNORE = "build/\n.env\n"
LOGO = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="16" fill="#7c3aed"/>
  <circle cx="32" cy="32" r="13" fill="none" stroke="#fff" stroke-width="7"/>
</svg>
'''
APP = {
    MAIN: '''# The start of the app. "vpp run" builds this file and everything it includes.
app("{title}")

UI.palette("sunset")
UI.style("apple")
UI.logo("images/logo.svg")

include("data.vpp")
include("backend.vpp")
include("web.vpp")
''',
    "data.vpp": '''# What the app stores.
data User: email, password

data Note:
    title: text
    body: long?
''',
    "backend.vpp": '''# The server: accounts, data and your own routes.
with backend:
    login(User).limit(5 per minute)
    crud(Note).owned()
''',
    "web.vpp": '''# The pages.
with web-ui:
    page("Welcome", "/"):
        hero("{title}", "Your new app. Change this page in web.vpp."):
            button(login)
        form(register)

    page("Sign in", "/login").hidden():
        form(login)

    page("Notes", "/notes").private():
        card("New note"):
            form(Note)
        cards(Note).edit().delete()
''',
    "images/logo.svg": LOGO,
}
SITE = {
    MAIN: '''# The start of the website. "vpp run" builds this file and everything it includes.
app("{title}")

UI.palette("ocean", dark: "midnight")
UI.style("apple")
UI.logo("images/logo.svg")

include("pages.vpp")
''',
    "pages.vpp": '''# The pages.
with web-ui:
    page("Home", "/"):
        hero("{title}", "Your new website. Change this page in pages.vpp."):
            button("About").to("/about")
        grid(3):
            card("Fast"):
                text("Plain files that any web host can serve.")
            card("Simple"):
                text("One short script for the whole site.")
            card("Yours"):
                text("Change the colors in main.vpp.")

    page("About", "/about"):
        heading("About")
        text("Write something about yourself here.")
''',
    "images/logo.svg": LOGO,
}
TUI = {
    MAIN: '''# The start of the app. "vpp run" builds this file and everything it includes.
app("{title}")

UI.palette("midnight")

include("data.vpp")
include("screens.vpp")
''',
    "data.vpp": '''# What the app stores. It is saved in a file on the computer.
data Task:
    title: text
    priority: low | normal | high = normal
    done: bool
''',
    "screens.vpp": '''# The screens.
with tui:
    screen("Tasks"):
        row:
            stat("Open", Task).filter(done: false)
            gauge("Done", Task).filter(done: true)
        table(Task).columns(title, priority, done).sort(-created)
''',
}
KINDS = {"app": APP, "site": SITE, "tui": TUI}
README = '''# {title}

Written in [V++](https://github.com/master3716/VPP).

```sh
vpp run      # build it and start it
vpp check    # look for mistakes
vpp build    # build it, to ship
```

{files}

Keep `main.vpp.lock` in git once it appears. It makes every computer build the same program.
'''
ABOUT = {MAIN: "the start: name, colors, and which files belong to the app", "data.vpp": "what the app stores", "backend.vpp": "the server",
         "web.vpp": "the pages", "pages.vpp": "the pages", "screens.vpp": "the screens", "images/logo.svg": "your logo"}


def build_folder(script):
    """build/<name>. A project goes by its folder's name, because Docker keeps databases apart by the name of this folder."""
    p = Path(script).resolve()
    name = p.stem
    if p.name == MAIN:
        name = re.sub(r"[^a-z0-9_-]+", "-", p.parent.name.lower()).strip("-_") or "app"
    return p.parent / "build" / name


def titled(name):
    words = re.sub(r"[^\w]+|_+", " ", name).strip() or "My app"
    return words[:1].upper() + words[1:]


def single(name):
    """The starter app as one file."""
    parts = [APP[n].split("\n", 1)[1] for n in ("data.vpp", "backend.vpp", "web.vpp")]
    head = 'app("{title}")\n\nUI.palette("sunset")\nUI.style("apple")\n'
    return "\n".join([head, *parts]).replace("{title}", titled(name)).replace("web.vpp", f"{name}.vpp")


def init(folder, kind):
    root = Path(folder or ".")
    if (root / MAIN).exists():
        raise VppError(f"{root / MAIN} already exists", hint="this folder is a project already. Try: vpp run")
    title = titled(root.resolve().name)
    files = {n: t.replace("{title}", title) for n, t in KINDS[kind].items()}
    taken = [n for n in files if (root / n).exists() and n.endswith(".vpp")]
    if taken:
        raise VppError(f"{root / taken[0]} already exists", hint="start in an empty folder, or give a new one: vpp init my-app")
    files["README.md"] = README.replace("{title}", title).replace("{files}", "\n".join(f"- `{n}`: {ABOUT[n]}" for n in files))
    files[".gitignore"] = IGNORE
    said = [f"Vee made {title}:\n"]
    for n, t in files.items():
        p = root / n
        if p.exists():
            said.append(f"  {n:<18} was here already, so it was left alone")
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t, encoding="utf-8", newline="\n")
        said.append(f"  {n:<18} {ABOUT.get(n, '')}".rstrip())
    print("\n".join(said))
    print("\nNext:\n")
    if folder and root.resolve() != Path.cwd():
        print(f"  cd {root}" if " " not in str(root) else f'  cd "{root}"')
    print("  vpp run")
    if kind == "app":
        print("\nIt stores data, so start Docker first, or set DATABASE_URL to your own PostgreSQL.")
