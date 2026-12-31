"""Runs generated servers for real: the tests of tests/everything/server.vpp, and what happens to data when a script changes.

    python tests/live.py

It needs PostgreSQL. V++ brings its own, or set VPP_TEST_DATABASE to an address where databases can be made."""
import base64
import email
import email.policy
import http.client
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vpp import backend, compiler, deps, pg, pgwire, probe, testing, work  # noqa: E402

CACHE = Path(os.environ.get("VPP_LIVE_CACHE") or ROOT / "build" / "check" / "live")
# Speed of the server does not matter here, speed of the compiler does.
os.environ.update(CARGO_PROFILE_RELEASE_LTO="off", CARGO_PROFILE_RELEASE_OPT_LEVEL="0", CARGO_PROFILE_RELEASE_STRIP="none", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="256")
bad = []
CACHE.mkdir(parents=True, exist_ok=True)

OLD = """data User: name, email, password
data Club: name
data Task: title, status: todo | doing | done = todo, points: number = 1, due: date?, note: long?, club: Club?
data Old: name
with backend:
    login(User)
    crud(Club)
    crud(Task)
    crud(Old)
"""
RENAMED = """data User: name, email, password, city = "none"
data Group was Club: name
data Todo was Task:
    summary: text was title
    status: todo | doing | done | later = todo
    points: int = 0
    due: date?
    note: long = "-"
    group: Group? was club
    tag: text?
    labels: list(text) = list("new")
with backend:
    login(User)
    crud(Group)
    crud(Todo).unique(summary)
"""
IMPOSSIBLE = """data User: name, email, password
data Group was Club: name
data Todo was Task:
    summary: text
    status: todo | doing = todo
    points: date?
    due: date
    must: text
    group: Group?
with backend:
    login(User)
    crud(Group)
    crud(Todo).owned()
"""


def ok(what, good, more=""):
    print(("  ok    " if good else "  FAIL  ") + what + ("" if good else f"\n{more}"), flush=True)
    if not good:
        bad.append(what)


def build(name, text=None):
    """Compiles a script to a server, and returns a copy of the program."""
    src = CACHE / f"{name}.vpp"
    CACHE.mkdir(parents=True, exist_ok=True)
    if text:
        src.write_text(text, encoding="utf-8")
    else:
        src = ROOT / "tests" / "everything" / f"{name}.vpp"
    app = compiler.load(src)
    compiler.write(compiler.generate(app), CACHE / "app")
    compiler.cargo(app, CACHE / "app", "backend")
    return app


