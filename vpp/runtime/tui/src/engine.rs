//! Layout, scrolling, focus, keys and saving. Fixed code that ships with the V++ compiler. parts.rs draws the parts.
#![allow(dead_code)]
use std::{
    cell::RefCell,
    io,
    path::PathBuf,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
    time::Duration,
};

pub use chrono::NaiveDateTime;
pub use ratatui::{
    buffer::Buffer,
    crossterm::event::KeyCode,
    layout::{Alignment, Constraint, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
};
use ratatui::{
    crossterm::event::{self, Event, KeyEvent, KeyEventKind, KeyModifiers},
    layout::Flex,
    widgets::{Block, BorderType, Padding, Paragraph, Tabs, Widget as _},
    Frame,
};
pub use serde_json::{json, Map, Value};

use crate::{parts, remote::Remote};

pub type Record = Map<String, Value>;

#[derive(Clone, Copy, PartialEq)]
pub enum Kind { Text, Long, Int, Number, Bool, Date, Time, Email, Url, File, Choice, Link(usize), /** What is in it: text, int, number, email, url, date or choice. */ List(&'static str) }

pub struct Field {
    pub name: &'static str,
    pub label: &'static str,
    pub kind: Kind,
    pub optional: bool,
    pub choices: &'static [&'static str],
    pub initial: &'static str,
}
impl Field {
    pub fn keys(&self) -> &'static [&'static str] { if self.kind == Kind::Bool { &["true", "false"] } else { self.choices } }
}
pub struct Data { pub name: &'static str, pub title: &'static str, pub fields: &'static [Field] }
impl Data {
    pub fn field(&self, name: &str) -> &'static Field { self.fields.iter().find(|f| f.name == name).expect("checked by the compiler") }
}

pub type Filter = &'static [(&'static str, &'static str)];
#[derive(Clone, Copy)]
pub enum Go { Nowhere, Screen(usize), Open(&'static str), Run(&'static str) }

pub enum Item {
    Row(&'static [Item]),
    Column(&'static [Item]),
    Grid(usize, &'static [Item]),
    Card(&'static str, &'static [Item]),
    Tabs { id: usize, tabs: &'static [(&'static str, &'static [Item])] },
    Details { id: usize, title: &'static str, items: &'static [Item] },
    Hero { title: &'static str, text: &'static str, items: &'static [Item] },
    Heading(&'static str),
    Subheading(&'static str),
    Text(&'static str),
    List { items: &'static [&'static str], steps: bool },
    Code { code: &'static str, title: &'static str },
    Note { text: &'static str, kind: &'static str },
    Quote { text: &'static str, by: &'static str },
    Badge(&'static str),
    Divider,
    Lines { head: &'static [&'static str], rows: &'static [&'static [&'static str]] },
    Button { id: usize, text: &'static str, go: Go },
    Link { id: usize, text: &'static str, go: Go },
    Form { id: usize, data: usize },
    Table { id: usize, data: usize, columns: &'static [&'static str], sort: &'static str, desc: bool, filter: Filter },
    Cards { id: usize, data: usize, columns: &'static [&'static str], sort: &'static str, desc: bool, filter: Filter },
    Board { id: usize, data: usize, by: &'static str, filter: Filter },
    Ranking { id: usize, data: usize, by: &'static str, of: &'static str },
    Stat { label: &'static str, data: usize, filter: Filter },
    Gauge { label: &'static str, data: usize, filter: Filter },
    Chart { data: usize, by: &'static str },
    Command { title: &'static str, run: &'static str, seconds: u64 },
    Widget { id: usize, make: fn() -> Box<dyn Part> },
    /// What .style(), .align(), .does() and .edit() add to a part.
    With { shape: Option<Shape>, align: Option<Alignment>, wish: Option<&'static Wish>, edit: Option<&'static Edit>, item: &'static Item },
}
pub struct Screen { pub title: &'static str, pub items: &'static [Item] }
#[derive(Clone, Copy)]
pub struct Shape { pub round: bool, pub thick: bool, pub upper: bool, pub lower: bool, pub roomy: bool }
#[derive(Clone, Copy)]
pub struct Theme { pub text: Color, pub muted: Color, pub primary: Color, pub on_primary: Color, pub accent: Color, pub danger: Color, pub border: Color, pub background: Color, pub shape: Shape }
/// Where the rows are, when they are not in a file on this computer.
pub struct Server { pub address: &'static str, pub login: bool, pub apis: &'static [&'static str] }
pub struct Spec { pub name: &'static str, pub file: &'static str, pub server: Option<Server>, pub side: bool, pub theme: Theme, pub other: Option<Theme>, pub parts: usize, pub data: &'static [Data], pub screens: &'static [Screen] }

// ---- what the AI writes for .does(), .edit() and widget() ----
/// What a wish changes in one row. Nothing by default.
pub struct Change { pub hide: bool, pub color: Option<Color>, pub badge: Option<String>, pub text: Vec<(&'static str, String)> }
impl Default for Change { fn default() -> Self { Change { hide: false, color: None, badge: None, text: vec![] } } }
impl Change {
    pub fn words(&self, field: &str) -> Option<String> { self.text.iter().find(|(f, _)| *f == field).map(|(_, t)| t.clone()) }
}
/// What a wish knows while it draws or answers a key.
pub struct Around<'a> { pub rows: Vec<&'a Record>, pub now: NaiveDateTime, pub width: u16, pub theme: Theme, all: &'a [Vec<Record>], data: &'static [Data] }
impl<'a> Around<'a> {
    /// Every saved row of some data, by its name in the script.
    pub fn all(&self, name: &str) -> &'a [Record] { self.data.iter().position(|d| d.name == name).map(|i| self.all[i].as_slice()).unwrap_or_default() }
}
/// What a key does. The engine checks it like something typed in a form.
pub enum Act { Set(&'static str, Value), Add(&'static str, Record), Delete, Go(&'static str), Say(String) }
type Lines = fn(&Around) -> Vec<Line<'static>>;
pub struct Wish {
    pub theme: Option<fn(Theme) -> Theme>,
    pub above: Option<Lines>,
    pub below: Option<Lines>,
    pub change: Option<fn(&Record, NaiveDateTime, &Theme) -> Change>,
    pub key: Option<fn(char, Option<&Record>, &Around) -> Vec<Act>>,
    pub keys: &'static str,
}
pub type Draw = fn(&Cx, &Item, Rect, &mut Buffer);
pub struct Edit { pub draw: Draw, pub height: Option<fn(&Cx, &Item, u16) -> u16> }
/// A part of your own, made with widget("...").
pub trait Part {
    fn height(&self, width: u16) -> u16;
    fn draw(&self, cx: &Cx, area: Rect, buf: &mut Buffer);
    /// Runs before every drawing and before every key, for parts that keep time.
    fn tick(&mut self, _now: NaiveDateTime) {}
    /// Returns true if it used the key.
    fn key(&mut self, _key: KeyCode) -> bool { false }
}

// ---- what a part can use while it draws ----
pub struct Form { pub data: usize, pub id: Option<u64>, pub values: Vec<String>, pub at: usize, pub error: String, place: Option<usize> }
pub struct Cx<'a> {
    pub data: &'static [Data],
    pub rows: &'a [Vec<Record>],
    pub theme: Theme,
    pub align: Alignment,
    pub now: NaiveDateTime,
    pub find: &'a str,
    /// The keyboard is on this part.
    pub on: bool,
    /// The chosen row, and the chosen lane or leaderboard.
    pub at: usize,
    pub column: usize,
    pub form: Option<&'a Form>,
    outputs: &'a [(&'static str, Arc<Mutex<String>>)],
    wish: Option<&'static Wish>,
}

pub fn show(v: &Value) -> String {
    match v { Value::Null => String::new(), Value::String(s) => s.clone(), Value::Bool(b) => if *b { "[x]" } else { "[ ]" }.into(),
        Value::Array(a) => a.iter().map(show).collect::<Vec<_>>().join(", "), v => v.to_string() }
}
pub fn plain(v: &Value) -> String {
    // A value with a comma in it gets quotes, so that editing a row does not cut it in two.
    if let Value::Array(a) = v { return a.iter().map(show).map(|s| if s.contains([',', '"']) { format!("\"{}\"", s.replace('"', "\"\"")) } else { s }).collect::<Vec<_>>().join(", "); }
     if let Value::Bool(b) = v { b.to_string() } else { show(v) } }
pub fn hits(r: &Record, filter: &[(&str, &str)]) -> bool { filter.iter().all(|(k, v)| r.get(*k).map(plain).as_deref() == Some(*v)) }

/// Breaks a line between words, so that it fits. Its colors stay.
pub fn wrap(line: Line, width: u16) -> Vec<Line<'static>> {
    let (width, style) = (width.max(1) as usize, line.style);
    let (mut out, mut now, mut used): (Vec<Line>, Vec<Span>, usize) = (vec![], vec![], 0);
    for span in line.spans {
        for word in span.content.split_inclusive(' ') {
            let mut word = Span::styled(word.to_string(), span.style);
            while word.width() > width {  // longer than a whole line
                if used > 0 { out.push(Line::from(std::mem::take(&mut now))); used = 0; }
                let mut cut = String::new();
                for c in word.content.chars() { if Span::raw(format!("{cut}{c}")).width() > width { break; } cut.push(c); }
                if cut.is_empty() { break; }
                let rest = word.content[cut.len()..].to_string();
                out.push(Line::from(Span::styled(cut, span.style)));
                word = Span::styled(rest, span.style);
            }
            if used + Span::raw(word.content.trim_end().to_string()).width() > width && used > 0 { out.push(Line::from(std::mem::take(&mut now))); used = 0; }
            used += word.width();
            now.push(word);
        }
    }
    if !now.is_empty() || out.is_empty() { out.push(Line::from(now)); }
    out.into_iter().map(|l| l.style(style)).collect()
}

impl<'a> Cx<'a> {
    pub fn case(&self, s: &str) -> String { let t = self.theme.shape; if t.upper { s.to_uppercase() } else if t.lower { s.to_lowercase() } else { s.to_string() } }
    pub fn bold(&self, s: Style) -> Style { s.add_modifier(Modifier::BOLD) }
    pub fn strong(&self, c: Color) -> Style { self.bold(Style::new().fg(c)) }
    pub fn badge(&self, text: &str) -> Span<'static> { Span::styled(format!(" {text} "), self.bold(Style::new().fg(self.theme.background).bg(self.theme.accent))) }
    pub fn nothing(&self) -> Line<'static> { Line::styled(if self.find.is_empty() { " Nothing here yet. Press a to add one." } else { " Nothing matches." }, Style::new().fg(self.theme.muted)) }
    pub fn output(&self, run: &str) -> String { self.outputs.iter().find(|(r, _)| *r == run).and_then(|(_, s)| s.lock().ok().map(|s| s.clone())).unwrap_or_default() }

    /// The box around a part. It lights up while the keyboard is on the part.
    pub fn frame(&self, title: String) -> Block<'static> {
        let t = &self.theme;
        let line = if t.shape.thick { BorderType::Thick } else if t.shape.round { BorderType::Rounded } else { BorderType::Plain };
        Block::bordered().title(title).border_type(line).border_style(Style::new().fg(if self.on { t.primary } else { t.border })).title_style(self.strong(t.text))
    }

    /// Text with **bold**, `code` and [links](https://example.com).
    pub fn rich(&self, text: &str) -> Line<'static> {
        let (mut spans, mut rest) = (vec![], text);
        while let Some(i) = rest.find(['*', '`', '[']) {
            let after = &rest[i..];
            let (found, n) = if let Some(end) = after.strip_prefix("**").and_then(|t| t.find("**")) {
                (Some(Span::styled(after[2..2 + end].to_string(), Style::new().add_modifier(Modifier::BOLD))), end + 4)
            } else if let Some(end) = after.strip_prefix('`').and_then(|t| t.find('`')) {
                (Some(Span::styled(after[1..1 + end].to_string(), Style::new().fg(self.theme.accent))), end + 2)
            } else if let Some((words, to)) = after.strip_prefix('[').and_then(|t| t.split_once("](")).and_then(|(w, t)| t.split_once(')').map(|(a, _)| (w, a))) {
                (Some(Span::styled(format!("{words} ({to})"), Style::new().fg(self.theme.primary))), words.len() + to.len() + 4)
            } else { (None, after.chars().next().map_or(1, char::len_utf8)) };
            if i > 0 { spans.push(Span::raw(rest[..i].to_string())); }
            spans.push(found.unwrap_or_else(|| Span::raw(after[..n].to_string())));
            rest = &rest[i + n..];
        }
        if !rest.is_empty() { spans.push(Span::raw(rest.to_string())); }
        Line::from(spans)
    }

    pub fn cell(&self, f: &Field, r: &Record) -> String { cell(self.data, self.rows, f, r) }
    pub fn change(&self, r: &Record) -> Change { self.wish.and_then(|w| w.change).map(|f| f(r, self.now, &self.theme)).unwrap_or_default() }

    /// One field of a row the way a table shows it, with what a wish changed. The badge goes behind the title.
    pub fn value(&self, f: &Field, r: &Record, change: &Change, title: bool) -> Line<'static> {
        let mut line = Line::raw(change.words(f.name).unwrap_or_else(|| self.cell(f, r)));
        if let (true, Some(b)) = (title, &change.badge) { line.spans.push(Span::raw(" ")); line.spans.push(self.badge(b)); }
        line
    }

    /// The rows of a table or cards, in order, without what is searched away, filtered or hidden.
    pub fn visible(&self, item: &Item) -> Vec<&'a Record> {
        let (data, sort, desc, filter) = match item {
            Item::Table { data, sort, desc, filter, .. } | Item::Cards { data, sort, desc, filter, .. } => (*data, *sort, *desc, *filter),
            Item::Board { data, filter, .. } => (*data, "", true, *filter),
            _ => return vec![],
        };
        self.sorted(data, sort, desc, filter)
    }
    fn sorted(&self, data: usize, sort: &str, desc: bool, filter: &[(&str, &str)]) -> Vec<&'a Record> {
        let d = &self.data[data];
        let find = self.find.to_lowercase();
        let mut v: Vec<&'a Record> = self.rows[data].iter()
            .filter(|r| hits(r, filter) && (find.is_empty() || d.fields.iter().any(|f| self.cell(f, r).to_lowercase().contains(&find))) && !self.change(r).hide).collect();
        let field = d.fields.iter().find(|f| f.name == sort);
        v.sort_by(|a, b| {
            let get = |r: &Record| r.get(sort).cloned().unwrap_or(Value::Null);
            let o = match field {
                None => a["id"].as_u64().cmp(&b["id"].as_u64()),
                Some(f) if f.kind == Kind::Choice => {
                    let at = |r: &Record| f.choices.iter().position(|c| get(r) == *c);
                    at(a).cmp(&at(b))
                }
                Some(_) => {
                    let (x, y) = (get(a), get(b));
                    match (x.as_f64(), y.as_f64()) {
                        (Some(x), Some(y)) => x.total_cmp(&y),
                        // Empty values go last in both directions.
                        _ => match (x.is_null(), y.is_null()) {
                            (true, false) => return std::cmp::Ordering::Greater,
                            (false, true) => return std::cmp::Ordering::Less,
                            _ => plain(&x).to_lowercase().cmp(&plain(&y).to_lowercase()),
                        },
                    }
                }
            };
            if desc { o.reverse() } else { o }
        });
        v
    }
    /// The cards in one column of a board.
    pub fn lane(&self, item: &Item, column: usize) -> Vec<&'a Record> {
        let Item::Board { data, by, .. } = item else { return vec![] };
        let Some(want) = self.data[*data].field(by).choices.get(column) else { return vec![] };
        self.visible(item).into_iter().filter(|r| r.get(*by).map(plain).as_deref() == Some(*want)).collect()
    }
    /// The leaderboards of a ranking: the id and the title of each linked row.
    pub fn groups(&self, item: &Item) -> Vec<(u64, String)> {
        let Item::Ranking { data, of, .. } = item else { return vec![] };
        let Kind::Link(to) = self.data[*data].field(of).kind else { return vec![] };
        self.rows[to].iter().filter_map(|r| Some((r["id"].as_u64()?, self.cell(self.data[to].field(self.data[to].title), r)))).collect()
    }
    /// The rows of one leaderboard, best first.
    pub fn standings(&self, item: &Item, group: u64) -> Vec<&'a Record> {
        let Item::Ranking { data, by, of, .. } = item else { return vec![] };
        self.sorted(*data, by, true, &[]).into_iter().filter(|r| r.get(*of).and_then(Value::as_u64) == Some(group)).collect()
    }
    /// The lines of a form, with the field that is being filled in.
    pub fn fields(&self, data: usize, form: Option<&Form>) -> Vec<Line<'static>> {
        let t = &self.theme;
        self.data[data].fields.iter().enumerate().map(|(i, x)| {
            let on = form.is_some_and(|f| f.at == i);
            let raw = form.map(|f| f.values[i].as_str()).unwrap_or(x.initial);
            let value = match x.kind {
                Kind::Bool => if raw == "true" { "[x]".into() } else { "[ ]".into() },
                Kind::File => raw.split_once('/').map_or(raw, |(_, name)| name).to_string(),
                Kind::Choice => format!("< {} >", if raw.is_empty() { "none" } else { raw }),
                Kind::Link(o) => format!("< {} >", self.rows[o].iter().find(|r| plain(&r["id"]) == *raw).map(|r| self.cell(self.data[o].field(self.data[o].title), r)).unwrap_or("none".into())),
                _ => format!("{raw}{}", if on { "_" } else { "" }),
            };
            let hint = if !raw.is_empty() { String::new() } else { match x.kind {
                Kind::Date => " YYYY-MM-DD".into(), Kind::Time => " YYYY-MM-DD HH:MM".into(),
                Kind::List("choice") => format!(" {}", x.choices.join(", ")), Kind::List("int" | "number") => " 1, 2, 3".into(),
                Kind::List("date") => " YYYY-MM-DD, YYYY-MM-DD".into(), Kind::List(_) => " one, two, three".into(), _ => String::new(),
            } };
            let style = if on { self.strong(t.primary) } else { Style::new().fg(t.muted) };
            Line::from(vec![Span::styled(format!("{}{:<16}", if on { "> " } else { "  " }, x.label), style), Span::raw(value), Span::styled(hint, Style::new().fg(t.muted))])
        }).collect()
    }
}

fn cell(data: &[Data], rows: &[Vec<Record>], f: &Field, r: &Record) -> String {
    let v = r.get(f.name).unwrap_or(&Value::Null);
    match f.kind {
        Kind::Link(d) => rows[d].iter().find(|x| x["id"] == *v).map(|x| { let t = &data[d]; show(x.get(t.title).unwrap_or(&Value::Null)) }).unwrap_or_default(),
        Kind::File => show(v).split_once('/').map(|(_, name)| name.to_string()).unwrap_or_default(),
        _ => show(v),
    }
}

// ---- the app ----
struct SignIn { email: String, password: String, second: bool, error: String }
enum Mode { SignIn(SignIn), Look, Find, Edit(Form), Delete(usize, u64), Help, Output(&'static str, Arc<Mutex<Option<String>>>, u16) }
#[derive(Clone, Copy, Default)]
struct At { row: usize, column: usize, open: bool }
/// A part the keyboard can be on.
#[derive(Clone)]
struct Spot { id: usize, item: &'static Item, wishes: Vec<&'static Wish>, own: Option<&'static Wish> }
/// What a part gets from the parts around it.
#[derive(Clone, Copy)]
struct Env { theme: Theme, align: Alignment, wish: Option<&'static Wish>, edit: Option<&'static Edit> }

struct App {
    spec: &'static Spec,
    path: PathBuf,
    remote: Option<Remote>,
    rows: Vec<Vec<Record>>,
    next: u64,
    screen: usize,
    focus: usize,
    at: Vec<At>,
    widgets: Vec<Option<RefCell<Box<dyn Part>>>>,
    find: String,
    mode: Mode,
    message: String,
    outputs: Vec<(&'static str, Arc<Mutex<String>>)>,
    scroll: u16,
    follow: bool,
    other: bool,
}

pub fn data_dir() -> PathBuf {
    let var = |n: &str| std::env::var_os(n).filter(|v| !v.is_empty()).map(PathBuf::from);
    var("VPP_DATA").or_else(|| var("APPDATA")).or_else(|| var("XDG_DATA_HOME"))
        .or_else(|| var("HOME").map(|h| h.join(".local/share"))).unwrap_or_else(|| PathBuf::from("."))
}

fn load(spec: &Spec, path: &PathBuf) -> io::Result<(Vec<Vec<Record>>, u64)> {
    let empty = (spec.data.iter().map(|_| vec![]).collect(), 1);
    let text = match std::fs::read_to_string(path) {
        Ok(t) => t,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(empty),
        Err(e) => return Err(e),
    };
    let bad = || io::Error::new(io::ErrorKind::InvalidData, format!("{} is damaged. Fix or move it, then start again", path.display()));
    let v: Value = serde_json::from_str(&text).map_err(|_| bad())?;
    let next = v["next"].as_u64().ok_or_else(bad)?;
    let rows = spec.data.iter().map(|d| {
        v["rows"][d.name].as_array().map(|a| a.iter().filter_map(|r| r.as_object().cloned()).collect()).unwrap_or_default()
    }).collect();
    Ok((rows, next))
}

fn inside(item: &'static Item) -> Vec<&'static [Item]> {
    match item {
        Item::Row(x) | Item::Column(x) | Item::Grid(_, x) | Item::Card(_, x) | Item::Details { items: x, .. } | Item::Hero { items: x, .. } => vec![x],
        Item::Tabs { tabs, .. } => tabs.iter().map(|(_, x)| *x).collect(),
        Item::With { item, .. } => vec![std::slice::from_ref(item)],
        _ => vec![],
    }
}
fn walk(items: &'static [Item], f: &mut dyn FnMut(&'static Item)) {
    for i in items { f(i); for x in inside(i) { walk(x, f); } }
}
fn shell(run: &str) -> String {
    let mut c = if cfg!(windows) { let mut c = Command::new("cmd"); c.args(["/C", run]); c } else { let mut c = Command::new("sh"); c.args(["-c", run]); c };
    match c.stdin(Stdio::null()).output() {
        Ok(o) => {
            let mut t = String::from_utf8_lossy(&o.stdout).into_owned();
            if !o.status.success() { t.push_str(&String::from_utf8_lossy(&o.stderr)); }
            // Control characters would break the screen.
            t.replace('\t', "    ").chars().filter(|c| *c == '\n' || !c.is_control()).collect()
        }
        Err(e) => format!("could not run: {e}"),
    }
}

/// Opens an address in the browser. The address is a plain argument, never a line for a shell.
fn open(address: &str) -> bool {
    let (program, first): (&str, &[&str]) = if cfg!(windows) { ("rundll32", &["url.dll,FileProtocolHandler"]) } else if cfg!(target_os = "macos") { ("open", &[]) } else { ("xdg-open", &[]) };
    Command::new(program).args(first).arg(address).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().is_ok()
}

pub fn run(spec: &'static Spec) -> io::Result<()> {
    let path = data_dir().join(spec.file);
    let remote = Remote::new(spec);
    let (rows, next) = if remote.is_some() { (spec.data.iter().map(|_| vec![]).collect(), 1) } else { load(spec, &path)? };
    let mut found: Vec<(&'static str, u64)> = vec![];
    let mut widgets: Vec<Option<RefCell<Box<dyn Part>>>> = (0..spec.parts).map(|_| None).collect();
    for s in spec.screens {
        walk(s.items, &mut |i| match i {
            Item::Command { run, seconds, .. } if !found.iter().any(|(r, _)| r == run) => found.push((*run, *seconds)),
            Item::Widget { id, make } => widgets[*id] = Some(RefCell::new(make())),
            _ => {}
        });
    }
    let outputs = found.into_iter().map(|(run, seconds)| {
        let slot = Arc::new(Mutex::new("…".to_string()));
        let out = slot.clone();
        std::thread::spawn(move || loop {
            let t = shell(run);
            if let Ok(mut s) = out.lock() { *s = t; }
            std::thread::sleep(Duration::from_secs(seconds));
        });
        (run, slot)
    }).collect();
    let mut app = App { spec, path, remote, rows, next, screen: 0, focus: 0, at: vec![At::default(); spec.parts], widgets, find: String::new(), mode: Mode::Look, message: String::new(), outputs, scroll: 0, follow: true, other: false };
    app.enter(0);
    let mut term = ratatui::init();
    let result = loop {
        app.sync();
        let now = chrono::Local::now().naive_local();
        for w in app.widgets.iter().flatten() { w.borrow_mut().tick(now); }
        if let Err(e) = term.draw(|f| app.draw(f)) { break Err(e); }
        match event::poll(Duration::from_millis(250)) {
            Ok(false) => continue,
            Ok(true) => {}
            Err(e) => break Err(e),
        }
        match event::read() {
            Ok(Event::Key(k)) if k.kind != KeyEventKind::Release => if app.key(k) { break Ok(()); },
            Ok(_) => {}
            Err(e) => break Err(e),
        }
    };
    ratatui::restore();
    result
}

impl App {
    fn theme(&self) -> Theme { if self.other { self.spec.other.unwrap_or(self.spec.theme) } else { self.spec.theme } }
    fn env(&self) -> Env { Env { theme: self.theme(), align: Alignment::Left, wish: None, edit: None } }
    fn cx(&self, env: &Env, id: Option<usize>) -> Cx<'_> {
        let at = id.map(|i| self.at[i]).unwrap_or_default();
        let form = if let Mode::Edit(f) = &self.mode { Some(f).filter(|f| f.place.is_some() && f.place == id) } else { None };
        Cx { data: self.spec.data, rows: &self.rows, theme: env.theme, align: env.align, now: chrono::Local::now().naive_local(), find: &self.find,
            on: id.is_some() && self.spot().is_some_and(|s| Some(s.id) == id), at: at.row, column: at.column, form, outputs: &self.outputs, wish: env.wish }
    }
    fn around(&self, env: &Env, item: &Item, width: u16) -> Around<'_> {
        let cx = self.cx(env, id_of(item));
        let rows = match item { Item::Ranking { .. } => cx.groups(item).get(cx.column).map(|(g, _)| cx.standings(item, *g)).unwrap_or_default(), _ => cx.visible(item) };
        Around { rows, now: cx.now, width, theme: env.theme, all: &self.rows, data: self.spec.data }
    }

    /// What the keyboard can be on in this screen, from top to bottom.
    fn spots(&self) -> Vec<Spot> {
        fn go(app: &App, items: &'static [Item], wishes: &[&'static Wish], own: Option<&'static Wish>, out: &mut Vec<Spot>) {
            for item in items {
                if let Item::With { wish, item, .. } = item {
                    let mut all = wishes.to_vec();
                    all.extend(wish.iter());
                    go(app, std::slice::from_ref(item), &all, *wish, out);
                    continue;
                }
                if let Some(id) = id_of(item) { out.push(Spot { id, item, wishes: wishes.to_vec(), own }); }
                match item {
                    Item::Tabs { id, tabs } => go(app, tabs[app.at[*id].column].1, wishes, None, out),
                    Item::Details { id, items, .. } => if app.at[*id].open { go(app, items, wishes, None, out) },
                    _ => for x in inside(item) { go(app, x, wishes, None, out) },
                }
            }
        }
        let mut out = vec![];
        go(self, self.spec.screens[self.screen].items, &[], None, &mut out);
        out
    }
    fn spot(&self) -> Option<Spot> { let v = self.spots(); let n = v.len().checked_sub(1)?; v.into_iter().nth(self.focus.min(n)) }

    fn enter(&mut self, n: usize) { self.screen = n; self.focus = 0; self.scroll = 0; self.follow = true; self.find.clear(); self.message.clear(); }

    /// Takes over what the server sent, and asks for a sign-in when it wants one.
    fn sync(&mut self) {
        let Some(r) = &mut self.remote else { return };
        match r.fresh() {
            Some(Ok(rows)) => { self.rows = rows; if self.message.starts_with("Cannot reach") { self.message.clear(); } }
            Some(Err(e)) => self.message = e,
            None => {}
        }
        if r.needs_sign_in() && !matches!(self.mode, Mode::SignIn(_)) {
            self.rows.iter_mut().for_each(Vec::clear);
            self.mode = Mode::SignIn(SignIn { email: String::new(), password: String::new(), second: false, error: String::new() });
        }
    }
    /// Keeps a row, here or on the server. Every change goes through here.
    fn put(&mut self, data: usize, id: Option<u64>, mut row: Record) -> Result<(), String> {
        if let Some(r) = &mut self.remote { row = r.put(data, id, &row)?; }
        else { row.insert("id".into(), json!(id.unwrap_or(self.next))); if id.is_none() { self.next += 1; } }
        match self.rows[data].iter_mut().find(|r| r["id"] == row["id"]) { Some(r) => *r = row, None => self.rows[data].push(row) }
        self.save();
        Ok(())
    }

    fn save(&mut self) {
        if self.remote.is_some() { return; }
        let rows: Map<String, Value> = self.spec.data.iter().zip(&self.rows).map(|(d, r)| (d.name.to_string(), json!(r))).collect();
        let text = serde_json::to_string_pretty(&json!({ "next": self.next, "rows": rows })).unwrap_or_default();
        let go = || -> io::Result<()> {
            if let Some(p) = self.path.parent() { std::fs::create_dir_all(p)?; }
            // Write to a second file first, so a crash cannot leave half a file.
            let tmp = self.path.with_extension("tmp");
            std::fs::write(&tmp, text)?;
            std::fs::rename(&tmp, &self.path)
        };
        if let Err(e) = go() { self.message = format!("Could not save: {e}"); }
    }

    /// The row that the keyboard is on.
    fn current(&self) -> Option<(usize, u64)> {
        let s = self.spot()?;
        let env = Env { wish: s.own, ..self.env() };
        let (cx, data) = (self.cx(&env, Some(s.id)), data_of(s.item)?);
        let rows = match s.item {
            Item::Board { .. } => cx.lane(s.item, cx.column),
            Item::Ranking { .. } => { let (g, _) = cx.groups(s.item).into_iter().nth(cx.column)?; cx.standings(s.item, g) }
            _ => cx.visible(s.item),
        };
        Some((data, rows.get(cx.at.min(rows.len().checked_sub(1)?))?["id"].as_u64()?))
    }
    fn many(&self, s: &Spot) -> usize {
        let env = Env { wish: s.own, ..self.env() };
        let cx = self.cx(&env, Some(s.id));
        match s.item {
            Item::Board { .. } => cx.lane(s.item, cx.column).len(),
            Item::Ranking { .. } => cx.groups(s.item).get(cx.column).map(|(g, _)| cx.standings(s.item, *g).len()).unwrap_or(0),
            _ => cx.visible(s.item).len(),
        }
    }

    fn open(&mut self, data: usize, id: Option<u64>, preset: &[(&str, String)], place: Option<usize>) {
        let d = &self.spec.data[data];
        let row = id.and_then(|id| self.rows[data].iter().find(|r| r["id"] == id));
        let values = d.fields.iter().map(|f| match row {
            Some(r) => plain(&r.get(f.name).cloned().unwrap_or(Value::Null)),
            None => preset.iter().find(|(n, _)| *n == f.name).map(|(_, v)| v.clone()).unwrap_or(f.initial.to_string()),
        }).collect();
        self.mode = Mode::Edit(Form { data, id, values, at: 0, error: String::new(), place });
        self.follow = true;
    }

    fn parse(&self, f: &Field, s: &str) -> Result<Value, String> {
        let t = s.trim();
        if f.kind == Kind::Bool { return Ok(json!(t == "true")); }
        if let Kind::List(item) = f.kind { return self.parse_list(f, item, t); }
        if t.is_empty() { return if f.optional { Ok(Value::Null) } else { Err(format!("{} is required", f.label)) }; }
        let no = |what: &str| Err(format!("{} must be {what}", f.label));
        match f.kind {
            Kind::Int => t.parse::<i64>().map(|n| json!(n)).or_else(|_| no("a whole number")),
            Kind::Number => match t.parse::<f64>() { Ok(n) if n.is_finite() => Ok(json!(n)), _ => no("a number") },
            Kind::Date => if chrono::NaiveDate::parse_from_str(t, "%Y-%m-%d").is_ok() { Ok(json!(t)) } else { no("a date such as 2027-01-31") },
            Kind::Time => if chrono::NaiveDateTime::parse_from_str(t, "%Y-%m-%d %H:%M").is_ok() { Ok(json!(t)) } else { no("a time such as 2027-01-31 18:30") },
            Kind::Email => if t.contains('@') && !t.contains(' ') { Ok(json!(t)) } else { no("an email address") },
            Kind::Url => if t.starts_with("http://") || t.starts_with("https://") { Ok(json!(t)) } else { no("a web address") },
            Kind::File => Ok(json!(t)),
            Kind::Link(_) => t.parse::<u64>().map(|n| json!(n)).or_else(|_| no("one of the rows")),
            _ => Ok(json!(t)),
        }
    }

    /// one, two, "three, with a comma"
    fn parse_list(&self, f: &Field, item: &str, text: &str) -> Result<Value, String> {
        let (mut parts, mut now, mut quoted) = (vec![], String::new(), false);
        let mut chars = text.chars().peekable();
        while let Some(c) = chars.next() {
            match c {
                '"' if quoted && chars.peek() == Some(&'"') => { chars.next(); now.push('"'); }
                '"' => quoted = !quoted,
                ',' if !quoted => parts.push(std::mem::take(&mut now)),
                c => now.push(c),
            }
        }
        parts.push(now);
        let one = Field { name: f.name, label: f.label, kind: match item { "int" => Kind::Int, "number" => Kind::Number, "email" => Kind::Email, "url" => Kind::Url, "date" => Kind::Date, _ => Kind::Text }, optional: true, choices: f.choices, initial: "" };
        let mut out: Vec<Value> = vec![];
        for p in parts.iter().map(|p| p.trim()).filter(|p| !p.is_empty()) {
            if item == "choice" && !f.choices.contains(&p) { return Err(format!("{}: pick from {}", f.label, f.choices.join(", "))); }
            let v = self.parse(&one, p)?;
            if item != "choice" || !out.contains(&v) { out.push(v); }
        }
        Ok(Value::Array(out))
    }

    fn submit(&mut self) {
        let Mode::Edit(form) = &self.mode else { return };
        let (data, id) = (form.data, form.id);
        let mut row = Record::new();
        for (i, f) in self.spec.data[data].fields.iter().enumerate() {
            match self.parse(f, &form.values[i]) {
                Ok(v) => { row.insert(f.name.into(), v); }
                Err(e) => { if let Mode::Edit(form) = &mut self.mode { form.error = e; form.at = i; } return; }
            }
        }
        if let Err(e) = self.put(data, id, row) {
            if let Mode::Edit(form) = &mut self.mode { form.error = e; }
            return;
        }
        self.message = "Saved".into();
        self.mode = Mode::Look;
    }

    /// Changes one field of a row, checked like something typed in a form.
    fn set(&mut self, data: usize, id: u64, field: &str, value: &Value) -> Result<(), String> {
        let f = self.spec.data[data].fields.iter().find(|f| f.name == field).ok_or(format!("There is no field {field}"))?;
        let v = self.allowed(f, &plain(value))?;
        let Some(mut row) = self.rows[data].iter().find(|r| r["id"] == id).cloned() else { return Ok(()) };
        row.insert(f.name.into(), v);
        self.put(data, Some(id), row)
    }
    fn allowed(&self, f: &Field, text: &str) -> Result<Value, String> {
        let v = self.parse(f, text)?;
        match f.kind {
            Kind::Choice if !v.is_null() && !f.choices.iter().any(|c| v == *c) => Err(format!("{} cannot be {text}", f.label)),
            Kind::Link(d) if !v.is_null() && !self.rows[d].iter().any(|r| r["id"] == v) => Err(format!("{} must be one of the rows", f.label)),
            _ => Ok(v),
        }
    }
    fn act(&mut self, acts: Vec<Act>) {
        for a in acts {
            let now = self.current();
            let done = match a {
                Act::Say(s) => { self.message = s; Ok(()) }
                Act::Go(title) => { if let Some(i) = self.spec.screens.iter().position(|s| s.title == title) { self.enter(i); } Ok(()) }
                Act::Delete => { if let Some((d, id)) = now { self.mode = Mode::Delete(d, id); } Ok(()) }
                Act::Set(field, v) => now.map(|(d, id)| self.set(d, id, field, &v)).unwrap_or(Ok(())),
                Act::Add(name, given) => self.spec.data.iter().position(|d| d.name == name).ok_or(format!("There is no data called {name}")).and_then(|d| {
                    let mut row = Record::new();
                    for f in self.spec.data[d].fields { row.insert(f.name.into(), self.allowed(f, &given.get(f.name).map(plain).unwrap_or(f.initial.to_string()))?); }
                    self.put(d, None, row)
                }),
            };
            if let Err(e) = done { self.message = e; return; }
        }
    }
    fn go(&mut self, go: Go, title: &'static str) {
        match go {
            Go::Nowhere => {}
            Go::Screen(n) => self.enter(n),
            Go::Open(address) => self.message = if open(address) { format!("Opened {address}") } else { format!("Open {address} in your browser") },
            Go::Run(run) => {
                let slot = Arc::new(Mutex::new(None));
                let out = slot.clone();
                std::thread::spawn(move || { let t = shell(run); if let Ok(mut s) = out.lock() { *s = Some(t); } });
                self.mode = Mode::Output(title, slot, 0);
            }
        }
    }

    /// The values a choice, bool or link field steps through with the arrow keys.
    fn options(&self, f: &Field) -> Vec<String> {
        let mut v: Vec<String> = match f.kind {
            Kind::Bool => return vec!["false".into(), "true".into()],
            Kind::Choice => f.choices.iter().map(|s| s.to_string()).collect(),
            Kind::Link(d) => self.rows[d].iter().map(|r| plain(&r["id"])).collect(),
            _ => return vec![],
        };
        if f.optional { v.insert(0, String::new()); }
        v
    }

    /// Returns true to quit.
    fn key(&mut self, k: KeyEvent) -> bool {
        if k.modifiers.contains(KeyModifiers::CONTROL) && k.code == KeyCode::Char('c') { return true; }
        match &mut self.mode {
            Mode::SignIn(s) => {
                let now = if s.second { &mut s.password } else { &mut s.email };
                match k.code {
                    KeyCode::Esc => return true,
                    KeyCode::Tab | KeyCode::BackTab | KeyCode::Down | KeyCode::Up => s.second = !s.second,
                    KeyCode::Backspace => { now.pop(); }
                    KeyCode::Char(c) => now.push(c),
                    KeyCode::Enter if !s.second => s.second = true,
                    KeyCode::Enter => if let Some(r) = &mut self.remote {
                        match r.sign_in(s.email.trim(), &s.password) {
                            Ok(rows) => { self.rows = rows; self.mode = Mode::Look; self.message.clear(); }
                            Err(e) => { s.error = e; s.password.clear(); }
                        }
                    },
                    _ => {}
                }
            }
            Mode::Help => { self.mode = Mode::Look; }
            Mode::Output(_, _, scroll) => match k.code {
                KeyCode::Down | KeyCode::PageDown => *scroll = scroll.saturating_add(1),
                KeyCode::Up | KeyCode::PageUp => *scroll = scroll.saturating_sub(1),
                _ => self.mode = Mode::Look,
            },
            Mode::Find => match k.code {
                KeyCode::Esc => { self.find.clear(); self.mode = Mode::Look; }
                KeyCode::Enter => self.mode = Mode::Look,
                KeyCode::Backspace => { self.find.pop(); }
                KeyCode::Char(c) => self.find.push(c),
                _ => {}
            },
            Mode::Delete(data, id) => {
                let (data, id) = (*data, *id);
                self.mode = Mode::Look;
                if k.code == KeyCode::Char('y') {
                    let used = self.spec.data.iter().zip(&self.rows).any(|(d, rows)| d.fields.iter()
                        .any(|f| f.kind == Kind::Link(data) && rows.iter().any(|r| r.get(f.name).and_then(Value::as_u64) == Some(id))));
                    if used && self.remote.is_none() { self.message = "Other rows use this one, so it was not deleted".into(); return false; }
                    if let Some(Err(e)) = self.remote.as_mut().map(|r| r.delete(data, id)) { self.message = e; return false; }
                    self.rows[data].retain(|r| r["id"] != id);
                    self.message = "Deleted".into();
                    self.save();
                }
            }
            Mode::Edit(form) => {
                let (at, fields) = (form.at, self.spec.data[form.data].fields);
                let f = &fields[at];
                match k.code {
                    KeyCode::Esc => self.mode = Mode::Look,
                    KeyCode::Tab | KeyCode::Down => form.at = (at + 1) % fields.len(),
                    KeyCode::BackTab | KeyCode::Up => form.at = (at + fields.len() - 1) % fields.len(),
                    KeyCode::Enter => self.submit(),
                    KeyCode::Left | KeyCode::Right | KeyCode::Char(' ') if matches!(f.kind, Kind::Bool | Kind::Choice | Kind::Link(_)) => {
                        let now = form.values[at].clone();
                        let o = self.options(f);
                        if !o.is_empty() {
                            let n = match o.iter().position(|x| *x == now) {
                                None => 0,
                                Some(i) if k.code == KeyCode::Left => (i + o.len() - 1) % o.len(),
                                Some(i) => (i + 1) % o.len(),
                            };
                            if let Mode::Edit(form) = &mut self.mode { form.values[at] = o[n].clone(); }
                        }
                    }
                    _ if matches!(f.kind, Kind::Bool | Kind::Choice | Kind::Link(_)) => {}
                    _ if f.kind == Kind::File => {}
                    KeyCode::Backspace => { form.values[at].pop(); }
                    KeyCode::Char(c) => form.values[at].push(c),
                    _ => {}
                }
            }
            Mode::Look => return self.look(k.code),
        }
        false
    }

    fn look(&mut self, code: KeyCode) -> bool {
        let spots = self.spots();
        let screens = self.spec.screens.len();
        self.message.clear();
        let spot = self.spot();
        self.focus = self.focus.min(spots.len().saturating_sub(1));
        if let Some(Spot { id, item: Item::Widget { .. }, .. }) = &spot {
            if !matches!(code, KeyCode::Tab | KeyCode::BackTab | KeyCode::Esc) && self.widgets[*id].as_ref().is_some_and(|w| w.borrow_mut().key(code)) { return false; }
        }
        let lanes = spot.as_ref().map(|s| match s.item {
            Item::Board { data, by, .. } => self.spec.data[*data].field(by).choices.len(),
            Item::Ranking { .. } => self.cx(&self.env(), None).groups(s.item).len(),
            Item::Tabs { tabs, .. } => tabs.len(),
            _ => 0,
        }).unwrap_or(0);
        let data = spot.as_ref().and_then(|s| data_of(s.item));
        match (code, &spot) {
            (KeyCode::Char('q'), _) => return true,
            (KeyCode::Esc, _) => self.find.clear(),
            (KeyCode::Char('?'), _) => self.mode = Mode::Help,
            (KeyCode::Char('S'), _) if self.spec.server.as_ref().is_some_and(|s| s.login) => if let Some(r) = &mut self.remote { r.sign_out(); },
            (KeyCode::Char('t'), _) if self.spec.other.is_some() => self.other = !self.other,
            (KeyCode::PageDown, _) => { self.scroll = self.scroll.saturating_add(8); self.follow = false; }
            (KeyCode::PageUp, _) => { self.scroll = self.scroll.saturating_sub(8); self.follow = false; }
            (KeyCode::Right | KeyCode::Left, Some(s)) if lanes > 1 => {
                let at = &mut self.at[s.id];
                at.column = if code == KeyCode::Right { (at.column + 1) % lanes } else { (at.column + lanes - 1) % lanes };
                at.row = 0;
            }
            (KeyCode::Right | KeyCode::Char(']'), _) => self.enter((self.screen + 1) % screens),
            (KeyCode::Left | KeyCode::Char('['), _) => self.enter((self.screen + screens - 1) % screens),
            (KeyCode::Char(c @ '1'..='9'), _) if (c as usize - '1' as usize) < screens => self.enter(c as usize - '1' as usize),
            (KeyCode::Tab, Some(_)) => { self.focus = (self.focus + 1) % spots.len(); self.follow = true; }
            (KeyCode::BackTab, Some(_)) => { self.focus = (self.focus + spots.len() - 1) % spots.len(); self.follow = true; }
            (KeyCode::Down | KeyCode::Char('j') | KeyCode::Up | KeyCode::Char('k'), Some(s)) => {
                self.follow = true;
                let down = matches!(code, KeyCode::Down | KeyCode::Char('j'));
                if data.is_some() {
                    let n = self.many(s).saturating_sub(1);
                    let row = &mut self.at[s.id].row;
                    *row = if down { (*row + 1).min(n) } else { row.min(&mut n.clone()).saturating_sub(1) };
                } else { self.focus = if down { (self.focus + 1) % spots.len() } else { (self.focus + spots.len() - 1) % spots.len() }; }
            }
            (KeyCode::Down, None) => { self.scroll = self.scroll.saturating_add(1); self.follow = false; }
            (KeyCode::Up, None) => { self.scroll = self.scroll.saturating_sub(1); self.follow = false; }
            (KeyCode::Enter, Some(Spot { item: Item::Button { go, text, .. } | Item::Link { go, text, .. }, .. })) => self.go(*go, text),
            (KeyCode::Enter | KeyCode::Char(' '), Some(Spot { id, item: Item::Details { .. }, .. })) => self.at[*id].open = !self.at[*id].open,
            (KeyCode::Enter | KeyCode::Char('a'), Some(Spot { id, item: Item::Form { data, .. }, .. })) => self.open(*data, None, &[], Some(*id)),
            (KeyCode::Char('/'), _) if data.is_some() => self.mode = Mode::Find,
            (KeyCode::Char('a'), Some(s)) if data.is_some() => {
                let column = self.at[s.id].column;
                let preset = match s.item {
                    Item::Board { data, by, .. } => vec![(*by, self.spec.data[*data].field(by).choices[column].to_string())],
                    Item::Ranking { of, .. } => self.cx(&self.env(), None).groups(s.item).get(column).map(|(g, _)| (*of, g.to_string())).into_iter().collect(),
                    _ => vec![],
                };
                self.open(data.unwrap_or(0), None, &preset, None);
            }
            (KeyCode::Char('e') | KeyCode::Enter, Some(_)) if data.is_some() => if let Some((d, id)) = self.current() { self.open(d, Some(id), &[], None) },
            (KeyCode::Char('d') | KeyCode::Delete, Some(_)) if data.is_some() => if let Some((d, id)) = self.current() { self.mode = Mode::Delete(d, id) },
            (KeyCode::Char(c @ ('<' | '>' | ',' | '.')), Some(Spot { id, item: Item::Board { by, data, .. }, .. })) => if let Some((d, row)) = self.current() {
                let (choices, now) = (self.spec.data[*data].field(by).choices, self.at[*id].column);
                let to = if matches!(c, '>' | '.') { (now + 1).min(choices.len() - 1) } else { now.saturating_sub(1) };
                if to != now {
                    if let Err(e) = self.set(d, row, by, &json!(choices[to])) { self.message = e; }
                    self.at[*id].column = to;  // stay on the card
                    self.at[*id].row = 0;
                    for i in 0..self.many(spot.as_ref().unwrap_or(&spots[0])) { self.at[*id].row = i; if self.current() == Some((d, row)) { break; } }
                }
            },
            (KeyCode::Char(c @ ('+' | '=' | '-')), Some(Spot { id, item: Item::Ranking { by, .. }, .. })) => if let Some((d, row)) = self.current() {
                let points = self.rows[d].iter().find(|r| r["id"] == row).and_then(|r| r.get(*by)).and_then(Value::as_i64).unwrap_or(0);
                let new = if c == '-' { points.saturating_sub(1) } else { points.saturating_add(1) };
                if let Err(e) = self.set(d, row, by, &json!(new)) { self.message = e; }
                for i in 0..self.many(spot.as_ref().unwrap_or(&spots[0])) { self.at[*id].row = i; if self.current() == Some((d, row)) { break; } }
            },
            (KeyCode::Char(' '), Some(_)) if data.is_some() => if let Some((d, id)) = self.current() {
                if let Some(f) = self.spec.data[d].fields.iter().find(|f| f.kind == Kind::Bool) {
                    let v = self.rows[d].iter().find(|r| r["id"] == id).and_then(|r| r.get(f.name)) == Some(&Value::Bool(true));
                    if let Err(e) = self.set(d, id, f.name, &json!(!v)) { self.message = e; }
                }
            },
            (KeyCode::Char(c), _) => self.wished(c, &spot),
            _ => {}
        }
        false
    }

    /// Keys that .does() added. The part that the keyboard is on comes first, then what is around it.
    fn wished(&mut self, c: char, spot: &Option<Spot>) {
        let wishes = match spot { Some(s) => s.wishes.clone(), None => outer(self.spec.screens[self.screen].items) };
        for w in wishes.iter().rev() {
            let Some(key) = w.key else { continue };
            let env = Env { wish: spot.as_ref().and_then(|s| s.own), ..self.env() };
            let row = self.current().and_then(|(d, id)| self.rows[d].iter().find(|r| r["id"] == id));
            let around = self.around(&env, spot.as_ref().map(|s| s.item).unwrap_or(&Item::Divider), 80);
            let acts = key(c, row, &around);
            if !acts.is_empty() { return self.act(acts); }
        }
    }

    // ---- drawing ----
    fn draw(&mut self, f: &mut Frame) {
        for s in self.spots() {  // rows can be gone since the last time
            if let Item::Ranking { .. } = s.item { let n = self.cx(&self.env(), None).groups(s.item).len(); self.at[s.id].column = self.at[s.id].column.min(n.saturating_sub(1)); }
            if data_of(s.item).is_some() { let n = self.many(&s); self.at[s.id].row = self.at[s.id].row.min(n.saturating_sub(1)); }
        }
        let t = self.theme();
        let cx = self.cx(&self.env(), None);
        f.render_widget(Block::new().style(Style::new().fg(t.text).bg(t.background)), f.area());
        let many = self.spec.screens.len() > 1;
        let side = self.spec.side && many;
        let [top, body, foot] = Layout::vertical([Constraint::Length(if side { 0 } else { 2 }), Constraint::Min(0), Constraint::Length(1)]).areas(f.area());
        let titles = || self.spec.screens.iter().enumerate().map(|(i, s)| format!("{} {}", i + 1, cx.case(s.title)));
        let chosen = Style::new().fg(t.on_primary).bg(t.primary);
        let body = if side {
            let wide = titles().map(|s| s.chars().count()).chain([self.spec.name.chars().count()]).max().unwrap_or(0) as u16 + 4;
            let [menu, body] = Layout::horizontal([Constraint::Length(wide.min(28)), Constraint::Min(0)]).areas(body);
            let mut lines = vec![Line::styled(format!(" {}", self.spec.name), cx.strong(t.primary)), Line::default()];
            lines.extend(titles().enumerate().map(|(i, s)| Line::styled(format!(" {s} "), if i == self.screen { chosen } else { Style::new().fg(t.muted) })));
            f.render_widget(Paragraph::new(lines), menu);
            body
        } else {
            let [name, tabs] = Layout::horizontal([Constraint::Length(self.spec.name.chars().count() as u16 + 3), Constraint::Min(0)]).areas(top);
            f.render_widget(Paragraph::new(format!(" {}", self.spec.name)).style(cx.strong(t.primary)), name);
            if many { f.render_widget(Tabs::new(titles()).select(self.screen).style(Style::new().fg(t.muted)).highlight_style(chosen).divider(" "), tabs); }
            body
        };
        // The screen is drawn on a sheet that can be taller than the terminal, and a part of the sheet is shown.
        let items = self.spec.screens[self.screen].items;
        let heights = self.heights(&self.env(), items, body.width, body.height);
        let tall = heights.iter().sum::<u16>().clamp(body.height, 4000);
        let sheet = Rect { x: 0, y: 0, width: body.width, height: tall };
        let mut page = Buffer::empty(sheet);
        page.set_style(sheet, Style::new().fg(t.text).bg(t.background));
        let mut found = vec![];
        self.column(&self.env(), items, sheet, &mut page, &mut found);
        let mut scroll = self.scroll;
        if let (true, Some(s)) = (self.follow, self.spot()) {
            if let Some((_, r)) = found.iter().find(|(id, _)| *id == s.id) {
                if r.y < scroll { scroll = r.y; }
                if r.bottom() > scroll + body.height { scroll = r.y.min(r.bottom().saturating_sub(body.height)); }
            }
        }
        let scroll = scroll.min(tall - body.height);
        for y in 0..body.height { for x in 0..body.width { f.buffer_mut()[(body.x + x, body.y + y)] = page[(x, y + scroll)].clone(); } }
        let (help, color) = (self.help(tall > body.height), if matches!(self.mode, Mode::Delete(..)) { t.danger } else { t.muted });
        f.render_widget(Paragraph::new(help).style(Style::new().fg(color)), foot);
        let env = self.env();
        let cx = self.cx(&env, None);
        let area = f.area();
        match &self.mode {
            Mode::Edit(form) if form.place.is_none() => {
                let mut lines = cx.fields(form.data, Some(form));
                lines.extend([Line::default(), Line::styled(form.error.clone(), Style::new().fg(t.danger))]);
                let title = format!(" {} {} ", if form.id.is_some() { "Edit" } else { "Add" }, self.spec.data[form.data].name.to_lowercase());
                parts::popup(&cx, middle(area, 64, lines.len() as u16 + 2), lines, title, f.buffer_mut());
            }
            Mode::SignIn(s) => {
                let t = self.theme();
                let field = |name: &str, value: String, on: bool| Line::from(vec![Span::styled(format!("{}{name:<10}", if on { "> " } else { "  " }), if on { cx.strong(t.primary) } else { Style::new().fg(t.muted) }), Span::raw(format!("{value}{}", if on { "_" } else { "" }))]);
                let at = self.remote.as_ref().map(|r| r.address().to_string()).unwrap_or_default();
                let mut lines = vec![field("Email", s.email.clone(), !s.second), field("Password", "•".repeat(s.password.chars().count()), s.second), Line::default()];
                lines.extend(if s.error.is_empty() { wrap(Line::styled(format!("Your account at {at}. No account yet? Make one there."), Style::new().fg(t.muted)), 58) } else { wrap(Line::styled(s.error.clone(), Style::new().fg(t.danger)), 58) });
                parts::popup(&cx, middle(area, 62, lines.len() as u16 + 2), lines, " Sign in ".into(), f.buffer_mut());
            }
            Mode::Help => {
                let mut text = vec!["←/→ or 1-9   change screen", "Tab          next part", "↑/↓          move", "PgUp/PgDn    scroll", "a            add", "e or Enter   edit, press, open", "space        tick or untick", "d            delete", "/            find"];
                let mut seen = (false, false);
                walk(items, &mut |i| match i { Item::Board { .. } => seen.0 = true, Item::Ranking { .. } => seen.1 = true, _ => {} });
                if seen.0 { text.push("< and >      move a card"); }
                if seen.1 { text.push("+ and -      change points"); }
                if self.spec.other.is_some() { text.push("t            light or dark"); }
                if self.spec.server.as_ref().is_some_and(|s| s.login) { text.push("S            sign out"); }
                let mut own = vec![];
                walk(items, &mut |i| if let Item::With { wish: Some(w), .. } = i { if !w.keys.is_empty() && !own.contains(&w.keys) { own.push(w.keys); } });
                text.extend(own);
                text.extend(["q            quit", "", "Press any key"]);
                let lines: Vec<Line> = text.into_iter().map(|t| Line::raw(format!(" {t}"))).collect();
                parts::popup(&cx, middle(area, 48, lines.len() as u16 + 2), lines, " Keys ".into(), f.buffer_mut());
            }
            Mode::Output(title, slot, scroll) => {
                let text = slot.lock().ok().and_then(|s| s.clone()).unwrap_or("Running…".into());
                let lines: Vec<Line> = text.lines().skip(*scroll as usize).map(|l| Line::raw(l.to_string())).collect();
                parts::popup(&cx, middle(area, area.width.saturating_sub(8), area.height.saturating_sub(6)), lines, format!(" {title}   ↑/↓ scroll, any other key closes "), f.buffer_mut());
            }
            _ => {}
        }
        self.scroll = scroll;
    }

    fn help(&self, tall: bool) -> String {
        match &self.mode {
            Mode::Find => return format!(" Find: {}_   Enter keep   Esc clear", self.find),
            Mode::SignIn(_) => return " Tab next field   Enter sign in   Esc quit".into(),
            Mode::Edit(_) => return " Tab next field   ←/→ change a choice   Enter save   Esc cancel".into(),
            Mode::Delete(..) => return " Delete this row?   y yes   any other key no".into(),
            _ if !self.message.is_empty() => return format!(" {}", self.message),
            _ if !self.find.is_empty() => return format!(" Showing rows with \"{}\"   Esc show all", self.find),
            _ => {}
        }
        let spot = self.spot();
        let mut s = match spot.as_ref().map(|s| s.item) {
            Some(Item::Table { .. } | Item::Cards { .. }) => " a add   e edit   d delete   space tick   / find",
            Some(Item::Board { .. }) => " ←/→ column   < > move   a add   e edit   d delete   / find",
            Some(Item::Ranking { .. }) => " + - points   ←/→ next one   a add   e edit   d delete",
            Some(Item::Button { .. } | Item::Link { .. }) => " Enter press   Tab next",
            Some(Item::Details { .. }) => " Enter open or close   Tab next",
            Some(Item::Form { .. }) => " Enter fill in   Tab next",
            Some(Item::Tabs { .. }) => " ←/→ change tab   Tab next",
            Some(_) => " Tab next",
            None => " ←/→ screens",
        }.to_string();
        for w in spot.map(|s| s.wishes).unwrap_or_else(|| outer(self.spec.screens[self.screen].items)) { if !w.keys.is_empty() { s = format!(" {}  {s}", w.keys); } }
        if tall { s += "   PgDn more"; }
        s + "   ? help   q quit"
    }

    /// The height of each item under each other. Items that take what is left share it, and never get less than 8 lines.
    fn heights(&self, env: &Env, items: &'static [Item], width: u16, room: u16) -> Vec<u16> {
        let need: Vec<u16> = items.iter().map(|i| self.height(env, i, width)).collect();
        let fill = need.iter().filter(|h| **h == 0).count() as u16;
        if fill == 0 { return need; }
        let left = room.saturating_sub(need.iter().sum());
        let mut extra = left % fill;
        need.iter().map(|h| if *h > 0 { *h } else { let one = u16::from(extra > 0); extra = extra.saturating_sub(1); (left / fill + one).max(8) }).collect()
    }
    fn total(&self, env: &Env, items: &'static [Item], width: u16) -> u16 {
        let need: Vec<u16> = items.iter().map(|i| self.height(env, i, width)).collect();
        if need.contains(&0) { 0 } else { need.iter().sum() }
    }
    /// 0 takes the room that is left.
    fn height(&self, env: &Env, item: &'static Item, width: u16) -> u16 {
        let outer = env;
        let env = &Env { wish: None, edit: None, ..*env };  // for the parts inside
        let side = |x: &'static [Item]| { let w = width / x.len().max(1) as u16; let v: Vec<u16> = x.iter().map(|i| self.height(env, i, w)).collect(); if v.contains(&0) { 0 } else { v.into_iter().max().unwrap_or(1) } };
        match item {
            Item::Row(x) => side(x),
            Item::Column(x) => self.total(env, x, width),
            Item::Grid(n, x) => { let v: Vec<u16> = x.chunks(*n).map(|c| { let w = width / *n as u16; let v: Vec<u16> = c.iter().map(|i| self.height(env, i, w)).collect(); if v.contains(&0) { 0 } else { v.into_iter().max().unwrap_or(1) } }).collect(); if v.contains(&0) { 0 } else { v.iter().sum() } }
            Item::Card(_, x) => { let p = pad(env); match self.total(env, x, width.saturating_sub(2 + 2 * p)) { 0 => 0, n => n + 2 } }
            Item::Tabs { id, tabs } => match self.total(env, tabs[self.at[*id].column].1, width) { 0 => 0, n => n + 1 },
            Item::Details { id, items, .. } => if self.at[*id].open { match self.total(env, items, width.saturating_sub(2)) { 0 => 0, n => n + 1 } } else { 1 },
            Item::Hero { items, .. } => { let own = self.leaf(outer, item, width); if items.is_empty() { own } else { match self.total(env, items, width) { 0 => 0, n => own + n } } }
            Item::Widget { id, .. } => self.widgets[*id].as_ref().map(|w| w.borrow().height(width)).unwrap_or(1),
            Item::With { shape, align, wish, edit, item } => {
                let env = within(outer, *shape, *align, *wish, *edit);
                let (above, below) = self.surround(&env, item, width);
                match self.height(&env, item, width) { 0 => 0, n => n + (above.len() + below.len()) as u16 }
            }
            _ => self.leaf(outer, item, width),
        }
    }
    fn leaf(&self, env: &Env, item: &'static Item, width: u16) -> u16 {
        let cx = self.cx(env, id_of(item));
        match env.edit.and_then(|e| e.height) { Some(f) => f(&cx, item, width), None => parts::height(&cx, item, width) }
    }
    /// What .does() puts over and under a part.
    fn surround(&self, env: &Env, item: &'static Item, width: u16) -> (Vec<Line<'static>>, Vec<Line<'static>>) {
        let Some(w) = env.wish else { return (vec![], vec![]) };
        if w.above.is_none() && w.below.is_none() { return (vec![], vec![]); }
        let around = self.around(env, item, width);
        let lines = |f: Option<Lines>| f.map(|f| f(&around).into_iter().flat_map(|l| wrap(l, width)).take(20).collect()).unwrap_or_default();
        (lines(w.above), lines(w.below))
    }

    fn column(&self, env: &Env, items: &'static [Item], area: Rect, buf: &mut Buffer, found: &mut Vec<(usize, Rect)>) {
        let mut y = area.y;
        for (item, h) in items.iter().zip(self.heights(env, items, area.width, area.height)) {
            let height = h.min(area.bottom().saturating_sub(y));
            self.item(env, item, Rect { y, height, ..area }, buf, found);
            y += height;
        }
    }
    fn line(&self, env: &Env, items: &'static [Item], columns: usize, area: Rect, buf: &mut Buffer, found: &mut Vec<(usize, Rect)>) {
        for (item, a) in items.iter().zip(Layout::horizontal(vec![Constraint::Fill(1); columns]).split(area).iter()) { self.item(env, item, *a, buf, found); }
    }

    fn item(&self, env: &Env, item: &'static Item, area: Rect, buf: &mut Buffer, found: &mut Vec<(usize, Rect)>) {
        if area.is_empty() { return; }
        if let Some(id) = id_of(item) { found.push((id, area)); }
        let inner = &Env { wish: None, edit: None, ..*env };
        let cx = self.cx(env, id_of(item));
        let below = |n: u16| Rect { y: area.y + n.min(area.height), height: area.height.saturating_sub(n), ..area };
        match item {
            Item::Row(x) => self.line(inner, x, x.len(), area, buf, found),
            Item::Column(x) => self.column(inner, x, area, buf, found),
            Item::Grid(n, x) => {
                let need: Vec<u16> = x.chunks(*n).map(|c| c.iter().map(|i| self.height(inner, i, area.width / *n as u16)).max().unwrap_or(1)).collect();
                let rows = Layout::vertical(need.iter().map(|h| if *h == 0 { Constraint::Fill(1) } else { Constraint::Length(*h) })).split(area);
                for (c, a) in x.chunks(*n).zip(rows.iter()) { self.line(inner, c, *n, *a, buf, found); }
            }
            Item::Card(title, x) => {
                let block = cx.frame(if title.is_empty() { String::new() } else { format!(" {} ", cx.case(title)) }).padding(Padding::horizontal(pad(env)));
                let space = block.inner(area);
                block.render(area, buf);
                self.column(inner, x, space, buf, found);
            }
            Item::Tabs { id, tabs } => {
                let mut spans = vec![Span::raw(" ")];
                for (i, (title, _)) in tabs.iter().enumerate() {
                    let look = if i == self.at[*id].column { Style::new().fg(env.theme.primary).add_modifier(Modifier::BOLD | Modifier::UNDERLINED) } else { Style::new().fg(env.theme.muted) };
                    spans.extend([Span::styled(cx.case(title), look), Span::raw("   ")]);
                }
                if cx.on { spans.push(Span::styled("←/→", Style::new().fg(env.theme.primary))); }
                Paragraph::new(Line::from(spans)).render(area, buf);
                self.column(inner, tabs[self.at[*id].column].1, below(1), buf, found);
            }
            Item::Details { id, title, items } => {
                let look = cx.strong(if cx.on { env.theme.primary } else { env.theme.text });
                Paragraph::new(Line::styled(format!(" {} {}", if self.at[*id].open { "▾" } else { "▸" }, cx.case(title)), look)).render(area, buf);
                if self.at[*id].open { let a = below(1); self.column(inner, items, Rect { x: a.x + 2.min(a.width), width: a.width.saturating_sub(2), ..a }, buf, found); }
            }
            Item::Hero { items, .. } => {
                let own = self.leaf(env, item, area.width);
                self.paint(env, &cx, item, Rect { height: own.min(area.height), ..area }, buf);
                self.column(&Env { align: Alignment::Center, ..*inner }, items, below(own), buf, found);
            }
            Item::Widget { id, .. } => if let Some(w) = &self.widgets[*id] { w.borrow().draw(&cx, area, buf); },
            Item::With { shape, align, wish, edit, item } => {
                let env = within(env, *shape, *align, *wish, *edit);
                buf.set_style(area, Style::new().fg(env.theme.text).bg(env.theme.background));
                let (above, under) = self.surround(&env, item, area.width);
                let (a, u) = (above.len() as u16, under.len() as u16);
                Paragraph::new(above).render(Rect { height: a.min(area.height), ..area }, buf);
                let middle = area.height.saturating_sub(a + u);
                self.item(&env, item, Rect { y: area.y + a.min(area.height), height: middle, ..area }, buf, found);
                Paragraph::new(under).render(below(a + middle), buf);
            }
            _ => self.paint(env, &cx, item, area, buf),
        }
    }
    fn paint(&self, env: &Env, cx: &Cx, item: &'static Item, area: Rect, buf: &mut Buffer) {
        match env.edit { Some(e) => (e.draw)(cx, item, area, buf), None => parts::draw(cx, item, area, buf) }
    }
}

fn within(env: &Env, shape: Option<Shape>, align: Option<Alignment>, wish: Option<&'static Wish>, edit: Option<&'static Edit>) -> Env {
    let mut theme = Theme { shape: shape.unwrap_or(env.theme.shape), ..env.theme };
    if let Some(f) = wish.and_then(|w| w.theme) { theme = f(theme); }
    Env { theme, align: align.unwrap_or(env.align), wish, edit }
}
fn pad(env: &Env) -> u16 { u16::from(env.theme.shape.roomy) }
/// The wishes of a screen with nothing to choose on it.
fn outer(items: &'static [Item]) -> Vec<&'static Wish> {
    let mut v = vec![];
    walk(items, &mut |i| if let Item::With { wish: Some(w), .. } = i { v.push(*w); });
    v
}
fn id_of(item: &Item) -> Option<usize> {
    match item {
        Item::Tabs { id, .. } | Item::Details { id, .. } | Item::Button { id, .. } | Item::Link { id, .. } | Item::Form { id, .. } | Item::Table { id, .. }
        | Item::Cards { id, .. } | Item::Board { id, .. } | Item::Ranking { id, .. } | Item::Widget { id, .. } => Some(*id),
        _ => None,
    }
}
/// The data of a part that shows rows to choose from.
fn data_of(item: &Item) -> Option<usize> {
    match item { Item::Table { data, .. } | Item::Cards { data, .. } | Item::Board { data, .. } | Item::Ranking { data, .. } => Some(*data), _ => None }
}

fn middle(a: Rect, w: u16, h: u16) -> Rect {
    let [a] = Layout::vertical([Constraint::Length(h.min(a.height))]).flex(Flex::Center).areas(a);
    let [a] = Layout::horizontal([Constraint::Length(w.min(a.width))]).flex(Flex::Center).areas(a);
    a
}
