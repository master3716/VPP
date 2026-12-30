"""Tests under 'with tests:'. They run against the real server, with an empty database of their own."""
import dataclasses
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import app as A
from . import deps, keywords, pg, pgwire, resolve
from .parser import ListOf, Name, Quantity, VppError, logical_lines, parse_block

STEPS = ("as", "sign-out", "add", "change", "remove", "call", "jobs", "wait", "expect-mail", "expect")
PROMPT = """You are part of the compiler of V++, a programming language. Write the steps of one test for an app.
You do not see the code of the app on purpose: test what the script promises, not what some code happens to do.

The script line: test({word})

The data in this app:
{data}

The server lines of the script:
{lines}

Steps, one on each line:
    as("dana")                                  # what follows is done by this person. Accounts are made for you.{admin}
    sign-out()                                  # what follows is done by a visitor
    add(Task, title: "Milk", done: true)        # adds a row through the server. Required fields you leave out get a fitting value, optional ones stay empty
    add(Task, title: "Milk").age(31 days)       # the same, and the row was made 31 days ago
    change(Task, done: true).where(title: "Milk")
    remove(Task, title: "Milk")
    call("/api/stats", limit: 5).returns(open: 1)   # a route from the script
    jobs()                                      # runs every timed job (every ...) once, now
    wait(1 second)                              # rarely needed: messages in a queue are waited for by themselves
    expect(Task, title: "Milk")                 # this person sees at least one such row
    expect(Task, done: true).count(2)           # exactly two such rows
    expect(Task, title: "Milk").none()          # no such row
{mail}    expect(Task).none()                         # without values, it is about every row that this person sees
    add, change, remove and call can end in .refused(), when the server must say no.

Rules:
- Each test starts empty, signed out. {login}
- A date or time can be written as 3 days, for three days from now, or 3 days ago. Today is 0 days. Days are in UTC. A choice is written as status: done. A link is the title of the row it links to. A list is list("a", "b"), and expect(Task, tags: "a") finds rows whose list has "a". A file is its name, such as "cat.png".
- Prove the sentence, and also the other side of it: what must stay, or who must still be allowed. At most 25 steps.
- Use only these steps, and no comments. Put any decision you had to make in "notes", in one or two sentences.
- If these steps cannot test the sentence, do not test a part of it. """ + resolve.CANNOT


def lines_of(app):
    return "\n".join(line_text(app, s.loc) for s in app.block("backend")) or "none"


def line_text(app, loc):
    text = app.prog.files.get(loc.file, (None, ""))[1].split("\n")
    out = [text[loc.line - 1].strip()] if 0 < loc.line <= len(text) else [""]
    for more in text[loc.line:loc.line + 12]:  # modifiers on lines of their own
        if not more.strip().startswith((".", ")")) and out[-1].count('"""') % 2 == 0:
            break
        out.append("    " + more.strip())
    return "\n".join(out)


def fields_of(app):
    out = []
    for m in app.models.values():
        if m is app.user:
            continue
        out.append(f"{m.name}: " + "; ".join(f"{f.name} ({'one of ' + ', '.join(f.options) if f.options else 'a ' + f.kind}{', may be empty' if f.optional else ''})" for f in m.fields))
    return "\n".join(out) or "none"


def request(app, s):
    data, lines = fields_of(app), lines_of(app)
    r = resolve.Request("test", s.args[0], s.loc, PROMPT.format(
        word=json.dumps(s.args[0], ensure_ascii=False), data=data, lines=lines, mail='    expect-mail("dana").says("is done")          # this person got an email with these words in its subject or text. .none() for no such email, also without .says()\n' if app.mail else "",
        admin=" The first person is an admin." if app.admins else "", login="Most things need as(...) first." if app.login else "This app has no accounts, so do not use as()."),
        resolve.CODE_SCHEMA, json.dumps([data, lines]))
    r.shown = "test()"
    r.problems = lambda code: problems(app, code, s.loc)
    return r


def steps_from(app, code, loc):
    lines = logical_lines(code, "the test")
    if not lines:
        raise VppError("there are no steps")
    block, i = parse_block(lines, 0, lines[0][0])
    if i < len(lines):
        raise VppError("the steps do not line up")
    for s in block:
        s.shown = s.loc
        check(app, s)
    return block


def problems(app, code, loc):
    try:
        steps = steps_from(app, code, loc)
    except VppError as e:
        return [str(e).replace("\n", " ")]
    bad = [] if any(s.head in ("expect", "expect-mail") or s.mod("returns") or s.mod("refused") for s in steps) else ["the test expects nothing"]
    return bad + (["at most 25 steps"] if len(steps) > 25 else [])


