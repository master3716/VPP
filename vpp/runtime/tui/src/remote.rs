//! Keeps the rows on the app's server. Fixed code that ships with the V++ compiler.
use std::{
    path::PathBuf,
    sync::{Arc, Mutex},
    time::Duration,
};

use crate::engine::{data_dir, Kind, Record, Server, Spec, Value};

type Rows = Vec<Vec<Record>>;
/// 401 means: sign in again.
type Answer<T> = Result<T, (u16, String)>;

pub struct Remote {
    spec: &'static Spec,
    server: &'static Server,
    base: String,
    agent: ureq::Agent,
    session: Arc<Mutex<Option<String>>>,
    file: PathBuf,
    /// Counts changes, so that rows from before a change never replace it.
    turn: Arc<Mutex<u64>>,
    fresh: Arc<Mutex<Option<(u64, Answer<Rows>)>>>,
}

#[derive(Clone)]
struct Line { agent: ureq::Agent, base: String, session: Arc<Mutex<Option<String>>> }

impl Line {
    /// One request. Returns the JSON of the answer, and the cookie that came with it.
    fn call(&self, method: &str, path: &str, body: Option<&Value>) -> Answer<(Value, Option<String>)> {
        let mut b = ureq::http::Request::builder().method(method).uri(format!("{}{path}", self.base)).header("content-type", "application/json");
        if let Some(s) = self.session.lock().ok().and_then(|s| s.clone()) { b = b.header("cookie", format!("session={s}")); }
        let r = b.body(body.map(Value::to_string).unwrap_or_default()).map_err(|e| (0, e.to_string()))?;
        let mut r = self.agent.run(r).map_err(|e| (0, format!("Cannot reach the server: {e}")))?;
        let code = r.status().as_u16();
        let cookie = r.headers().get_all("set-cookie").iter().filter_map(|v| v.to_str().ok()).find_map(|v| v.strip_prefix("session=")?.split(';').next()).map(String::from);
        let text = r.body_mut().with_config().limit(50 << 20).read_to_string().map_err(|e| (0, e.to_string()))?;
        let v: Value = serde_json::from_str(&text).unwrap_or(Value::Null);
        if code >= 400 { return Err((code, clean(v["error"].as_str().unwrap_or(&format!("The server answered {code}"))))); }
        Ok((v, cookie))
    }

    fn all(&self, spec: &'static Spec, server: &'static Server) -> Answer<Rows> {
        let mut out = vec![];
        for (d, api) in spec.data.iter().zip(server.apis) {
            let mut rows: Vec<Record> = vec![];
            for page in 1..=50 {  // the newest 5000 rows
                let (v, _) = self.call("GET", &format!("{api}?size=100&page={page}"), None)?;
                let items = v["items"].as_array().ok_or((0, "That server is not this app".to_string()))?;
                rows.extend(items.iter().filter_map(|r| Some(arrived(d, r.as_object()?.clone()))));
                if items.len() < 100 { break; }
            }
            out.push(rows);
        }
        Ok(out)
    }
}

/// Control characters would break the screen.
fn clean(s: &str) -> String { s.chars().filter(|c| *c == '\n' || !c.is_control()).collect() }

/// A row the way the parts know it: times on this computer's clock, as text.
fn arrived(d: &crate::engine::Data, mut r: Record) -> Record {
    for f in d.fields {
        if let Some(Value::Array(a)) = r.get_mut(f.name) { for v in a { if let Value::String(s) = v { *s = clean(s); } } continue; }
        let Some(Value::String(s)) = r.get_mut(f.name) else { continue };
        *s = match f.kind {
            Kind::Time => chrono::DateTime::parse_from_rfc3339(s).map(|t| t.with_timezone(&chrono::Local).format("%Y-%m-%d %H:%M").to_string()).unwrap_or_default(),
            _ => clean(s),
        };
    }
    r
}
fn leaving(d: &crate::engine::Data, r: &Record) -> Value {
    Value::Object(d.fields.iter().map(|f| {
        let mut v = r.get(f.name).cloned().unwrap_or(Value::Null);
        if let (Kind::Time, Value::String(s)) = (f.kind, &v) {
            if let Some(t) = chrono::NaiveDateTime::parse_from_str(s, "%Y-%m-%d %H:%M").ok().and_then(|t| t.and_local_timezone(chrono::Local).earliest()) { v = Value::String(t.to_rfc3339()); }
        }
        (f.name.to_string(), v)
    }).collect())
}

