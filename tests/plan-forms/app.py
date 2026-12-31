"""An app of the older kind: pages, forms, cookies, redirects and a token in every form. LEAK=name switches on a mistake."""
import html
import os
import re
import secrets
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

LEAK = os.environ.get("LEAK", "")
people, visits, tools, asks = {}, {}, {}, {}
if sys.argv[1:2] == ["keeper"]:  # the command that makes someone a keeper, for the running app
    with open("keepers.txt", "a", encoding="utf-8") as f:
        f.write(sys.argv[2] + "\n")
    sys.exit()


class Go(Exception):
    def __init__(self, status, text="", to=None):
        self.status, self.text, self.to = status, text, to


def keeper(me):
    try:
        with open("keepers.txt", encoding="utf-8") as f:
            return bool(me) and me["email"] in f.read().split("\n")
    except OSError:
        return False


class App(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def handle_all(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        self.key = c["visit"].value if "visit" in c and c["visit"].value in visits else secrets.token_hex(8)
        visit = visits.setdefault(self.key, {"token": secrets.token_hex(8), "me": None})
        try:
            data = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(), keep_blank_values=True).items()}
            if self.command == "POST" and data.get("token") != visit["token"]:
                raise Go(403, "This form is too old")
            text = self.page(self.command, self.path.strip("/").split("/"), data, visit, people.get(visit["me"]))
            status, to = 200, None
        except Go as e:
            text, status, to = e.text, e.status, e.to
        out = f"<!doctype html><title>Lending</title><body>{text}</body>".encode()
        self.send_response(status)
        self.send_header("Set-Cookie", f"visit={self.key}; HttpOnly; Path=/")
        if to:
            self.send_header("Location", to)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    do_GET = do_POST = handle_all

    def page(self, method, path, d, visit, me):
        token = f'<input type="hidden" name="token" value="{visit["token"]}">'
        if path == ["join"]:
            if method == "GET":
                return f"<form method=post>{token}<input name=email><input name=password type=password></form>"
            if any(p["email"] == d["email"] for p in people.values()):
                raise Go(200, "That address is taken")
            pid = len(people) + 1
            people[pid] = {"id": pid, "email": d["email"], "password": d["password"]}
            visit["me"] = pid
            raise Go(303, to="/")
        if path == [""]:
            return "<ul>" + "".join(f'<li><a href="/tools/{t["id"]}">{html.escape(t["name"])}</a></li>' for t in tools.values()) + "</ul>"
        if path[0] == "tools" and method == "GET":
            t = tools.get(int(path[1])) or self.none()
            mine = [a for a in asks.values() if a["tool"] == t["id"] and me and (me["id"] in (a["by"], t["by"]) or LEAK == "others-requests")]
            comment = "".join(f"<!-- {html.escape(a['message'])} -->" for a in asks.values() if a["tool"] == t["id"]) if LEAK == "in-a-comment" else ""
            return (f"<h1>{html.escape(t['name'])}</h1><p>{html.escape(t['about'])}</p><b>{t['price']}</b> <i>{t['state']}</i>{comment}"
                    + "".join(f'<p class="ask" data-id="{a["id"]}">{html.escape(a["message"])}</p>' for a in mine))
        if method != "POST":
            self.none()
        if not me:
            raise Go(302, to="/join")
        if path == ["tools"]:
            tid = secrets.randbelow(10**7) + 10**6
            tools[tid] = {"id": tid, "by": me["id"], "name": "", "about": "", "price": 0, "state": "free", **self.tool(d)}
            raise Go(303, to=f"/tools/{tid}")
        if path == ["requests"]:
            t = tools.get(int(d["tool"])) or self.none()
            aid = secrets.randbelow(10**7) + 10**6
            asks[aid] = {"id": aid, "tool": t["id"], "by": me["id"], "message": d["message"]}
            raise Go(303, to=f"/tools/{t['id']}#request-{aid}")
        if path[0] == "requests" and path[2:] == ["delete"]:
            a = asks.get(int(path[1])) or self.none()
            if a["by"] != me["id"]:
                raise Go(200, "You cannot do this")  # says no with 200, as many older apps do
            del asks[a["id"]]
            raise Go(303, to="/")
        t = tools.get(int(path[1])) or self.none()
        if path[2:] == ["delete"]:
            if t["by"] != me["id"] and LEAK != "delete":
                raise Go(200, "You cannot do this")
            del tools[t["id"]]
            raise Go(303, to="/")
        if t["by"] != me["id"] and not keeper(me) and LEAK != "edit":
            raise Go(200, "You cannot do this")
        t.update(self.tool(d))
        raise Go(303, to=f"/tools/{t['id']}")

    def tool(self, d):
        out = {k: d[k] for k in ("name", "about", "state") if k in d}
        if out.get("state", "free") not in ("free", "lent"):
            raise Go(200, "Choose free or lent")
        if "price" in d:
            if not re.fullmatch(r"-?\d+(\.\d+)?", d["price"]) or float(d["price"]) < 0 and LEAK != "price":
                raise Go(200, "The price is wrong")
            out["price"] = d["price"]
        return out

    def none(self):
        raise Go(404, "It is not here")


ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), App).serve_forever()
