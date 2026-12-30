"""A small PostgreSQL client, so that 'vpp test' needs no library. It speaks only what a test needs: one connection, text values."""
import base64
import hashlib
import hmac
import os
import socket
import struct
import urllib.parse

from .parser import VppError


def quote(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v).upper()
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


class Connection:
    def __init__(self, url):
        u = urllib.parse.urlsplit(url)
        self.user, self.password = urllib.parse.unquote(u.username or "postgres"), urllib.parse.unquote(u.password or "")
        try:
            self.s = socket.create_connection((u.hostname or "127.0.0.1", u.port or 5432), 10)
            self.s.settimeout(60)
        except OSError as e:
            raise VppError(f"cannot reach the database: {e}")
        self.f = self.s.makefile("rb")
        body = struct.pack("!i", 196608) + b"".join(x.encode() + b"\0" for x in ("user", self.user, "database", u.path[1:] or self.user, "client_encoding", "UTF8")) + b"\0"
        self.s.sendall(struct.pack("!i", len(body) + 4) + body)
        self.sign_in()

    def send(self, kind, body):
        self.s.sendall(kind + struct.pack("!i", len(body) + 4) + body)

    def read(self):
        head = self.f.read(5)
        if len(head) < 5:
            raise VppError("the database closed the connection")
        body = self.f.read(struct.unpack("!i", head[1:])[0] - 4)
        if head[:1] == b"E":
            parts = dict((p[:1], p[1:].decode("utf-8", "replace")) for p in body.split(b"\0") if p)
            error = VppError(f"the database says: {parts.get(b'M')}")
            if parts.get(b"S") != "FATAL":
                while self.read()[0] != b"Z":
                    pass
            raise error
        return head[:1], body

    def sign_in(self):
        while True:
            kind, body = self.read()
            if kind == b"Z":
                return
            if kind != b"R":
                continue
            how = struct.unpack("!i", body[:4])[0]
            if how == 3:
                self.send(b"p", self.password.encode() + b"\0")
            elif how == 10:
                self.scram()
            elif how != 0:
                raise VppError("this database wants a sign-in that 'vpp test' does not know", hint="use one with scram-sha-256")

    def scram(self):
        nonce = base64.b64encode(os.urandom(18)).decode()
        first = f"n=,r={nonce}"
        msg = ("n,," + first).encode()
        self.send(b"p", b"SCRAM-SHA-256\0" + struct.pack("!i", len(msg)) + msg)
        server = self.read()[1][4:].decode()
        got = dict(x.split("=", 1) for x in server.split(","))
        if not got["r"].startswith(nonce):
            raise VppError("the database gave a wrong answer while signing in")
        salted = hashlib.pbkdf2_hmac("sha256", self.password.encode(), base64.b64decode(got["s"]), int(got["i"]))
        key = hmac.digest(salted, b"Client Key", "sha256")
        last = f"c=biws,r={got['r']}"
        sign = hmac.digest(hashlib.sha256(key).digest(), f"{first},{server},{last}".encode(), "sha256")
        proof = base64.b64encode(bytes(a ^ b for a, b in zip(key, sign))).decode()
        self.send(b"p", f"{last},p={proof}".encode())
        self.read()

    def run(self, sql):
        """Runs SQL and returns the rows of the last answer, with every value as text or None."""
        self.send(b"Q", sql.encode() + b"\0")
        rows = []
        while True:
            kind, body = self.read()
            if kind == b"T":
                rows = []
            elif kind == b"D":
                n, i, row = struct.unpack("!h", body[:2])[0], 2, []
                for _ in range(n):
                    size = struct.unpack("!i", body[i:i + 4])[0]
                    i += 4
                    row.append(None if size < 0 else body[i:i + size].decode())
                    i += max(size, 0)
                rows.append(row)
            elif kind == b"Z":
                return rows

    def close(self):
        try:
            self.send(b"X", b"")
            self.s.close()
        except OSError:
            pass
