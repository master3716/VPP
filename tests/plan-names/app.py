"""An app where names are addresses: a recipe moves when its title changes, and a token holds the nick of its owner, so a new nick needs a new token.
LEAK=name switches on a mistake."""
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LEAK = os.environ.get("LEAK", "")
people, recipes, remarks = {}, {}, {}
SECRET = secrets.token_hex(8)


class No(Exception):
    pass


class App(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def go(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            nick, _, sign = (self.headers.get("Authorization") or "").partition("/")
            me = people.get(nick) if sign == SECRET else None
            if nick and not me:
                raise No(401, "this token is too old")
            out, status = self.route(self.command, self.path.strip("/").split("/"), json.loads(self.rfile.read(n)) if n else {}, me), 200
        except No as e:
            status, out = e.args[0], {"error": e.args[1]}
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    do_GET = do_POST = do_PUT = do_DELETE = go

    def route(self, method, path, b, me):
        if path == [""]:
            return {}
        if path == ["people"] and method == "POST":
            people[b["nick"]] = {"nick": b["nick"], "about": ""}
            return {"nick": b["nick"], "token": f"{b['nick']}/{SECRET}"}
        if path[0] == "people":
            return people.get(path[1]) or self.none()
        if method != "GET" and not me:
            raise No(401, "sign in")
        if path == ["me"]:
            old = me["nick"]
            me.update({k: v for k, v in b.items() if k in ("nick", "about")})
            people[me["nick"]] = people.pop(old)
            for x in [*recipes.values(), *remarks.values()]:
                x["by"] = me["nick"] if x["by"] == old else x["by"]
            return {**me, "token": f"{me['nick']}/{SECRET}"}
        if path == ["recipes"]:
            if method == "GET":
                return {"recipes": list(recipes.values())}
            if method == "POST" and LEAK == "no-recipes":
                raise No(400, "the kitchen is closed")
            return {"recipe": self.keep({"title": b["title"], "steps": b["steps"], "by": me["nick"]})}
        r = recipes.get(path[1]) or self.none()
        if len(path) == 2:
            if method == "GET":
                return {"recipe": r}
            if r["by"] != me["nick"] and LEAK != {"PUT": "edit", "DELETE": "delete"}[method]:
                raise No(403, "not yours")
            del recipes[r["slug"]]
            return {"recipe": self.keep({**r, **{k: v for k, v in b.items() if k in ("title", "steps")}})} if method == "PUT" else {}
        if method == "GET":
            return {"remarks": [x for x in remarks.values() if x["of"] == r["n"]]}
        if method == "POST":
            x = {"id": len(remarks) + 1, "of": r["n"], "text": b["text"], "by": me["nick"]}
            remarks[x["id"]] = x
            return x
        x = remarks.get(int(path[3])) or self.none()
        if x["by"] != me["nick"] and LEAK != "remark":
            raise No(403, "not yours")
        del remarks[x["id"]]
        return {}

    def keep(self, r):
        r = {"n": secrets.randbelow(10**9), **r, "slug": re.sub(r"\W+", "-", r["title"].lower())}
        recipes[r["slug"]] = r
        return r

    def none(self):
        raise No(404, "it is not here")


ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), App).serve_forever()
