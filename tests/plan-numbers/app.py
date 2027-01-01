"""An app without one text of its own: only numbers, dates and ids that start at 1. So the same value is often there for another reason.
It answers with pages, and with JSON when JSON=1. LEAK=name switches on a mistake. PRIVATE=1 is for a plan where only the owner sees a booking."""
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

LEAK, JSON, PRIVATE = os.environ.get("LEAK", ""), os.environ.get("JSON"), os.environ.get("PRIVATE")
people, tables = {}, {"rooms": {}, "bookings": {}}
HELP = "<p>A room has 1, 2, 3 or 4 places. A fee is 0 to 9: 0 1 2 3 4 5 6 7 8 9. Open since 2031.</p>"  # every small number is on every page


class App(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def answer(self, status, out, to=None):
        out = (out if isinstance(out, str) else json.dumps(out)).encode()
        self.send_response(status)
        if to:
            self.send_header("Location", to)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def no(self):  # pages say no with 200, as many older apps do
        self.answer(404 if JSON else 200, {"error": "no"} if JSON else HELP + "There is nothing here for you")

    def show(self, kind, me, x, one=False):
        x = {k: v for k, v in x.items() if k != "by"}
        fee = kind == "bookings" and x.pop("fee")
        if kind == "bookings" and (me["chief"] or tables[kind][x["id"]]["by"] is me or LEAK == "fee"):
            x["fee"] = fee
        if JSON:
            out = [{**x, "room": {"id": x["room"], "places": tables["rooms"][x["room"]]["places"]}} if "room" in x else x]
            if LEAK == "loose-fee" and kind == "bookings":
                out.append({"fee": fee})  # next to the booking, without its id
            return out[0] if one and len(out) == 1 else out
        return " ".join(f"<td>{v}</td>" for v in x.values()) + (f"<!-- {fee} -->" if LEAK == "loose-fee" and kind == "bookings" else "")

    def go(self):
        d = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()).items()}
        me = people.get(self.headers.get("Authorization"))
        kind, rid = (*self.path.strip("/").split("/"), None)[:2]
        if kind == "join":
            token = secrets.token_hex(8)
            people[token] = {"email": d["email"], "chief": False}
            return self.answer(200, {"token": token})
        if kind == "librarian":
            next(p for p in people.values() if p["email"] == d["email"])["chief"] = True
            return self.answer(200, {})
        if kind not in tables:
            return self.answer(200, "Hello")
        if not me and (kind == "bookings" or self.command != "GET"):
            return self.answer(401, "sign in")
        me, table = me or {"chief": False}, tables[kind]
        x = table.get(int(rid)) if rid else None
        if self.command == "GET":
            mine = [x for x in table.values() if kind == "rooms" or not PRIVATE or x["by"] is me or LEAK == "list"]
            if rid:
                return self.answer(200, self.show(kind, me, x, True) if JSON else HELP + self.show(kind, me, x)) if x in mine or x and LEAK == "page" else self.no()
            rows = [self.show(kind, me, x) for x in mine]
            return self.answer(200, [y for r in rows for y in r] if JSON else HELP + "".join(f"<tr>{r}</tr>" for r in rows))
        if rid and (not x or x["by"] is not me and LEAK != {"DELETE": "delete"}.get(self.command, "change")):
            return self.no()
        if self.command == "DELETE":
            del table[x["id"]]
            return self.answer(200, {} if JSON else HELP)
        if any(k in d and not (re.fullmatch(r"-?\d+", d[k]) and low <= int(d[k]) <= high) and LEAK != "range" for k, low, high in (("places", 1, 4), ("seats", 1, 4), ("fee", 0, 9))):
            return self.answer(400, "a wrong number")
        new = {k: v if k == "day" else int(v) for k, v in d.items() if k in ("places", "room", "day", "seats", "fee")}
        if x:
            x.update(new)
        else:
            x = {"id": max([0, *table]) + 1, "by": me, **new}
            table[x["id"]] = x
        self.answer(200 if rid else 303, {} if JSON else HELP, None if rid else f"/{kind}/{x['id']}")
    do_GET = do_POST = do_DELETE = go


ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), App).serve_forever()
