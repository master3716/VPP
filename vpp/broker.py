"""A small message queue for 'vpp run' and 'vpp test', so that nobody has to install RabbitMQ to try an app.

It speaks the part of AMQP 0-9-1 that the generated server uses: durable queues, confirmed messages, acknowledgements,
and a dead-letter queue. In production the app uses a real RabbitMQ, which this does not replace.
"""
import collections
import json
import os
import socket
import struct
import threading
from pathlib import Path

END = b"\xce"


def short(s):
    b = s.encode()
    return bytes([len(b)]) + b


def long(b):
    return struct.pack("!I", len(b)) + b


class Reader:
    def __init__(self, data):
        self.d, self.i = data, 0

    def take(self, n):
        out = self.d[self.i:self.i + n]
        if len(out) < n:
            raise ValueError("short frame")
        self.i += n
        return out

    def num(self, kind):
        return struct.unpack("!" + kind, self.take(struct.calcsize("!" + kind)))[0]

    def short(self):
        return self.take(self.num("B")).decode()

    def table(self):
        r, out = Reader(self.take(self.num("I"))), {}
        while r.i < len(r.d):
            name = r.short()
            out[name] = r.value()
        return out

    def value(self):
        t = self.take(1)
        if t == b"S":
            return self.take(self.num("I")).decode("utf-8", "replace")
        if t == b"F":
            return self.table()
        if t == b"A":
            r, out = Reader(self.take(self.num("I"))), []
            while r.i < len(r.d):
                out.append(r.value())
            return out
        if t == b"V":
            return None
        return self.num({b"t": "?", b"b": "b", b"B": "B", b"s": "h", b"u": "H", b"I": "i", b"i": "I", b"l": "q", b"L": "Q", b"f": "f", b"d": "d", b"T": "Q"}[t])


class Queue:
    def __init__(self):
        self.waiting, self.dead = collections.deque(), None  # each message: (headers, body)


class Broker:
    """Every queue, behind one lock. With a file, messages that nobody handled yet are kept for the next start."""

    def __init__(self, keep=None):
        self.queues, self.readers, self.lock, self.keep = {}, [], threading.RLock(), Path(keep) if keep else None
        self.ends = set()
        if self.keep and self.keep.exists():
            try:
                for name, (dead, waiting) in json.loads(self.keep.read_text(encoding="utf-8")).items():
                    q = self.queues[name] = Queue()
                    q.dead = dead
                    q.waiting.extend((bytes.fromhex(h), bytes.fromhex(b)) for h, b in waiting)
            except (ValueError, TypeError):
                pass
        self.s = socket.create_server(("127.0.0.1", 0))
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                s, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=Client(self, s).run, daemon=True).start()

    def push(self):
        """Gives waiting messages to whoever listens. The caller holds the lock."""
        moved = True
        while moved:
            moved = False
            for r in list(self.readers):
                q = self.queues.get(r.queue)
                if q and q.waiting and (not r.prefetch or len(r.open) < r.prefetch):
                    r.give(q.waiting.popleft())
                    self.readers.remove(r)  # take turns
                    self.readers.append(r)
                    moved = True

    def purge(self):
        with self.lock:
            for q in self.queues.values():
                q.waiting.clear()

    def busy(self):
        """Whether a message still waits, or is being handled."""
        with self.lock:
            heard = {r.queue for r in self.readers}
            return any(q.waiting for n, q in self.queues.items() if n in heard) or any(r.open for r in self.readers)

    def stop(self):
        try:
            self.s.close()
        except OSError:
            pass
        with self.lock:
            for r in list(self.readers):
                r.back()
            if self.keep:
                text = json.dumps({n: [q.dead, [(h.hex(), b.hex()) for h, b in q.waiting]] for n, q in self.queues.items()})
                self.keep.parent.mkdir(parents=True, exist_ok=True)
                self.keep.with_suffix(".new").write_text(text, encoding="utf-8")
                os.replace(self.keep.with_suffix(".new"), self.keep)


class Listener:
    def __init__(self, client, channel, queue, tag, prefetch):
        self.client, self.channel, self.queue, self.tag, self.prefetch = client, channel, queue, tag, prefetch
        self.open = {}

    def give(self, message):
        head, body = message
        n = self.client.tags[self.channel] = self.client.tags.get(self.channel, 0) + 1
        self.open[n] = message
        self.client.content(self.channel, 60, 60, short(self.tag) + struct.pack("!QB", n, 0) + short("") + short(self.queue), head, body)

    def back(self):
        q = self.client.broker.queues.get(self.queue)
        for n in sorted(self.open, reverse=True):
            q.waiting.appendleft(self.open[n])
        self.open = {}