def check(app, s):
    """Mistakes in a step that can be found before anything runs."""
    keywords.check_stmt(s, "tests", app.prog)
    if s.head == "test":
        raise VppError("a test cannot be inside a test", s.loc)
    if s.head == "as" and not app.login:
        raise VppError("as() needs login, and this app has no accounts", s.loc)
    if s.head == "expect-mail" and not app.mail:
        raise VppError("expect-mail needs a mail line", s.loc, 'mail("Tasks <hello@example.com>")')
    if s.head == "jobs" and not app.jobs:
        raise VppError("jobs() needs an every line", s.loc)
    if s.head in ("add", "change", "remove", "expect"):
        m = app.models[s.args[0].text]
        if not m.crud:
            raise VppError(f"{s.head} needs crud({m.name})", s.loc)
        for call in [s, *[x for x in s.mods if x.name == "where"]]:
            for k, v in call.kwargs.items():
                f = next((f for f in m.fields if f.name == k), None)
                if not f:
                    raise VppError(f"{m.name} has no field {k!r}", s.loc, keywords.suggest(k, [f.name for f in m.fields]))
                for x in (v if isinstance(v, ListOf) else [v]) if f.choices else []:
                    if str(x) not in f.choices:
                        raise VppError(f"{k} cannot hold {str(x)!r}", s.loc, "choices are " + ", ".join(f.choices))
                if isinstance(v, ListOf) != (f.type == "list") and (isinstance(v, ListOf) or s.head in ("add", "change") and call is s):
                    raise VppError(f"{k} is {'not ' if f.type != 'list' else ''}a list", s.loc, f'{k}: list("a", "b")' if f.type == "list" else None)
                if f.options and str(v) not in f.options:
                    raise VppError(f"{k} cannot be {str(v)!r}", s.loc, "choices are " + ", ".join(f.options))
        if s.head == "change" and not s.kwargs:
            raise VppError("change needs new values", s.loc, 'change(Task, done: true).where(title: "Milk")')
    if s.head == "call" and s.args[0] not in [r.args[0] for r in app.routes]:
        raise VppError(f"the script has no route {s.args[0]!r}", s.loc, keywords.suggest(s.args[0], [r.args[0] for r in app.routes]))


def plain(v):
    return [plain(x) for x in v] if isinstance(v, ListOf) else v.text if isinstance(v, Name) else v


class Failed(Exception):
    def __init__(self, step, found):
        self.step, self.found = step, found


