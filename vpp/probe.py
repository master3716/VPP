"""Checks a running app against its plan: signs in as different people and tries to break every rule.

It knows nothing about how the app is made. door.json says which requests add, show, change and delete each kind of data.
"Refused" only counts when the same request works for someone who may do it. Otherwise a wrong address would look like good security."""
import http.client
import http.cookiejar
import json
import os
import random
import re
import signal
import socket
import string
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .parser import Name, VppError
from .plan import DOOR, VERBS, an, many, one, words

LOCAL = ("localhost", "127.0.0.1", "::1", "0.0.0.0")
START = 180  # seconds that an app may take to start
SKIP = {"node_modules", ".git", ".next", "dist", "build", "target", "vendor", ".venv", "venv", "__pycache__", "coverage"}


class Door:
    """door.json: how to reach the app."""

    def __init__(self, path, plan):
        self.path = Path(path)
        try:
            d = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            raise VppError(f"{DOOR} is not valid JSON: {e}")
        if not isinstance(d, dict):
            raise VppError(f"{DOOR} must hold an object")
        self.start, self.url, self.ready = d.get("start"), d.get("url"), d.get("ready", "/")
        self.headers, self.people, self.data, self.env = d.get("headers", {}), d.get("people", {}), d.get("data", {}), d.get("env", {})
        self.other = {self.route(k) for k in d.get("other", {})}
        unknown = set(d) - {"start", "url", "ready", "env", "headers", "people", "data", "other"}
        if unknown:
            raise VppError(f"{DOOR}: unknown word {sorted(unknown)[0]!r}")
        if not isinstance(self.url, str) or not re.match("https?://", self.url):
            raise VppError(f"{DOOR} needs a url", hint='"url": "http://localhost:{port}"')
        for what, v in (("headers", self.headers), ("people", self.people), ("data", self.data), ("env", self.env)):
            if not isinstance(v, dict):
                raise VppError(f"{DOOR}: {what} must be an object")
        for name, verbs in self.data.items():
            if name not in plan.data:
                raise VppError(f"{DOOR}: the plan has no data called {name!r}")
            for verb, step in verbs.items():
                if verb == "names":
                    continue
                if verb not in (*VERBS, "list"):
                    raise VppError(f"{DOOR}: {name} has an unknown word {verb!r}", hint="use add, see, list, change, delete and names")
                self.good(step, f"{name}.{verb}")
        odd = set(self.people) - {"join", "headers", "roles", "open", "guest"}
        if odd:
            raise VppError(f"{DOOR}: people has an unknown word {sorted(odd)[0]!r}")
        for k, steps in self.people.items():
            if k == "headers":
                continue
            for i, s in enumerate(steps if k != "roles" else [s for v in steps.values() for s in v]):
                self.good(s, f"people.{k} step {i + 1}")

    @staticmethod
    def good(step, where):
        if not isinstance(step, dict) or not (isinstance(step.get("send"), str) and re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) (/|https?://)\S*", step["send"]) or isinstance(step.get("run"), str)):
            raise VppError(f"{DOOR}: {where} needs a request", hint='"send": "POST /api/invoices"')
        extra = set(step) - {"send", "run", "json", "form", "headers", "keep", "id", "as"}
        if extra:
            raise VppError(f"{DOOR}: {where} has an unknown word {sorted(extra)[0]!r}")

    @staticmethod
    def route(text):
        method, _, path = text.partition(" ")
        return method.upper(), re.sub(r"\{[^}]*\}|\[[^\]]*\]|:\w+|<[^>]*>", "{}", path.split("?")[0]).rstrip("/") or "/"

    def routes(self):
        steps = [s for v in self.data.values() for k, s in v.items() if k != "names"]
        for k, v in self.people.items():
            steps += [] if k == "headers" else v if k != "roles" else [s for x in v.values() for s in x]
        return {self.route(s["send"]) for s in steps if "send" in s} | self.other


class Reply:
    def __init__(self, status, body, headers=None):
        self.status, self.body = status, body
        self.headers, self.asked = headers, ""
        try:
            self.json = json.loads(body)
        except ValueError:
            self.json = None

    @property
    def ok(self):
        return 200 <= self.status < 300


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # being sent to the sign-in page is a refusal
        return None


def fill(x, values):
    """Puts values into a template. A text that is only "{amount}" becomes the number itself."""
    if isinstance(x, dict):
        return {k: fill(v, values) for k, v in x.items() if not (isinstance(v, str) and re.fullmatch(r"\{\w+\}", v) and values.get(v[1:-1], 0) is LEAVE)}
    if isinstance(x, list):
        return [fill(v, values) for v in x]
    if not isinstance(x, str):
        return x
    m = re.fullmatch(r"\{([\w.]+)\}", x)
    if m and m[1] in values:
        return values[m[1]]

    def put(m):
        if m[1].startswith("env."):
            v = os.environ.get(m[1][4:])
            if v is None:
                raise VppError(f"{DOOR} needs {m[1][4:]} in the environment")
            return v
        if m[1] not in values:
            raise VppError(f"{DOOR} uses {{{m[1]}}}, and nothing with that name was kept", hint="known: " + ", ".join(sorted(values)))
        v = values[m[1]]
        return v if isinstance(v, str) else json.dumps(v)
    return re.sub(r"\{([\w.]+)\}", put, x)


class Straight(urllib.request.HTTPHandler):
    """Goes to the address of localhost that answered. Windows tries the other one first, and waits two seconds each time."""

    def __init__(self, world):
        super().__init__()
        self.world = world

    def http_open(self, req):
        world = self.world

        class Connection(http.client.HTTPConnection):
            def connect(self):
                if self.host != "localhost" or not world.address:
                    return super().connect()
                self.sock = socket.create_connection((world.address, self.port), self.timeout)
        return self.do_open(Connection, req)


def outside():
    """The environment for other programs. The installed vpp brings libraries of its own, and other programs must not use those."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        old = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if old:
            env["LD_LIBRARY_PATH"] = old
    return env


OWNERS = [a + b for a in ("owner", "user", "author", "creator", "created_by", "createdBy", "account", "member") for b in ("", "_id", "Id")]  # what apps call it
LEAVE = object()  # a value that is left out of the request


def spread(body, more):
    """Puts more values next to the others, in every object of a body. This is what someone does who edits a request by hand."""
    if not isinstance(body, dict):
        return body
    return {**{k: spread(v, more) for k, v in body.items()}, **{k: v for k, v in more.items() if k not in body}}


def dig(o, path):
    for k in path.split("."):
        if isinstance(o, list) and k.isdigit() and int(k) < len(o):
            o = o[int(k)]
        elif isinstance(o, dict) and k in o:
            o = o[k]
        else:
            return None
    return o


class Person:
    """Someone with their own cookies and tokens."""

    def __init__(self, world, name, what):
        self.world, self.name, self.what = world, name, what
        self.jar = http.cookiejar.CookieJar(http.cookiejar.DefaultCookiePolicy(secure_protocols=("https", "http") if world.local else ("https",)))
        self.kept, self.roles, self.account, self.guest = {}, set(), False, False
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({}) if world.local else urllib.request.ProxyHandler(), Stay(), urllib.request.HTTPCookieProcessor(self.jar), Straight(world))

    def send(self, step, values=None, more=None):
        v = {**self.world.values, **self.kept, **(values or {})}
        if self.guest:  # someone without an account tries anyway, without what only accounts have
            v.update({k: "" for k in re.findall(r"\{(\w+)\}", json.dumps([step["send"], step.get("json"), step.get("form")])) if k not in v})
        method, path = step["send"].split(" ", 1)
        url = fill(path, {k: urllib.parse.quote(str(x), safe="") if k not in self.world.values else x for k, x in v.items() if x is not LEAVE})
        url = url if url.startswith("http") else self.world.base + url
        if urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(self.world.base).hostname and not self.world.yours:
            raise VppError(f"{DOOR} sends a request to {urllib.parse.urlsplit(url).hostname}, which is not the app's own address", hint="add --mine if that server is yours")
        head = {"Accept": "application/json, text/html;q=0.9, */*;q=0.5", "Origin": self.world.base, "User-Agent": "vpp-check"}
        for h in (self.world.door.headers, self.kept_headers(), step.get("headers", {})):
            for k, x in h.items():
                if not self.missing(x, v):
                    head[k] = str(fill(x, v))
        data = None
        if "json" in step:
            body = spread(fill(step["json"], v), more or {})
            data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif "form" in step:
            data, head["Content-Type"] = urllib.parse.urlencode({k: x if isinstance(x, str) else json.dumps(x) for k, x in spread(fill(step["form"], v), more or {}).items()}).encode(), "application/x-www-form-urlencoded"
        self.sent = f"{method} {url.removeprefix(self.world.base)}" + (f"  {data.decode()[:200]}" if data else "")
        self.world.count += 1
        req = urllib.request.Request(url, data, head, method=method)
        for again in (True, False):
            try:
                with self.open.open(req, timeout=30) as r:
                    return Reply(r.status, r.read(4_000_000).decode("utf-8", "replace"), r.headers)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    if again:
                        time.sleep(min(int(e.headers.get("Retry-After") or 5) if str(e.headers.get("Retry-After") or 5).isdigit() else 5, 65))
                        continue
                    raise VppError("the app says that these are too many requests, so nothing can be checked", hint="turn its limits off when VPP_CHECK is set")
                return Reply(e.code, e.read(4_000_000).decode("utf-8", "replace"), e.headers)
            except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
                why = getattr(e, "reason", e)
                if isinstance(why, (http.client.HTTPException, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) and self.world.alive():
                    return Reply(500, "(the app dropped the connection without an answer)")
                raise VppError(f"the app stopped answering at {self.sent.split('  ')[0]}: {getattr(e, 'reason', e)}", hint=self.world.log())

    def kept_headers(self):
        return self.world.door.people.get("headers", {})

    @staticmethod
    def missing(template, values):
        """A guest has no token, so the header that needs one is not sent."""
        return any(k not in values and not k.startswith("env.") for k in re.findall(r"\{([\w.]+)\}", str(template)))

    def keep(self, step, reply):
        self.kept.update(self.read(step, reply))

    def read(self, step, reply):
        """What the step wants to keep of its answer."""
        out = {}
        for name, where in step.get("keep", {}).items():
            if where.startswith("cookie:"):
                got = next((urllib.parse.unquote(c.value) for c in self.jar if c.name == where[7:]), None)
            elif where.startswith("re:"):
                m = re.search(where[3:], reply.body)
                got = m[1] if m else None
            else:
                got = dig(reply.json, where)
            if got is None:
                raise VppError(f"{DOOR}: {step['send']} gave no {name} ({where})", hint=f"it answered {reply.status}: {short(reply.body)}")
            out[name] = got
        return out


def short(text, n=200):
    text = " ".join(re.sub(r"<(script|style)\b.*?</\1>|<[^>]+>", " ", text, flags=re.S).split())
    return text[:n] + ("…" if len(text) > n else "") or "(nothing)"


class Row:
    def __init__(self, data, rid, by, values, members=None):
        self.data, self.id, self.by, self.values, self.members = data, rid, by, values, members or set()
        self.links = {}  # field -> Row
        self.before = None  # what pages showed before a change


class Result:
    def __init__(self, state, rule, loc, what, sent="", got=""):
        self.state, self.rule, self.loc, self.what, self.sent, self.got = state, rule, loc, what, sent, got

    def as_dict(self):
        return {"state": self.state, "rule": self.rule, "line": str(self.loc) if self.loc else "", "what": self.what, "request": self.sent, "answer": self.got}


class Broken(Exception):
    pass


class World:
    """A run of the app, and the people in it."""

    def __init__(self, plan, door, folder, mine=False, say=lambda t: None):
        self.plan, self.door, self.folder, self.yours, self.say = plan, door, Path(folder), mine, say
        self.notes = []  # what was not tried, and why
        self.values, self.results, self.count, self.proc, self.logfile = {}, [], 0, None, None
        self.address = None  # which address of localhost the app listens on
        self.dice, self.used = random.Random(), set()
        self.pages = None  # does this app answer with pages? None until it is known
        self.port = self.free_port() if "{port}" in door.url or door.start else None
        self.values["port"] = self.port
        self.base = fill(door.url, self.values).rstrip("/")
        self.local = urllib.parse.urlsplit(self.base).hostname in LOCAL
        if not self.local and not mine:
            raise VppError(f"{self.base} is not on this computer", hint="the check adds, changes and deletes rows, so use a test copy. If this server is yours and may be filled with test rows, add --mine")
        self.people = []

    @staticmethod
    def free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    # ---- start and stop ----
    def surroundings(self):
        return {**{k: str(v) for k, v in self.door.env.items()}, "PORT": str(self.port), "VPP_CHECK": "1"}

    def log(self):
        if not self.logfile:
            return None
        text = Path(self.logfile.name).read_text(encoding="utf-8", errors="replace").strip()
        return "its last words:\n" + "\n".join(text.splitlines()[-12:]) if text else "it printed nothing"

    def alive(self):
        return not self.proc or self.proc.poll() is None

    def __enter__(self):
        if self.door.start:
            self.say(f"Starting the app: {self.door.start}")
            self.logfile = tempfile.NamedTemporaryFile("wb", suffix=".log", delete=False)
            env = {**outside(), **self.surroundings()}
            self.proc = subprocess.Popen(self.door.start.replace("{port}", str(self.port)), shell=True, cwd=self.folder, env=env, stdin=subprocess.DEVNULL,
                                         stdout=self.logfile, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            self.wait()
        except BaseException:
            self.__exit__()
            raise
        return self

    def wait(self):
        end = time.time() + (START if self.proc else 5)
        opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if self.local else []), Stay(), Straight(self))
        at = urllib.parse.urlsplit(self.base)
        while True:
            for ip in ("127.0.0.1", "::1") if at.hostname == "localhost" and not self.address else ():
                try:
                    socket.create_connection((ip, at.port or 80), 1).close()
                    self.address = ip
                    break
                except OSError:
                    pass
            try:
                opener.open(self.base + self.door.ready, timeout=10).close()
                return
            except urllib.error.HTTPError as e:
                if e.code < 500:
                    return
            except (urllib.error.URLError, OSError, http.client.HTTPException):
                pass
            if self.proc and self.proc.poll() is not None:
                raise VppError(f"the app stopped by itself ({self.door.start})", hint=self.log())
            if time.time() > end:
                raise VppError(f"nothing answers at {self.base + self.door.ready}", hint=self.log() or f'start the app first, or add "start" to {DOOR}')
            time.sleep(0.3)

    def __exit__(self, *_):
        if self.proc and self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                for s in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(self.proc.pid, s)
                        self.proc.wait(5)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                    except ProcessLookupError:
                        break
        if self.logfile:
            self.logfile.close()
            try:
                os.unlink(self.logfile.name)
            except OSError:
                pass

    # ---- people ----
    def do(self, person, steps, where):
        for s in steps:
            who = next((p for p in self.people if s.get("as") in p.roles), None) if s.get("as") else person
            if not who:
                raise VppError(f"{DOOR}: {where} needs someone with the role {s['as']!r} first")
            if "run" in s:
                line = fill(s["run"], {**self.values, **person.kept})
                r = subprocess.run(line, shell=True, cwd=self.folder, capture_output=True, text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL, env={**outside(), **self.surroundings()})
                if r.returncode:
                    raise VppError(f"{DOOR}: {where} failed: {line}", hint=short(r.stderr or r.stdout, 400))
                continue
            got = who.send(s, {**person.kept, **{k: v for k, v in who.kept.items() if k not in person.kept}} if who is not person else None)
            if got.status >= 400:
                raise VppError(f"{DOOR}: {where} was refused: {who.sent}", hint=f"it answered {got.status}: {short(got.body)}")
            if s.get("keep"):
                before = dict(who.kept)
                who.keep(s, got)
                if who is not person:  # an admin made this account, and the answer is about the new person
                    for k in s["keep"]:
                        person.kept[k] = who.kept.pop(k)
                    who.kept.update({k: v for k, v in before.items() if k in s["keep"]})

    def fresh(self, name, what):
        p = Person(self, name, what)
        tag = "".join(self.dice.choices(string.ascii_lowercase + string.digits, k=10))
        p.kept = {"name": f"{name} {tag}", "username": f"{name.lower()}{tag}", "email": f"{name.lower()}-{tag}@example.com", "password": f"Pw-{tag}-{tag.upper()}9!"}
        return p

    def join(self, name, what, role=None):
        p = self.fresh(name, what)
        steps = self.door.people.get("join")
        if not steps:
            raise VppError(f"{DOOR} does not say how someone gets an account", hint='add "people": {"join": [...]}')
        self.people.append(p)
        self.do(p, steps, "people.join")
        p.account = True
        if role:
            more = self.door.people.get("roles", {}).get(role)
            if more is None:
                raise VppError(f"{DOOR} does not say how someone becomes {role}", hint=f'add "people": {{"roles": {{"{role}": [...]}}}}')
            self.do(p, more, f"people.roles.{role}")
            p.roles.add(role)
        return p

    # ---- who may do what ----
    def may(self, p, verb, row, field=None, data=None):
        """True, False, or None when the plan does not say."""
        d = data or row.data
        r = self.plan.rule(verb, d.name, field)
        if not r:
            return None
        if field and (verb, d.name, field) in self.plan.rules and verb == "see" and not self.may(p, verb, row):
            return False  # nobody sees a field of a row that they cannot see
        for w in r.who:
            if w == "everyone" or w == "signed-in" and p.account or w in p.roles or w == "owner" and row and (row.by is p):
                return True
            if w in self.plan.data and row and p in row.members:
                return True
            link = next((f.name for f in self.plan.links(d) if w in (f.name, f"{f.name}-owner")), None)
            if link and row and row.links.get(link):
                if row.links[link].by is p if w.endswith("-owner") else self.may(p, "see", row.links[link]):
                    return True
        return False

    # ---- rows ----
    def names(self, d):
        return self.door.data.get(d.name, {}).get("names", {})

    def once(self, draw):
        """A value that this run did not use yet. A small range can run out of them, so nothing may depend on it."""
        for _ in range(60):
            v = draw()
            if v not in self.used:
                break
        self.used.add(v)
        return v

    def value(self, d, f, by, links):
        """A value for a field that the rules allow. Choices, yes or no, and small numbers come back in other rows."""
        n = self.dice.randrange(10**8, 10**9)
        kind = f.type
        if kind == "User":
            return by.kept.get("user_id", LEAVE)
        if kind in self.plan.data:
            return links[f.name].id if f.name in links else LEAVE
        if kind == "list":
            return [f.choices[0]] if f.choices else [self.simple(f.item, n)]
        if kind == "choice":
            frozen = self.plan.frozen.get(d.name)
            stop = frozen[1] if frozen and frozen[0].name == f.name else None
            first = f.default.text if isinstance(f.default, Name) else f.options[0]
            return first if first != stop else next((o for o in f.options if o != stop), first)
        if kind == "bool":
            return bool(f.default) if f.default is not None else False
        if kind in ("int", "number"):
            low, high = self.plan.ranges.get((d.name, f.name), (None, None))[:2]
            low = 1 if low is None and (high is None or high > 1) else low if low is not None else high - 10
            top = high if high is not None else max(low + 9000, 9999)
            low, top = int(-(-low // 1)), max(int(-(-low // 1)), int(top // 1))

            def draw():
                v = self.dice.randint(low, top)
                return v + 300 if high is None and 1900 <= v <= 2100 else v  # every page with a date has such a number
            return self.once(draw)
        if kind in ("date", "time"):
            return self.once(lambda: self.simple(kind, self.dice.randrange(10**8, 10**9)))
        return self.simple(kind, n)

    def simple(self, kind, n):
        day = f"{2030 + n % 60}-{n % 12 + 1:02}-{n % 27 + 1:02}"
        return {"email": f"mark{n}@example.com", "url": f"https://example.com/mark{n}", "date": day, "time": f"{day}T{n % 24:02}:{n % 60:02}:00Z", "int": n % 9000 + 1, "number": n % 9000 + 1,
                "bool": False, "file": LEAVE, "image": LEAVE}.get(kind, f"mark{n}")

    def marks(self, row, field=None):
        """Values that show that an answer holds this row."""
        good = ("text", "long", "email", "url")
        fs = [f for f in row.data.fields if (f.type in good or f.type == "list" and f.item in good) and (f.name == field if field else True)]
        out = []
        for f in fs:
            v = row.values.get(f.name)
            v = v[0] if isinstance(v, list) and v else v
            if isinstance(v, str):
                out.append((f.name, v))
        return out

    def holds(self, reply, row, field=None, p=None):
        """Does this answer show the row, or the value of one field of it? Texts are like nothing else in the app, but another row
        can have the same number, date or choice. None means that the value is there, and that it may belong to something else."""
        marks = self.marks(row, field)
        asked = "" if reply.ok else urllib.parse.unquote(reply.asked)  # "there is no mark123" only repeats the address
        if any((v in reply.body or json.dumps(v)[1:-1] in reply.body or v.replace("@", "&#64;") in reply.body) and v not in asked for _, v in marks):
            return True
        if marks and (field or any(("see", row.data.name, name) not in self.plan.rules or not p or self.may(p, "see", row, name) for name, _ in marks)):
            return False  # they would have seen one of these texts
        if not reply.ok:
            return False
        name, value = self.names(row.data).get(field, field), row.values.get(field)
        part = self.mine(reply.json, row)
        if field:
            return True if part and name in part and same(part[name], value) else None if self.tally(reply, name, value) else False
        if reply.json is not None:
            return part is not None
        return None if any(self.tally(reply, None, row.values[f.name]) for f in self.plain(row, p)) else False

    def plain(self, row, p=None):
        """The fields of a row that are no text, without the ones that p may not see even when the row is there."""
        return [f for f in row.data.fields if f.type in ("int", "number", "date", "time", "choice") and row.values.get(f.name, LEAVE) is not LEAVE and (("see", row.data.name, f.name) not in self.plan.rules or not p or self.may(p, "see", row, f.name))]

    def tally(self, reply, name, value, key=None):
        """How often an answer shows a value: in JSON under this name, and on a page anywhere. With a key, parts that have an id of their own are left out."""
        if value is None or value is LEAVE:
            return 0
        if reply.json is None:
            return on_page(value, reply.body)
        count, todo = 0, [reply.json]
        for x in todo:
            if key and isinstance(x, dict) and key in x:
                continue
            if isinstance(x, dict):
                count += name in x and (same(x[name], value) or isinstance(x[name], list) and any(same(v, value) for v in x[name]))
            todo += x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()
        return count

    def sure(self, p, row, fs, verb, reply):
        """holds said None. Does p see one of these fields? None when nothing can tell."""
        found = [self.follows(p, row, f, verb, reply) for f in fs]
        return True if True in found else None if None in found else False

    def follows(self, p, row, f, verb, reply):
        """The value is in this answer, and it may be there for another reason. So a second row gets another value.
        Only when the answer changes with it, p really sees the value. Two comparisons have to agree, because ids are numbers too."""
        sent, votes = p.sent, []
        try:
            while max(votes.count(True), votes.count(False)) < 2:
                votes.append(self.compare(p, row, f, verb))
        except Broken:  # no second row. A value inside another row is not from this one
            return None if self.tally(reply, self.names(row.data).get(f.name, f.name), row.values[f.name], self.key(row.data)) else False
        finally:
            p.sent = sent
        return votes.count(True) == 2

    def compare(self, p, row, f, verb):
        name, step, old = self.names(row.data).get(f.name, f.name), self.step(row.data, verb), row.values[f.name]
        rest = {g.name: row.values[g.name] for g in self.plain(row)}

        def read(r):
            reply = p.send(step, {**{k: v for k, v in r.values.items() if v is not LEAVE}, "id": r.id})
            return reply if reply.ok else Reply(reply.status, "")

        def twin(value):
            change = {} if value is None else {f.name: value}
            try:
                return self.rowsets(row.data, "see", f.name, {**rest, **change})  # the same in everything else
            except Broken:
                return self.rowsets(row.data, "see", f.name, change)  # some apps want no two rows that look the same
        first = read(row)
        other = twin(self.new_value(row.data, f, old, row))
        new = other.values[f.name]
        if same(new, old):
            raise Broken(f"there is no second value for {f.name}")
        second = read(other)
        if self.tally(second, name, new) <= self.tally(first, name, new):
            return False
        if verb == "see":  # two pages, each with its own value
            return self.tally(first, name, old) > self.tally(second, name, old)
        twin(old)  # a list, which now has the first value once more
        return self.tally(read(row), name, old) > self.tally(second, name, old)

    def step(self, d, verb):
        return self.door.data.get(d.name, {}).get(verb)

    @staticmethod
    def rid(step, reply):
        """The id of the row that this request made."""
        where = step.get("id", "id")
        if not where.startswith("re:"):
            return dig(reply.json, where)
        m = re.search(where[3:], "\n".join(f"{k}: {v}" for k, v in (reply.headers or {}).items()) + "\n" + reply.body)
        return m[1] if m else None

    def add(self, p, d, change=None, deep=0, more=None):
        """p adds a row. Returns (row or None, reply). Rows it links to are made first, by someone who may."""
        step = self.step(d, "add")
        if not step:
            raise Broken(f'{DOOR} does not say how to add {one(d.name)}: "{d.name}": {{"add": {{"send": "POST /..."}}}}')
        if deep > 6:
            raise Broken(f"{d.name} links to itself, so no first row can be made")
        links = {}
        for f in self.plan.links(d):
            if f.optional and f.type == d.name:
                continue
            links[f.name] = self.make(self.plan.data[f.type], p, deep + 1)
        values = {f.name: self.value(d, f, p, links) for f in d.fields}
        values.update(change or {})
        reply = p.send(step, {**{f.name: LEAVE for f in d.fields}, **values}, more)
        rid = self.rid(step, reply)
        row = Row(d, rid, p, values)
        row.links = links
        return (row if rid is not None and reply.status < 400 else None), reply

    def adder(self, d, wish=None):
        """Someone who may add rows of this kind."""
        r = self.plan.rule("add", d.name)
        if wish and (not r or self.may(wish, "add", None, data=d) or any(w not in ("nobody", "owner") and w not in self.plan.roles and w not in ("signed-in", "everyone") for w in r.who)):
            return wish
        return next((p for p in self.cast if self.may(p, "add", None, data=d)), None)

    def make(self, d, wish=None, deep=0, change=None):
        """A new row that must work, or Broken."""
        p = self.adder(d, wish)
        if not p:
            raise Broken(f"nobody in the plan can add {one(d.name)}, so there is no row to try things on")
        row, reply = self.add(p, d, change, deep)
        if not row:
            why = "" if reply.status >= 400 else f'. The answer has no "{self.step(d, "add").get("id", "id")}", which {DOOR} calls the id'
            raise Broken(f"{p.name} ({p.what}) could not add {one(d.name)}: {p.sent} answered {reply.status}: {short(reply.body)}{why}")
        return row

    def enter(self, row, p, group):
        """Makes p one of the people of a row, such as a member of a team."""
        g = self.plan.data[group]
        to = next(f.name for f in g.fields if f.type == row.data.name)
        me = next(f.name for f in g.fields if f.type == "User")
        if "user_id" not in p.kept:
            raise Broken(f'{DOOR} has to keep the "user_id" of a new account, so that people can be put into {many(row.data.name)}')
        step = self.step(g, "add")
        if not step:
            raise Broken(f"{DOOR} does not say how to add {one(group)}")
        links = {f.name: self.make(self.plan.data[f.type], row.by) for f in self.plan.links(g) if f.name != to}
        values = {f.name: self.value(g, f, row.by, links) for f in g.fields}
        reply = row.by.send(step, {**values, to: row.id, me: p.kept["user_id"]})
        if reply.status >= 400:
            raise Broken(f"{row.by.name} could not add {p.name} to {one(row.data.name)}: {row.by.sent} answered {reply.status}: {short(reply.body)}")
        row.members.add(p)

    def look(self, p, row):
        """What p gets to see of a row: its own address, and the list. Returns [(reply, request)]."""
        v = {k: x for k, x in row.values.items() if x is not LEAVE}
        out = []
        for verb in ("see", "list"):
            step = self.step(row.data, verb)
            if step:
                reply = p.send(step, {**v, "id": row.id})
                reply.asked = p.sent
                if reply.ok and not self.pages:
                    self.pages = reply.json is None
                out.append((reply, p.sent))
        return out

    def sees(self, p, row, field=None):
        found = [(r, self.holds(r, row, field, p)) for r, _ in self.look(p, row)]
        fs = [f for f in row.data.fields if f.name == field] if field else self.plain(row, p)
        return any(x or x is None and bool(self.sure(p, row, fs, v, r)) for v, (r, x) in zip(self.ways(row.data), found))

    def ways(self, d):
        """The requests that show rows of this kind, in the order of look."""
        return [v for v in ("see", "list") if self.step(d, v)]

    def shows(self, p, row):
        """How much of a row each answer shows. Only good to compare with the same question later."""
        found = [(r, self.holds(r, row, None, p)) for r, _ in self.look(p, row)] if p else []
        return [sum(self.tally(r, None, row.values[f.name]) for f in self.plain(row, p)) if x is None else int(x) for r, x in found]

    def gone(self, p, row, before, reply):
        """Did this request delete the row? p looked before it, and looks again."""
        if not any(before):
            return self.took(None, reply)
        return all(now < then for now, then in zip(self.shows(p, row), before) if then)

    def new_value(self, d, f, old, row=None):
        if f.type == "choice":
            frozen = self.plan.frozen.get(d.name)
            stop = frozen[1] if frozen and frozen[0].name == f.name else None
            return next((o for o in f.options if o not in (old, stop)), None)
        if f.type == "bool":
            return not old
        for _ in range(9):
            v = self.value(d, f, row.by if row else self.cast[0], {})
            if v is not LEAVE and v != old:
                return v
        if f.type in ("int", "number"):  # a range with very few numbers
            low, high = self.plan.ranges.get((d.name, f.name), (None, None))[:2]
            return next((v for v in (old - 1, old + 1) if (low is None or v >= low) and (high is None or v <= high)), None)
        return None

    def opened(self, p, row):
        """What the page of a row gives for the next request, such as its version. People open a row before they change it.
        Someone who may not see it gets the version that others see, so that they are not refused only because of an old one."""
        step = self.step(row.data, "see")
        if not step or not step.get("keep"):
            return {}

        def read(q, r=row):
            reply = q.send(step, {**{k: x for k, x in r.values.items() if x is not LEAVE}, "id": r.id})
            return q.read(step, reply) if reply.ok else {}
        if self.may(p, "see", row):
            return read(p)
        readers = [q for q in {id(q): q for q in [row.by, *self.cast]}.values() if self.may(q, "see", row)]
        if not readers:
            return {}
        got = {k: v for k, v in read(readers[0]).items() if k not in p.kept}
        if not got:
            return {}
        # A token belongs to one person. With the token of another, everyone is refused, and that would look like a rule that holds.
        again = read(readers[-1])  # someone else, or the same person once more
        for k, v in got.items():
            if again.get(k) != v or len(readers) == 1 and len(str(v)) > 9 and read(row.by, self.make(row.data, row.by)).get(k) == v:
                raise Broken(f'the {k} that {DOOR} keeps when it sees {one(row.data.name)} looks like a token of one person, and {p.name} cannot see that page. Keep it in "join" and "guest" instead, so that everyone has their own')
        return got

    def remove(self, p, row):
        """p tries to delete a row. Returns the reply."""
        return p.send(self.step(row.data, "delete"), {**{k: v for k, v in row.values.items() if v is not LEAVE}, **self.opened(p, row), "id": row.id})

    def change(self, p, row, f, value, more=None):
        """p tries to change one field. Returns the reply."""
        step = self.step(row.data, "change")
        now = {**row.values, f.name: value}
        only = {g.name: LEAVE for g in row.data.fields}
        body = step.get("json", step.get("form"))
        whole = isinstance(body, dict) and "{changes}" not in body.values()
        values = {**self.opened(p, row), **(now if whole else only), f.name: value, "id": row.id}
        if not whole:
            names = self.names(row.data)
            values["changes"] = {names.get(f.name, f.name): value}
        self.note(row, f, value)
        reply = p.send(step, values, more)
        if reply.ok:
            self.moved(p, row, step, reply)
        return reply

    def note(self, row, f, value):
        """What the pages show before a change. A number that was there already proves nothing afterwards."""
        row.before = None
        q = self.reader(row, f)
        if self.pages is not False and q and f.type not in ("text", "long", "email", "url"):
            said = q.sent
            row.before = [(self.tally(r, None, value), self.tally(r, None, row.values.get(f.name))) if r.ok and r.json is None else None for r, _ in self.look(q, row)]
            q.sent = said

    def reader(self, row, f):
        return next((p for p in [row.by, *self.cast] if self.may(p, "see", row, f.name) is not False and self.may(p, "see", row)), None)

    def moved(self, p, row, step, reply):
        """Some apps give a row a new address when its title changes, and a person a new token when their name does."""
        if p is row.by or "{id}" not in step["send"]:  # never the token of someone else
            try:
                p.kept.update(p.read(step, reply))
            except VppError:
                pass  # this answer has none, so the old one stays
        if row.data.name == "User":
            row.id = row.by.kept.get("user_id", row.id)
            return
        new, old, sent = self.rid(step if "id" in step else self.step(row.data, "add") or {}, reply), row.id, p.sent
        q = next((q for q in [row.by, *self.cast] if self.may(q, "see", row)), None)
        look = self.step(row.data, "see")
        if new is None or same(new, old) or not q or not look:
            return
        said = q.sent

        def there():  # not in the list, which shows the row wherever it is
            return self.holds(q.send(look, {**{k: v for k, v in row.values.items() if v is not LEAVE}, "id": row.id}), row, None, q) is not False
        if not there():
            row.id = new
            if not there():
                row.id = old
        q.sent = said
        p.sent = sent

    def renew(self, p):
        """A new account for the same person."""
        p.jar.clear()
        p.kept = self.fresh(p.name, p.what).kept
        self.do(p, self.door.people["join"], "people.join")

    def has(self, row, f, value):
        """Reads the row as someone who may see it. True, False, or None when nobody may."""
        p = self.reader(row, f)
        if not p or not (self.step(row.data, "see") or self.step(row.data, "list")):
            return None
        probe = Row(row.data, row.id, row.by, {**row.values, f.name: value}, row.members)
        looked = self.look(p, probe)
        if isinstance(value, str) and f.type in ("text", "long", "email", "url"):
            return any(self.holds(r, probe, f.name) for r, _ in looked)
        name = self.names(row.data).get(f.name, f.name)
        old = row.values.get(f.name)
        for i, (r, _) in enumerate(looked):
            mine = self.mine(r.json, row)
            if mine is not None:
                return any(same(x, value) for x in said(mine, name))
            if r.json is None and r.ok and (not self.marks(row) or self.holds(r, row)):  # a page. The value counts when it took the place of the old one
                new, was = self.tally(r, None, value), self.tally(r, None, old)
                before = row.before[i] if row.before and not same(old, value) else None
                if before:
                    if new > before[0]:
                        return True
                    if was and was >= before[1] and (not new or f.type in ("int", "number")):  # a page can list all choices
                        return False
                elif bool(new) != bool(was):
                    return bool(new)
        return None

    def took(self, now, reply):
        """Did the app do it? What people see afterwards decides. Without that, a clear answer does. A page is not clear: many say "you cannot do this" with 200."""
        if now is not None:
            return now
        if reply.status >= 400 or reply.json is not None or not reply.body:
            return reply.ok
        text = "the answer is a page, and no other page shows the value, so V++ cannot tell if it was changed"
        if not any(r.what == text for r in self.results):
            self.result("unproven", (None, DOOR), text, None, reply)
        return False

    def key(self, d):
        """What the answers of the app call the id of such a row."""
        where = (self.step(d, "add") or {}).get("id", "id")
        return "id" if where.startswith("re:") else where.split(".")[-1]

    def mine(self, o, row):
        """The part of an answer that is this row. Something else can have the same id, such as room 3 inside booking 8 when we look for booking 3.
        So the part that looks most like the row wins, and a part inside another row has to look like it at all."""
        if row.id is None:
            return None
        key = self.key(row.data)
        fields = {self.names(row.data).get(k, k): v for k, v in row.values.items()}
        best, most, todo = None, (-1, -1), [(o, False)]
        for x, inside in todo:  # the outer parts come first
            if isinstance(x, dict):
                if key in x and same(x[key], row.id):
                    looks = (sum(k in x and same(x[k], v) for k, v in fields.items()), sum(k in x for k in fields))
                    if looks > most and (looks[1] or not inside or len(x) == 1):
                        best, most = x, looks
                todo += [(v, inside or key in x) for v in x.values()]
            elif isinstance(x, list):
                todo += [(v, inside) for v in x]
        return best

    # ---- the checks ----
    def result(self, state, rule, what, p=None, reply=None, row=None, field=None):
        loc, text = (rule.loc, rule.text) if hasattr(rule, "loc") else rule
        got = f"{reply.status} {short(reply.body)}" if reply else ""
        shown = next((v for _, v in self.marks(row, field) if v in reply.body), None) if row and reply else None
        if shown and shown not in got:  # it is further down, or in a part that people do not see on the page
            i = reply.body.index(shown)
            got = f"{reply.status} … {' '.join(reply.body[max(0, i - 90):i + len(shown) + 40].split())} …"
        self.results.append(Result(state, text, loc, what, p.sent if p and hasattr(p, "sent") else "", got))

    def gather(self):
        """The people that the rules talk about."""
        plan = self.plan
        def visitor(name):
            p = self.fresh(name, "without an account")
            self.do(p, self.door.people.get("guest", []), "people.guest")
            p.guest = True
            return p
        guest = visitor("Someone")
        if plan.signup == "nobody" or not plan.signup and not self.door.people.get("join"):
            self.cast = [guest, visitor("Another")]
            return
        self.say("Making accounts")
        chiefs = [self.join(r.replace("-", " ").title(), f"with the role {r}", r) for r in plan.roles]  # before the others, because some apps make the first account the admin
        self.cast = [self.join("Ann", "with an account"), self.join("Ben", "with an account"), *chiefs, guest]
        self.member = None
        if any(w in plan.data for r in plan.rules.values() for w in r.who):
            self.member = self.join("Mia", "with an account")
            self.cast.insert(2, self.member)

    def run(self):
        self.gather()
        self.check_sign_up()
        for d in self.plan.data.values():
            if not any(k[1] == d.name for k in self.plan.rules) and d.name not in self.plan.frozen and not any(k[0] == d.name for k in self.plan.ranges):
                continue
            self.say(f"Trying {many(d.name)}")
            for check in ((self.check_users,) if d.name == "User" else (self.check_add, self.check_see, self.check_change, self.check_delete, self.check_freeze, self.check_values, self.check_name)):
                try:
                    check(d)
                except Broken as e:
                    loc = next((r.loc for k, r in self.plan.rules.items() if k[1] == d.name), d.loc)
                    reason = re.sub(r"\d+", "#", str(e))  # the same reason comes back with other test values
                    if not any(re.sub(r"\d+", "#", r.what) == reason for r in self.results):
                        self.result("unproven", (loc, f"data {d.name}"), str(e))
                except VppError as e:
                    if not self.results:
                        raise
                    self.result("unproven", (d.loc, f"data {d.name}"), e.msg + (f". {e.hint}" if e.hint else ""))
                    if not self.alive():
                        return self.results  # what was found until now still counts
        self.check_roles()
        return self.results

    def check_name(self, d):
        """Ann adds a row and says that it is Ben's. If Ben then has the rights of the owner, the app believed her."""
        ann, ben = self.cast[0], self.cast[1]
        rule = next((r for r in (self.plan.rule("see", d.name), self.plan.rule("change", d.name)) if r and "owner" in r.who), None)
        if not rule or not ann.account or self.adder(d, ann) is not ann or not {"json", "form"} & set(self.step(d, "add") or {}):
            return
        if "user_id" not in ben.kept:
            self.notes.append(f"whether someone can add {one(d.name)} in another person's name, because {DOOR} keeps no user_id")
            return
        row, reply = self.add(ann, d, more={k: ben.kept["user_id"] for k in OWNERS if k not in {f.name for f in d.fields} | set(self.names(d).values())})
        sent = ann.sent
        if not row:
            self.make(d, ann)  # when she cannot add any, being refused means nothing
        if row and self.may(ben, rule.verb, row) is False:
            f = self.changeable(d)
            if rule.verb == "change" and not (f and self.step(d, "change") and self.new_value(d, f, row.values[f.name], row)):
                return

            def can(x):
                if rule.verb == "see":
                    return self.sees(ben, x)
                new = self.new_value(d, f, x.values[f.name], x)
                answer = self.change(ben, x, f, new)
                now = self.has(x, f, new)
                return self.took(now, answer)
            theirs = can(row)
            if theirs and can(self.make(d, ann)):
                return  # he can do it with every row, which the other checks have said, so it is not because of the name
        elif row:
            return
        else:
            theirs = False  # the server wants nothing that it does not know
        ann.sent = sent
        self.result("broken" if theirs else "holds", rule, f"Ann, with an account, added {one(d.name)} in Ben's name" if theirs else f"Ann cannot add {one(d.name)} in Ben's name", ann, reply)

    def power(self, role):
        """Something that people with this role can do and others cannot. Returns a function that tells if someone can do it, or None."""
        chief, ann = next(p for p in self.cast if role in p.roles), self.cast[0]
        for d in self.plan.data.values():
            if d.name == "User":
                continue
            try:
                row = self.make(d, ann)
            except Broken:
                continue
            nobody = self.fresh("Nobody", "")
            nobody.account = True
            if self.may(chief, "see", row) and self.may(nobody, "see", row) is False and self.sees(chief, row):
                return lambda p, row=row: self.sees(p, row)
            if self.may(chief, "add", row) and self.may(nobody, "add", row) is False and self.step(d, "add") and not self.plan.links(d):
                return lambda p, d=d: self.add(p, d)[0] is not None
            f = self.changeable(d)
            if f and self.step(d, "change") and self.may(chief, "change", row) and self.may(nobody, "change", row) is False:
                def changes(p, row=row, f=f, d=d):
                    new = self.new_value(d, f, row.values[f.name], row)
                    reply = self.change(p, row, f, new)
                    now = self.has(row, f, new)
                    return self.took(now, reply)
                return changes
        return None

    def check_roles(self):
        """Someone sends "admin": true along when they make an account, or when they change their own."""
        user = self.plan.data.get("User")
        step = self.step(user, "change") if user else None
        field = user and next((f for f in user.fields if f.type == "text" and self.plan.rule("change", "User", f.name) and "owner" in self.plan.rule("change", "User", f.name).who), None)
        for role, loc in self.plan.roles.items():
            rule = (loc, f"role({role})")
            try:
                can = self.power(role)
                if not can:
                    self.notes.append(f"whether someone can make themselves {role}, because the plan gives that role nothing of its own that can be tried")
                    continue
                name = role.replace("-", "_")
                more = {"role": role, "roles": [role], name: True, f"is_{name}": True, "is" + name.title().replace("_", ""): True}
                eve = self.join("Eve", "with an account")
                if can(eve):
                    continue  # the checks above have said this already
                if step and field and {"json", "form"} & set(step) and "user_id" in eve.kept:
                    row = Row(user, eve.kept["user_id"], eve, {f.name: eve.kept.get(f.name, LEAVE) for f in user.fields})
                    reply = self.change(eve, row, field, f"Eve {self.dice.randrange(10**6)}", more)
                    sent = eve.sent
                    now = can(eve)
                    eve.sent = sent
                    self.result("broken" if now else "holds", rule, f"Eve, with an account, made herself {role} when she changed her own details" if now else f"Eve cannot make herself {role} when she changes her own details", eve, reply)
                if self.plan.signup == "anyone":
                    eve, reply = self.fresh("Mallory", "without an account"), None
                    for s in self.door.people["join"]:
                        if "run" in s or s.get("as"):
                            self.do(eve, [s], "people.join")
                            continue
                        got = eve.send(s, None, more)
                        reply, sent = (got, eve.sent) if reply is None else (reply, sent)
                        if got.status >= 400:
                            break
                        if s.get("keep"):
                            eve.keep(s, got)
                    else:
                        eve.account = True
                    now = eve.account and can(eve)
                    if reply:
                        eve.sent = sent
                        self.result("broken" if now else "holds", rule, f"Mallory made an account and made herself {role} with it" if now else f"nobody can make themselves {role} when they make an account", eve, reply)
            except (Broken, VppError) as e:
                self.notes.append(f"whether someone can make themselves {role}: {getattr(e, 'msg', e)}")

    def check_sign_up(self):
        if self.plan.signup != "invited":
            return
        rule = (self.plan.signup_loc, "sign-up(invited)")
        steps = self.door.people.get("open")
        if not steps:
            self.result("unproven", rule, f'{DOOR} has no "people": {{"open": [...]}} with the steps of a stranger who tries to make an account')
            return
        p = self.fresh("Stranger", "without an invitation")
        try:
            for s in steps:
                r = p.send(s)
                if r.status >= 400 or r.status in range(300, 400) and "keep" in s:
                    self.result("holds", rule, "a stranger cannot make an account", p, r)
                    return
                if s.get("keep"):
                    p.keep(s, r)
        except VppError:
            self.result("holds", rule, "a stranger cannot make an account", p)
            return
        self.result("broken", rule, "a stranger made an account without an invitation", p, r)

    def rowsets(self, d, verb, field=None, change=None):
        """A fresh row with its members, for one rule."""
        row = self.make(d, self.cast[0], change=change)
        for r in {id(r): r for r in (self.plan.rule(verb, d.name, field), self.plan.rule("see", d.name)) if r}.values():
            for w in r.who:
                if w in self.plan.data and self.member and self.member is not row.by and self.member not in row.members:
                    self.enter(row, self.member, w)
        return row

    def check_add(self, d):
        rule = self.plan.rule("add", d.name)
        if not rule:
            return
        step = self.step(d, "add")
        if rule.who == ["nobody"] and not step:
            self.result("holds", rule, f"{DOOR} lists no way to add {one(d.name)}, so nothing was tried")
            return
        worked, refused = None, []
        base = {f.name: self.make(self.plan.data[f.type], self.cast[0]) for f in self.plan.links(d) if not (f.optional and f.type == d.name)}
        for p in self.cast:
            may = self.may_add(p, d, base)
            values = {f.name: self.value(d, f, p, base) for f in d.fields}
            reply = p.send(step, {**{f.name: LEAVE for f in d.fields}, **values})
            sent = p.sent
            row = Row(d, self.rid(step, reply), p, values)
            row.links = base
            there = reply.status < 400 and row.id is not None or self.anyone_finds(row)
            p.sent = sent
            if may and there:
                worked = p
                self.result("holds", rule, f"{p.name} can add {one(d.name)}", p, reply)
            elif may:
                self.result("broken", rule, f"{p.name}, {p.what}, may add {one(d.name)} but cannot", p, reply)
            elif there:
                self.result("broken", rule, f"{p.name}, {p.what}, added {one(d.name)}", p, reply)
            else:
                refused.append((p, reply, sent))
        self.settle(rule, refused, worked or rule.who == ["nobody"], "add", d)

    def may_add(self, p, d, links):
        probe = Row(d, None, None, {})
        probe.links = links
        return self.may(p, "add", probe)

    def anyone_finds(self, row):
        if not self.marks(row) or not self.step(row.data, "list"):
            return False
        p = next((p for p in self.cast if self.plan.roles and p.roles or self.may(p, "see", row)), None)
        return bool(p) and bool(self.holds(p.send(self.step(row.data, "list"), {k: v for k, v in row.values.items() if v is not LEAVE}), row))

    def settle(self, rule, refused, worked, verb, d, field=None):
        """Refusals only count when the same request worked for someone."""
        for p, reply, sent in refused:
            p.sent = sent
            thing = f"the {field} of {one(d.name)}" if field else one(d.name)
            if reply.status >= 500:
                self.result("unproven", rule, f"the app crashed when {p.name}, {p.what}, tried to {verb} {thing}. A crash is not a refusal", p, reply)
            elif worked:
                self.result("holds", rule, f"{p.name}, {p.what}, cannot {verb} {thing}", p, reply)
            else:
                self.result("unproven", rule, f"{p.name} was refused, but the request worked for nobody, so it may just be wrong", p, reply)

    def check_see(self, d):
        for field in [None, *(f.name for f in d.fields if ("see", d.name, f.name) in self.plan.rules)]:
            rule = self.plan.rules.get(("see", d.name, field))
            if not rule:
                continue
            if not self.step(d, "see") and not self.step(d, "list"):
                self.result("holds" if rule.who == ["nobody"] else "unproven", rule, f"{DOOR} lists no way to see {many(d.name)}, so nothing was tried")
                continue
            row = self.rowsets(d, "see", field)
            f = next((f for f in d.fields if f.name == field), None)
            if f and row.values.get(field) is LEAVE:
                self.result("unproven", rule, f"the check cannot fill in the field {field}")
                continue
            worked, refused, ways, verbs = None, [], None, self.ways(d)
            for p in self.cast:
                may = self.may(p, "see", row, field)
                looked = self.look(p, row)
                shown = [self.holds(r, row, field, p) for r, _ in looked]
                shown = [self.sure(p, row, [f] if f else self.plain(row, p), v, r) if x is None else x for v, x, (r, _) in zip(verbs, shown, looked)]
                hit = next((x for x, yes in zip(looked, shown) if yes), None)
                if may:
                    ways = [a or bool(b) for a, b in zip(ways or [False] * len(shown), shown)]
                r, p.sent = hit or looked[0]
                thing = f"the {field.replace('_', ' ')} of {row.by.name}'s {words(d.name)}" if field else f"{row.by.name}'s {words(d.name)}" if p is not row.by else f"their own {words(d.name)}"
                if may and hit:
                    worked = p
                    self.result("holds", rule, f"{p.name} can see {thing}", p, r)
                elif may and any(x.ok and x.json is None for x, _ in looked) and not self.marks(row, field):
                    self.result("unproven", rule, f"{p.name} gets a page, and V++ does not find {thing} on it. It looks for numbers, dates and choices the way they were sent", p, r)
                elif may:
                    self.result("broken", rule, f"{p.name}, {p.what}, may see {thing} but cannot", p, r)
                elif hit:
                    self.result("broken", rule, f"{p.name}, {p.what}, saw {thing}", p, r, row, field)
                elif None in shown:
                    r, p.sent = looked[shown.index(None)]
                    self.result("unproven", rule, f"{p.name}, {p.what}, gets an answer with the same value as {thing}, and V++ cannot tell if it comes from there", p, r)
                else:
                    refused.append((p, r, p.sent))
            self.settle(rule, refused, worked or rule.who == ["nobody"], "see", d, field and field.replace("_", " "))
            for verb, yes in zip(verbs, ways or []):
                if worked and not yes and refused:
                    self.result("unproven", rule, f"{self.step(d, verb)['send']} showed it to nobody, not even to those who may see it. So its refusals prove nothing")

    def changeable(self, d):
        """A field to try changes on: one without its own rule, and with a value that is easy to find again."""
        fs = [f for f in d.fields if ("change", d.name, f.name) not in self.plan.rules and f.type not in self.plan.data and f.type not in ("file", "image", "password")]
        frozen = self.plan.frozen.get(d.name)
        fs = [f for f in fs if not (frozen and frozen[0].name == f.name)] or fs
        return next((f for f in fs if f.type in ("text", "long")), fs[0] if fs else None)

    def check_change(self, d):
        for field in [None, *(f.name for f in d.fields if ("change", d.name, f.name) in self.plan.rules)]:
            rule = self.plan.rules.get(("change", d.name, field))
            if not rule:
                continue
            f = next((f for f in d.fields if f.name == field), None) if field else self.changeable(d)
            if not self.step(d, "change"):
                nobody = rule.who == ["nobody"]
                self.result("holds" if nobody else "unproven", rule, f"{DOOR} lists no way to change {many(d.name)}, so nothing was tried" if nobody else f'{DOOR} does not say how to change {one(d.name)}')
                continue
            if not f:
                continue
            worked, refused = None, []
            row = self.rowsets(d, "change", field)
            for p in sorted(self.cast, key=lambda p: bool(self.may(p, "change", row, field))):  # those who may not go first, while the row is as it was
                may, old = self.may(p, "change", row, field), row.values[f.name]
                new = self.new_value(d, f, old, row)
                if new is None:
                    self.result("unproven", rule, f"the check has no second value for {f.name}")
                    break
                reply = self.change(p, row, f, new)
                sent, now = p.sent, self.has(row, f, new)
                p.sent = sent
                did = self.took(now, reply)
                thing = f"the {f.name.replace('_', ' ')} of {row.by.name}'s {words(d.name)}" if field else f"{row.by.name}'s {words(d.name)}" if p is not row.by else f"their own {words(d.name)}"
                if did:
                    row.values[f.name] = new
                if may and did:
                    worked = p
                    self.result("holds", rule, f"{p.name} can change {thing}", p, reply)
                elif may:
                    self.result("broken", rule, f"{p.name}, {p.what}, may change {thing} but cannot", p, reply)
                elif did:
                    self.result("broken", rule, f"{p.name}, {p.what}, changed {thing}", p, reply)
                else:
                    refused.append((p, reply, sent))
            self.settle(rule, refused, worked or rule.who == ["nobody"], "change", d, field and field.replace("_", " "))

    def check_delete(self, d):
        rule = self.plan.rule("delete", d.name)
        if not rule:
            return
        step = self.step(d, "delete")
        if not step:
            nobody = rule.who == ["nobody"]
            self.result("holds" if nobody else "unproven", rule, f"{DOOR} lists no way to delete {many(d.name)}, so nothing was tried" if nobody else f"{DOOR} does not say how to delete {one(d.name)}")
            return
        worked, refused = None, []
        for p in self.cast:
            row = self.rowsets(d, "delete")
            may = self.may(p, "delete", row)
            reader = next((q for q in [row.by, *self.cast] if self.may(q, "see", row)), None)
            before = self.shows(reader, row)
            reply = self.remove(p, row)
            sent = p.sent
            gone = self.gone(reader, row, before, reply)
            p.sent = sent
            thing = f"{row.by.name}'s {words(d.name)}" if p is not row.by else f"their own {words(d.name)}"
            if may and gone:
                worked = p
                self.result("holds", rule, f"{p.name} can delete {thing}", p, reply)
            elif may:
                self.result("broken", rule, f"{p.name}, {p.what}, may delete {thing} but cannot", p, reply)
            elif gone:
                self.result("broken", rule, f"{p.name}, {p.what}, deleted {thing}", p, reply)
            else:
                refused.append((p, reply, sent))
        self.settle(rule, refused, worked or rule.who == ["nobody"], "delete", d)

    def check_freeze(self, d):
        if d.name not in self.plan.frozen:
            return
        f, stop, loc, text = self.plan.frozen[d.name]
        rule, name = (loc, text), words(d.name)
        row = self.rowsets(d, "change")
        if not self.step(d, "change"):
            self.result("unproven", rule, f"{DOOR} does not say how to change {one(d.name)}")
            return
        chief = next((p for p in [row.by, *self.cast] if self.may(p, "change", row, f.name)), None)
        if not chief:
            row, reply = self.add(row.by, d, {f.name: stop})
        else:
            reply = self.change(chief, row, f, stop)
        if not row or self.has(row, f, stop) is False or not reply.ok and chief:
            self.result("unproven", rule, f"no {name} could be made {stop}", chief, reply)
            return
        row.values[f.name] = stop
        g = self.changeable(d)
        if g and g.name == f.name:
            g = None
        tries = [p for p in self.cast if p.account or self.plan.signup == "nobody"]
        for p in tries:
            if self.may(p, "change", row, g.name) if g else False:
                new = self.new_value(d, g, row.values[g.name], row)
                reply = self.change(p, row, g, new)
                sent, now = p.sent, self.has(row, g, new)
                p.sent = sent
                if self.took(now, reply):
                    self.result("broken", rule, f"{p.name}, {p.what}, changed {one(d.name)} that is {stop}", p, reply)
                    row.values[g.name] = new
                else:
                    self.result("holds", rule, f"{p.name} cannot change {one(d.name)} that is {stop}", p, reply)
            back = next((o for o in f.options if o != stop), not stop if f.type == "bool" else None)
            if self.may(p, "change", row, f.name):
                reply = self.change(p, row, f, back)
                sent, now = p.sent, self.has(row, f, back)
                p.sent = sent
                if self.took(now, reply):
                    self.result("broken", rule, f"{p.name}, {p.what}, changed the {f.name} of {one(d.name)} back from {stop}", p, reply)
                    self.change(p, row, f, stop)
            if self.may(p, "delete", row) and self.step(d, "delete"):
                reader = next((q for q in [row.by, *self.cast] if self.may(q, "see", row)), None)
                before = self.shows(reader, row)
                reply = self.remove(p, row)
                sent = p.sent
                gone = self.gone(reader, row, before, reply)
                p.sent = sent
                self.result("broken" if gone else "holds", rule, f"{p.name}{', ' + p.what + ',' if gone else ''} {'deleted' if gone else 'cannot delete'} {one(d.name)} that is {stop}", p, reply)
                if gone:
                    return

    def check_values(self, d):
        """Numbers out of range, and choices that do not exist. Sent past the form, straight to the server."""
        bad = []
        for (name, fname), (low, high, loc, text) in self.plan.ranges.items():
            if name == d.name:
                f = next(f for f in d.fields if f.name == fname)
                bad += [(f, v, (loc, text), f"{an(fname.replace('_', ' '))} of {v}") for v in ([low - 1] if low is not None else []) + ([high + 1] if high is not None else [])]
        known = self.plan.rule("add", d.name) or self.plan.rule("change", d.name)
        bad += [(f, "not-a-choice", (f.loc, f"{f.name}: {' | '.join(f.options)}"), f"the {f.name} \"not-a-choice\"") for f in d.fields if f.options and known]
        if not bad or not self.step(d, "add"):
            return
        good = self.make(d, self.cast[0])
        for f, v, rule, said in bad:
            sent_in = json.dumps(self.step(d, "add")) if self.step(d, "add") else ""
            if f"{{{f.name}}}" in sent_in:
                row, reply = self.add(good.by, d, {f.name: v})
                sent = good.by.sent
                kept = row and self.has(row, f, v)
                good.by.sent = sent
                state = "broken" if row and kept is not False else "holds"
                self.result(state, rule, f"the server {'accepted' if state == 'broken' else 'does not accept'} {said}", good.by, reply)
            if self.step(d, "change") and self.may(good.by, "change", good, f.name):
                reply = self.change(good.by, good, f, v)
                sent, now = good.by.sent, self.has(good, f, v)
                good.by.sent = sent
                state = "broken" if (self.took(now, reply)) else "holds"
                self.result(state, rule, f"a change to {said} {'was accepted' if state == 'broken' else 'is not accepted'}", good.by, reply)

    def check_users(self, d):
        """People are rows too, but they are made by joining."""
        ann, ben = self.cast[0], self.cast[1]
        if not ann.account:
            return
        if "user_id" not in ann.kept:
            raise Broken(f'{DOOR} has to keep the "user_id" of a new account to check the rules for User')
        row = Row(d, ann.kept["user_id"], ann, {f.name: ann.kept.get(f.name, LEAVE) for f in d.fields})
        for f in d.fields:  # what nobody was asked when they joined, such as a phone number
            if row.values[f.name] is LEAVE and self.step(d, "change") and self.may(ann, "change", row, f.name) and f.type in ("text", "long", "email", "url"):
                v = self.simple(f.type, self.dice.randrange(10**8, 10**9))
                if self.change(ann, row, f, v).ok:
                    row.values[f.name] = v
        for (verb, name, field), rule in self.plan.rules.items():
            if name != "User":
                continue
            step = self.step(d, "see") or self.step(d, "list") if verb == "see" else self.step(d, verb)
            if not step:
                self.result("holds" if rule.who == ["nobody"] else "unproven", rule, f"{DOOR} lists no way to {verb} a user, so nothing was tried")
                continue
            if verb == "delete":
                for p in (ben, self.cast[-1]):
                    reader = ann if self.may(ann, "see", row) else None
                    before = self.shows(reader, row)
                    reply = p.send(step, {"id": row.id})
                    sent = p.sent
                    gone = self.gone(reader, row, before, reply)
                    p.sent = sent
                    if self.may(p, verb, row):
                        continue
                    self.result("broken" if gone else "holds", rule, f"{p.name}, {p.what}, {'deleted' if gone else 'cannot delete'} Ann's account", p, reply)
                continue
            f = next((f for f in d.fields if f.name == field), None) if field else next((f for f in d.fields if f.type == "text" and row.values.get(f.name) is not LEAVE and ("see", "User", f.name) not in self.plan.rules), None)
            if not f or row.values.get(f.name) is LEAVE:
                self.result("unproven", rule, f"the check does not know Ann's {field or 'details'}")
                continue
            worked, refused = None, []
            for p in self.cast:
                may = self.may(p, verb, row, field)
                if verb == "see":
                    looked = self.look(p, row)
                    seen = [self.holds(r, row, f.name, p) for r, _ in looked]
                    hit = next((x for x, yes in zip(looked, seen) if yes), None)
                    if not hit and None in seen:  # there is no second Ann to compare with
                        self.result("unproven", rule, f"{p.name} gets an answer with the same {f.name.replace('_', ' ')} as Ann's account, and V++ cannot tell if it is hers", p, looked[seen.index(None)][0])
                        continue
                    reply, p.sent = hit or looked[0]
                    did = bool(hit)
                else:
                    if may and p is not ann:
                        continue
                    new = f"mark{self.dice.randrange(10**8, 10**9)}" + ("@example.com" if f.type == "email" else "")
                    reply = self.change(p, row, f, new)
                    sent, now = p.sent, self.has(row, f, new)
                    p.sent, did = sent, self.took(now, reply)
                    if did:
                        row.values[f.name] = new
                past = {"see": "saw", "change": "changed"}[verb]
                thing = f"the {f.name.replace('_', ' ')} of Ann's account"
                if may and did:
                    worked = p
                    self.result("holds", rule, f"{p.name} can {verb} {thing}", p, reply)
                elif may and verb == "change" and reply.ok and not any(r.ok for r, _ in self.look(p, row)):
                    p.sent = sent
                    self.result("unproven", rule, f'the app no longer knows {p.name} after she changed {thing}. If it answers with a new token or id, {DOOR} has to keep it: "change": {{..., "keep": {{"token": "..."}}}}', p, reply)
                    return self.renew(p)
                elif may:
                    self.result("broken", rule, f"{p.name}, {p.what}, may {verb} {thing} but cannot", p, reply)
                elif did:
                    self.result("broken", rule, f"{p.name}, {p.what}, {past} {thing}", p, reply)
                else:
                    refused.append((p, reply, p.sent))
            self.settle(rule, refused, worked or rule.who == ["nobody"], verb, d, field)


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or isinstance(a, int) and not isinstance(a, bool) and isinstance(b, bool) and a == int(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (int, float, str)) and isinstance(b, (int, float, str)):
        x, y = (re.sub(r"^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(\.0+)?(Z|\+00:00)?$", r"\1T\2", str(v)) for v in (a, b))  # one moment, written in two ways
        if re.fullmatch(r"\d{4}-\d\d-\d\d(T00:00:00)?", x) and re.fullmatch(r"\d{4}-\d\d-\d\d(T00:00:00)?", y):
            return x[:10] == y[:10]
        return x == y or bool(re.fullmatch(r"-?\d+(\.\d+)?", x) and re.fullmatch(r"-?\d+(\.\d+)?", y)) and float(x) == float(y)
    return a == b


def said(part, name):
    """What a part of an answer says about a field. The outermost place counts, because rows inside it have fields of their own."""
    level = [part]
    while level:
        if got := [x[name] for x in level if isinstance(x, dict) and name in x]:
            return got
        level = [v for x in level for v in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else ())]
    return []


