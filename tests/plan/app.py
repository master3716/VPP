"""A small app that keeps the rules of main.vpp. LEAK=name makes it break one of them, to see if 'vpp check' notices."""
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LEAK = os.environ.get("LEAK", "")
LEAK2 = os.environ.get("LEAK2", "")  # anyone may make an account, and say that they are an admin
users, tokens, rows = {}, {}, {"projects": {}, "members": {}, "tasks": {}}
PHASES = ("planned", "active", "closed")
users[1] = {"id": 1, "name": "Root", "email": "root@example.com", "password": "root-password", "admin": True}


class No(Exception):
    def __init__(self, status, why):
        self.status, self.why = status, why


def member(me, p):
    return any(m["project"] == p["id"] and m["person"] == me["id"] for m in rows["members"].values())


def form(me):
    return f"form-of-{me['id']}-{me['email']}"


def sees(me, p):
    return LEAK == "outsider" or bool(me) and (p["owner"] == me["id"] or me["admin"] or member(me, p))


def show_project(me, p):
    p = dict(p)
    if not (me and (p["owner"] == me["id"] or me["admin"])) and LEAK != "hidden-field":
        p.pop("budget")
    return p


def show_task(me, t):
    t = dict(t)
    if not me or t["owner"] != me["id"]:
        t.pop("notes")
    return t


def check_project(b):
    if "budget" in b and (type(b["budget"]) not in (int, float) or b["budget"] < 0) and LEAK != "range":
        raise No(400, "bad budget")
    if "phase" in b and b["phase"] not in PHASES and LEAK != "choice":
        raise No(400, "bad phase")


def check_task(b):
    if "points" in b and not (type(b["points"]) is int and 1 <= b["points"] <= 100):
        raise No(400, "bad points")


class App(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def go(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else {}
            me = users.get(tokens.get((self.headers.get("Authorization") or "").removeprefix("Bearer ")))
            out, status = self.route(self.command, self.path.split("/")[1:], body, me), 200
        except No as e:
            out, status = {"error": e.why}, e.status
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    do_GET = do_POST = do_PATCH = do_DELETE = go

    def route(self, method, path, b, me):
        kind, rid = path[0], int(path[1]) if len(path) > 1 and re.fullmatch(r"\d+", path[1]) else None
        if kind == "":
            return {"ok": True}
        if kind == "login":
            u = next((u for u in users.values() if u["email"] == b.get("email") and u["password"] == b.get("password")), None)
            if not u:
                raise No(401, "wrong")
            t = secrets.token_hex(8)
            tokens[t] = u["id"]
            return {"token": t}
        if kind == "accounts":
            if not (me and me["admin"]) and LEAK != "open-sign-up":
                raise No(403, "ask an admin")
            u = {"id": len(users) + 1, "name": b["name"], "email": b["email"], "password": b["password"], "admin": bool((me or LEAK2) and b.get("admin"))}
            users[u["id"]] = u
            return {"id": u["id"]}
        if not me and LEAK != "guest":
            raise No(401, "sign in")
        me = me or {"id": 0, "admin": True}
        if kind == "users":
            if method == "PATCH":
                if rid != me["id"]:
                    raise No(403, "not you")
                users[rid].update({k: v for k, v in b.items() if k in ("name", "email") or k == "admin" and LEAK == "makes-self-admin"})
                return {}
            return [{"id": u["id"], "name": u["name"], **({"email": u["email"]} if u is me or me["admin"] or LEAK == "emails" else {})} for u in users.values()]
        table = rows[kind]
        if method == "POST":
            return self.add(kind, table, b, me)
        if rid is None:
            if kind == "projects":
                return [show_project(me, p) for p in table.values() if sees(me, p) or LEAK == "list"]
            return [show_task(me, t) if kind == "tasks" else t for t in table.values() if sees(me, rows["projects"][t["project"]])]
        x = table.get(rid)
        if not x:
            raise No(404, "nothing here")
        p = x if kind == "projects" else rows["projects"][x["project"]]
        if method == "GET":
            if LEAK == "broken-address":
                raise No(404, "nothing here")
            if not sees(me, p):
                raise No(404, "nothing here")
            return {**show_project(me, x), "form": form(me)} if kind == "projects" else show_task(me, x) if kind == "tasks" else x
        if method == "PATCH":
            return self.change(kind, x, p, b, me)
        mine = p["owner"] == me["id"] or kind == "tasks" and x["owner"] == me["id"]
        if LEAK == "says-no-but-does":
            table.pop(rid)
        if not mine:
            raise No(403, "not yours")
        if kind == "projects":
            if x["phase"] == "closed" and LEAK != "delete-frozen":
                raise No(409, "closed")
            for k in ("tasks", "members"):
                rows[k] = {i: r for i, r in rows[k].items() if r["project"] != rid}
        table.pop(rid, None)
        return {}

    def add(self, kind, table, b, me):
        rid = secrets.randbelow(10**9) + 10**6
        if kind == "projects":
            check_project(b)
            x = {"title": str(b["title"]), "budget": b["budget"], "phase": b.get("phase", "planned"), "version": 1}
        else:
            p = rows["projects"].get(b.get("project"))
            if not p or not sees(me, p):
                raise No(404, "no such project")
            if kind == "members":
                if p["owner"] != me["id"] and LEAK != "anyone-invites":
                    raise No(403, "not your project")
                x = {"project": p["id"], "person": b["person"]}
            else:
                check_task(b)
                x = {"project": p["id"], "title": str(b["title"]), "notes": str(b["notes"]), "points": b["points"], "done": bool(b.get("done"))}
        table[rid] = {"id": rid, "owner": b.get("owner_id", me["id"]) if LEAK == "others-name" else me["id"], **x}
        return {"id": rid}

    def change(self, kind, x, p, b, me):
        if not sees(me, p) and LEAK != "change":
            raise No(404, "nothing here")
        if kind == "members":
            raise No(405, "no")
        if kind == "projects":
            if p["owner"] != me["id"]:
                if LEAK == "pretends":
                    return {"ok": True}
                if LEAK != "change" and not (set(b) == {"phase"} and (me["admin"] or LEAK == "one-field")):
                    raise No(403, "not yours")
            if x["phase"] == "closed" and LEAK != "frozen":
                raise No(409, "closed")
            if os.environ.get("FORMS") and self.headers.get("X-Form") != form(me):  # a token that belongs to one person, as in a form
                raise No(403, "this form is not yours")
            if os.environ.get("VERSIONS") and self.headers.get("If-Match") != str(x["version"]):  # an app that wants to hear which version someone saw
                raise No(412, "someone else changed this project")
            check_project(b)
            x["version"] += 1
        else:
            check_task(b)
        x.update({k: v for k, v in b.items() if k in x and k not in ("id", "owner", "project", "version")})
        return {"ok": True}


ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), App).serve_forever()
