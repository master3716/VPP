"""What the AI is asked for in a terminal app: .does(), .edit() and widget() under 'with tui:'."""
import json
import re

from . import parts, resolve
from .resolve import CANNOT, CODE_SCHEMA, Request

RESERVED = "a d e j k q t ? / [ ] < > , . + - = space and the digits"
TAKEN = set("adejkqt?/[]<>,.+-= 123456789")
ROWS = {"table", "cards", "board", "ranking"}

API = """What you can use, with use crate::engine::*; :
- type Record = serde_json::Map<String, Value>, one saved row. It has "id" (a number) and the fields. Empty is Value::Null. Read it
  with r.get("due").and_then(Value::as_str) and the like, and never assume a type. Value and json! are there.
- Theme {{ text, muted, primary, on_primary, accent, danger, border, background: Color, shape: Shape {{ round, thick, upper, lower, roomy: bool }} }}. Both are Copy.
- From ratatui 0.29: Style, Color, Modifier, Line, Span, Rect, Buffer, Layout, Constraint, Alignment. NaiveDateTime from chrono.
  crate::engine::* brings all of these except Layout's Flex and the widgets of ratatui, such as ratatui::widgets::Paragraph.
- wrap(line, width) -> Vec<Line<'static>> breaks a line between words. plain(&Value) -> String. show(&Value) -> String.
Colors come only from the theme. Never let color alone carry a meaning: add a word or a sign too. It must work at 40 columns."""

RULES = """- Return a complete Rust module. Use only crate::engine, ratatui, serde_json, chrono::{{Datelike, Duration, NaiveDate, NaiveDateTime, NaiveTime, Timelike}} and std::{{cmp, collections, fmt, iter}}.
- No unsafe, no macros of your own, no attributes except #[derive(...)], no files, processes, threads, network or printing.
- It must never panic: no unwrap, expect, panic or indexing that can fail, no subtraction that can go below zero in unsigned numbers,
  and no division by zero. A parameter that you do not need starts with an underscore. Draw only with .render(area, buf) of ratatui widgets, inside area.
- It runs many times a second, so keep it light. Whatever is shown depends only on what the function is given, and on what a widget remembers.
- Do what the sentence asks for and nothing more. Put any decision you had to make in "notes", in one or two sentences.
- If this cannot do all of it, do not do a part of it. """ + CANNOT

DOES = """You are part of the compiler of V++, a programming language. Someone added a wish to one part of a terminal app, made with Rust and ratatui.
Write a small Rust module that makes the wish true.

The V++ line: {line}
The wish: {word}

The compiler draws the part itself. Your module can have these, and only the ones the wish needs, spelled exactly like this:

    pub fn theme(t: Theme) -> Theme                       // other colors or another shape for this part
    pub fn above(a: &Around) -> Vec<Line<'static>>        // lines over the part
    pub fn below(a: &Around) -> Vec<Line<'static>>        // lines under the part
{change}    pub fn key(key: char, row: Option<&Record>, a: &Around) -> Vec<Act>   // answers keys, while the keyboard is on this part
    pub const KEYS: &str = "p raise priority";            // needed with key: what the help line says

- Around has rows: Vec<&Record> ({rows}), now: NaiveDateTime, width: u16 and theme: Theme.
  a.all("Name") -> &[Record] gives every saved row of some data.
{changes}- Act is Set("field", Value) and Delete for the chosen row, Add("Data", Record), Go("screen title") and Say(String), a message in the
  bottom line. Return vec![] for keys that you do not use. Delete asks the person first. Values are checked like typed ones.
  These keys are taken: {reserved}.

The data in this app:
{data}

""" + API + """

Rules:
""" + RULES