def data():
    base = os.environ.get("VPP_TEST_DATABASE")
    stop = None
    if not base:
        base, stop = pg.start(deps.postgres(), CACHE / "app")
    root = pgwire.Connection(base)
    root.run("DROP DATABASE IF EXISTS vpp_live WITH (FORCE)")
    root.run("CREATE DATABASE vpp_live")
    url = re.sub(r"/[^/?]*(\?.*)?$", "/vpp_live", base)
    db = pgwire.Connection(url)

    def server(*args):
        program = CACHE / "app/backend/target/release" / ("server.exe" if os.name == "nt" else "server")
        if os.environ.get("CARGO_TARGET_DIR"):
            program = Path(os.environ["CARGO_TARGET_DIR"]) / "release" / program.name
        r = subprocess.run([str(program), *args], env={**os.environ, "DATABASE_URL": url, "RUST_LOG": "error"}, capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr
    try:
        (CACHE / "old.vpp").write_text(OLD, encoding="utf-8")
        old = compiler.load(CACHE / "old.vpp")
        db.run(backend.schema_sql(old))  # the way version 0.3 made its tables
        db.run("INSERT INTO users (name, email, password_hash) VALUES ('a', 'a@x.com', 'x'); INSERT INTO clubs (name) VALUES ('Chess'); INSERT INTO olds (name) VALUES ('keep me');"
               "INSERT INTO tasks (title, status, points, due, note, club) VALUES ('one', 'todo', 2, '2026-01-02', NULL, 1), ('two', 'done', 5, NULL, 'hi', NULL)")
        build("renamed", RENAMED)
        code, said = server("data")
        ok("looking changes nothing", code == 0 and "tasks is now called todos" in said and db.run("SELECT count(*) FROM tasks") == [["2"]], said)
        code, said = server("data", "delete")
        rows = db.run('SELECT summary, status, points, due, note, "group", tag, labels FROM todos ORDER BY id')
        ok("names, types and new fields change, and every row stays",
           code == 0 and rows == [["one", "todo", "2", "2026-01-02", "-", "1", None, "{new}"], ["two", "done", "5", None, "hi", None, None, "{new}"]], f"{said}\n{rows}")
        ok("a table that only version 0.3 knew is never deleted", db.run("SELECT name FROM olds") == [["keep me"]])
        code, said = server("data")
        ok("the second time there is nothing to do", code == 0 and "change:" not in said, said)
        build("impossible", IMPOSSIBLE)
        code, said = server("data", "delete")
        for part in ('hold "done"', "cannot become a date", "is empty in 1 rows", "2 rows have no value", "belong to nobody"):
            ok(f"refused, with the line: {part}", code == 3 and part in said, said)
        ok("a refused change leaves everything as it was", db.run("SELECT count(*) FROM todos WHERE tag IS NULL") == [["2"]])
        less = RENAMED.replace("    tag: text?\n", "").replace("    note: long = \"-\"\n", "")
        build("less", less)
        code, said = server("data")
        ok("a field that is gone from the script is kept", code == 0 and "unused: todos.note" in said and "unused: todos.tag" in said, said)
        server("data", "delete")
        lists = less.replace("    summary: text was title\n", "    summary: list(text) was title\n").replace("status: todo | doing | done | later = todo", "status: list(todo | doing | done)")
        build("lists", lists)
        code, said = server("data", "delete")
        ok("a value becomes a list with that value", code == 0 and db.run("SELECT summary, status FROM todos ORDER BY id") == [["{one}", "{todo}"], ["{two}", "{done}"]], said)
        db.run("UPDATE todos SET status = '{todo,done}' WHERE id = 1")
        build("fewer", lists.replace("list(todo | doing | done)", "list(todo | doing)"))
        code, said = server("data", "delete")
        ok("a choice that lists still hold is not lost", code == 3 and '2 row(s) hold "done"' in said, said)
        build("less", less)
        code, said = server("data", "delete")
        ok("a list never becomes one value", code == 3 and "summary cannot become text" in said and "status cannot become text" in said, said)
        ok("it is deleted only on request", db.run("SELECT count(*) FROM information_schema.columns WHERE table_name = 'todos' AND column_name IN ('note', 'tag')") == [["0"]])
    finally:
        db.close()
        root.run("DROP DATABASE IF EXISTS vpp_live WITH (FORCE)")
        root.close()
        if stop:
            stop()


def everything_app():
    app = build("server")
    if os.environ.get("CARGO_TARGET_DIR"):
        target = CACHE / "app/backend/target/release"
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(os.environ["CARGO_TARGET_DIR"]) / "release/server", target / "server")
    return app


def everything():
    app = everything_app()
    for message in testing.run(app, CACHE / "app"):
        bad.append(message)
        print(message)


