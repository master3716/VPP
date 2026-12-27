"""A list to choose from: arrow keys to move, typing to search, Enter to choose. Works on Windows, Mac and Linux."""
import os
import shutil
import sys

from .parser import VppError

ROWS = 10


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def line(what):
    if not interactive():
        raise VppError(f"{what.lower()} is missing", hint="run this in a terminal, or give it on the command line")
    try:
        got = input(f"{what}: ").strip()
    except (EOFError, KeyboardInterrupt):
        raise VppError("nothing was chosen")
    if not got:
        raise VppError("nothing was chosen")
    return got


def matches(options, text):
    words = text.lower().split()
    return [o for o in options if all(w in o.lower() for w in words)] if words else list(options)


def step(options, text, at, key):
    """One key press. Returns (text, at, chosen)."""
    found = matches(options, text)
    if key == "up":
        at = (at - 1) % max(1, len(found))
    elif key == "down":
        at = (at + 1) % max(1, len(found))
    elif key == "enter":
        return text, at, found[at] if found else None
    elif key == "back":
        text, at = text[:-1], 0
    elif len(key) == 1 and key.isprintable():
        text, at = text + key, 0
    return text, at, None


def _keys_windows():
    import msvcrt
    while True:
        c = msvcrt.getwch()
        if c in "\x00\xe0":
            yield {"H": "up", "P": "down"}.get(msvcrt.getwch(), "")
        else:
            yield {"\r": "enter", "\x08": "back", "\x1b": "quit", "\x03": "quit"}.get(c, c)


def _keys_unix():
    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        new = termios.tcgetattr(fd)
        new[3] &= ~termios.ISIG  # Ctrl+C arrives as a key, so the terminal is always put back
        termios.tcsetattr(fd, termios.TCSADRAIN, new)
        while True:
            c = os.read(fd, 1)
            if c == b"\x1b":
                rest = os.read(fd, 2) if select.select([fd], [], [], 0.05)[0] else b""
                yield {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down", b"": "quit"}.get(rest, "")
                continue
            while c and c[0] >= 0xC0 and len(c) < (2 if c[0] < 0xE0 else 3 if c[0] < 0xF0 else 4):
                c += os.read(fd, 1)
            if not c:
                yield "quit"
            yield {b"\r": "enter", b"\n": "enter", b"\x7f": "back", b"\x08": "back", b"\x03": "quit", b"\x04": "quit"}.get(c, c.decode(errors="ignore"))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def choose(title, options):
    if not interactive():
        raise VppError(f"{title[:-1] if title.endswith('?') else title}: this needs a terminal",
                       hint="give the choice on the command line, such as: vpp compiler agent claude --model claude-opus-5-6")
    if os.name == "nt":
        os.system("")  # turns on colors in older Windows terminals
    text, at, drawn = "", 0, 0
    purple, dim, off = "\x1b[38;5;141m", "\x1b[2m", "\x1b[0m"
    keys = _keys_windows() if os.name == "nt" else _keys_unix()
    try:
        while True:
            found = matches(options, text)
            top = min(max(0, at - ROWS + 1), max(0, len(found) - ROWS))
            wide = shutil.get_terminal_size().columns - 4
            out = [f"{purple}{title}{off}", f"  Search: {text}_"]
            out += [(f"{purple}> {o[:wide]}{off}" if i == at else f"  {o[:wide]}") for i, o in list(enumerate(found))[top:top + ROWS]]
            out += [f"{dim}  Nothing matches{off}"] * (not found)
            out += [f"{dim}  {len(found)} of {len(options)}   up/down move   Enter choose   Esc cancel{off}"]
            sys.stdout.write((f"\x1b[{drawn}A" if drawn else "") + "".join(f"\r\x1b[K{ln}\n" for ln in out) + "\x1b[J")
            sys.stdout.flush()
            drawn = len(out)
            key = next(keys)
            if key == "quit":
                raise VppError("nothing was chosen")
            text, at, chosen = step(options, text, at, key)
            if chosen is not None:
                shown = " ".join(chosen.split())
                sys.stdout.write(f"\x1b[{drawn}A\x1b[J{title} {purple}{shown}{off}\n")
                return chosen
    finally:
        keys.close()
