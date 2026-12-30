"""The source of the ready-made parts, for .edit(): the AI gets the real code of one part and returns a changed copy."""
import re
from functools import lru_cache
from pathlib import Path

RUNTIME = Path(__file__).parent / "runtime"
# Parts that are made of several functions. The rest of what they use is imported.
WITH = {"AuthForm": ("FormBox", "Input"), "DataForm": ("FormBox", "Input"), "RouteForm": ("FormBox", "Input"),
        "Rows": ("Cell", "DeleteButton"), "Ranking": ("Standings",)}
WEB = {"section": "Section", "card": "Card", "details": "Details", "row": "RowBox", "column": "Column", "grid": "Grid", "hero": "Hero",
       "tabs": "Tabs", "heading": "Heading", "subheading": "Heading", "text": "Text", "badge": "Badge", "list": "List", "steps": "List",
       "code": "Code", "note": "Note", "quote": "Quote", "image": "Picture", "link": "Link", "static-table": "StaticTable",
       "icon-button": "Button", "table": "Rows", "cards": "Rows", "board": "Board", "ranking": "Ranking", "people": "People",
       "stat": "Stat", "chart": "Chart", "progress": "Progress", "calendar": "Calendar"}


def component(s):
    """The name of the React component that draws an element."""
    w = str(s.args[0]) if s.args else ""
    if s.head == "button":
        return "Button" if isinstance(s.args[0], str) else {"login": "SignInButton", "logout": "SignOut"}.get(w, "Button")
    if s.head == "form":
        return "RouteForm" if isinstance(s.args[0], str) else "AuthForm" if w in ("login", "register") else "DataForm"
    return WEB[s.head]


@lru_cache
def library():
    """Every top-level name in lib.tsx: name -> (kind, code)."""
    text = (RUNTIME / "web/src/lib.tsx").read_text(encoding="utf-8")
    found = list(re.finditer(r"^(?:/\*\*[^\n]*\*/\n)?export (?:async )?(function|const|type|interface|class) (\w+)", text, re.M))
    ends = [m.start() for m in found[1:]] + [len(text)]
    out = {}
    for m, end in zip(found, ends):
        code = re.sub(r"\n+(//[^\n]*\n*)+$", "\n", text[m.start():end])  # comments that belong to what follows
        out[m[2]] = (m[1], code.strip() + "\n")
    return out


@lru_cache
def web(name):
    """One part as a module of its own, ready to be changed."""
    lib = library()
    mine = [name, *WITH.get(name, ())]
    code = "\n".join(lib[n][1] if n == name else lib[n][1].replace("export ", "", 1) for n in mine)
    bare = re.sub(r'"[^"\n]*"', '""', code)
    need = []
    for n, (kind, _) in lib.items():
        if n in mine:
            continue
        pattern = rf"<{n}\b|\b{n}\(" if kind in ("function", "const", "class") and n[0].isupper() else rf"(?<![\w.$/-]){n}\b(?!\s*:)" if n[0].islower() else rf"[:&|<(,] ?{n}\b|\bas {n}\b"
        if re.search(pattern, bare):
            need.append(f"type {n}" if kind in ("type", "interface") else n)
    hooks = [h for h in ("Fragment", "useCallback", "useContext", "useEffect", "useId", "useMemo", "useRef", "useState") if re.search(rf"\b{h}\b", code)]
    hooks += [f"type {t}" for t in ("FormEvent", "ReactNode") if re.search(rf"\b{t}\b", code)]
    head = (f'import {{ {", ".join(hooks)} }} from "react";\n' if hooks else "") + (f'import {{ {", ".join(sorted(need))} }} from "../lib";\n' if need else "")
    return (head + "\n" if head else "") + code


def calls(code):
    """The addresses that code asks the server for, as written. An api that is not called right there counts as '?'."""
    code = re.sub(r'^import [^;]*;', "", code, flags=re.M)
    found = set()
    for m in re.finditer(r"(?<![\w./$])(?:api|useApi)\b(?!\s*:)", code):
        i = m.end()
        if code[i:i + 1] == "<":
            depth = 0
            while i < len(code):
                depth += (code[i] == "<") - (code[i] == ">" and code[i - 1] != "=")
                i += 1
                if not depth:
                    break
        if code[i:i + 1] != "(":
            found.add("?")
            continue
        start, depth, quote = i + 1, 0, ""
        for i in range(start, len(code)):
            c = code[i]
            if quote:
                quote = "" if c == quote and code[i - 1] != "\\" else quote
            elif c in "\"'`":
                quote = c
            elif c in "([{":
                depth += 1
            elif c in ")]}" and depth:
                depth -= 1
            elif c in "),":
                break
        found.add(re.sub(r"\s+", "", code[start:i]))
    return found


TUI = {"static-table": ("lines", "Lines"), "steps": ("list", "List"), "divider": ("divider", "Divider")}


def terminal(head):
    """The same for a terminal app: (the function that draws a part, its Item, how tall it is)."""
    name, item = TUI.get(head, (head, head.title()))
    code = (RUNTIME / "tui/src/parts.rs").read_text(encoding="utf-8")
    engine = (RUNTIME / "tui/src/engine.rs").read_text(encoding="utf-8")
    body = re.search(rf"^pub fn {name}\(.*?^}}\n", code, re.M | re.S)[0].replace(f"pub fn {name}(", "pub fn draw(", 1)
    high = re.search(rf"^        ((?:Item::\w+[^|=]*\| )*Item::{item}\b[^=]*) => (.*),$", code, re.M)
    want = re.search(rf"^    ({item}\b.*?),$", engine, re.M)[1]
    return head_of(code) + body, f"Item::{want}", f"{high[2]} lines" if high else "as tall as the room that is left"


def head_of(code):
    return re.search(r"^use ratatui.*?^};\n\nuse crate::engine::\*;\n", code, re.M | re.S)[0] + "\n"