class Browser:
    """Keeps cookies, and shows where it is sent instead of going there."""

    def __init__(self, port):
        self.port, self.cookies = port, {}

    def __call__(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, None if body is None else body if isinstance(body, bytes) else json.dumps(body),
                  {"content-type": "application/json", "cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), **(headers or {})})
        r = c.getresponse()
        for h in r.headers.get_all("set-cookie") or []:
            name, value = h.split(";")[0].split("=", 1)
            self.cookies[name] = value
            if not value:
                del self.cookies[name]
        data = r.read()
        self.headers = r.headers
        try:
            return r.status, json.loads(data) if data else None
        except ValueError:
            return r.status, data


class Google(http.server.BaseHTTPRequestHandler):
    """Stands in for Google: gives out whatever the test wants to be true about a person."""
    who, asked = {}, {}

    def do_POST(self):
        Google.asked = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["content-length"])).decode()))
        part = base64.urlsafe_b64encode(json.dumps({"iss": "https://accounts.google.com", "aud": "test", "exp": int(time.time()) + 60, "email_verified": True, **Google.who}).encode()).decode().rstrip("=")
        body = json.dumps({"id_token": f"x.{part}.x"}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


PNG = b"\x89PNG\r\n\x1a\n" + bytes(30)


def files():
    app = everything_app()
    with testing.Session(app, CACHE / "app") as s:
        s.people, s.who = {}, None
        s.test([])
        ann, no = Browser(s.port), Browser(s.port)
        s.do_as(SimpleNamespace(args=["Ann"]))
        ann.cookies["session"] = s.people["Ann"]

        def up(b, name, data):
            return b("POST", "/api/files?name=" + urllib.parse.quote(name), data, {"content-type": "text/html"})
        ok("a visitor cannot upload", up(no, "a.png", PNG)[0] == 401)
        pic, page = up(ann, "../../c\u05d0t <b>.png", PNG)[1]["file"], up(ann, "evil.png", b"<script>alert(1)</script>")[1]["file"]
        ok("a name cannot leave its folder", re.fullmatch(r"[0-9a-f]{40}/c\u05d0t b.png", pic), pic)
        ok("a page that says it is a picture is refused as one", ann("POST", "/api/photos", {"title": "x", "picture": page})[0] == 400)
        ok("a made-up file is refused", ann("POST", "/api/photos", {"title": "x", "picture": "0" * 40 + "/a.png"})[0] == 400)
        code, row = ann("POST", "/api/photos", {"title": "x", "picture": pic, "notes": page})
        ok("a real one is kept", code == 201 and row["picture"] == pic, row)
        at = "/api/files/" + urllib.parse.quote(pic)
        code, data = ann("GET", at)
        ok("a picture opens", (code, data, ann.headers["content-type"]) == (200, PNG, "image/png"))
        ann("GET", "/api/files/" + page)
        ok("a page never opens on this site", ann.headers["content-type"] == "application/octet-stream" and ann.headers["content-disposition"].startswith("attachment") and "sandbox" in ann.headers["content-security-policy"])
        ok("a visitor cannot open files", no("GET", at)[0] == 401)
        ok("over 10 MB is refused", up(ann, "a.bin", bytes((10 << 20) + 1))[0] == 413)
        up(ann, "loose.txt", b"nobody keeps me")
        s.db.run("UPDATE files SET created_at = now() - interval '2 days'; ALTER TABLE photos RENAME COLUMN notes TO old_notes")  # as if the script had lost the field
        for _ in range(150):
            up(ann, "a.txt", b"a")
        left = [r[0] for r in s.db.run("SELECT name FROM files WHERE created_at < now() - interval '1 day' ORDER BY name")]
        ok("loose files go, and files that any row names stay", left == ["c\u05d0t b.png", "evil.png"], left)


def terminal():
    """The terminal app and the website of one script show the same rows."""
    if os.name == "nt":
        return
    import pty
    import select
    app = everything_app()
    compiler.cargo(app, CACHE / "app", "tui")
    home = CACHE / "home"
    shutil.rmtree(home, ignore_errors=True)

    class Screen:
        def __init__(self, port):
            self.pid, self.fd = pty.fork()
            if not self.pid:
                import fcntl
                import struct
                import termios
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 110, 0, 0))
                os.environ.update(TERM="xterm-256color", VPP_DATA=str(home), VPP_SERVER=f"http://127.0.0.1:{port}")
                program = str(Path(os.environ.get("CARGO_TARGET_DIR") or CACHE / "app/tui/target") / "release/tui")
                os.execv(program, [program])

        def __call__(self, keys="", wait=1.0):
            """Presses keys, and returns the text that was drawn since."""
            for k in keys if isinstance(keys, list) else [keys]:
                os.write(self.fd, k.encode())
                time.sleep(.08)
            out, end = b"", time.time() + wait
            while time.time() < end:
                if select.select([self.fd], [], [], .1)[0]:
                    try:
                        out += os.read(self.fd, 65536)
                    except OSError:
                        break
            return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "|", out.decode("utf-8", "replace"))

        def close(self):
            os.write(self.fd, b"\x03")
            os.waitpid(self.pid, 0)
    with testing.Session(app, CACHE / "app") as s:
        web = Browser(s.port)
        web("POST", "/api/auth/register", {"name": "Dana", "email": "dana@x.com", "password": "password1"})
        s.db.run("UPDATE users SET email_ok = true")
        web("POST", "/api/auth/login", {"email": "dana@x.com", "password": "password1"})
        web("POST", "/api/tasks", {"title": "Milk", "at": "2027-01-02T03:04:00Z"})
        t = Screen(s.port)
        ok("it asks for a sign-in", "Password" in t())
        said = t(["dana@x.com", "\t", "wrong", "\r"])
        ok("a wrong password is refused", "Wrong" in said, said)
        said = t(["password1", "\r"], 2)
        ok("the rows of the website show up", "Milk" in said, said)
        ok("only its user can read the session", oct((home / "try.session").stat().st_mode)[-3:] == "600" and not (home / "try.json").exists())
        said = t(["a", "Bread", "\r"], 2)
        ok("a new row reaches the server", sorted(r["title"] for r in web("GET", "/api/tasks")[1]["items"]) == ["Bread", "Milk"], said)
        t(["\x1b[B", "e", "\x7f", "x", "\r"], 2)  # the last row is Milk
        row = [r for r in web("GET", "/api/tasks")[1]["items"] if r["title"] == "Milx"]
        ok("a change keeps the other fields, also a time", row and row[0]["at"] == "2027-01-02T03:04:00Z", row)
        web("POST", "/api/tasks", {"title": "Eggs"})
        said = t("", 7)
        ok("a change on the website shows by itself", "Eggs" in said, said)
        t(["d", "y"], 1.5)
        ok("a deleted row is gone from the server", len(web("GET", "/api/tasks")[1]["items"]) == 2)
        t.close()
        t = Screen(s.port)
        ok("the next start needs no sign-in", re.search("Milx|Eggs", t("", 2)))
        s.db.run("DELETE FROM sessions")
        ok("when the session ends, it asks again and hides the rows", "Password" in t("", 7))
        t.close()