class Client:
    def __init__(self, broker, s):
        self.broker, self.s, self.out = broker, s, threading.Lock()
        self.tags, self.sent, self.half, self.prefetch = {}, {}, {}, {}

    def frame(self, kind, channel, body):
        return struct.pack("!BHI", kind, channel, len(body)) + body + END

    def write(self, data):
        try:
            with self.out:
                self.s.sendall(data)
        except OSError:
            pass  # the reading side notices and cleans up

    def method(self, channel, c, m, args=b""):
        self.write(self.frame(1, channel, struct.pack("!HH", c, m) + args))

    def content(self, channel, c, m, args, head, body):
        data = self.frame(1, channel, struct.pack("!HH", c, m) + args) + self.frame(2, channel, struct.pack("!HHQ", 60, 0, len(body)) + head)
        for i in range(0, len(body), 100_000):
            data += self.frame(3, channel, body[i:i + 100_000])
        self.write(data)

    def run(self):
        f = self.s.makefile("rb")
        try:
            if f.read(8) != b"AMQP\0\0\x09\x01":
                return
            self.method(0, 10, 10, b"\0\x09" + long(b"") + long(b"PLAIN AMQPLAIN") + long(b"en_US"))
            while True:
                head = f.read(7)
                if len(head) < 7:
                    return
                kind, channel, size = struct.unpack("!BHI", head)
                body = f.read(size)
                if f.read(1) != END:
                    return
                if kind == 1:
                    r = Reader(body)
                    if self.handle(channel, (r.num("H"), r.num("H")), r) is False:
                        return
                elif kind == 2:
                    self.half[channel][1:] = [struct.unpack("!Q", body[4:12])[0], body[12:], b""]
                    self.whole(channel)
                elif kind == 3:
                    self.half[channel][3] += body
                    self.whole(channel)
        except (OSError, ValueError, KeyError, IndexError):
            pass
        finally:
            with self.broker.lock:
                self.drop(lambda r: True)
                self.broker.push()
            self.s.close()

    def drop(self, which):
        for r in [r for r in self.broker.readers if r.client is self and which(r)]:
            r.back()
            self.broker.readers.remove(r)

    def whole(self, channel):
        queue, size, head, body = self.half[channel]
        if len(body) < size:
            return
        del self.half[channel]
        with self.broker.lock:
            q = self.broker.queues.get(queue)
            if q:
                q.waiting.append((head, body))
            if channel in self.sent:
                self.sent[channel] += 1
                self.method(channel, 60, 80, struct.pack("!QB", self.sent[channel], 0))
            self.broker.push()

    def handle(self, ch, what, r):
        b = self.broker
        if what == (10, 11):  # any name and password will do: it only listens on this computer
            self.method(0, 10, 30, struct.pack("!HIH", 2047, 131072, 0))
        elif what == (10, 40):
            self.method(0, 10, 41, short(""))
        elif what == (10, 50):
            self.method(0, 10, 51)
            return False
        elif what == (20, 10):
            self.method(ch, 20, 11, long(b""))
        elif what == (20, 40):
            with b.lock:
                self.drop(lambda x: x.channel == ch)
                b.push()
            self.method(ch, 20, 41)
        elif what == (50, 10):
            r.num("H")
            name = r.short()
            r.num("B")
            args = r.table()
            with b.lock:
                q = b.queues.setdefault(name, Queue())
                q.dead = args.get("x-dead-letter-routing-key") or q.dead
                self.method(ch, 50, 11, short(name) + struct.pack("!II", len(q.waiting), 0))
        elif what == (60, 10):
            r.num("I")
            self.prefetch[ch] = r.num("H")
            self.method(ch, 60, 11)
        elif what == (60, 20):
            r.num("H")
            queue, tag = r.short(), r.short()
            with b.lock:
                tag = tag or f"reader-{id(self)}-{ch}-{len(b.readers)}"
                self.method(ch, 60, 21, short(tag))
                b.readers.append(Listener(self, ch, queue, tag, self.prefetch.get(ch, 0)))
                b.push()
        elif what == (60, 40):
            r.num("H")
            r.short()
            self.half[ch] = [r.short(), 0, b"", b""]
        elif what in ((60, 80), (60, 90), (60, 120)):
            n, flags = r.num("Q"), r.num("B")
            many, again = what != (60, 90) and flags & 1, flags & (1 if what == (60, 90) else 2)
            with b.lock:
                for x in b.readers:
                    if x.client is self and x.channel == ch:
                        for k in [k for k in x.open if k == n or many and (k < n or n == 0)]:
                            message = x.open.pop(k)
                            q = b.queues[x.queue]
                            if what != (60, 80):
                                if again:
                                    q.waiting.appendleft(message)
                                elif q.dead in b.queues:
                                    b.queues[q.dead].waiting.append(message)
                b.push()
        elif what == (85, 10):
            self.sent[ch] = 0
            self.method(ch, 85, 11)


def start(keep):
    """Returns (address, the broker)."""
    b = Broker(keep)
    return f"amqp://app:local-only@127.0.0.1:{b.port}/%2f", b