impl Remote {
    pub fn new(spec: &'static Spec) -> Option<Self> {
        let server = spec.server.as_ref()?;
        let base = std::env::var("VPP_SERVER").ok().filter(|v| !v.is_empty()).unwrap_or(server.address.into()).trim_end_matches('/').to_string();
        let agent = ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(15))).http_status_as_error(false).max_redirects(0).build().into();
        let file = data_dir().join(spec.file).with_extension("session");
        // A session only goes to the server that gave it.
        let session = std::fs::read_to_string(&file).ok().and_then(|t| t.split_once('\n').filter(|(b, _)| *b == base).map(|(_, s)| s.trim().to_string()));
        let me = Self { spec, server, base, agent, session: Arc::new(Mutex::new(session)), file, turn: Arc::default(), fresh: Arc::default() };
        let (line, turn, fresh) = (me.line(), me.turn.clone(), me.fresh.clone());
        std::thread::spawn(move || loop {
            let ready = !server.login || line.session.lock().is_ok_and(|s| s.is_some());
            if ready {
                let at = turn.lock().map(|t| *t).unwrap_or(0);
                let got = line.all(spec, server);
                if let Ok(mut f) = fresh.lock() { *f = Some((at, got)); }
            }
            for _ in 0..20 {  // five seconds, or at once after a sign-in
                std::thread::sleep(Duration::from_millis(250));
                if !ready && line.session.lock().is_ok_and(|s| s.is_some()) { break; }
            }
        });
        Some(me)
    }
    fn line(&self) -> Line { Line { agent: self.agent.clone(), base: self.base.clone(), session: self.session.clone() } }
    pub fn needs_sign_in(&self) -> bool { self.server.login && self.session.lock().is_ok_and(|s| s.is_none()) }
    pub fn address(&self) -> &str { &self.base }

    /// New rows, when they arrived since the last time.
    pub fn fresh(&mut self) -> Option<Result<Rows, String>> {
        let (at, got) = self.fresh.lock().ok()?.take()?;
        match got {
            Err((401, _)) if self.server.login => { self.forget(); None }
            Err((_, e)) => Some(Err(e)),
            Ok(rows) => (at == *self.turn.lock().ok()?).then_some(Ok(rows)),
        }
    }

    fn change<T>(&mut self, r: Answer<T>) -> Result<T, String> {
        if let Ok(mut t) = self.turn.lock() { *t += 1; }
        r.map_err(|(code, e)| { if code == 401 && self.server.login { self.forget(); } e })
    }
    /// Adds a row, or changes one. Returns it the way the server kept it.
    pub fn put(&mut self, data: usize, id: Option<u64>, row: &Record) -> Result<Record, String> {
        let (d, api) = (&self.spec.data[data], self.server.apis[data]);
        let (method, path) = match id { Some(id) => ("PUT", format!("{api}/{id}")), None => ("POST", api.to_string()) };
        let r = self.line().call(method, &path, Some(&leaving(d, row)));
        let (v, _) = self.change(r)?;
        v.as_object().map(|o| arrived(d, o.clone())).ok_or("The server gave a strange answer".into())
    }
    pub fn delete(&mut self, data: usize, id: u64) -> Result<(), String> {
        let r = self.line().call("DELETE", &format!("{}/{id}", self.server.apis[data]), None);
        self.change(r).map(|_| ())
    }

    pub fn sign_in(&mut self, email: &str, password: &str) -> Result<Rows, String> {
        self.forget();
        let (_, cookie) = self.line().call("POST", "/api/auth/login", Some(&serde_json::json!({ "email": email, "password": password }))).map_err(|(_, e)| e)?;
        let token = cookie.ok_or("The server gave no session")?;
        if let Ok(mut s) = self.session.lock() { *s = Some(token.clone()); }
        if let Err(e) = self.keep(&token) { return Err(format!("Could not save the session: {e}")); }
        let r = self.line().all(self.spec, self.server);
        self.change(r)
    }
    /// Only this user of the computer can read the file.
    fn keep(&self, token: &str) -> std::io::Result<()> {
        use std::io::Write;
        if let Some(p) = self.file.parent() { std::fs::create_dir_all(p)?; }
        let _ = std::fs::remove_file(&self.file);
        let mut o = std::fs::OpenOptions::new();
        o.write(true).create_new(true);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut o, 0o600);
        writeln!(o.open(&self.file)?, "{}\n{token}", self.base)
    }
    fn forget(&mut self) {
        if let Ok(mut s) = self.session.lock() { *s = None; }
        let _ = std::fs::remove_file(&self.file);
    }
    pub fn sign_out(&mut self) {
        let _ = self.line().call("POST", "/api/auth/logout", None);
        self.forget();
    }
}