class Post(socketserver.StreamRequestHandler):
    """A small mail server without encryption. Keeps everything it hears."""
    heard, got = [], []

    def handle(self):
        def say(s):
            self.wfile.write(s.encode() + b"\r\n")
        say("220 here")
        while line := self.rfile.readline():
            Post.heard.append(line)
            word = line.split()[0].upper() if line.split() else b""
            if word == b"EHLO":
                say("250-here\r\n250-AUTH PLAIN LOGIN\r\n250 8BITMIME")
            elif word == b"DATA":
                say("354 go on")
                body = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    body += part
                Post.got.append(email.message_from_bytes(body, policy=email.policy.default))
                say("250 kept")
            elif word == b"QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


def post():
    """Email over a real SMTP connection, the way a mail program reads it."""
    app = everything_app()
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Post)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    for url, sends in ((f"smtp://127.0.0.1:{port}", True), (f"smtp://dana:secret@127.0.0.1:{port}", False)):
        Post.heard, Post.got = [], []
        with testing.Session(app, CACHE / "app", {"SMTP_URL": url, "MAIL_DIR": ""}) as s:
            b = Browser(s.port)
            code, _ = b("POST", "/api/auth/register", {"name": "Dana", "email": "dana@x.com", "password": "password1"})
            s.db.run("UPDATE users SET email_ok = true")
            b("POST", "/api/auth/login", {"email": "dana@x.com", "password": "password1"})
            b("POST", "/api/remind", {"email": "dana@x.com"})
            if sends:
                ok("two emails arrive", code == 202 and len(Post.got) == 2, s.said())
                m = Post.got[1]
                ok("a mail program can read letters of every language", m.get_content_type() == "text/plain" and m.get_content_charset() == "utf-8" and "\u05e9\u05dc\u05d5\u05dd" in m["subject"] and "\u05de\u05e9\u05d9\u05de\u05d5\u05ea" in m.get_content(), m)
                ok("it says who it is from, and when", m["from"] == "Try <hello@example.com>" and m["date"] and m["message-id"], m)
            else:
                ok("a password is never sent without encryption", not Post.got and not any(b"AUTH" in x for x in Post.heard), Post.heard)
    server.shutdown()


def places():
    """Guesses are counted for a connection, not for one of its many addresses."""
    with testing.Session(everything_app(), CACHE / "app", {"TRUST_PROXY": "1"}) as s:
        def tries(address):
            return [Browser(s.port)("POST", "/api/auth/login", {"email": "x@x.com", "password": "guess guess"}, {"x-forwarded-for": address(i)})[0] for i in range(8)]
        ok("switching IPv6 addresses gives no more guesses", tries(lambda i: f"2001:db8:1:2::{i + 1}")[-1] == 429)
        ok("a made-up address in front of the real one gives none either", tries(lambda i: f"9.9.9.{i}, 8.8.8.8")[-1] == 429)
        ok("other people can still sign in", tries(lambda i: "2001:db8:1:3::1")[0] == tries(lambda i: "7.7.7.7")[0] == 400)


PLAN = """app("Game night")
data Game: name
data Table:
    name: text
    game: Game
data Score:
    table: Table
    player: text
    points: int
with people:
    sign-up(anyone)
    role(admin)
with rules:
    add(Game).by(admin)
    see(Game).by(everyone)
    change(Game).by(admin)
    delete(Game).by(admin)
    add(Table).by(admin)
    see(Table).by(everyone)
    change(Table).by(admin)
    delete(Table).by(admin)
    add(Score).by(admin)
    see(Score).by(everyone)
    change(Score).by(admin)
    delete(Score).by(admin)
"""


