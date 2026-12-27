//! Draws screens and handles keys. Fixed code that ships with the V++ compiler.
#![allow(dead_code)]
use std::{
    io,
    path::PathBuf,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
    time::Duration,
};

use ratatui::{
    crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers},
    layout::{Constraint, Flex, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, BorderType, Clear, Gauge, Paragraph, Row, Table, TableState, Tabs, Wrap},
    Frame,
};
use serde_json::{json, Map, Value};

pub type Record = Map<String, Value>;

#[derive(Clone, Copy, PartialEq)]
pub enum Kind { Text, Long, Int, Number, Bool, Date, Time, Email, Url, Choice, Link(usize) }

pub struct Field {
    pub name: &'static str,
    pub label: &'static str,
    pub kind: Kind,
    pub optional: bool,
    pub choices: &'static [&'static str],
    pub initial: &'static str,
}
pub struct Data { pub name: &'static str, pub title: &'static str, pub fields: &'static [Field] }

pub enum Item {
    Row(&'static [Item]),
    Column(&'static [Item]),
    Heading(&'static str),
    Text(&'static str),
    Table { data: usize, columns: &'static [&'static str], sort: &'static str, desc: bool },
    Stat { label: &'static str, data: usize, filter: &'static [(&'static str, &'static str)] },
    Gauge { label: &'static str, data: usize, filter: &'static [(&'static str, &'static str)] },
    Chart { data: usize, by: &'static str },
    Command { title: &'static str, run: &'static str, seconds: u64 },
}
pub struct Screen { pub title: &'static str, pub items: &'static [Item] }
pub struct Theme { pub text: Color, pub muted: Color, pub primary: Color, pub on_primary: Color, pub accent: Color, pub danger: Color, pub border: Color, pub background: Color, pub round: bool }
pub struct Spec { pub name: &'static str, pub file: &'static str, pub theme: Theme, pub data: &'static [Data], pub screens: &'static [Screen] }

struct Form { data: usize, id: Option<u64>, values: Vec<String>, at: usize, error: String }
enum Mode { Look, Find, Edit(Form), Delete(usize, u64), Help }

struct App {
    spec: &'static Spec,
    path: PathBuf,
    rows: Vec<Vec<Record>>,
    next: u64,
    screen: usize,
    focus: usize,
    state: Vec<TableState>,
    find: String,
    mode: Mode,
    message: String,
    outputs: Vec<(&'static str, Arc<Mutex<String>>)>,
}

fn data_dir() -> PathBuf {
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

fn tables(items: &'static [Item], out: &mut Vec<&'static Item>) {
    for i in items {
        match i {
            Item::Row(x) | Item::Column(x) => tables(x, out),
            Item::Table { .. } => out.push(i),
            _ => {}
        }
    }
}
fn commands(items: &'static [Item], out: &mut Vec<(&'static str, u64)>) {
    for i in items {
        match i {
            Item::Row(x) | Item::Column(x) => commands(x, out),
            Item::Command { run, seconds, .. } if !out.iter().any(|(r, _)| r == run) => out.push((run, *seconds)),
            _ => {}
        }
    }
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

pub fn run(spec: &'static Spec) -> io::Result<()> {
    let path = data_dir().join(spec.file);
    let (rows, next) = load(spec, &path)?;
    let mut found = vec![];
    for s in spec.screens { commands(s.items, &mut found); }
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
    let mut app = App { spec, path, rows, next, screen: 0, focus: 0, state: vec![], find: String::new(), mode: Mode::Look, message: String::new(), outputs };
    app.enter(0);
    let mut term = ratatui::init();
    let result = loop {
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

fn show(v: &Value) -> String {
    match v { Value::Null => String::new(), Value::String(s) => s.clone(), Value::Bool(b) => if *b { "[x]" } else { "[ ]" }.into(), v => v.to_string() }
}
fn plain(v: &Value) -> String { if let Value::Bool(b) = v { b.to_string() } else { show(v) } }
fn hits(r: &Record, filter: &[(&str, &str)]) -> bool { filter.iter().all(|(k, v)| r.get(*k).map(plain).as_deref() == Some(*v)) }

impl App {
    fn list(&self) -> Vec<&'static Item> { let mut v = vec![]; tables(self.spec.screens[self.screen].items, &mut v); v }

    fn enter(&mut self, n: usize) {
        self.screen = n; self.focus = 0; self.find.clear(); self.message.clear();
        self.state = self.list().iter().map(|_| TableState::default().with_selected(0)).collect();
    }

    fn save(&mut self) {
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

    fn cell(&self, f: &Field, r: &Record) -> String {
        let v = r.get(f.name).unwrap_or(&Value::Null);
        match f.kind {
            Kind::Link(d) => self.rows[d].iter().find(|x| x["id"] == *v).map(|x| show(&x[self.spec.data[d].title])).unwrap_or_default(),
            _ => show(v),
        }
    }

    fn visible(&self, item: &Item) -> Vec<&Record> {
        let Item::Table { data, sort, desc, .. } = item else { return vec![] };
        let d = &self.spec.data[*data];
        let find = self.find.to_lowercase();
        let mut v: Vec<&Record> = self.rows[*data].iter()
            .filter(|r| find.is_empty() || d.fields.iter().any(|f| self.cell(f, r).to_lowercase().contains(&find))).collect();
        let field = d.fields.iter().find(|f| f.name == *sort);
        v.sort_by(|a, b| {
            let o = match field {
                None => a["id"].as_u64().cmp(&b["id"].as_u64()),
                Some(f) if f.kind == Kind::Choice => {
                    let at = |r: &Record| f.choices.iter().position(|c| r[f.name] == *c);
                    at(a).cmp(&at(b))
                }
                Some(f) => {
                    let (x, y) = (&a[f.name], &b[f.name]);
                    match (x.as_f64(), y.as_f64()) {
                        (Some(x), Some(y)) => x.total_cmp(&y),
                        // Empty values go last in both directions.
                        _ => match (x.is_null(), y.is_null()) {
                            (true, false) => return std::cmp::Ordering::Greater,
                            (false, true) => return std::cmp::Ordering::Less,
                            _ => plain(x).to_lowercase().cmp(&plain(y).to_lowercase()),
                        },
                    }
                }
            };
            if *desc { o.reverse() } else { o }
        });
        v
    }

    fn current(&self) -> Option<(usize, u64)> {
        let l = self.list();
        let t = *l.get(self.focus)?;
        let Item::Table { data, .. } = t else { return None };
        let v = self.visible(t);
        let i = self.state[self.focus].selected()?.min(v.len().checked_sub(1)?);
        Some((*data, v[i]["id"].as_u64()?))
    }

    fn open(&mut self, data: usize, id: Option<u64>) {
        let d = &self.spec.data[data];
        let row = id.and_then(|id| self.rows[data].iter().find(|r| r["id"] == id));
        let values = d.fields.iter().map(|f| match row { Some(r) => plain(&r.get(f.name).cloned().unwrap_or(Value::Null)), None => f.initial.to_string() }).collect();
        self.mode = Mode::Edit(Form { data, id, values, at: 0, error: String::new() });
    }

    fn parse(&self, f: &Field, s: &str) -> Result<Value, String> {
        let t = s.trim();
        if f.kind == Kind::Bool { return Ok(json!(t == "true")); }
        if t.is_empty() { return if f.optional { Ok(Value::Null) } else { Err(format!("{} is required", f.label)) }; }
        let no = |what: &str| Err(format!("{} must be {what}", f.label));
        match f.kind {
            Kind::Int => t.parse::<i64>().map(|n| json!(n)).or_else(|_| no("a whole number")),
            Kind::Number => match t.parse::<f64>() { Ok(n) if n.is_finite() => Ok(json!(n)), _ => no("a number") },
            Kind::Date => if chrono::NaiveDate::parse_from_str(t, "%Y-%m-%d").is_ok() { Ok(json!(t)) } else { no("a date such as 2027-01-31") },
            Kind::Time => if chrono::NaiveDateTime::parse_from_str(t, "%Y-%m-%d %H:%M").is_ok() { Ok(json!(t)) } else { no("a time such as 2027-01-31 18:30") },
            Kind::Email => if t.contains('@') && !t.contains(' ') { Ok(json!(t)) } else { no("an email address") },
            Kind::Url => if t.starts_with("http://") || t.starts_with("https://") { Ok(json!(t)) } else { no("a web address") },
            Kind::Link(_) => t.parse::<u64>().map(|n| json!(n)).or_else(|_| no("one of the rows")),
            _ => Ok(json!(t)),
        }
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
        match id {
            Some(id) => {
                row.insert("id".into(), json!(id));
                if let Some(r) = self.rows[data].iter_mut().find(|r| r["id"] == id) { *r = row; }
            }
            None => { row.insert("id".into(), json!(self.next)); self.next += 1; self.rows[data].push(row); }
        }
        self.message = "Saved".into();
        self.mode = Mode::Look;
        self.save();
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
            Mode::Help => { self.mode = Mode::Look; }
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
                    if used { self.message = "Other rows use this one, so it was not deleted".into(); return false; }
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
                    KeyCode::Backspace => { form.values[at].pop(); }
                    KeyCode::Char(c) => form.values[at].push(c),
                    _ => {}
                }
            }
            Mode::Look => {
                let l = self.list();
                let screens = self.spec.screens.len();
                self.message.clear();
                match k.code {
                    KeyCode::Char('q') => return true,
                    KeyCode::Esc => self.find.clear(),
                    KeyCode::Char('?') => self.mode = Mode::Help,
                    KeyCode::Right | KeyCode::Char(']') => self.enter((self.screen + 1) % screens),
                    KeyCode::Left | KeyCode::Char('[') => self.enter((self.screen + screens - 1) % screens),
                    KeyCode::Char(c @ '1'..='9') if (c as usize - '1' as usize) < screens => self.enter(c as usize - '1' as usize),
                    _ if l.is_empty() => {}
                    KeyCode::Tab => self.focus = (self.focus + 1) % l.len(),
                    KeyCode::Down | KeyCode::Char('j') => {
                        let n = self.visible(l[self.focus]).len();
                        let i = self.state[self.focus].selected().unwrap_or(0);
                        self.state[self.focus].select(Some((i + 1).min(n.saturating_sub(1))));
                    }
                    KeyCode::Up | KeyCode::Char('k') => {
                        let i = self.state[self.focus].selected().unwrap_or(0);
                        self.state[self.focus].select(Some(i.saturating_sub(1)));
                    }
                    KeyCode::Char('/') => self.mode = Mode::Find,
                    KeyCode::Char('a') => if let Item::Table { data, .. } = l[self.focus] { self.open(*data, None) },
                    KeyCode::Char('e') | KeyCode::Enter => if let Some((d, id)) = self.current() { self.open(d, Some(id)) },
                    KeyCode::Char('d') | KeyCode::Delete => if let Some((d, id)) = self.current() { self.mode = Mode::Delete(d, id) },
                    KeyCode::Char(' ') => if let Some((d, id)) = self.current() {
                        if let Some(f) = self.spec.data[d].fields.iter().find(|f| f.kind == Kind::Bool) {
                            if let Some(r) = self.rows[d].iter_mut().find(|r| r["id"] == id) {
                                let v = r.get(f.name) == Some(&Value::Bool(true));
                                r.insert(f.name.into(), json!(!v));
                            }
                            self.save();
                        }
                    },
                    _ => {}
                }
            }
        }
        false
    }

    // ---- drawing ----
    fn frame(&self, title: String, on: bool) -> Block<'static> {
        let t = &self.spec.theme;
        Block::bordered().title(title).border_type(if t.round { BorderType::Rounded } else { BorderType::Plain })
            .border_style(Style::new().fg(if on { t.primary } else { t.border })).title_style(Style::new().fg(t.text).add_modifier(Modifier::BOLD))
    }

    fn draw(&mut self, f: &mut Frame) {
        let t = &self.spec.theme;
        f.render_widget(Block::new().style(Style::new().fg(t.text).bg(t.background)), f.area());
        let [top, body, foot] = Layout::vertical([Constraint::Length(2), Constraint::Min(0), Constraint::Length(1)]).areas(f.area());
        let name_width = self.spec.name.chars().count() as u16 + 3;
        let [name, tabs] = Layout::horizontal([Constraint::Length(name_width), Constraint::Min(0)]).areas(top);
        f.render_widget(Paragraph::new(format!(" {}", self.spec.name)).style(Style::new().fg(t.primary).add_modifier(Modifier::BOLD)), name);
        if self.spec.screens.len() > 1 {
            f.render_widget(Tabs::new(self.spec.screens.iter().enumerate().map(|(i, s)| format!("{} {}", i + 1, s.title)))
                .select(self.screen).style(Style::new().fg(t.muted)).highlight_style(Style::new().fg(t.on_primary).bg(t.primary)).divider(" "), tabs);
        }
        let mut n = 0;
        self.items(f, body, self.spec.screens[self.screen].items, true, &mut n);
        let help = match &self.mode {
            Mode::Find => format!(" Find: {}_   Enter keep   Esc clear", self.find),
            Mode::Edit(_) => " Tab next field   ←/→ change a choice   Enter save   Esc cancel".into(),
            Mode::Delete(..) => " Delete this row?   y yes   any other key no".into(),
            _ if !self.message.is_empty() => format!(" {}", self.message),
            _ if !self.find.is_empty() => format!(" Showing rows with \"{}\"   Esc show all", self.find),
            _ if self.list().is_empty() => " ←/→ screens   ? help   q quit".into(),
            _ => " a add   e edit   d delete   space tick   / find   ? help   q quit".into(),
        };
        let color = if matches!(self.mode, Mode::Delete(..)) { t.danger } else { t.muted };
        f.render_widget(Paragraph::new(help).style(Style::new().fg(color)), foot);
        match &self.mode {
            Mode::Edit(form) => self.form(f, form),
            Mode::Help => {
                let text = "←/→ or 1-9   change screen\nTab          next table\n↑/↓          move\na            add\ne or Enter   edit\nspace        tick or untick\nd            delete\n/            find\nq            quit\n\nPress any key";
                let area = middle(f.area(), 44, 13);
                f.render_widget(Clear, area);
                f.render_widget(Paragraph::new(text).style(Style::new().bg(t.background).fg(t.text)).block(self.frame(" Keys ".into(), true)), area);
            }
            _ => {}
        }
    }

    fn form(&self, f: &mut Frame, form: &Form) {
        let (t, d) = (&self.spec.theme, &self.spec.data[form.data]);
        let mut lines = vec![];
        for (i, x) in d.fields.iter().enumerate() {
            let on = i == form.at;
            let raw = &form.values[i];
            let value = match x.kind {
                Kind::Bool => if raw == "true" { "[x]".into() } else { "[ ]".into() },
                Kind::Choice => format!("< {} >", if raw.is_empty() { "none" } else { raw }),
                Kind::Link(o) => format!("< {} >", self.rows[o].iter().find(|r| plain(&r["id"]) == *raw).map(|r| show(&r[self.spec.data[o].title])).unwrap_or("none".into())),
                _ => format!("{raw}{}", if on { "_" } else { "" }),
            };
            let hint = match x.kind { Kind::Date if raw.is_empty() => " YYYY-MM-DD", Kind::Time if raw.is_empty() => " YYYY-MM-DD HH:MM", _ => "" };
            let style = if on { Style::new().fg(t.primary).add_modifier(Modifier::BOLD) } else { Style::new().fg(t.muted) };
            lines.push(Line::from(vec![Span::styled(format!("{}{:<16}", if on { "> " } else { "  " }, x.label), style), Span::raw(value), Span::styled(hint, Style::new().fg(t.muted))]));
        }
        lines.push(Line::default());
        lines.push(Line::styled(form.error.clone(), Style::new().fg(t.danger)));
        let area = middle(f.area(), 64, d.fields.len() as u16 + 4);
        f.render_widget(Clear, area);
        let title = format!(" {} {} ", if form.id.is_some() { "Edit" } else { "Add" }, d.name.to_lowercase());
        f.render_widget(Paragraph::new(lines).style(Style::new().bg(t.background).fg(t.text)).block(self.frame(title, true)), area);
    }

    fn size(&self, i: &Item) -> Constraint {
        match i {
            Item::Heading(_) => Constraint::Length(1),
            Item::Text(s) => Constraint::Length(s.lines().count() as u16 + 1),
            Item::Stat { .. } => Constraint::Length(4),
            Item::Gauge { .. } => Constraint::Length(3),
            Item::Chart { data, by } => Constraint::Length(self.keys(*data, by).len() as u16 + 2),
            Item::Row(x) => x.iter().map(|i| self.size(i)).max_by_key(|c| if let Constraint::Length(n) = c { *n } else { u16::MAX }).unwrap_or(Constraint::Fill(1)),
            Item::Column(x) => {
                let mut n = 0;
                for i in *x { match self.size(i) { Constraint::Length(k) => n += k, c => return c } }
                Constraint::Length(n)
            }
            _ => Constraint::Fill(1),
        }
    }

    fn keys(&self, data: usize, by: &str) -> Vec<&'static str> {
        let f = self.spec.data[data].fields.iter().find(|f| f.name == by).expect("checked by the compiler");
        if f.kind == Kind::Bool { vec!["true", "false"] } else { f.choices.to_vec() }
    }

    fn items(&mut self, f: &mut Frame, area: Rect, items: &'static [Item], down: bool, n: &mut usize) {
        let areas = if down { Layout::vertical(items.iter().map(|i| self.size(i))).split(area) }
            else { Layout::horizontal(items.iter().map(|_| Constraint::Fill(1))).split(area) };
        for (i, a) in items.iter().zip(areas.iter()) { self.item(f, *a, i, n); }
    }

    fn item(&mut self, f: &mut Frame, a: Rect, i: &'static Item, n: &mut usize) {
        let t = &self.spec.theme;
        match i {
            Item::Row(x) => self.items(f, a, x, false, n),
            Item::Column(x) => self.items(f, a, x, true, n),
            Item::Heading(s) => f.render_widget(Paragraph::new(format!(" {s}")).style(Style::new().fg(t.accent).add_modifier(Modifier::BOLD)), a),
            Item::Text(s) => f.render_widget(Paragraph::new(s.lines().map(|l| Line::raw(format!(" {l}"))).collect::<Vec<_>>()).wrap(Wrap { trim: false }), a),
            Item::Stat { label, data, filter } => {
                let c = self.rows[*data].iter().filter(|r| hits(r, filter)).count();
                f.render_widget(Paragraph::new(vec![Line::styled(c.to_string(), Style::new().fg(t.primary).add_modifier(Modifier::BOLD)), Line::styled(*label, Style::new().fg(t.muted))])
                    .centered().block(self.frame(String::new(), false)), a);
            }
            Item::Gauge { label, data, filter } => {
                let (all, c) = (self.rows[*data].len(), self.rows[*data].iter().filter(|r| hits(r, filter)).count());
                let r = if all == 0 { 0.0 } else { c as f64 / all as f64 };
                f.render_widget(Gauge::default().ratio(r).label(format!("{c} of {all}")).gauge_style(Style::new().fg(t.primary).bg(t.border)).block(self.frame(format!(" {label} "), false)), a);
            }
            Item::Chart { data, by } => {
                let keys = self.keys(*data, by);
                let count = |k: &str| self.rows[*data].iter().filter(|r| hits(r, &[(*by, k)])).count();
                let top = keys.iter().map(|k| count(k)).max().unwrap_or(0).max(1);
                let wide = (a.width as usize).saturating_sub(20);
                let lines: Vec<Line> = keys.iter().map(|k| Line::from(vec![Span::styled(format!(" {:<11}", if *k == "true" { "yes" } else if *k == "false" { "no" } else { k }), Style::new().fg(t.muted)),
                    Span::styled("█".repeat(count(k) * wide / top), Style::new().fg(t.primary)), Span::raw(format!(" {}", count(k)))])).collect();
                f.render_widget(Paragraph::new(lines).block(self.frame(format!(" {} by {by} ", self.spec.data[*data].name), false)), a);
            }
            Item::Command { title, run, .. } => {
                let text = self.outputs.iter().find(|(r, _)| r == run).and_then(|(_, s)| s.lock().ok().map(|s| s.clone())).unwrap_or_default();
                f.render_widget(Paragraph::new(text).block(self.frame(format!(" {title} "), false)), a);
            }
            Item::Table { data, columns, .. } => {
                let d = &self.spec.data[*data];
                let cols: Vec<&Field> = columns.iter().filter_map(|c| d.fields.iter().find(|f| f.name == *c)).collect();
                let rows: Vec<Row> = self.visible(i).iter().map(|r| Row::new(cols.iter().map(|c| self.cell(c, r)).collect::<Vec<_>>())).collect();
                let (me, count) = (*n, rows.len());
                *n += 1;
                let on = me == self.focus;
                let block = self.frame(format!(" {} ({count}) ", d.name), on);
                if count == 0 {
                    let text = if self.find.is_empty() { " Nothing here yet. Press a to add one." } else { " Nothing matches." };
                    f.render_widget(Paragraph::new(text).style(Style::new().fg(t.muted)).block(block), a);
                    return;
                }
                let widths: Vec<Constraint> = cols.iter().map(|c| match c.kind { Kind::Bool => Constraint::Length(c.label.chars().count().max(4) as u16), Kind::Text | Kind::Long => Constraint::Fill(2), _ => Constraint::Fill(1) }).collect();
                let table = Table::new(rows, widths).header(Row::new(cols.iter().map(|c| c.label)).style(Style::new().fg(t.muted).add_modifier(Modifier::BOLD)))
                    .row_highlight_style(if on { Style::new().fg(t.on_primary).bg(t.primary) } else { Style::new() }).block(block);
                let s = &mut self.state[me];
                s.select(Some(s.selected().unwrap_or(0).min(count - 1)));
                f.render_stateful_widget(table, a, s);
            }
        }
    }
}

fn middle(a: Rect, w: u16, h: u16) -> Rect {
    let [a] = Layout::vertical([Constraint::Length(h.min(a.height))]).flex(Flex::Center).areas(a);
    let [a] = Layout::horizontal([Constraint::Length(w.min(a.width))]).flex(Flex::Center).areas(a);
    a
}