CHANGE = """    pub fn change(row: &Record, now: NaiveDateTime, theme: &Theme) -> Change   // runs for every row
"""
CHANGES = """- Change {{ hide: bool, color: Option<Color>, badge: Option<String>, text: Vec<(&'static str, String)> }}. Start from Change::default().
  hide leaves the row out, color is for the whole row, badge is a small label behind the title, and text shows other words in a field.
"""

CX = """- cx: &Cx has data: &[Data], rows: &[Vec<Record>] (one list for each data, in the order below), theme, align, now: NaiveDateTime,
  on: bool (the keyboard is on this part), at: usize (the chosen row) and column: usize (the chosen lane or leaderboard).
- cx.frame(title: String) -> Block, cx.rich(&str) -> Line, which reads **bold**, `code` and [links](to), cx.strong(Color) -> Style, cx.bold(Style) -> Style,
  cx.badge(&str) -> Span, cx.case(&str) -> String, cx.cell(&Field, &Record) -> String, cx.output(command) -> String
- Data {{ name, title, fields: &[Field] }}, data.field("name") -> &Field. Field {{ name, label, kind: Kind, optional, choices, initial }}, field.keys()"""

EDIT = """You are part of the compiler of V++, a programming language. Someone wants a change inside a ready-made part of a terminal app, made with Rust
and ratatui. You get the code that draws that part. Return the whole module with the change made.

The V++ line: {line}
The change: {word}

THE CODE OF THE PART:
<<<
{source}
>>>
The part is described by {item}
Now it is {height} tall.

The data in this app:
{data}

""" + API + """
""" + CX + """
- cx.visible(item) -> Vec<&Record> gives the rows of a table or cards, cx.change(&Record) -> Change what a .does() on the line changes in one,
  and cx.value(&Field, &Record, &Change, is_title) -> Line a field with that change in it. Keep using them where the code does.

Rules:
- Keep: pub fn draw(cx: &Cx, item: &Item, area: Rect, buf: &mut Buffer). Keep everything that the change does not mention as it is.
- If the height has to change, add: pub fn height(cx: &Cx, item: &Item, width: u16) -> u16. 0 takes the room that is left.
- You change what is shown. What keys do, and what is saved, stays the same: that cannot be done here, but .does() can add keys.
""" + RULES

WIDGET = """You are part of the compiler of V++, a programming language. Write one part of a terminal app, in Rust with ratatui.

The V++ line: {line}
What it must be: {word}

    pub struct Widget {{ ... }}                    // what it remembers while the app runs
    impl Widget {{ pub fn new() -> Self {{ ... }} }}
    impl Part for Widget {{
        fn height(&self, width: u16) -> u16;       // 0 takes the room that is left
        fn draw(&self, cx: &Cx, area: Rect, buf: &mut Buffer);
        fn tick(&mut self, now: NaiveDateTime);    // only if it keeps time. Runs 4 times a second, before draw and before each key
        fn key(&mut self, key: KeyCode) -> bool;   // only if it answers keys. Returns true for a key that it used
    }}

- height, draw and key get no time of their own, except cx.now in draw. A timer, a clock or a calendar remembers what tick gives it.
- Your struct is called Widget, so write use ratatui::widgets::Widget as _; for .render(). KeyCode comes from crate::engine.
- It gets keys while the keyboard is on it. Tab always leaves it. Do not use keys that it does not need, so that q still quits.
  Show which keys it takes, when cx.on is true.

The data in this app:
{data}

""" + API + """
""" + CX + """

Rules:
""" + RULES


def describe(app):
    out = []
    for m in app.models.values():
        if any(f.type == "password" for f in m.fields):
            continue
        out.append(f"{m.name}: " + "; ".join(f"{x.name} ({'one of ' + ', '.join(x.options) if x.options else 'id of a ' + x.type if x.type in app.models else 'text such as 2026-12-31' if x.type == 'date' else 'text such as 2026-12-31 18:30' if x.type == 'time' else x.kind}"
                                             f"{', or null' if x.optional else ''})" for x in m.fields))
    return "\n".join(out) or "none"