class Session:
    """One running server with an empty database."""

    def __init__(self, app, folder, more=None):
        self.more = more or {}
        self.app, self.folder, self.stops = app, folder, []
        self.db = self.server = None

    def __enter__(self):
        try:
            self.begin()
        except BaseException:
            self.__exit__()
            raise
        return self

    def begin(self):
        app, env = self.app, {k: v for k, v in os.environ.items() if k not in ("SMTP_URL", "APP_URL")}
        env["APP_URL"] = "http://localhost"
        self.mail = Path(tempfile.mkdtemp(prefix="vpp-mail-"))
        self.stops.append(lambda: shutil.rmtree(self.mail, ignore_errors=True))
        if app.pg:
            base = os.environ.get("VPP_TEST_DATABASE")
            if not base:
                programs = deps.postgres()
                if not programs:
                    raise VppError("tests need PostgreSQL, and there is no ready-made one for this system", hint="set VPP_TEST_DATABASE to the address of an empty one")
                base, stop = pg.start(programs, self.folder)
                if stop:
                    self.stops.append(stop)
            name = "vpp_test_" + secrets.token_hex(6)
            root = pgwire.Connection(base)
            root.run(f"CREATE DATABASE {name}")
            self.stops.append(lambda: (root.run(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"), root.close()))
            env["DATABASE_URL"] = self.url = re.sub(r"/[^/?]*(\?.*)?$", "/" + name, base)
        if app.mq:
            from . import broker
            env["RABBITMQ_URL"], self.queue = broker.start(None)
            self.stops.append(self.queue.stop)
        self.port = pg.free_port()
        env.update(PORT=str(self.port), RUST_LOG="warn", MAIL_DIR=str(self.mail), VPP_TEST="1")
        env.update(self.more)
        env["WEB_DIR"] = str((Path(self.folder) / "web" / "dist").resolve())
        self.env, self.log = env, tempfile.TemporaryFile()
        self.program = str((Path(self.folder) / "backend/target/release" / ("server.exe" if os.name == "nt" else "server")).resolve())
        self.server = subprocess.Popen([self.program], cwd=self.folder, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        self.stops.append(self.stop_server)
        for _ in range(150):
            if self.server.poll() is not None:
                raise VppError("the server stopped while the tests started it:\n" + self.said())
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/ready", timeout=5).close()
                break
            except OSError:
                time.sleep(.1)
        else:
            raise VppError("the server did not start for the tests:\n" + self.said())
        for _ in range(100):  # until the server listens to its queues
            if not app.mq or len(self.queue.readers) >= len(app.consumes):
                break
            time.sleep(.05)
        else:
            raise VppError("the server does not listen to its queues:\n" + self.said())
        if app.pg:
            self.db = pgwire.Connection(self.url)
            self.stops.append(self.db.close)

    def said(self):
        self.log.seek(0)
        return self.log.read().decode("utf-8", "replace")[-1500:]

    def stop_server(self):
        if self.server and self.server.poll() is None:
            self.server.terminate()
            try:
                self.server.wait(10)
            except subprocess.TimeoutExpired:
                self.server.kill()

    def __exit__(self, *_):
        for stop in reversed(self.stops):
            try:
                stop()
            except (VppError, OSError):
                pass
        self.stops = []

    # ---- one test ----
    def test(self, steps):
        self.settle()
        if self.app.mq:
            self.queue.purge()
        if self.db:
            names = [r[0] for r in self.db.run("SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public' AND tablename NOT LIKE 'vpp\\_%'")]
            if names:
                self.db.run(f"TRUNCATE {', '.join(names)} RESTART IDENTITY CASCADE")
        self.people, self.who = {}, None
        for f in self.mail.iterdir():
            f.unlink()
        for s in steps:
            getattr(self, "do_" + s.head.replace("-", "_"))(s)
        self.log.seek(0)

    def http(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data, method=method, headers={"content-type": "application/json"})
        if self.who:
            r.add_header("cookie", f"session={self.people[self.who]}")
        try:
            with urllib.request.urlopen(r, timeout=30) as f:
                return f.status, json.loads(f.read() or b"null")
        except urllib.error.HTTPError as e:
            text = e.read()
            try:
                return e.code, json.loads(text)
            except ValueError:
                return e.code, text.decode("utf-8", "replace")

    def done(self, s, answer):
        """Checks that the server did it, or refused it when the step says so."""
        code, body = answer
        said = body.get("error") if isinstance(body, dict) else body
        if code >= 500:
            raise Failed(s, f"the server had an error: {self.said().strip().splitlines()[-1:] or said}")
        if s.mod("refused"):
            if code < 400:
                raise Failed(s, "the server allowed it")
            return None
        if code >= 400:
            raise Failed(s, f"the server refused it: {said}")
        return body

    def do_as(self, s):
        name = s.args[0]
        self.who = name
        if name in self.people:
            return
        u, first = self.app.user, not self.people
        slug = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "person"
        values = {"password_hash": "!"}
        for f in u.fields:
            if f.type == "password":
                continue
            values[f.name] = f"{slug}{len(self.people)}@example.com" if f.name == "email" else name if f is u.title_field() else self.sample(f)
        if self.app.admins:
            values["is_admin"] = first
        if self.app.accounts_need_email:
            values["email_ok"] = True
        q = pgwire.quote
        cols = ", ".join(f'"{k}"' for k in values)
        uid = self.db.run(f'INSERT INTO "{u.table}" ({cols}) VALUES ({", ".join(map(q, values.values()))}) RETURNING id')[0][0]
        import hashlib
        token = secrets.token_hex(32)
        self.db.run(f"INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ('{hashlib.sha256(token.encode()).hexdigest()}', {uid}, now() + interval '1 day')")
        self.people[name] = token
        self.emails = {**getattr(self, "emails", {}), name: values["email"]}

    def do_sign_out(self, s):
        self.who = None

    def value(self, f, v, s):
        """A value from the script, the way the server takes it."""
        if f.type == "list":
            one = dataclasses.replace(f, type="text" if f.item == "choice" else f.item)
            return [self.value(one, x, s) for x in v] if isinstance(v, ListOf) else self.value(one, v, s)
        now = datetime.datetime.now(datetime.timezone.utc)
        if isinstance(v, Quantity) and v.kind == "duration" and f.type in ("date", "time"):
            t = now + datetime.timedelta(seconds=A.seconds(v))
            return t.date().isoformat() if f.type == "date" else t.isoformat()
        if f.type == "time" and isinstance(v, str) and "T" not in v:
            return v.replace(" ", "T") + ("Z" if " " in v else "T00:00Z")
        if f.type in self.app.models:
            to = self.app.models[f.type]
            title = to.title_field()
            r = self.db.run(f'SELECT id FROM "{to.table}" WHERE "{title.name}"::text = {pgwire.quote(str(v))} ORDER BY id DESC LIMIT 1')
            if not r:
                raise Failed(s, f"there is no {to.name} called {str(v)!r}")
            return int(r[0][0])
        if f.type in ("file", "image"):
            return self.upload(s, str(v), f.type == "image")
        return v.text if isinstance(v, Name) else v

    def upload(self, s, name, image):
        data = b"\x89PNG\r\n\x1a\n" + bytes(20) if image else b"some words"
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/files?name={urllib.parse.quote(name)}", data, headers={"cookie": f"session={self.people.get(self.who)}"})
        try:
            with urllib.request.urlopen(r, timeout=30) as f:
                return json.loads(f.read())["file"]
        except urllib.error.HTTPError as e:
            if s and s.mod("refused"):
                return "0/none"
            raise Failed(s, f"the server refused the file: {e.read().decode('utf-8', 'replace')}")

    def sample(self, f, s=None):
        """A value for a field that the test does not care about."""
        if f.optional:
            return None
        if f.type == "list":
            return []
        if f.type in self.app.models:
            to = self.app.models[f.type]
            r = self.db.run(f'SELECT id FROM "{to.table}" ORDER BY id DESC LIMIT 1')
            if not r:
                raise Failed(s, f"{f.name} needs a {to.name}, so add one first")
            return int(r[0][0])
        if f.type in ("file", "image"):
            return self.upload(s, "cat.png" if f.type == "image" else "notes.txt", f.type == "image")
        today = datetime.datetime.now(datetime.timezone.utc)
        return {"text": f.name, "long": f.name, "email": "someone@example.com", "url": "https://example.com", "int": 1, "number": 1.0, "bool": False,
                "date": today.date().isoformat(), "time": today.isoformat()}.get(f.type, f.options[0] if f.options else None)

    def do_add(self, s):
        m = self.app.models[s.args[0].text]
        body = {f.name: self.value(f, s.kwargs[f.name], s) if f.name in s.kwargs else self.sample(f, s) for f in m.fields if f.name in s.kwargs or f.default is None}
        row = self.done(s, self.http("POST", m.api, body))
        if s.mod("age") and row:
            self.db.run(f'UPDATE "{m.table}" SET created_at = now() - interval \'{A.seconds(s.mod("age").args[0])} seconds\' WHERE id = {int(row["id"])}')

    def rows(self, m, s):
        out, page = [], 1
        while True:
            code, body = self.http("GET", f"{m.api}?size=100&page={page}")
            if code >= 400:
                raise Failed(s, f"the server did not show the rows: {body.get('error') if isinstance(body, dict) else body}")
            out += body["items"]
            if page * 100 >= body["total"]:
                return out
            page += 1

    def fits(self, m, row, want, s):
        for k, v in want.items():
            f = next(f for f in m.fields if f.name == k)
            if f.type in ("file", "image"):  # by its name
                if (row.get(k) or "/").split("/", 1)[1] != str(v):
                    return False
                continue
            a, b = row.get(k), self.value(f, v, s)
            if f.type == "time" and a and b:
                a, b = (datetime.datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in (a, b))
                if abs((a - b).total_seconds()) > 60:
                    return False
            elif f.type == "list" and not isinstance(v, ListOf):  # one value: it is somewhere in the list
                if b not in (a or []):
                    return False
            elif a != b:
                return False
        return True

    def pick(self, s, want):
        m = self.app.models[s.args[0].text]
        found = [r for r in self.rows(m, s) if self.fits(m, r, want, s)]
        if found or not s.mod("refused"):
            if not found:
                raise Failed(s, "this person sees no such row")
            return m, found
        # Someone who cannot even see the row tries anyway, with its number.
        for r in self.db.run(f'SELECT row_to_json(t) FROM "{m.table}" t ORDER BY id'):
            row = json.loads(r[0])
            if self.fits(m, row, want, s):
                return m, [row]
        raise Failed(s, "there is no such row")

    def do_change(self, s):
        m, found = self.pick(s, s.mod("where").kwargs if s.mod("where") else {})
        for row in found:
            body = {f.name: self.value(f, s.kwargs[f.name], s) if f.name in s.kwargs else row.get(f.name) for f in m.fields}
            self.done(s, self.http("PUT", f"{m.api}/{row['id']}", body))

    def do_remove(self, s):
        m, found = self.pick(s, s.kwargs)
        for row in found:
            self.done(s, self.http("DELETE", f"{m.api}/{row['id']}"))

    def do_call(self, s):
        from . import backend
        r = next(r for r in self.app.routes if r.args[0] == s.args[0])
        body = {k: plain(v) for k, v in s.kwargs.items()}
        if backend.verb(r) == "get":
            q = urllib.parse.urlencode({k: str(v).lower() if isinstance(v, bool) else v for k, v in body.items()})
            answer = self.http("GET", s.args[0] + ("?" + q if q else ""))
        else:
            answer = self.http("POST", s.args[0], body)
        got = self.done(s, answer)
        for k, v in (s.mod("returns").kwargs if s.mod("returns") else {}).items():
            have, want = got.get(k), plain(v)
            same = abs(have - want) < 1e-9 * max(1, abs(want)) if isinstance(want, (int, float)) and isinstance(have, (int, float)) and not isinstance(want, bool) else have == want
            if not same:
                raise Failed(s, f"{k} is {json.dumps(have, ensure_ascii=False)}")

    def settle(self, longest=20):
        """Waits until every message is handled, so a test does not have to guess how long that takes."""
        end = time.time() + longest
        while self.app.mq and self.queue.busy() and time.time() < end:
            time.sleep(.02)

    def do_jobs(self, s):
        r = subprocess.run([self.program, "jobs"], cwd=self.folder, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if r.returncode:
            raise Failed(s, "a job failed: " + r.stdout.decode("utf-8", "replace").strip()[-600:])

    def do_expect_mail(self, s):
        self.settle()
        to = self.emails.get(s.args[0]) if s.args[0] in self.people else s.args[0] if "@" in s.args[0] else None
        if not to:
            raise Failed(s, f"nobody called {s.args[0]!r} is in this test yet")
        got = [m for m in (json.loads(f.read_text(encoding="utf-8")) for f in sorted(self.mail.glob("*.json"))) if m["to"] == to]
        said = s.mod("says")
        fit = [m for m in got if not said or said.args[0].lower() in (m["subject"] + "\n" + m["text"]).lower()]
        if s.mod("none") and fit:
            raise Failed(s, f"there is one: {fit[0]['subject']!r}")
        if not s.mod("none") and not fit:
            raise Failed(s, "there is no such email" + (f", but there is: {got[-1]['subject']!r}, {got[-1]['text'][:200]!r}" if got else ""))

    def do_wait(self, s):
        time.sleep(min(A.seconds(s.args[0]), 30))

    def do_expect(self, s):
        self.settle()
        m = self.app.models[s.args[0].text]
        n = len([r for r in self.rows(m, s) if self.fits(m, r, s.kwargs, s)])
        want = s.mod("count").args[0] if s.mod("count") else 0 if s.mod("none") else None
        if n != want if want is not None else not n:
            raise Failed(s, f"there {'is' if n == 1 else 'are'} {n or 'none'}")


def tests_of(app):
    """[(test line, its steps, whether the AI wrote them)]"""
    out = []
    for s in app.block("tests"):
        if s.block:
            out.append((s, s.block, False))
        else:
            rid = next(r for x, r in app.tests if x is s)
            out.append((s, steps_from(app, app.values[rid]["code"], s.loc), True))
    return out


def step_text(app, s, step, by_ai):
    if not by_ai:
        return line_text(app, step.loc)
    rid = next(r for x, r in app.tests if x is s)
    return app.values[rid]["code"].split("\n")[step.loc.line - 1].strip()


def run(app, folder, say=print):
    """Runs every test. Returns the messages of those that failed."""
    from . import review
    todo, bad = tests_of(app), []
    if not todo:
        return bad
    with Session(app, folder) as session:
        for s, steps, by_ai in todo:
            try:
                session.test(steps)
                say(f"  ok    {s.args[0]}")
            except Failed as e:
                say(f"  FAIL  {s.args[0]}")
                notes = [f"step: {step_text(app, s, e.step, by_ai)}"] if by_ai else []
                loc = s.loc if by_ai else e.step.loc
                bad.append(review.fail("V006", loc, app, [f"test: {s.args[0]}", *notes, f"found: {e.found}"],
                                       "either the app or the test is wrong. Change the line of the one that is" + (", or write the steps of the test yourself" if by_ai else "")))
    return bad


def untested(app):
    """Server code from the AI, when the script has no tests at all."""
    return [] if app.block("tests") else [s for s in app.routes + app.consumes + app.jobs if s.mod("does")]
