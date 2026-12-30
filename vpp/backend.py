"""Generates the Rust server."""
import hashlib
import re

from . import app as A
from . import race
from .parser import ListOf, VppError

SQL = {"text": "TEXT", "long": "TEXT", "email": "TEXT", "url": "TEXT", "file": "TEXT", "image": "TEXT", "choice": "TEXT", "int": "BIGINT",
       "number": "DOUBLE PRECISION", "bool": "BOOLEAN", "date": "DATE", "time": "TIMESTAMPTZ"}
RUST = {"text": "String", "long": "String", "email": "String", "url": "String", "file": "String", "image": "String", "choice": "String", "int": "i64",
        "number": "f64", "bool": "bool", "date": "NaiveDate", "time": "DateTime<Utc>"}
TEXTY = {"text", "long", "email", "url", "choice", "file", "image"}
LIMITS = {"text": 500, "long": 20000, "email": 254, "url": 2000, "file": 300, "image": 300}


def q(s):
    return "'" + s.replace("'", "''") + "'"


def rs(s):
    out = ['"']
    for c in s:
        out.append({'"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}.get(c, c))
    return "".join(out) + '"'


def ident(n):
    return "r#" + n if n in A.RUST_WORDS else n


def rust_type(f):
    if f.type == "list":
        return f"Vec<{RUST[f.item]}>"
    return RUST.get(f.type, "i64")


def default_of(f):
    if f.type == "list":
        return f.default or ListOf()
    return False if f.type == "bool" and f.default is None and not f.optional else f.default


def rust_literal(f, d):
    if isinstance(d, ListOf):
        return "vec![" + ", ".join(repr(float(v)) if f.item == "number" else rs(v) + ".to_string()" if isinstance(v, str) else str(v) for v in d) + "]"
    if isinstance(d, bool):
        return str(d).lower()
    if f.type == "number":
        return repr(float(d))
    if isinstance(d, str):
        return rs(d) + ".to_string()"
    return str(d)


def sql_type(f):
    return SQL[f.item] + "[]" if f.type == "list" else SQL[f.type]


def owned(m):
    return bool(m.crud and m.crud.mod("owned"))


def ordered(app):
    done, busy, out = set(), set(), []

    def go(m):
        if m.name in done:
            return
        if m.name in busy:
            raise VppError(f"{m.name} is part of a circle of links", m.loc)
        busy.add(m.name)
        for f in m.fields:
            if f.type in app.models:
                go(app.models[f.type])
        done.add(m.name)
        out.append(m)
    for m in app.models.values():
        if m.crud or m is app.user:
            go(m)
    return out


def schema_lines(app):
    """(sql, loc) for every line of the schema."""
    L = []
    start = app.pg.loc if app.pg else app.start
    if app.user:
        models = [app.user] + [m for m in ordered(app) if m is not app.user]
    else:
        models = ordered(app)
    for m in models:
        L.append((f'CREATE TABLE IF NOT EXISTS "{m.table}" (', m.loc))
        L.append(("    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,", m.loc))
        for f in m.fields:
            if f.type == "password":
                L.append(("    password_hash TEXT NOT NULL,", f.loc))
                continue
            if f.type in app.models:
                r = app.models[f.type]
                t = f'BIGINT{"" if f.optional else " NOT NULL"} REFERENCES "{r.table}"(id)' + (
                    " ON DELETE SET NULL" if f.optional else " ON DELETE CASCADE" if m.guard and m.guard.name == "follows" and m.guard.args[0].text == f.name else "")
            else:
                t = sql_type(f) + ("" if f.optional else " NOT NULL")
                d = default_of(f)
                if d is not None:
                    t += " DEFAULT " + default_sql(f)
                if f.type == "choice":
                    t += f' CHECK ("{f.name}" IN ({", ".join(q(o) for o in f.options)}))'
                if f.choices:
                    t += f' CHECK ("{f.name}" <@ ARRAY[{", ".join(q(o) for o in f.choices)}]::TEXT[])'
                if m is app.user and f.name == "email":
                    t += " UNIQUE"
            L.append((f'    "{f.name}" {t},', f.loc))
        if owned(m):
            L.append((f'    owner_id BIGINT NOT NULL REFERENCES "{app.user.table}"(id) ON DELETE CASCADE,',
                      m.crud.mod("owned").loc))
        if m is app.user and app.admins:
            L.append(("    is_admin BOOLEAN NOT NULL DEFAULT false,", app.admins.loc))
        if m is app.user and app.accounts_need_email:
            L.append(("    email_ok BOOLEAN NOT NULL DEFAULT false,", app.login.loc))
        if m is app.user and app.google:
            L.append(("    google_id TEXT UNIQUE,", app.google.loc))
        L.append(("    created_at TIMESTAMPTZ NOT NULL DEFAULT now()", m.loc))
        L.append((");", m.loc))
        if m is app.user and app.admins:
            L.append((f'ALTER TABLE "{m.table}" ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT false;', app.admins.loc))
            L.append((f'UPDATE "{m.table}" SET is_admin = true WHERE id = (SELECT MIN(id) FROM "{m.table}") AND NOT EXISTS (SELECT 1 FROM "{m.table}" WHERE is_admin);', app.admins.loc))
        if m.guard and m.guard.name == "admins":
            L.append((f'CREATE TABLE IF NOT EXISTS "{m.table}_admins" (row_id BIGINT NOT NULL REFERENCES "{m.table}"(id) ON DELETE CASCADE, '
                      f'user_id BIGINT NOT NULL REFERENCES "{app.user.table}"(id) ON DELETE CASCADE, PRIMARY KEY (row_id, user_id));', m.guard.loc))
        if m.crud and m.crud.mod("unique"):
            u = m.crud.mod("unique")
            L.append((f'CREATE UNIQUE INDEX IF NOT EXISTS "{m.table}_unique" ON "{m.table}" ({", ".join(chr(34) + a.text + chr(34) for a in u.args)});', u.loc))
        if owned(m):
            L.append((f'CREATE INDEX IF NOT EXISTS "{m.table}_owner" ON "{m.table}" (owner_id);', m.crud.mod("owned").loc))
        for f in m.fields:
            if f.type in app.models:
                L.append((f'CREATE INDEX IF NOT EXISTS "{m.table}_{f.name}" ON "{m.table}" ("{f.name}");', f.loc))
    L += fixed_lines(app)
    if not L:
        L.append(("SELECT 1;", start))
    return L


def fixed_lines(app):
    L = []
    if app.login:
        l = app.login.loc
        L += [("CREATE TABLE IF NOT EXISTS sessions (", l), ("    token_hash TEXT PRIMARY KEY,", l),
              (f'    user_id BIGINT NOT NULL REFERENCES "{app.user.table}"(id) ON DELETE CASCADE,', l),
              ("    expires_at TIMESTAMPTZ NOT NULL", l), (");", l),
              ("CREATE TABLE IF NOT EXISTS login_attempts (key TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now());", l),
              ("CREATE INDEX IF NOT EXISTS login_attempts_key ON login_attempts (key);", l)]
    if app.login and app.mail:
        L.append((f'CREATE TABLE IF NOT EXISTS links (token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES "{app.user.table}"(id) ON DELETE CASCADE, '
                  "kind TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL);", app.mail.loc))
    if app.files:
        L.append(("CREATE TABLE IF NOT EXISTS files (key TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, data BYTEA NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now());", app.files.loc))
    if app.jobs:
        L.append(("CREATE TABLE IF NOT EXISTS job_runs (name TEXT PRIMARY KEY, last_run TIMESTAMPTZ NOT NULL);",
                  app.jobs[0].loc))
    return L


def default_sql(f):
    d = default_of(f)
    if isinstance(d, ListOf):
        return f"ARRAY[{', '.join(q(v) if isinstance(v, str) else str(v) for v in d)}]::{sql_type(f)}"
    return "" if d is None else str(d).upper() if isinstance(d, bool) else q(d) if isinstance(d, str) else str(d)


def tables(app, f):
    """What the database must look like. The server compares it with what is there, and changes only what differs."""
    start = app.pg.loc if app.pg else app.start
    f.w("//! The tables this app needs.\nuse crate::migrate::{Col, Table};\n\npub static TABLES: &[Table] = &[", start)
    models = ([app.user] if app.user else []) + [m for m in ordered(app) if m is not app.user]

    def col(name, kind, loc, was="", empty=False, default="", choices=(), link="", unique=False):
        f.w(f"        Col {{ name: {rs(name)}, was: {rs(was)}, kind: {rs(kind)}, empty: {str(empty).lower()}, default: {rs(default)}, "
            f"choices: &[{', '.join(map(rs, choices))}], link: {rs(link)}, unique: {str(unique).lower()}, at: {rs(str(loc))} }},", loc)
    for m in models:
        u = m.crud and m.crud.mod("unique")
        f.w(f"    Table {{ name: {rs(m.table)}, was: {rs(m.was)}, at: {rs(str(u.loc if u else m.loc))}, unique: &[{', '.join(rs(a.text) for a in u.args) if u else ''}], cols: &[", m.loc)
        for x in m.fields:
            if x.type == "password":
                col("password_hash", "TEXT", x.loc)
            elif x.type in app.models:
                gone = " ON DELETE SET NULL" if x.optional else " ON DELETE CASCADE" if m.guard and m.guard.name == "follows" and m.guard.args[0].text == x.name else ""
                col(x.name, "BIGINT", x.loc, x.was, x.optional, link=f'REFERENCES "{app.models[x.type].table}"(id){gone}')
            else:
                col(x.name, sql_type(x), x.loc, x.was, x.optional, default_sql(x), x.options or x.choices, unique=m is app.user and x.name == "email")
        if owned(m):
            col("owner_id", "BIGINT", m.crud.mod("owned").loc, link=f'REFERENCES "{app.user.table}"(id) ON DELETE CASCADE')
        if m is app.user and app.admins:
            col("is_admin", "BOOLEAN", app.admins.loc, default="FALSE")
        if m is app.user and app.accounts_need_email:
            col("email_ok", "BOOLEAN", app.login.loc, default="FALSE")
        if m is app.user and app.google:
            col("google_id", "TEXT", app.google.loc, empty=True, unique=True)
        f.w("    ] },", m.loc)
    f.w("];", start)


def rest_lines(app):
    """Tables of the runtime, which only it uses."""
    L = []
    if app.admins:
        t = app.user.table
        L.append((f'UPDATE "{t}" SET is_admin = true WHERE id = (SELECT MIN(id) FROM "{t}") AND NOT EXISTS (SELECT 1 FROM "{t}" WHERE is_admin);', app.admins.loc))
    for m in app.models.values():
        if m.guard and m.guard.name == "admins":
            if m.was:
                L.append((f'ALTER TABLE IF EXISTS "{m.was}_admins" RENAME TO "{m.table}_admins";', m.loc))
            L.append((f'CREATE TABLE IF NOT EXISTS "{m.table}_admins" (row_id BIGINT NOT NULL REFERENCES "{m.table}"(id) ON DELETE CASCADE, '
                      f'user_id BIGINT NOT NULL REFERENCES "{app.user.table}"(id) ON DELETE CASCADE, PRIMARY KEY (row_id, user_id));', m.guard.loc))
    L += fixed_lines(app)
    return L or [("SELECT 1;", app.pg.loc)]


def schema_sql(app):
    return "\n".join(t for t, _ in schema_lines(app))


def generate(app):
    out, start = app.out, app.loc("backend")
    L = lambda s: s.loc
    ver = [app.pg.loc, start] if app.pg else [start]
    out.runtime("backend/Cargo.toml", "backend/Cargo.toml", ver + [x.loc for x in (app.mq, app.mail, app.google) if x],
                "the libraries the server needs", FEATURES=", ".join(f'"{n}"' for n, x in (("rabbitmq", app.mq), ("mail", app.mail), ("google", app.google)) if x))
    out.runtime("backend/Cargo.lock", "backend/Cargo.lock", ver, "exact versions of the libraries")
    out.runtime("backend/src/support.rs", "backend/src/support.rs", [start], "support code for every server")
    if app.pg:
        f = out.file("backend/src/schema.sql")
        f.w("-- Tables that only the server itself uses.", start)
        for t, loc in rest_lines(app):
            f.w(t, loc)
        out.runtime("backend/src/migrate.rs", "backend/src/migrate.rs", [app.pg.loc], "changes the tables when the script changes")
        g = out.file("backend/src/schema.rs")
        tables(app, g)
        text = re.sub(r', at: "[^"]*"', "", g.text()) + f.text()  # a line that only moved changes nothing
        g.w(f'pub const MARK: &str = "{hashlib.sha256(text.encode()).hexdigest()[:16]}";', app.pg.loc)
        out.decide(app.pg.loc, "When data changes in the script, the server changes its tables at the next start. It never deletes data by itself.")
    if app.login:
        lim, ses = app.login.mod("limit"), app.login.mod("session")
        rate = lim.args[0] if lim else None
        days = A.seconds(ses.args[0]) if ses else 7 * 86400
        out.runtime("backend/src/auth.rs", "backend/src/auth.rs", [L(app.login)], "accounts and sessions",
                    USER=app.user.name, TABLE=f'\\"{app.user.table}\\"', SESSION=str(days),
                    LIMIT=str(int(rate.value) if rate else 5), WINDOW=str(A.SECONDS[rate.unit] if rate else 60),
                    **confirming(app))
        t = f'\\"{app.user.table}\\"'
        if app.mail:
            confirm = CONFIRM.replace("@@TABLE@@", t).replace("@@USER@@", app.user.name) if app.mail.mod("confirm") else ""
            out.runtime("backend/src/links.rs", "backend/src/links.rs", [app.mail.loc], "links in emails", USER=app.user.name, TABLE=t, APP=rs(app.prog.name),
                        CONFIRM=confirm, NOW_OK=", email_ok = true" if app.accounts_need_email else "")
        if app.google:
            name = app.google_name()
            out.runtime("backend/src/google.rs", "backend/src/google.rs", [app.google.loc], "sign-in with Google", USER=app.user.name, TABLE=t,
                        CLOSED=str(bool(app.login.mod("closed"))).lower(), NAME=f'{rs(name.name)}: name,' if name else "")
    if app.mail:
        out.runtime("backend/src/mail.rs", "backend/src/mail.rs", [app.mail.loc], "sends email", FROM=rs(app.mail.args[0]))
    if app.admins:
        out.runtime("backend/src/roles.rs", "backend/src/roles.rs", [app.admins.loc], "admins",
                    TABLE=f'\\"{app.user.table}\\"', NAME=f'\\"{app.user.title_field().name}\\"')
    if app.mq:
        out.runtime("backend/src/mq.rs", "backend/src/mq.rs", [app.mq.loc], "RabbitMQ connection")
    compute(app)
    if app.files:
        who = [m for m in app.models.values() if m.crud and any(f.type in ("file", "image") for f in m.fields)]
        read, write = (any(access(app, m)[i] for m in who) for i in (0, 1))
        out.runtime("backend/src/files.rs", "backend/src/files.rs", [app.files.loc], "uploads", USE="" if read and write else "use crate::auth::Session;\n",
                    READER="" if read else "_: Session, ", WRITER="" if write else "_: Session, ")
        out.decide(app.files.loc, ("Anyone" if write else "Every signed-in user") + " can upload files of up to 10 MB. They are kept in the database. "
                   "Someone who has the address of a file can open it" + ("." if read else ", if they are signed in."))
    if app.jobs:
        out.runtime("backend/src/jobs.rs", "backend/src/jobs.rs", [L(j) for j in app.jobs], "timed jobs")
    models(app)
    api(app)
    ai(app)
    main_rs(app)


CONFIRM = """
#[derive(serde::Deserialize)]
pub struct Confirm {
    token: String,
}

pub async fn confirm(State(app): State<App>, Body(input): Body<Confirm>) -> Result<Response, AppError> {
    let id = take(&app, &input.token, "confirm-email").await?;
    sqlx::query("UPDATE @@TABLE@@ SET email_ok = true WHERE id = $1").bind(id).execute(&app.db).await?;
    auth::start(&app, @@USER@@::find(&app, id).await?, StatusCode::OK).await
}"""


def confirming(app):
    """The parts of auth.rs that ask people to prove their address."""
    if not (app.mail and app.mail.mod("confirm")):
        return {"EMAIL_OK": "", "BOOL": "", "OK": "", "UNCONFIRMED": "", "SIGNED_UP": "start(&app, user, StatusCode::CREATED).await"}
    return {"EMAIL_OK": ", email_ok", "BOOL": ", bool", "OK": ", email_ok",
            "UNCONFIRMED": """
    if !email_ok {
        crate::links::confirm_later(&app, id, &email).await?;
        return Err(AppError::bad("Open the link that we sent to your email first"));
    }""", "SIGNED_UP": """if let Err(e) = crate::links::confirm_later(&app, user.id, &user.email).await {
        tracing::error!("a link was not sent: {e}"); // signing in sends another one
    }
    Ok((StatusCode::ACCEPTED, Json(serde_json::json!({ "sent": "Almost done. Open the link that we sent to your email" }))).into_response())"""}


def models(app):
    f = app.out.file("backend/src/model.rs")
    start = app.loc("backend")
    ms = [m for m in app.models.values() if m.crud or m is app.user]
    if not ms:
        f.w("//! No data in this script.", start)
        return
    f.w("//! Data types, one for each `data` in the script.\n#![allow(unused_imports)]", start)
    f.w("use chrono::{DateTime, NaiveDate, Utc};\nuse serde::{Deserialize, Serialize};\nuse sqlx::FromRow;\n", start)
    f.w("use crate::{support::{looks_like_email, looks_like_url, AppError}, App};", start)
    for m in ms:
        f.w(f"\n// @vpp {m.loc} data {m.name}\n#[derive(Debug, Clone, Serialize, FromRow)]\npub struct {m.name} {{\n    pub id: i64,", m.loc)
        for x in m.fields:
            if x.type != "password":
                t = rust_type(x)
                f.w(f"    pub {ident(x.name)}: {f'Option<{t}>' if x.optional else t},", x.loc)
        if m is app.user and app.admins:
            f.w("    pub is_admin: bool,", app.admins.loc)
        f.w("    pub created_at: DateTime<Utc>,\n}", m.loc)
        cols = columns(m)
        if m is app.user and app.admins:
            cols += ", is_admin"
        if m is app.user:
            f.w(f"\nimpl {m.name} {{", m.loc)
            sql = f'SELECT {cols} FROM "{m.table}" WHERE id = $1'
            f.w(f"    pub async fn find(app: &App, id: i64) -> Result<Self, AppError> {{\n"
                f"        Ok(sqlx::query_as({rs(sql)}).bind(id).fetch_one(&app.db).await?)\n    }}\n}}", app.login.loc)
        inp = f"{m.name}SignUp" if m is app.user else f"{m.name}Input"
        loc = app.login.loc if m is app.user else m.crud.loc
        f.w(f"\n#[derive(Debug, Deserialize)]\n#[allow(dead_code)]\npub struct {inp} {{", loc)
        for x in m.fields:
            t = "String" if x.type == "password" else rust_type(x)
            opt = x.optional or default_of(x) is not None
            f.w(f"    pub {ident(x.name)}: {f'Option<{t}>' if opt else t},", x.loc)
        f.w(f"}}\n\nimpl {inp} {{\n    #[allow(dead_code)]\n    pub fn check(&self) -> Result<(), AppError> {{", loc)
        for x in m.fields:
            if x.type == "list":
                f.w(f"        if let Some(v) = &self.{ident(x.name)} {{", x.loc)
                for l in list_rules(x.item, x.choices, A.label(x.name)):
                    f.w("            " + l, x.loc)
                f.w("        }", x.loc)
            if x.type not in TEXTY:
                continue
            opt = x.optional or default_of(x) is not None
            name, lab, ln = ident(x.name), A.label(x.name), []
            if x.type == "choice":
                ln.append(f"if ![{', '.join(rs(o) for o in x.options)}].contains(&v.as_str()) {{ "
                          f"return Err(AppError::bad({rs(f'{lab}: pick one of the choices')})); }}")
            else:
                if not opt:
                    ln.append(f"if v.trim().is_empty() {{ return Err(AppError::bad({rs(f'{lab} is required')})); }}")
                ln.append(f"if v.chars().count() > {LIMITS[x.type]} {{ return Err(AppError::bad({rs(f'{lab} is too long')})); }}")
                if x.type == "email":
                    ln.append(f"if !looks_like_email(v.trim()) {{ return Err(AppError::bad({rs(f'{lab} is not an email address')})); }}")
                if x.type == "url":
                    ln.append(f"if !looks_like_url(v) {{ return Err(AppError::bad({rs(f'{lab} must start with https:// or http://')})); }}")
            f.w((f"        if let Some(v) = &self.{name} {{" if opt else f"        {{\n            let v = &self.{name};"), x.loc)
            for l in ln:
                f.w("            " + l, x.loc)
            f.w("        }", x.loc)
        f.w("        Ok(())\n    }", loc)
        if m is app.user:
            fs = m.fields
            names = ", ".join("password_hash" if x.type == "password" else f'"{x.name}"' for x in fs)
            sql = f'INSERT INTO "{m.table}" ({names}) VALUES ({", ".join(f"${i}" for i in range(1, len(fs) + 1))}) RETURNING {cols}'
            if app.admins:  # the lock makes two first visitors take turns, so there is one first account
                sql = sql.replace(") VALUES (", ", is_admin) VALUES (").replace(") RETURNING", f', NOT EXISTS (SELECT 1 FROM "{m.table}")) RETURNING')
            f.w("\n    #[allow(dead_code)]\n    pub async fn insert(self, app: &App, password_hash: String) -> Result<" + m.name + ", AppError> {", loc)
            if app.admins:
                f.w("        let mut tx = app.db.begin().await?;\n        sqlx::query(crate::roles::LOCK).execute(&mut *tx).await?;", app.admins.loc)
            f.w(f"        {'let user = ' if app.admins else 'Ok('}sqlx::query_as({rs(sql)})", loc)
            for x in fs:
                f.w("            ." + ("bind(password_hash)" if x.type == "password" else f"bind({value(x, 'self')})"), x.loc)
            f.w("            .fetch_one(&mut *tx).await?;\n        tx.commit().await?;\n        Ok(user)\n    }" if app.admins
                else "            .fetch_one(&app.db).await?)\n    }", loc)
        f.w("}", loc)


def list_rules(item, choices, lab):
    """Rust lines that check a list called v."""
    def no(test, why):
        return f"if {test} {{ return Err(AppError::bad({rs(f'{lab}: {why}')})); }}"
    out = [no("v.len() > 200", "at most 200 values")]
    if choices:
        out.append(no(f"v.iter().any(|x| ![{', '.join(rs(o) for o in choices)}].contains(&x.as_str()))", "pick from the choices"))
        out.append(no("v.iter().enumerate().any(|(i, x)| v[..i].contains(x))", "pick each choice once"))
    elif item in LIMITS:
        out.append(no("v.iter().any(|x| x.trim().is_empty())", "a value is empty"))
        out.append(no(f"v.iter().any(|x| x.chars().count() > {LIMITS[item]})", "a value is too long"))
        if item == "email":
            out.append(no("!v.iter().all(|x| looks_like_email(x.trim()))", "use email addresses"))
        if item == "url":
            out.append(no("!v.iter().all(|x| looks_like_url(x))", "each must start with https:// or http://"))
    elif item == "number":
        out.append(no("!v.iter().all(|x| x.is_finite())", "use numbers"))
    return out


def columns(m):
    return ", ".join(["id"] + [f'"{x.name}"' for x in m.fields if x.type != "password"] + ["created_at"])


def value(x, src):
    d = default_of(x)
    v = f"{src}.{ident(x.name)}"
    return f"{v}.unwrap_or({rust_literal(x, d)})" if d is not None and not x.optional else v


def access(app, m):
    c = m.crud
    pub = c.mod("public")
    if owned(m) and pub and pub.args:
        raise VppError(".owned() and .public(write) cannot be used together", pub.loc)
    return (not app.login or bool(pub)), (not app.login or bool(pub and pub.args))


def filters(app, m):
    return [x for x in m.fields if x.type in ("choice", "bool") or x.type in app.models]


def actions(m):
    only = m.crud.mod("only")
    return [a.text for a in only.args] if only else ["list", "create", "update", "delete"]


def calendars(app, m):
    """Dates that a calendar on the web goes by. The list can then be asked for one month."""
    return sorted({str(s.kwargs["by"]) for s in A.walk(app.block("web-ui")) if s.head == "calendar" and s.args[0].text == m.name and "by" in s.kwargs})


def charts(app, m):
    """Fields that a chart on the web groups by."""
    return sorted({s.kwargs["by"].text for s in A.walk(app.block("web-ui"))
                   if s.head == "chart" and s.args[0].text == m.name and "by" in s.kwargs})


def api(app):
    f = app.out.file("backend/src/api.rs")
    start = app.loc("backend")
    f.w("//! API routes for rows and for `route` lines.\n#![allow(unused_imports, unused_variables)]", start)
    f.w("use axum::{extract::{Path, Query, State}, http::StatusCode, Json};\nuse chrono::{DateTime, NaiveDate, Utc};\n"
        "use serde::{Deserialize, Serialize};\nuse serde_json::Value;\n", start)
    if app.login:
        f.w("use crate::auth::Session;", app.login.loc)
    f.w("use crate::{ai, model::*, support::*, App};", start)
    if any(m.crud and ranked(app, m) for m in app.models.values()):
        f.w("\n#[derive(Deserialize)]\npub struct Points {\n    add: i64,\n}", start)
    for m in app.models.values():
        if m.crud:
            crud(app, f, m)
    if app.admins:
        roles(app, f)
    for s in app.routes:
        route(app, f, s)


def ranked(app, m):
    """The number fields that a ranking on the web adds points to."""
    return sorted({str(s.kwargs["by"]) for s in A.walk(app.block("web-ui")) if s.head == "ranking" and s.args[0].text == m.name and "by" in s.kwargs})


def roles(app, f):
    """What the signed-in person may change, and the admins of single rows."""
    ms, loc = [m for m in app.models.values() if m.guard and m.guard.name == "admins"], app.admins.loc
    f.w("\n#[derive(Serialize)]\npub struct May {\n    admin: bool,\n    rows: std::collections::BTreeMap<&'static str, Vec<i64>>,\n}\n\n"
        "/// The pages use this to leave out buttons. Every route checks again for itself.\n"
        "pub async fn may(State(app): State<App>, session: Session) -> Result<Json<May>, AppError> {\n"
        f"    let {'mut ' if ms else ''}rows = std::collections::BTreeMap::new();", loc)
    for m in ms:
        sql = f'SELECT row_id FROM "{m.table}_admins" WHERE user_id = $1 ORDER BY row_id'
        f.w(f"    let own: Vec<(i64,)> = sqlx::query_as({rs(sql)}).bind(session.user_id).fetch_all(&app.db).await?;\n"
            f"    rows.insert({rs(m.api)}, own.into_iter().map(|(id,)| id).collect());", m.guard.loc)
    f.w("    Ok(Json(May { admin: session.is_admin(&app).await?, rows }))\n}", loc)
    for m in ms:
        t, one, loc = m.table, A.snake(m.name), m.guard.loc
        f.w(f"\n/// Admins can change every row, and a row's own admins can change that row.\n"
            f"async fn may_change_{one}(app: &App, session: &Session, id: i64) -> Result<(), AppError> {{\n"
            f"    let (own,): (bool,) = sqlx::query_as({rs(f'SELECT EXISTS(SELECT 1 FROM {chr(34)}{t}_admins{chr(34)} WHERE row_id = $1 AND user_id = $2)')}).bind(id).bind(session.user_id).fetch_one(&app.db).await?;\n"
            f"    if own {{ Ok(()) }} else {{ session.must_be_admin(app).await }}\n}}\n\n"
            f"pub async fn admins_of_{one}(State(app): State<App>, session: Session, Path(id): Path<i64>) -> Result<Json<Vec<i64>>, AppError> {{\n"
            f"    session.must_be_admin(&app).await?;\n"
            f"    let rows: Vec<(i64,)> = sqlx::query_as({rs(f'SELECT user_id FROM {chr(34)}{t}_admins{chr(34)} WHERE row_id = $1 ORDER BY user_id')}).bind(id).fetch_all(&app.db).await?;\n"
            f"    Ok(Json(rows.into_iter().map(|(id,)| id).collect()))\n}}\n", loc)
        for verb_, sql in (("add", f'INSERT INTO "{t}_admins" (row_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING'),
                           ("remove", f'DELETE FROM "{t}_admins" WHERE row_id = $1 AND user_id = $2')):
            f.w(f"pub async fn {verb_}_admin_of_{one}(State(app): State<App>, session: Session, Path((id, user)): Path<(i64, i64)>) -> Result<StatusCode, AppError> {{\n"
                f"    session.must_be_admin(&app).await?;\n    sqlx::query({rs(sql)}).bind(id).bind(user).execute(&app.db).await?;\n    Ok(StatusCode::NO_CONTENT)\n}}\n", loc)


def crud(app, f, m):
    c, T, t = m.crud, m.name, m.table
    read_open, write_open = access(app, m)
    own_read, own = owned(m) and not read_open, owned(m)
    acts, cols, fs = actions(m), columns(m), m.fields
    f.w(f"\n// @vpp {c.loc} crud({T})", c.loc)
    if "list" in acts:
        flt = filters(app, m)
        search = [a.text for a in c.mod("search").args] if c.mod("search") else []
        size = c.mod("page").args[0] if c.mod("page") else 20
        f.w(f"#[derive(Deserialize)]\npub struct {T}Query {{\n    page: Option<i64>,\n    size: Option<i64>,", c.loc)
        if search:
            f.w("    q: Option<String>,", c.mod("search").loc)
        for x in flt:
            f.w(f"    {ident(x.name)}: Option<{rust_type(x)}>,", x.loc)
        spans = [m.field(n, c.loc, "calendar") for n in calendars(app, m)]
        for x in spans:
            f.w(f"    {x.name}_from: Option<{rust_type(x)}>,\n    {x.name}_to: Option<{rust_type(x)}>,", x.loc)
        f.w("}\n", c.loc)
        where, binds = [], []
        if own_read:
            binds.append(("session.user_id", c.mod("owned").loc))
            where.append(f"owner_id = ${len(binds)}")
        if search:
            binds.append(("&search", c.mod("search").loc))
            n = len(binds)
            where.append(f"(${n}::text IS NULL OR " + " OR ".join(f'"{x}" ILIKE ${n}' for x in search) + ")")
        for x in flt:
            binds.append((f"&query.{ident(x.name)}", x.loc))
            n, ty = len(binds), "bigint" if x.type in app.models else SQL[x.type].lower()
            where.append(f'(${n}::{ty} IS NULL OR "{x.name}" = ${n})')
        for x in spans:
            for end, op in (("from", ">="), ("to", "<")):
                binds.append((f"&query.{x.name}_{end}", x.loc))
                where.append(f'(${len(binds)}::{SQL[x.type].lower()} IS NULL OR "{x.name}" {op} ${len(binds)})')
        w = (" WHERE " + " AND ".join(where)) if where else ""
        if c.mod("sort"):
            name, desc = app.sort_column(m, c.mod("sort"))
        else:
            name, desc = "created_at", True
        sf = next((x for x in fs if x.name == name), None)
        key = f'"{name}"'
        if sf and sf.type == "choice":
            key = f"array_position(ARRAY[{', '.join(q(o) for o in sf.options)}], {key})"
        order = f"{key} {'DESC' if desc else 'ASC'} NULLS LAST, id {'DESC' if desc else 'ASC'}"
        sess = "session: Session, " if not read_open else ""
        f.w(f"pub async fn list_{t}(State(app): State<App>, {sess}Query(query): Query<{T}Query>) -> Result<Json<Page<{T}>>, AppError> {{\n"
            f"    let (page, size) = (query.page.unwrap_or(1).clamp(1, 1_000_000), query.size.unwrap_or({size}).clamp(1, 100));", c.loc)
        if search:
            f.w('    let search = query.q.as_deref().filter(|q| !q.trim().is_empty()).map(like);', c.mod("search").loc)
        k = len(binds)
        list_sql = f'SELECT {cols} FROM "{t}"{w} ORDER BY {order} LIMIT ${k + 1} OFFSET ${k + 2}'
        count_sql = f'SELECT COUNT(*) FROM "{t}"{w}'
        f.w(f"    let items = sqlx::query_as({rs(list_sql)})", c.loc)
        for b, loc in binds:
            f.w(f"        .bind({b})", loc)
        f.w(f"        .bind(size).bind((page - 1) * size).fetch_all(&app.db).await?;\n"
            f"    let (total,): (i64,) = sqlx::query_as({rs(count_sql)})", c.loc)
        for b, loc in binds:
            f.w(f"        .bind({b})", loc)
        f.w("        .fetch_one(&app.db).await?;\n    Ok(Json(Page { items, total, page, size }))\n}\n", c.loc)
    for by in charts(app, m):
        x = m.field(by, c.loc, "chart")
        if x.type not in ("choice", "bool"):
            continue
        sess = "session: Session, " if not read_open else ""
        w = " WHERE owner_id = $1" if own_read else ""
        sql = f'SELECT "{by}"::text, COUNT(*) FROM "{t}"{w} GROUP BY 1'
        f.w(f"#[derive(Serialize)]\npub struct {T}By{by.title().replace('_', '')} {{\n    value: Option<String>,\n    count: i64,\n}}\n\n"
            f"pub async fn count_{t}_by_{by}(State(app): State<App>, {sess[:-2]}) -> Result<Json<Vec<{T}By{by.title().replace('_', '')}>>, AppError> {{\n"
            f"    let rows: Vec<(Option<String>, i64)> = sqlx::query_as({rs(sql)}){'.bind(session.user_id)' if own_read else ''}.fetch_all(&app.db).await?;\n"
            f"    Ok(Json(rows.into_iter().map(|(value, count)| {T}By{by.title().replace('_', '')} {{ value, count }}).collect()))\n}}\n", c.loc)
    sess = "session: Session, " if not write_open else ""

    def links(loc):
        for x in fs:
            if x.type in ("file", "image"):
                v = f"input.{ident(x.name)}"
                call = f"crate::files::known(&app, {'v' if x.optional else '&' + v}, {str(x.type == 'image').lower()}, {rs(A.label(x.name))}).await?;"
                f.w(f"    if let Some(v) = &{v} {{ {call} }}" if x.optional else "    " + call, x.loc)
            r = app.models.get(x.type)
            if not r or not owned(r) or (r.crud.mod("public")):
                continue
            if write_open:
                raise VppError(f"{T}.{x.name} links to rows that belong to users, but anyone can change {t}", x.loc)
            sql = f'SELECT EXISTS(SELECT 1 FROM "{r.table}" WHERE id = $1 AND owner_id = $2)'
            v = f"input.{ident(x.name)}"
            f.w(f"    if let Some(id) = {v if x.optional else f'Some({v})'} {{\n"
                f"        let (mine,): (bool,) = sqlx::query_as({rs(sql)}).bind(id).bind(session.user_id).fetch_one(&app.db).await?;\n"
                f"        if !mine {{ return Err(AppError::bad({rs(f'{A.label(x.name)}: that row does not exist')})); }}\n    }}", x.loc)

    def guard(action):
        """Who may do this, checked before anything else."""
        g = m.guard
        if not g:
            return
        if g.name == "write" or (g.name == "admins" and action != "update"):
            f.w("    session.must_be_admin(&app).await?;", g.loc)
        elif g.name == "admins":
            f.w(f"    may_change_{A.snake(T)}(&app, &session, id).await?;", g.loc)
        else:
            link = m.field(g.args[0].text, g.loc, "follows")
            check = f"may_change_{A.snake(link.type)}(&app, &session, "
            if action != "create":
                old = f'SELECT "{link.name}" FROM "{t}" WHERE id = $1'
                f.w(f"    let (now,): (i64,) = sqlx::query_as({rs(old)}).bind(id).fetch_one(&app.db).await?;\n    {check}now).await?;", g.loc)
            if action in ("create", "update"):
                f.w(f"    {check}input.{ident(link.name)}).await?;", g.loc)

    def tell(event, var):
        for s, ev, mm in app.publishes:
            if ev == event and mm is m:
                f.w(f"    if let Err(e) = app.mq.publish({rs(s.args[0])}, &{var}).await {{\n"
                    f'        tracing::error!("the row was saved, but the message was not sent: {{e}}");\n    }}', s.loc)
                app.out.decide(s.loc, "If RabbitMQ is down, the row is still saved and the lost message is logged.")

    if "create" in acts:
        names = [f'"{x.name}"' for x in fs] + (["owner_id"] if own else [])
        sql = f'INSERT INTO "{t}" ({", ".join(names)}) VALUES ({", ".join(f"${i}" for i in range(1, len(names) + 1))}) RETURNING {cols}'
        f.w(f"pub async fn create_{A.snake(T)}(State(app): State<App>, {sess}Body(input): Body<{T}Input>) -> Result<(StatusCode, Json<{T}>), AppError> {{", c.loc)
        guard("create")
        f.w("    input.check()?;", c.loc)
        links(c.loc)
        f.w(f"    let row: {T} = sqlx::query_as({rs(sql)})", c.loc)
        for x in fs:
            f.w(f"        .bind({value(x, 'input')})", x.loc)
        if own:
            f.w("        .bind(session.user_id)", c.mod("owned").loc)
        f.w("        .fetch_one(&app.db).await?;", c.loc)
        tell("create", "row")
        f.w("    Ok((StatusCode::CREATED, Json(row)))\n}\n", c.loc)
    if "update" in acts:
        k = len(fs)
        sets = ", ".join(f'"{x.name}" = ${i}' for i, x in enumerate(fs, 1))
        sql = f'UPDATE "{t}" SET {sets} WHERE id = ${k + 1}{f" AND owner_id = ${k + 2}" if own else ""} RETURNING {cols}'
        f.w(f"pub async fn update_{A.snake(T)}(State(app): State<App>, {sess}Path(id): Path<i64>, Body(input): Body<{T}Input>) -> Result<Json<{T}>, AppError> {{", c.loc)
        guard("update")
        f.w("    input.check()?;", c.loc)
        links(c.loc)
        f.w(f"    let row: {T} = sqlx::query_as({rs(sql)})", c.loc)
        for x in fs:
            f.w(f"        .bind({value(x, 'input')})", x.loc)
        f.w("        .bind(id)", c.loc)
        if own:
            f.w("        .bind(session.user_id)", c.mod("owned").loc)
        f.w("        .fetch_one(&app.db).await?;", c.loc)
        tell("update", "row")
        f.w("    Ok(Json(row))\n}\n", c.loc)
        for by in ranked(app, m):
            sql = f'UPDATE "{t}" SET "{by}" = GREATEST(0, COALESCE("{by}", 0) + $1) WHERE id = $2{" AND owner_id = $3" if own else ""} RETURNING {cols}'
            f.w(f"/// Adds points in the database, so two people who press at the same time both count.\n"
                f"pub async fn add_{by}_to_{A.snake(T)}(State(app): State<App>, {sess}Path(id): Path<i64>, Body(points): Body<Points>) -> Result<Json<{T}>, AppError> {{", c.loc)
            guard("points")
            f.w(f"    if !(-1_000_000..=1_000_000).contains(&points.add) {{\n        return Err(AppError::bad(\"That is too many points at once\"));\n    }}\n"
                f"    let row: {T} = sqlx::query_as({rs(sql)}).bind(points.add).bind(id){'.bind(session.user_id)' if own else ''}.fetch_one(&app.db).await?;", c.loc)
            tell("update", "row")
            f.w("    Ok(Json(row))\n}\n", c.loc)
    if "delete" in acts:
        sql = f'DELETE FROM "{t}" WHERE id = $1{" AND owner_id = $2" if own else ""} RETURNING {cols}'
        f.w(f"pub async fn delete_{A.snake(T)}(State(app): State<App>, {sess}Path(id): Path<i64>) -> Result<StatusCode, AppError> {{", c.loc)
        guard("delete")
        f.w(f"    let row: {T} = sqlx::query_as({rs(sql)}).bind(id){'.bind(session.user_id)' if own else ''}.fetch_one(&app.db).await?;", c.loc)
        tell("delete", "row")
        f.w("    Ok(StatusCode::NO_CONTENT)\n}\n", c.loc)


def computes(app):
    return [(s, app.code[id(s)][1], app.values[app.code[id(s)][0]]) for s in app.routes if s.head == "compute"]


def compute(app):
    """The winners of the races, each in its own language, and the Rust that calls them."""
    todo, out = computes(app), app.out
    if not todo:
        return
    start = todo[0][0].loc
    f = out.file("backend/src/compute.rs")
    f.w("//! Calculations. For each one, the fastest of a C, a C++ and a Rust version was kept. The lockfile keeps it the same.", start)
    for s, fn, v in todo:
        takes, returns = app.compute_types(s)
        loc, lang = s.mod("does").loc, v["language"]
        path = f"backend/src/compute/{fn}.{'rs' if lang == 'rust' else lang}"
        g = out.file(path)
        g.w(f"// @vpp {loc} {race.LANGS[lang]} won this race", loc)
        g.w(v["code"].strip("\n"), loc, "written by the AI")
        order = sorted(v["race"]["times_ns"].items(), key=lambda x: x[1])
        out.decide(loc, f"{race.LANGS[lang]} won the race: " + ", ".join(f"{race.LANGS[k]} {race.fmt(t)}" for k, t in order) + ".")
        if v["notes"]:
            out.decide(loc, f"The AI's note: {v['notes']}")
        args = ", ".join(race.IN[t][1].format(n="in_" + n) for n, t in takes)
        kinds = ", ".join(race.OUT[t][1] for _, t in returns)
        if lang == "rust":
            f.w(f'\n// @vpp {loc}\n#[path = "compute/{fn}.rs"]\nmod {fn}_rust;\npub use {fn}_rust::{fn};', loc)
            continue
        ffi = {"int": "i64", "number": "f64", "bool": "bool", "text": "*const u8", "ints": "*const i64", "numbers": "*const f64"}
        lists = ("text", "ints", "numbers")
        decl = [x for n, t in takes for x in ([f"in_{n}: {ffi[t]}"] + ([f"in_{n}_len: usize"] if t in lists else []))]
        decl += [f"out_{n}: *mut {race.OUT[t][1]}" for n, t in returns]
        call = [x for n, t in takes for x in ([f"in_{n}.as_ptr()", f"in_{n}.len()"] if t in lists else [f"in_{n}"])] + [f"&mut out_{n}" for n, _ in returns]
        f.w(f"\n// @vpp {loc}\npub fn {fn}({args}) -> Option<({kinds},)> {{\n    extern \"C\" {{\n        fn {fn}({', '.join(decl)}) -> i32;\n    }}", loc)
        for n, t in returns:
            f.w(f"    let mut out_{n} = {race.OUT[t][1]}::default();", s.mod("returns").loc)
        f.w(f"    // The pointers and lengths come from slices that live until the call returns.\n    let status = unsafe {{ {fn}({', '.join(call)}) }};\n"
            f"    (status == 0).then_some(({', '.join('out_' + n for n, _ in returns)},))\n}}", loc)
    native = [(s, fn, v["language"]) for s, fn, v in todo if v["language"] != "rust"]
    if native:
        b = out.file("backend/build.rs")
        b.w("//! Compiles the calculations that C or C++ won.\nfn main() {", native[0][0].loc)
        for s, fn, lang in native:
            std = '.cpp(true).std("c++17")' if lang == "cpp" else '.std("c11")'
            b.w(f'    println!("cargo:rerun-if-changed=src/compute/{fn}.{lang}");\n'
                f'    cc::Build::new(){std}.file("src/compute/{fn}.{lang}").opt_level(3).flag_if_supported("-ffp-contract=off").compile("{fn}");', s.loc)
        b.w("}", native[0][0].loc)


def verb(s):
    m = s.mod("method")
    return m.args[0].text if m else ("post" if s.mod("takes") else "get")


def compute_route(app, f, s, fn, sess):
    takes, returns = app.compute_types(s)
    rust = {"int": "i64", "number": "f64", "bool": "bool", "text": "String", "ints": "Vec<i64>", "numbers": "Vec<f64>"}
    name = "".join(p.title() for p in fn.split("_"))
    f.w(f"\n// @vpp {s.loc} compute({s.args[0]})\n#[derive(Deserialize)]\npub struct {name}Input {{", s.loc)
    for n, t in takes:
        f.w(f"    {ident(n)}: {rust[t]},", s.mod("takes").loc)
    f.w(f"}}\n\n#[derive(Serialize)]\npub struct {name}Answer {{", s.loc)
    for n, t in returns:
        f.w(f"    {ident(n)}: {race.OUT[t][1]},", s.mod("returns").loc)
    f.w(f"}}\n\npub async fn {fn}({sess}Body(input): Body<{name}Input>) -> Result<Json<{name}Answer>, AppError> {{", s.loc)
    for n, t in takes:
        if t in ("ints", "numbers"):
            f.w(f"    if input.{ident(n)}.len() > {race.MAX_ITEMS} {{\n        return Err(AppError::bad({rs(f'{A.label(n)}: at most {race.MAX_ITEMS:,} values')}));\n    }}", s.mod("takes").loc)
        if t == "text":
            f.w(f"    if input.{ident(n)}.chars().count() > {LIMITS['text']} {{\n        return Err(AppError::bad({rs(f'{A.label(n)} is too long')}));\n    }}", s.mod("takes").loc)
    args = ", ".join(("&" if t in ("text", "ints", "numbers") else "") + f"input.{ident(n)}" for n, t in takes)
    names = ", ".join(ident(n) for n, _ in returns)
    f.w(f"    // Calculations get their own thread, so a long one does not hold up other visitors.\n"
        f"    let answer = tokio::task::spawn_blocking(move || crate::compute::{fn}({args})).await.map_err(|e| AppError::Internal(e.to_string()))?;\n"
        f"    let ({names},) = answer.ok_or_else(|| AppError::bad(\"There is no answer for these values\"))?;", s.loc)
    numbers = [ident(n) for n, t in returns if t == "number"]
    if numbers:
        f.w("    if !(" + " && ".join(f"{n}.is_finite()" for n in numbers) + ") {\n        return Err(AppError::bad(\"There is no answer for these values\"));\n    }", s.loc)
    f.w(f"    Ok(Json({name}Answer {{ {names} }}))\n}}", s.loc)
    if app.login:
        app.out.decide(s.loc, "Only signed-in users can call this route. Open it with .public()." if sess
                       else "Anyone can call this route, because of .public().")


def route(app, f, s):
    fn = app.code[id(s)][1]
    keys = ", ".join(rs(k) for k in s.mod("returns").kwargs)
    sess = "session: Session, " if app.login and not s.mod("public") else ""
    if s.head == "compute":
        return compute_route(app, f, s, fn, sess)
    user = "Some(session.user_id)" if sess else "None"
    f.w(f"\n// @vpp {s.loc} route({s.args[0]})", s.loc)
    if app.login:
        app.out.decide(s.loc, "Only signed-in users can call this route. Open it with .public()." if sess
                       else "Anyone can call this route, because of .public().")
    if not s.mod("takes"):
        f.w(f"pub async fn {fn}(State(app): State<App>, {sess[:-2]}) -> Result<Json<Value>, AppError> {{\n"
            f"    promised(ai::{fn}(&app, Value::Null, {user}).await?, &[{keys}])\n}}", s.loc)
        return
    st = "".join(p.title() for p in fn.split("_")) + "Input"
    f.w(f"#[derive(Deserialize, Serialize)]\npub struct {st} {{", s.loc)
    takes = s.mod("takes").kwargs
    for k, v in takes.items():
        f.w(f"    {ident(k)}: {'Vec<' + RUST[v[0].text] + '>' if isinstance(v, ListOf) else RUST.get(v.text, 'String')},", s.mod("takes").loc)
    ext = f"Query(input): Query<{st}>" if verb(s) == "get" else f"Body(input): Body<{st}>"
    f.w(f"}}\n\npub async fn {fn}(State(app): State<App>, {sess}{ext}) -> Result<Json<Value>, AppError> {{", s.loc)
    for k, v in takes.items():
        if isinstance(v, ListOf):
            f.w(f"    {{\n        let v = &input.{ident(k)};", s.mod("takes").loc)
            for l in list_rules(v[0].text, [], A.label(k)):
                f.w("        " + l, s.mod("takes").loc)
            f.w("    }", s.mod("takes").loc)
            continue
        if v.text in LIMITS:
            f.w(f"    if input.{ident(k)}.trim().is_empty() || input.{ident(k)}.chars().count() > {LIMITS[v.text]} {{\n"
                f"        return Err(AppError::bad({rs(f'{A.label(k)} is empty or too long')}));\n    }}", s.mod("takes").loc)
        if v.text == "email":
            f.w(f"    if !looks_like_email(&input.{ident(k)}) {{ return Err(AppError::bad({rs(f'{A.label(k)} is not an email address')})); }}", s.mod("takes").loc)
    f.w(f"    promised(ai::{fn}(&app, serde_json::to_value(input)?, {user}).await?, &[{keys}])\n}}", s.loc)


def ai(app):
    f = app.out.file("backend/src/ai.rs")
    f.w("//! Code written by the AI for `.does()` lines. The lockfile keeps it the same.\n"
        "#![allow(unused_variables, unused_imports, unused_mut, clippy::all)]\n"
        "use serde_json::{json, Value};\nuse sqlx::Row;\n\nuse crate::{support::AppError, App};", app.loc("backend"))
    for s in app.routes + app.consumes + app.jobs:
        if id(s) not in app.code or s.head == "compute":
            continue
        rid, fn = app.code[id(s)]
        v = app.values[rid]
        loc = s.mod("does").loc
        f.w(f"\n// @vpp {loc} .does({rs(s.mod('does').args[0])})\n"
            f"pub async fn {fn}(app: &App, input: Value, user_id: Option<i64>) -> Result<Value, AppError> {{", loc)
        for ln in v["code"].strip("\n").split("\n"):
            f.w(("    " + ln) if ln.strip() else "", loc, "written by the AI")
        f.w("}", loc)
        if v["notes"]:
            app.out.decide(loc, f"The AI's note: {v['notes']}")


def main_rs(app):
    f, start = app.out.file("backend/src/main.rs"), app.loc("backend")
    web = "web-ui" in app.prog.targets
    f.w(f"//! {app.prog.name}, generated by V++ from {app.prog.path.name}. Change the script, not this file.", app.start)
    f.w("use std::net::SocketAddr;\n\n#[allow(unused_imports)]\nuse axum::{http::{header, HeaderValue}, routing::{get, post}, Router};", start)
    if app.pg:
        f.w("use sqlx::{postgres::PgPoolOptions, PgPool};", app.pg.loc)
    f.w("use tower_http::{set_header::SetResponseHeaderLayer, trace::TraceLayer};\n\nmod ai;\nmod api;", start)
    if app.login:
        f.w("mod auth;", app.login.loc)
    if app.files:
        f.w("mod files;", app.files.loc)
    if app.google:
        f.w("mod google;", app.google.loc)
    if app.login and app.mail:
        f.w("mod links;", app.mail.loc)
    if app.mail:
        f.w("mod mail;", app.mail.loc)
    if computes(app):
        f.w("mod compute;", computes(app)[0][0].loc)
    if app.jobs:
        f.w("mod jobs;", app.jobs[0].loc)
    if app.pg:
        f.w("mod migrate;", app.pg.loc)
    f.w("mod model;", start)
    if app.mq:
        f.w("mod mq;", app.mq.loc)
    if app.admins:
        f.w("mod roles;", app.admins.loc)
    if app.pg:
        f.w("mod schema;", app.pg.loc)
    f.w("mod support;\n\nuse support::env;\n\n#[derive(Clone)]\npub struct App {", start)
    if app.pg:
        f.w("    pub db: PgPool,", app.pg.loc)
    if app.mq:
        f.w("    pub mq: mq::Mq,", app.mq.loc)
    if app.mail:
        f.w("    pub mail: mail::Mail,", app.mail.loc)
    if app.google:
        f.w("    pub google: google::Google,", app.google.loc)
    f.w("}\n\n#[tokio::main]\nasync fn main() -> Result<(), Box<dyn std::error::Error>> {\n"
        '    tracing_subscriber::fmt().with_env_filter(env("RUST_LOG", "info")).init();', start)
    pool = app.pg.mod("pool") if app.pg and app.pg.head == "postgres" else None
    if app.pg:
        f.w('    let url = std::env::var("DATABASE_URL").map_err(|_| "set DATABASE_URL to a PostgreSQL address")?;\n'
            f"    let db = PgPoolOptions::new().max_connections({pool.args[0] if pool else 10}).connect(&url).await?;\n"
            '    let command = match std::env::args().skip(1).collect::<Vec<_>>().join(" ").as_str() {\n        "" => "",\n        "data" => "show",\n        "data delete" => "delete",\n'
            + ('        "jobs" => "jobs",\n' if app.jobs else "") +
            '        other => return Err(format!("there is no command {other}. Use: server, server data, server data delete, or server jobs").into()),\n    };\n'
            '    let ok = migrate::migrate(&db, schema::TABLES, include_str!("schema.sql"), schema::MARK, if command == "jobs" { "" } else { command }).await?;\n'
            '    if !ok { std::process::exit(3); }\n    if ["show", "delete"].contains(&command) { return Ok(()); }', app.pg.loc)
    f.w("    let app = App {", start)
    if app.pg:
        f.w("        db,", app.pg.loc)
    if app.mq:
        f.w('        mq: mq::Mq::new(&env("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2f")),', app.mq.loc)
    if app.mail:
        f.w("        mail: mail::Mail::new()?,", app.mail.loc)
    if app.google:
        f.w("        google: google::Google::new()?,", app.google.loc)
    f.w("    };", start)
    if app.jobs:
        f.w('    if command == "jobs" {  // each job once, now', app.jobs[0].loc)
        for s in app.jobs:
            f.w(f"        ai::{app.code[id(s)][1]}(&app, serde_json::Value::Null, None).await.map_err(|e| e.to_string())?;", s.loc)
        f.w("        return Ok(());\n    }", app.jobs[0].loc)
    for s in app.consumes:
        if s.mod("log"):
            f.w(f'    app.mq.consume({rs(s.args[0])}, |message| async move {{\n        tracing::info!(queue = {rs(s.args[0])}, "{{message}}");\n        Ok(())\n    }});', s.loc)
        else:
            f.w(f"    let state = app.clone();\n    app.mq.consume({rs(s.args[0])}, move |message| {{\n        let app = state.clone();\n"
                f"        async move {{ ai::{app.code[id(s)][1]}(&app, message, None).await.map(|_| ()) }}\n    }});", s.loc)
        app.out.decide(s.loc, f"Messages that fail go to the queue {s.args[0]}.dead instead of being tried forever.")
    for s in app.jobs:
        fn = app.code[id(s)][1]
        f.w(f'    jobs::every(app.clone(), "{fn}", {A.seconds(s.args[0])}, |app| async move {{\n'
            f"        ai::{fn}(&app, serde_json::Value::Null, None).await.map(|_| ())\n    }});", s.loc)
    f.w("\n    let router = Router::new()\n        .route(\"/health\", get(|| async { \"ok\" }))", start)
    if not app.pg:
        f.w('        .route("/ready", get(|| async { "ok" }))', start)
    else:
        f.w('        .route("/ready", get(|axum::extract::State(app): axum::extract::State<App>| async move {\n'
        "            sqlx::query(\"SELECT 1\").execute(&app.db).await.map(|_| \"ok\").map_err(support::AppError::from)\n        }))", app.pg.loc)
    if app.login:
        l = app.login.loc
        f.w('        .route("/api/auth/login", post(auth::sign_in))\n        .route("/api/auth/logout", post(auth::sign_out))\n'
            '        .route("/api/auth/me", get(auth::me))', l)
        if not app.login.mod("closed"):
            f.w('        .route("/api/auth/register", post(auth::sign_up))', l)
        if app.mail:
            f.w('        .route("/api/auth/forgot", post(links::forgot))\n        .route("/api/auth/reset", post(links::reset))', app.mail.loc)
            if app.mail.mod("confirm"):
                f.w('        .route("/api/auth/confirm", post(links::confirm))', app.mail.mod("confirm").loc)
        if app.google:
            f.w('        .route("/api/auth/google", get(google::leave))\n        .route("/api/auth/google/back", get(google::back))', app.google.loc)
        if app.admins:
            f.w('        .route("/api/auth/may", get(api::may))\n        .route("/api/auth/people", get(roles::people))\n'
                '        .route("/api/auth/people/{id}", axum::routing::put(roles::set_admin))', app.admins.loc)
    if app.files:
        f.w('        .route("/api/files", post(files::add).layer(axum::extract::DefaultBodyLimit::max(files::LARGEST)))\n        .route("/api/files/{key}/{name}", get(files::get))', app.files.loc)
    for m in app.models.values():
        if not m.crud:
            continue
        acts, sn, loc = actions(m), A.snake(m.name), m.crud.loc
        r1 = [x for x, a in ((f"get(api::list_{m.table})", "list"), (f"post(api::create_{sn})", "create")) if a in acts]
        r2 = [x for x, a in ((f"put(api::update_{sn})", "update"), (f"delete(api::delete_{sn})", "delete")) if a in acts]
        if r1:
            f.w(f'        .route("{m.api}", {".".join(r1)})', loc)
        if r2:
            f.w(f'        .route("{m.api}/{{id}}", axum::routing::{".".join(r2)})', loc)
        for by in ranked(app, m):
            f.w(f'        .route("{m.api}/{{id}}/{by}", post(api::add_{by}_to_{sn}))', loc)
        if m.guard and m.guard.name == "admins":
            f.w(f'        .route("{m.api}/{{id}}/admins", get(api::admins_of_{sn}))\n'
                f'        .route("{m.api}/{{id}}/admins/{{user}}", axum::routing::put(api::add_admin_of_{sn}).delete(api::remove_admin_of_{sn}))', m.guard.loc)
        for by in charts(app, m):
            if m.field(by, loc, "chart").type in ("choice", "bool"):
                f.w(f'        .route("{m.api}/by/{by}", get(api::count_{m.table}_by_{by}))', loc)
    for s in app.routes:
        big = ".layer(axum::extract::DefaultBodyLimit::max(4 << 20))" if s.head == "compute" else ""
        f.w(f'        .route("{s.args[0]}", {verb(s)}(api::{app.code[id(s)][1]}){big})', s.loc)
    f.w('        .route("/api/{*rest}", axum::routing::any(|| async { support::AppError::NotFound }))', start)
    if web:
        wl = app.loc("web-ui")
        f.w('        .fallback_service({\n            let dir = env("WEB_DIR", "../web/dist");\n'
            '            tower_http::services::ServeDir::new(&dir).fallback(tower_http::services::ServeFile::new(format!("{dir}/index.html")))\n        })', wl)
    cors = app.one(app.block("backend"), "cors")
    if cors:
        f.w("        .layer(tower_http::cors::CorsLayer::new()\n"
            f"            .allow_origin([{', '.join(f'HeaderValue::from_static({rs(o)})' for o in cors.args)}])\n"
            "            .allow_methods([axum::http::Method::GET, axum::http::Method::POST, axum::http::Method::PUT, axum::http::Method::DELETE])\n"
            "            .allow_headers([header::CONTENT_TYPE]))", cors.loc)
        app.out.decide(cors.loc, "Other sites can call the API, but the sign-in cookie is not sent along.")
    f.w("        .layer(SetResponseHeaderLayer::if_not_present(header::X_CONTENT_TYPE_OPTIONS, HeaderValue::from_static(\"nosniff\")))\n"
        "        .layer(SetResponseHeaderLayer::if_not_present(header::X_FRAME_OPTIONS, HeaderValue::from_static(\"DENY\")))\n"
        "        .layer(SetResponseHeaderLayer::if_not_present(header::REFERRER_POLICY, HeaderValue::from_static(\"same-origin\")))\n"
        "        .layer(SetResponseHeaderLayer::if_not_present(header::CONTENT_SECURITY_POLICY, HeaderValue::from_static(\"default-src 'self'; img-src 'self' https: http: data:; "
        "font-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'\")))\n"
        "        .layer(TraceLayer::new_for_http())\n        .with_state(app);\n", start)
    f.w(f'    let addr: SocketAddr = format!("0.0.0.0:{{}}", env("PORT", "{app.port}")).parse()?;', app.port_s.loc if app.port_s else start)
    if not app.port_s:
        app.out.decide(start, "The server listens on port 8080. Change it with port().")
    f.w('    let listener = tokio::net::TcpListener::bind(addr).await?;\n    tracing::info!("open http://localhost:{}", addr.port());\n'
        "    axum::serve(listener, router.into_make_service_with_connect_info::<SocketAddr>())\n"
        "        .with_graceful_shutdown(stop()).await?;\n    Ok(())\n}\n\n"
        "async fn stop() {\n    #[cfg(unix)]\n    {\n        use tokio::signal::unix::{signal, SignalKind};\n"
        '        let mut term = signal(SignalKind::terminate()).expect("signal handler");\n'
        "        tokio::select! { _ = tokio::signal::ctrl_c() => {}, _ = term.recv() => {} }\n    }\n"
        "    #[cfg(not(unix))]\n    let _ = tokio::signal::ctrl_c().await;\n}", start)