def common(code):
    """Reasons to refuse any code for a terminal app before it is compiled."""
    bare = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', " ", code, flags=re.S)
    bare = re.sub(r"#\[derive\([\w\s,]*\)\]", " ", bare)
    bad = [f"the code may not use {m[0]!r}" for m in [re.search(resolve.BANNED_RUST + r"|\b(?:print|println|eprint|eprintln|dbg|panic|todo|unimplemented|unreachable|assert|macro_rules)!|\.(?:unwrap|expect)\(|\bcrate::(?!engine\b)|\bsuper::|\bstatic\b", re.sub(r"&?'static", " ", bare))] if m]
    other = {x for x in re.findall(r"\bstd::(\w+|\{)", bare)} - {"cmp", "collections", "fmt", "iter"}
    other |= {x for x in re.findall(r"^\s*(?:pub )?use (\w+)", bare, re.M)} - {"crate", "ratatui", "serde_json", "chrono", "std"}
    if other:
        bad.append(f"the code may not use {', '.join(sorted(other))}")
    if "chrono::Local" in bare or "chrono::Utc" in bare or re.search(r"use chrono::[^;]*\b(Local|Utc)\b", bare):
        bad.append("take the time from now, not from chrono")
    if bare.count("{") != bare.count("}"):
        bad.append("the braces in the code do not match")
    return bad


def request(kind, shown, s, word, loc, prompt, context, check):
    r = Request(kind, word, loc, prompt, CODE_SCHEMA, json.dumps(context))
    r.problems = lambda code: common(code) + check(code)
    r.shown = shown
    return r


def does(app, s, line):
    word, loc, rows = s.said("does").args[0], s.said("does").loc, s.head in ROWS
    data = describe(app)

    def check(code):
        names, bad = resolve.rust_names(code), []
        if not names or set(names) - {"theme", "above", "below", "key", "KEYS"} - ({"change"} if rows else set()):
            bad.append("make only theme, above, below, " + ("change, " if rows else "") + "key and KEYS public, and at least one of them")
        if ("key" in names) != ("KEYS" in names):
            bad.append("key and KEYS belong together")
        if "key" in names:
            taken = {a or b for a, b in re.findall(r"'(.)'\s*(?:=>|\||if\b)|==\s*'(.)'", code)} & TAKEN
            if taken:
                bad.append(f"the key {sorted(taken)[0]!r} is taken")
        return bad
    return request("tui-does", ".does()", s, word, loc, DOES.format(
        line=line + ".does(...)", word=word, data=data, reserved=RESERVED, change=CHANGE if rows else "", changes=CHANGES.format() if rows else "",
        rows="the rows that this part shows now" if rows else "always empty here"), [line, data], check)


def edit(app, s, line):
    word, loc, data = s.said("edit").args[0], s.said("edit").loc, describe(app)
    source, item, high = parts.terminal(s.head)

    def check(code):
        names = resolve.rust_names(code)
        return [] if "draw" in names and not set(names) - {"draw", "height"} else ["make draw public, and nothing else except height"]
    r = request("tui-edit", ".edit()", s, word, loc, EDIT.format(line=line + ".edit(...)", word=word, source=source, item=item, height=high, data=data),
                [line, data], check)
    return resolve.from_source(r, source, [line, data, source])


def widget(app, s):
    word, data = s.args[0], describe(app)

    def check(code):
        ok = re.search(r"\bpub struct Widget\b", code) and re.search(r"\bimpl Part for Widget\b", code) and re.search(r"\bpub fn new\(\) -> (Self|Widget)\b", code)
        return [] if ok else ["it needs pub struct Widget, pub fn new() -> Self and impl Part for Widget"]
    return request("tui-widget", "widget()", s, word, s.loc, WIDGET.format(line=f"widget({json.dumps(word, ensure_ascii=False)})", word=word, data=data), [data], check)
