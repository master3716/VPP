"""Runs the starter app on a computer without Node.js, Rust, a C compiler, Docker or PostgreSQL. Used by .github/workflows/bare.yml."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
PORT = "8123"
VPP = [os.environ["VPP_PROGRAM"]] if os.environ.get("VPP_PROGRAM") else [sys.executable, "-m", "vpp"]  # a finished program, or this code


def call(path, data, cookie=None):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", None if data is None else json.dumps(data).encode(),
                               {"content-type": "application/json", **({"cookie": cookie} if cookie else {})})
    with urllib.request.urlopen(r, timeout=20) as f:
        return json.loads(f.read() or b"null"), (f.headers.get("set-cookie") or "").split(";")[0]


def session(app, first):
    log = open(app / "log.txt", "wb")
    p = subprocess.Popen([*VPP, "run", "--port", PORT], cwd=app, stdout=log, stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
    try:
        for _ in range(900):
            if p.poll() is not None:
                sys.exit("vpp stopped by itself")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=5)
                break
            except OSError:
                time.sleep(1)
        me = {"email": "dana@example.com", "password": "a long password"}
        if first:
            _, cookie = call("/api/auth/register", {**me, "name": "Dana"})
            call("/api/notes", {"title": "עברית and naïve", "text": "hello"}, cookie)
        else:
            _, cookie = call("/api/auth/login", me)
        notes, _ = call("/api/notes", None, cookie)
        assert [n["title"] for n in notes["items"]] == ["עברית and naïve"], notes
        if WINDOWS:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            os.kill(0, signal.CTRL_C_EVENT)
        else:
            os.killpg(p.pid, signal.SIGINT)
        p.wait(60)
    finally:
        if p.poll() is None:
            p.kill()
        log.close()
        print((app / "log.txt").read_text(encoding="utf-8", errors="replace")[-6000:], flush=True)
    text = (app / "log.txt").read_text(encoding="utf-8", errors="replace")
    assert "Your data is kept" in text, "it did not stop in order"
    assert ("Getting PostgreSQL" in text) == first


FILLED = {
    "data.vpp": "data User: email, password\n\ndata Note:\n    title: text\n    body: long?\n",
    "backend.vpp": "with backend:\n    login(User)\n    crud(Note).owned()\n",
    "pages/home.vpp": 'with web-ui:\n    page("Welcome", "/"):\n        form(register)\n    page("Notes", "/notes").private():\n        form(Note)\n        cards(Note)\n',
}


def main():
    here = Path(tempfile.mkdtemp(prefix="bare pc "))
    keep = [r"C:\Windows\System32", r"C:\Windows"] if WINDOWS else ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    os.environ.update(PATH=os.pathsep.join(keep), VPP_HOME=str(here / "home"), PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", VPP_BARE="1", DOCKER_HOST="tcp://127.0.0.1:1")
    for name in ("node", "cargo", "postgres", *([] if sys.platform == "darwin" else ["cc", "gcc", "clang"])):
        assert not shutil.which(name), f"{name} is on this computer, so this test shows nothing"
    subprocess.run([*VPP, "init", "app", "--kind", "app"], cwd=here, check=True)
    for name, text in FILLED.items():  # what someone would write next
        (here / "app" / name).write_text(text, encoding="utf-8")
    session(here / "app", True)
    session(here / "app", False)
    if os.environ.get("VPP_PROGRAM"):
        return print("ALL GOOD", flush=True)
    print("The race:", flush=True)  # with the compilers V++ brought
    code = "import sys; from vpp import deps; deps.rust(); deps.c(); import unittest; unittest.main(module='tests.test_vpp', argv=['x', '-v', 'Race'])"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
    print("ALL GOOD", flush=True)


if __name__ == "__main__":
    if WINDOWS and "--inside" not in sys.argv:  # a console of its own, so that Ctrl+C does not reach the test's own parents
        with open("bare.log", "wb") as f:
            code = subprocess.run([sys.executable, __file__, "--inside"], stdout=f, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_CONSOLE).returncode
        sys.stdout.reconfigure(encoding="utf-8")
        print(Path("bare.log").read_text(encoding="utf-8", errors="replace"))
        sys.exit(code)
    sys.stdout.reconfigure(encoding="utf-8")
    if WINDOWS:  # GitHub starts programs with Ctrl+C turned off, and children inherit that
        import ctypes
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    try:
        main()
    except urllib.error.HTTPError as e:
        print(e, e.read())
        raise