def on_page(v, text):
    """How often is this value on a page, and not a part of another one? Pages write 1234 as 1,234.00 too."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        whole, _, rest = str(abs(v)).partition(".")
        digits = re.sub(r"(?<=\d)(?=(\d{3})+$)", "#", whole).replace("#", "[,.'\\s]?")
        rest = rest.rstrip("0")
        return len(re.findall(rf"(?<![\w])(?<!\d[.,]){'-' if v < 0 else '(?<!-)'}{digits}{f'[.,]{rest}0*' if rest else '(?:[.,]0{1,2})?'}(?!\w|[.,]\d)", text))
    return len(re.findall(rf"(?<![\w.-]){re.escape(str(v))}(?!{'[0-9]' if re.match(r'[0-9]{4}-', str(v)) else '[a-zA-Z0-9_-]'})", text))


# ---- addresses that the door does not mention ----
FOUND = [(re.compile(r"""\b(?:app|router|server|api|fastify|route|r)\.(get|post|put|patch|delete)\(\s*["'`](/[^"'`]*)["'`]""", re.I), {".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx"}),
         (re.compile(r"""@\w+\.(get|post|put|patch|delete)\(\s*["'](/[^"']*)["']"""), {".py"}),
         (re.compile(r"""["'`](GET|POST|PUT|PATCH|DELETE) (/[^"'`\s]*)["'`]\s*:"""), {".js", ".ts", ".mjs", ".cjs", ".tsx", ".jsx"})]  # a table of addresses


def forgotten(folder, door):
    """Addresses in the code that change something and that door.json does not mention. It knows the common ways to write them, not all."""
    known, out = door.routes(), {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith("."))
        for name in sorted(files):
            p = Path(root) / name
            kinds = [r for r, ends in FOUND if p.suffix in ends]
            nextjs = re.fullmatch(r"route\.(ts|js|tsx)", name) and "app" in p.relative_to(folder).parts
            if not kinds and not nextjs or p.stat().st_size > 2_000_000 or re.search(r"\.(test|spec)\.|^test_|^conftest\.", name) or not nextjs and {"tests", "__tests__"} & set(p.relative_to(folder).parts):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            hits = [(m[1].upper(), m[2]) for r in kinds for m in r.finditer(text)]
            if nextjs:
                parts = p.relative_to(folder).parts
                path = "/" + "/".join(x for x in parts[parts.index("app") + 1:-1] if not x.startswith("("))
                hits += [(m, path) for m in re.findall(r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE)\b", text)]
            for m, path in hits:
                key = Door.route(f"{m} {path}")
                if key not in known and not any(k[0] == key[0] and k[1].endswith(key[1]) for k in known):
                    out.setdefault(key, f"{m} {path} in {p.relative_to(folder).as_posix()}")
    return [out[k] for k in sorted(out, key=lambda k: (k[1], k[0]))]


def check(plan, folder, mine=False, say=lambda t: None):
    """Starts the app and tries every rule. Returns (results, addresses that were not checked, number of requests)."""
    door = Door(Path(folder) / DOOR, plan)
    with World(plan, door, folder, mine, say) as w:
        try:
            w.run()
        except BaseException:
            sys.stdout.flush()
            raise
    return w.results, [f"{DOOR} does not mention {x}" for x in forgotten(folder, door)] + w.notes, w.count
