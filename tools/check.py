"""Runs every check that a change to V++ has to pass. Start here, and end here.

    python tools/check.py          everything (a few minutes the first time)
    python tools/check.py --fast   without the real Rust and TypeScript compilers
    python tools/check.py --fix    also write the files that are made from others: the reference and docs/index.html"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CACHE = ROOT / "build" / "check"  # ignored by git. Keeping it makes the next run fast
FAST, FIX = "--fast" in sys.argv, "--fix" in sys.argv
failed = []


def step(name, *cmd, cwd=ROOT, **env):
    print(f"\n== {name}", flush=True)
    code = subprocess.run([str(c) for c in cmd], cwd=cwd, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", **env}).returncode
    if code:
        failed.append(name)
    return code == 0


def compile_everything():
    """tests/everything has a script for each kind of app that uses every word, and answers that an AI could give."""
    from vpp import compiler, deps, parts
    deps.known()
    npm, cargo = deps.npm(), deps.rust()
    for name in ("terminal", "web"):
        app = compiler.load(ROOT / "tests" / "everything" / f"{name}.vpp")
        compiler.write(compiler.generate(app), CACHE / name)
    step("Terminal app: Rust compiles without a warning", cargo, "build", "--release", "--locked", cwd=CACHE / "terminal" / "tui", RUSTFLAGS="-D warnings")
    web = CACHE / "web" / "web"
    if not (web / "node_modules").exists():
        step("Web libraries", *npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts", cwd=web)
    # .edit() hands out the source of each part. Every one must compile as it is, before anyone changes it.
    out = web / "src" / "parts"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    for c in sorted({*parts.WEB.values(), "AuthForm", "DataForm", "RouteForm", "SignOut", "SignInButton"}):
        (out / f"{c}.tsx").write_text(parts.web(c), encoding="utf-8")
    step("Web app: TypeScript compiles, with a copy of every part that .edit() can change", *npm, "exec", "--", "tsc", "--noEmit", cwd=web)
    for head in ("stat", "table", "cards", "board", "ranking", "form", "button", "link", "gauge", "chart", "command", "heading", "subheading", "text",
                 "list", "steps", "code", "note", "quote", "badge", "static-table", "hero"):
        parts.terminal(head)


def live():
    if hasattr(os, "geteuid") and os.geteuid() == 0 and not os.environ.get("VPP_TEST_DATABASE"):
        print("\nThe live test needs a user that is not root, or VPP_TEST_DATABASE")
        failed.append("Live servers")
        return
    step("Live servers: data changes, tests and accounts", sys.executable, "tests/live.py")


def docs():
    if FIX:
        step("Write the reference pages", sys.executable, "docs/make_reference.py")
    if FAST:
        return
    with tempfile.TemporaryDirectory() as t:
        if not step("Build the docs", sys.executable, "-m", "vpp", "build", "docs", "--out", Path(t) / "docs"):
            return
        made, page = (Path(t) / "docs/web/dist/site.html").read_text(encoding="utf-8"), ROOT / "docs" / "index.html"
        if FIX:
            page.write_text(made, encoding="utf-8", newline="\n")
        elif page.read_text(encoding="utf-8") != made:
            print("docs/index.html is old. Run: python tools/check.py --fix")
            failed.append("docs/index.html")


if __name__ == "__main__":
    ruff = shutil.which("ruff")
    if ruff:
        step("Lint", ruff, "check", "--target-version", "py310", "--select", "F,E9", "--preview", ".")
    else:
        print("ruff is not installed, so there is no lint. Get it with: pip install ruff")
    docs()
    step("Tests", sys.executable, "-m", "unittest", "discover", "-s", "tests")
    if not FAST:
        compile_everything()
        live()
    print("\nFAILED: " + ", ".join(failed) if failed else "\nEverything passes.")
    sys.exit(bool(failed))