def plans():
    """vpp check on a server that knows nothing about plans."""
    app = compiler.load(ROOT / "examples" / "game-night" / "main.vpp")
    compiler.write(compiler.generate(app), CACHE / "app")
    compiler.cargo(app, CACHE / "app", "backend")
    here = CACHE / "plan"
    here.mkdir(exist_ok=True)

    def rows(name, *fields):
        body = {f: "{%s}" % f for f in fields}
        at = f"/api/{name}"
        return {"add": {"send": f"POST {at}", "json": body, "id": "id"}, "see": {"send": f"GET {at}/{{id}}"}, "list": {"send": f"GET {at}"},
                "change": {"send": f"PUT {at}/{{id}}", "json": body}, "delete": {"send": f"DELETE {at}/{{id}}"}}

    def check(text):
        with testing.Session(app, CACHE / "app") as s:
            (here / "main.vpp").write_text(text, encoding="utf-8")
            (here / "door.json").write_text(json.dumps({
                "url": f"http://localhost:{s.port}", "ready": "/ready",
                "people": {"join": [{"send": "POST /api/auth/register", "json": {"name": "{name}", "email": "{email}", "password": "{password}"}, "keep": {"user_id": "id"}}], "roles": {"admin": []}},
                "data": {"Game": rows("games", "name"), "Table": rows("tables", "name", "game"), "Score": rows("scores", "table", "player", "points")}}), encoding="utf-8")
            return probe.check(work.of(here / "main.vpp"), here)[0]
    got = check(PLAN)
    ok("a server keeps its plan", len(got) > 40 and all(r.state == "holds" for r in got), "\n".join(f"{r.state} {r.rule}: {r.what} | {r.sent} | {r.got}" for r in got if r.state != "holds") + f"\n{len(got)} results")
    got = [r for r in check(PLAN.replace("see(Game).by(everyone)", "see(Game).by(signed-in)").replace("range", "")) if r.state != "holds"]
    ok("a plan that is stricter than the server fails", [(r.state, r.rule) for r in got] == [("broken", "see(Game).by(signed-in)")], [(r.rule, r.what) for r in got])


