"""Breaks long lines of a V++ script, so that people can read it. Short lines, comments and code samples stay as they are."""
import re
import textwrap

from vpp.app import PROSE
from vpp.parser import Name, VppError, logical_lines, parse_stmt

WIDTH = 100


def quoted(s, indent, prose):
    plain = '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    fits = len(plain) + indent <= WIDTH
    raw = '"""' not in s and not s.endswith('"')
    if prose and raw and not fits:
        lines = textwrap.wrap(s, WIDTH - indent - 6, break_long_words=False, break_on_hyphens=False)
        return '"""' + ("\n" + " " * indent).join(lines) + '"""'
    return plain


def block(s, indent, prose):
    lines = textwrap.wrap(s, WIDTH - indent - 4, break_long_words=False, break_on_hyphens=False) if prose else s.split("\n")
    pad = " " * (indent + 4)
    return '"""\n' + "\n".join((pad + ln).rstrip() for ln in lines) + "\n" + " " * indent + '"""'


def value(v, indent, prose):
    if isinstance(v, str) and not isinstance(v, Name):
        return quoted(v, indent, prose)
    if isinstance(v, Name) and not v.desc:
        return v.text
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError
    return str(v)


def statement(line):
    indent = len(line) - len(line.lstrip())
    toks = logical_lines(line.strip(), "x")[0][2]
    s = parse_stmt(toks, None)
    if s.kwargs:
        raise ValueError
    pad, prose = " " * indent, s.head in PROSE
    if s.head == "text" or (s.head == "code" and ("\n" in s.args[0] or '"' in s.args[0])):
        if len(line) <= WIDTH and "\\" not in line:
            raise ValueError
        if '"""' in s.args[0] or s.args[0] != s.args[0].strip():
            raise ValueError
        out = f"{pad}{s.head}({block(s.args[0], indent, prose)})"
    elif s.head in ("list", "steps"):
        out = f"{pad}{s.head}(\n" + "".join(f"{pad}    {value(a, indent + 4, True)},\n" for a in s.args) + f"{pad})"
    else:
        hang = indent + len(s.head) + 1
        args = [value(a, hang, prose) for a in s.args]
        out = f"{pad}{s.head}({', '.join(args)})"
        if len(out) > WIDTH or "\n" in out:
            out = f"{pad}{s.head}(" + (",\n" + " " * hang).join(args) + ")"
    far = pad + " " * (8 if s.has_block else 4)
    for m in s.mods:
        if m.kwargs:
            raise ValueError
        one = f".{m.name}(" + ", ".join(value(a, 0, False) for a in m.args) + ")"
        if len(s.mods) == 1 and len(one) < 20 or s.head == "code":
            out += one
        elif len(far + one) <= WIDTH:
            out += f"\n{far}{one}"
        else:
            hang = len(far) + len(m.name) + 2
            out += f"\n{far}.{m.name}(" + (",\n" + " " * hang).join(value(a, hang, False) for a in m.args) + ")"
    return out + (":" if s.has_block else "")


def wrap(text):
    out, inside = [], False
    for line in text.splitlines():
        opens = line.count('"""') % 2
        if inside or opens or not line.strip() or line.lstrip().startswith("#"):
            inside = inside != bool(opens)
            out.append(line)
            continue
        if re.match(r"\s*(section|page)\(", line) and out and out[-1].strip() and not out[-1].lstrip().startswith("#") \
                and not re.match(r"\s*with ", out[-1]):
            out.append("")
        if len(line) > WIDTH or (re.match(r"\s*code\(", line) and "\\" in line):
            try:
                line = statement(line)
            except (ValueError, VppError):
                pass
        out.append(line)
    return "\n".join(out) + "\n"
