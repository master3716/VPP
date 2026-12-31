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


# Only the folders, the files and what goes where. What the app does is up to its owner.
START = '''app("{title}")

'''
PLAN = {
    MAIN: START + '''# Say what you want, and V++ writes the plan here:
#
#     vpp plan "a page where my football team says who comes to training"
''',
}
APP = {
    MAIN: START + '''include("data.vpp")
include("backend.vpp")
include("pages/home.vpp")
include("tests.vpp")
''',
    "data.vpp": "# What the app stores.\n",
    "backend.vpp": "# The server.\n",
    "pages/home.vpp": '''with web-ui:
    page("Home", "/"):
        heading("{title}")
''',
    "tests.vpp": "# What must always be true.\n",
}
SITE = {
    MAIN: START + 'include("pages/home.vpp")\n',
    "pages/home.vpp": APP["pages/home.vpp"],
}
TUI = {
    MAIN: START + 'include("data.vpp")\ninclude("screens/home.vpp")\n',
    "data.vpp": APP["data.vpp"],
    "screens/home.vpp": '''with tui:
    screen("Home"):
        heading("{title}")
''',
}
KINDS = {"plan": PLAN, "app": APP, "site": SITE, "tui": TUI}
IGNORE = "build/\n.env\n.vpp/\n"
ABOUT = {MAIN: "the start, and which files belong to it", "data.vpp": "what the app stores", "backend.vpp": "the server", "tests.vpp": "what must always be true",
         "pages/home.vpp": "the first page", "screens/home.vpp": "the first screen", "images/": "your pictures"}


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
    """The start of an app in one file."""
    return (START + APP["pages/home.vpp"]).replace("{title}", titled(name))


def init(folder, kind):
    root = Path(folder or ".")
    if (root / MAIN).exists():
        raise VppError(f"{root / MAIN} already exists", hint="this folder is a project already. Try: vpp run")
    title = titled(root.resolve().name)
    files = {n: t.replace("{title}", title) for n, t in KINDS[kind].items()}
    taken = [n for n in files if (root / n).exists() and n.endswith(".vpp")]
    if taken:
        raise VppError(f"{root / taken[0]} already exists", hint="start in an empty folder, or give a new one: vpp init my-app")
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
    if kind == "plan":
        from .work import guide
        said += [f"  {n:<18} {'how coding agents work here' if n == 'VPP.md' else 'sends agents to VPP.md'}" for n in guide(root)]
        said[1:2] = [said[1].split("  the start")[0].rstrip().ljust(20) + " the plan: what the app does, and who may do what"]
    elif kind != "tui":
        (root / "images").mkdir(exist_ok=True)
        said.append(f"  {'images/':<18} {ABOUT['images/']}")
    print("\n".join(said))
    print("\nNext:\n")
    if folder and root.resolve() != Path.cwd():
        print(f"  cd {root}" if " " not in str(root) else f'  cd "{root}"')
    if kind == "plan":
        print('  vpp plan "what you want"')
        return
    print("  vpp run")
    print("\nThen fill in the files. How: https://master3716.github.io/VPP/")