def accounts():
    """Passwords, links in emails and Google, the way a browser and an attacker use them."""
    app = everything_app()
    fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    os.environ["GOOGLE_TOKEN_URL"] = f"http://127.0.0.1:{fake.server_port}/token"
    with testing.Session(app, CACHE / "app") as s:
        def mails(to):
            time.sleep(.3)
            return [m for m in (json.loads(f.read_text(encoding="utf-8")) for f in sorted(s.mail.glob("*.json"))) if m["to"] == to]

        def token(m, page):
            return re.search(rf"http://localhost/{page}#(\w{{64}})", m["text"])[1]

        def google(b, **who):
            Google.who = who
            code, _ = b("GET", "/api/auth/google")
            go = urllib.parse.urlsplit(b.headers["location"])
            q = dict(urllib.parse.parse_qsl(go.query))
            code, _ = b("GET", f"/api/auth/google/back?code=c&state={q['state']}")
            return b.headers["location"]
        ann, eve = Browser(s.port), Browser(s.port)
        me = {"name": "Ann", "email": "ann@x.com", "password": "first password"}
        code, said = ann("POST", "/api/auth/register", me)
        ok("a new account waits for its email", code == 202 and "sent" in said and not ann.cookies, said)
        ok("no sign-in before that", ann("POST", "/api/auth/login", me)[0] == 400)
        link = token(mails("ann@x.com")[0], "confirm-email")
        ok("a link for one thing does not do another", eve("POST", "/api/auth/reset", {"token": link, "password": "evil password"})[0] == 400)
        ok("the link signs in", ann("POST", "/api/auth/confirm", {"token": link})[0] == 200 and ann("GET", "/api/auth/me")[1]["email"] == "ann@x.com")
        ok("the link works once", eve("POST", "/api/auth/confirm", {"token": link})[0] == 400)
        s.db.run("DELETE FROM login_attempts")
        known, unknown = eve("POST", "/api/auth/forgot", {"email": "Ann@x.com "}), eve("POST", "/api/auth/forgot", {"email": "nobody@x.com"})
        ok("asking for a new password does not tell who has an account", known == unknown == (204, None))
        link = token([m for m in mails("ann@x.com") if "password" in m["subject"]][0], "reset-password")
        ok("nobody else got a mail", not mails("nobody@x.com"))
        ok("a short password is refused, and the link still works", eve("POST", "/api/auth/reset", {"token": link, "password": "short"})[0] == 400)
        new = Browser(s.port)
        ok("the link sets a new password", new("POST", "/api/auth/reset", {"token": link, "password": "second password"})[0] == 200)
        ok("other devices are signed out", ann("GET", "/api/auth/me")[0] == 401 and new("GET", "/api/auth/me")[0] == 200)
        ok("the old password is gone", ann("POST", "/api/auth/login", me)[0] == 400 and ann("POST", "/api/auth/login", {**me, "password": "second password"})[0] == 200)
        s.db.run("UPDATE links SET expires_at = now() - interval '1 second'")
        for _ in range(6):
            last = eve("POST", "/api/auth/forgot", {"email": "ann@x.com"})[0]
        ok("too many tries are stopped", last == 429)
        s.db.run("DELETE FROM login_attempts")
        crowd = [Browser(s.port) for _ in range(130)]
        with ThreadPoolExecutor(130) as pool:
            codes = list(pool.map(lambda x: x[1]("POST", "/api/auth/login", {"email": f"u{x[0]}@x.com", "password": "guess guess"})[0], enumerate(crowd)))
        peak = next((int(ln.split()[1]) // 1024 for ln in Path(f"/proc/{s.server.pid}/status").read_text().splitlines() if ln.startswith("VmHWM")), 0) if sys.platform == "linux" else 0
        ok("a crowd of guesses is stopped, and does not use up the memory", codes.count(429) >= 30 and set(codes) == {400, 429} and peak < 400, (peak, codes))
        s.db.run("DELETE FROM login_attempts")
        s.db.run("DELETE FROM links")
        before = len(mails("ann@x.com"))
        with ThreadPoolExecutor(5) as pool:  # at the same moment
            list(pool.map(lambda _: Browser(s.port)("POST", "/api/auth/forgot", {"email": "ann@x.com"}), range(5)))
        ok("nobody can fill a mailbox", len(mails("ann@x.com")) - before == 3)
        # Google
        ben = Browser(s.port)
        at = google(ben, sub="1", email="ben@g.com", name="Ben")
        ok("Google makes an account", at == "/" and ben("GET", "/api/auth/me")[1]["name"] == "Ben", (at, s.said()))
        ok("the secret of the sign-in is sent along", len(Google.asked["code_verifier"]) == 64 and Google.asked["redirect_uri"] == "http://localhost/api/auth/google/back")
        ok("the same person comes back to the same account", google(Browser(s.port), sub="1", email="new@g.com") == "/" and s.db.run("SELECT count(*) FROM users WHERE google_id = '1'") == [["1"]])
        ok("a password never opens a Google account", eve("POST", "/api/auth/login", {"email": "ben@g.com", "password": "!"})[0] == 400)
        s.db.run("DELETE FROM login_attempts")
        eve("POST", "/api/auth/register", {"name": "Eve", "email": "cat@g.com", "password": "evil password"})
        ok("whoever took an address first loses it to its owner", google(Browser(s.port), sub="2", email="cat@g.com") == "/" and
           eve("POST", "/api/auth/login", {"email": "cat@g.com", "password": "evil password"})[0] == 400)
        ok("an address that Google did not check is refused", "google-problem" in google(Browser(s.port), sub="3", email="ann@x.com", email_verified=False))
        ok("a token for another app is refused", "google-problem" in google(Browser(s.port), sub="3", email="ann@x.com", aud="other"))
        x = Browser(s.port)
        x("GET", "/api/auth/google")
        x("GET", "/api/auth/google/back?code=c&state=" + "0" * 64)
        ok("a sign-in that someone else started is refused", "google-problem" in x.headers["location"] and "session" not in x.cookies)
    fake.shutdown()


if __name__ == "__main__":
    deps.known()
    for part in sys.argv[1:] or ("data", "everything", "accounts", "files", "terminal", "post", "places", "plans"):
        {"data": data, "everything": everything, "accounts": accounts, "files": files, "terminal": terminal, "post": post, "places": places, "plans": plans}[part]()
    print("\nFAILED" if bad else "\nLive servers behave.")
    sys.exit(bool(bad))
