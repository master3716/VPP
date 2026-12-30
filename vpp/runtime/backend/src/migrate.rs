//! Brings the database in line with the script. Fixed code that ships with the V++ compiler.
//! It never deletes anything by itself, and it changes everything or nothing.
use sqlx::{Connection, PgConnection, Row};

pub struct Col {
    pub name: &'static str,
    /// The name this field had before, from `was`.
    pub was: &'static str,
    pub kind: &'static str,
    pub empty: bool,
    pub default: &'static str,
    pub choices: &'static [&'static str],
    /// The rest of a foreign key, such as REFERENCES "clubs"(id).
    pub link: &'static str,
    pub unique: bool,
    pub at: &'static str,
}
pub struct Table {
    pub name: &'static str,
    pub was: &'static str,
    pub cols: &'static [Col],
    pub unique: &'static [&'static str],
    pub at: &'static str,
}

/// What changed, what is stored but no longer used, and what a person has to decide.
#[derive(Default)]
pub struct Plan {
    pub done: Vec<String>,
    pub unused: Vec<String>,
    pub stop: Vec<String>,
    drops: Vec<String>,
}

type Res<T> = Result<T, sqlx::Error>;

fn q(s: &str) -> String { format!("\"{}\"", s.replace('"', "\"\"")) }
fn text(s: &str) -> String { format!("'{}'", s.replace('\'', "''")) }
fn words(kind: &str) -> &str {
    if kind.ends_with("[]") { return "a list"; }
    match kind { "TEXT" => "text", "BIGINT" => "a whole number", "DOUBLE PRECISION" => "a number", "BOOLEAN" => "yes or no", "DATE" => "a date", _ => "a time" }
}
fn real(kind: &str) -> &str { if kind == "TIMESTAMPTZ" { "timestamp with time zone" } else { kind } }

impl Col {
    fn check(&self, table: &str) -> String {
        let list: Vec<String> = self.choices.iter().map(|c| text(c)).collect();
        if self.kind.ends_with("[]") { return format!("ALTER TABLE {} ADD CONSTRAINT {} CHECK ({} <@ ARRAY[{}]::TEXT[])", q(table), q(&format!("{table}_{}_check", self.name)), q(self.name), list.join(", ")); }
        format!("ALTER TABLE {} ADD CONSTRAINT {} CHECK ({} IN ({}))", q(table), q(&format!("{table}_{}_check", self.name)), q(self.name), list.join(", "))
    }
    fn define(&self) -> String {
        format!("{} {}{}{}", q(self.name), self.kind, if self.empty { "" } else { " NOT NULL" }, if self.default.is_empty() { String::new() } else { format!(" DEFAULT {}", self.default) })
    }
}

async fn run(db: &mut PgConnection, sql: &str) -> Res<()> { sqlx::raw_sql(sql).execute(db).await.map(|_| ()) }
async fn count(db: &mut PgConnection, sql: &str) -> Res<i64> { sqlx::query_scalar(sql).fetch_one(db).await }
async fn exists(db: &mut PgConnection, table: &str) -> Res<bool> { sqlx::query_scalar("SELECT to_regclass(current_schema() || '.' || quote_ident($1)) IS NOT NULL").bind(table).fetch_one(db).await }

/// Changes the tables inside one transaction. The caller keeps or drops the transaction.
pub async fn plan(db: &mut PgConnection, tables: &'static [Table]) -> Res<Plan> {
    let mut p = Plan::default();
    run(db, "CREATE TABLE IF NOT EXISTS vpp_tables (name TEXT PRIMARY KEY)").await?;
    for t in tables {
        if !exists(db, t.name).await? && !t.was.is_empty() && exists(db, t.was).await? {
            run(db, &format!("ALTER TABLE {} RENAME TO {}", q(t.was), q(t.name))).await?;
            sqlx::query("DELETE FROM vpp_tables WHERE name = $1").bind(t.was).execute(&mut *db).await?;
            p.done.push(format!("{} is now called {}", t.was, t.name));
        }
        if !exists(db, t.name).await? {
            let cols: Vec<String> = t.cols.iter().map(|c| format!("{}, ", c.define())).collect();
            run(db, &format!("CREATE TABLE {} (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, {}created_at TIMESTAMPTZ NOT NULL DEFAULT now())", q(t.name), cols.concat())).await?;
            for c in t.cols { rules(db, t, c).await?; }
            p.done.push(format!("made the table {}", t.name));
        } else {
            alter(db, t, &mut p).await?;
        }
        unique(db, t, &mut p).await?;
        sqlx::query("INSERT INTO vpp_tables (name) VALUES ($1) ON CONFLICT DO NOTHING").bind(t.name).execute(&mut *db).await?;
    }
    let known: Vec<String> = sqlx::query_scalar("SELECT name FROM vpp_tables ORDER BY name").fetch_all(&mut *db).await?;
    for name in known {
        if !tables.iter().any(|t| t.name == name) && exists(db, &name).await? {
            let n = count(db, &format!("SELECT COUNT(*) FROM {}", q(&name))).await?;
            // Rows that nobody can see any more must not stop others from being deleted.
            for (c,) in sqlx::query_as::<_, (String,)>("SELECT conname::text FROM pg_constraint WHERE conrelid = to_regclass(quote_ident($1)) AND contype = 'f'").bind(&name).fetch_all(&mut *db).await? {
                run(db, &format!("ALTER TABLE {} DROP CONSTRAINT {}", q(&name), q(&c))).await?;
            }
            p.unused.push(format!("the table {name} with {n} rows"));
            p.drops.push(format!("DROP TABLE {} CASCADE; DELETE FROM vpp_tables WHERE name = {}", q(&name), text(&name)));
        }
    }
    Ok(p)
}

/// Links and choices of a column.
async fn rules(db: &mut PgConnection, t: &Table, c: &Col) -> Res<()> {
    if !c.link.is_empty() { run(db, &format!("ALTER TABLE {} ADD CONSTRAINT {} FOREIGN KEY ({}) {}", q(t.name), q(&format!("{}_{}_fkey", t.name, c.name)), q(c.name), c.link)).await?; }
    if !c.link.is_empty() || c.name == "owner_id" { run(db, &format!("CREATE INDEX IF NOT EXISTS {} ON {} ({})", q(&format!("{}_{}", t.name, if c.name == "owner_id" { "owner" } else { c.name })), q(t.name), q(c.name))).await?; }
    if !c.choices.is_empty() { run(db, &c.check(t.name)).await?; }
    if c.unique { run(db, &format!("ALTER TABLE {} ADD CONSTRAINT {} UNIQUE ({})", q(t.name), q(&format!("{}_{}_key", t.name, c.name)), q(c.name))).await?; }
    Ok(())
}

async fn alter(db: &mut PgConnection, t: &'static Table, p: &mut Plan) -> Res<()> {
    let table = q(t.name);
    let rows = count(db, &format!("SELECT COUNT(*) FROM {table}")).await?;
    let read = "SELECT column_name::text, CASE WHEN data_type <> 'ARRAY' THEN data_type::text ELSE CASE udt_name WHEN '_text' THEN 'text[]' WHEN '_int8' THEN 'bigint[]' WHEN '_float8' THEN 'double precision[]' WHEN '_date' THEN 'date[]' ELSE 'other' END END, is_nullable = 'YES', column_default IS NOT NULL FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = $1 ORDER BY ordinal_position";
    let mut have: Vec<(String, String, bool, bool)> = sqlx::query_as(read).bind(t.name).fetch_all(&mut *db).await?;
    // Every link and rule is made again, so a changed one is right.
    for r in sqlx::query("SELECT conname::text AS name FROM pg_constraint WHERE conrelid = to_regclass(quote_ident($1)) AND contype IN ('f', 'c')").bind(t.name).fetch_all(&mut *db).await? {
        run(db, &format!("ALTER TABLE {table} DROP CONSTRAINT {}", q(&r.get::<String, _>("name")))).await?;
    }
    for c in t.cols {
        let (name, label) = (q(c.name), format!("{}.{}", t.name, c.name));
        if !have.iter().any(|h| h.0 == c.name) {
            if let Some(old) = have.iter_mut().find(|h| !c.was.is_empty() && h.0 == c.was) {
                run(db, &format!("ALTER TABLE {table} RENAME COLUMN {} TO {name}", q(c.was))).await?;
                old.0 = c.name.into();
                p.done.push(format!("{}.{} is now called {}", t.name, c.was, c.name));
            }
        }
        let Some(old) = have.iter().find(|h| h.0 == c.name) else {
            if rows > 0 && !c.empty && c.default.is_empty() {
                p.stop.push(if c.name == "owner_id" { format!("{}: {} has {rows} rows that belong to nobody, and .owned() needs an owner for each. Delete them first, or keep the rows shared.", c.at, t.name) }
                    else { format!("{}: {label} is new, and {rows} rows have no value for it. Add ? so it may be empty, or a default such as = {}", c.at, if c.kind == "TEXT" { "\"unknown\"" } else { "0" }) });
                continue;
            }
            run(db, &format!("ALTER TABLE {table} ADD COLUMN {}", c.define())).await?;
            p.done.push(format!("added {label}"));
            continue;
        };
        let (kind, empty) = (old.1.clone(), old.2);
        run(db, &format!("ALTER TABLE {table} ALTER COLUMN {name} DROP DEFAULT")).await?;
        if !kind.eq_ignore_ascii_case(real(c.kind)) {
            let broken = if c.kind == "BIGINT" && kind == "double precision" { count(db, &format!("SELECT COUNT(*) FROM {table} WHERE {name} <> trunc({name}::numeric)")).await? } else { 0 };
            let mut try_it = db.begin().await?;
            let (was_list, list) = (kind.ends_with("[]"), c.kind.ends_with("[]"));
            // One value becomes a list with that value. A list never becomes one value, because the others would be lost.
            let using = if list && !was_list { format!("CASE WHEN {name} IS NULL OR {name}::TEXT = '' THEN '{{}}' ELSE ARRAY[{name}]::{} END", c.kind) } else { format!("{name}::{}", c.kind) };
            let ok = broken == 0 && (list || !was_list) && run(&mut try_it, &format!("ALTER TABLE {table} ALTER COLUMN {name} TYPE {} USING {using}", c.kind)).await.is_ok();
            if !ok {
                try_it.rollback().await?;
                p.stop.push(format!("{}: {label} cannot become {}, because some rows hold something else. Give the new field another name, and copy what you need.", c.at, words(c.kind)));
                continue;
            }
            try_it.commit().await?;
            p.done.push(format!("{label} is now {}", words(c.kind)));
        }
        if !c.default.is_empty() { run(db, &format!("ALTER TABLE {table} ALTER COLUMN {name} SET DEFAULT {}", c.default)).await?; }
        if c.empty && !empty {
            run(db, &format!("ALTER TABLE {table} ALTER COLUMN {name} DROP NOT NULL")).await?;
            p.done.push(format!("{label} may now be empty"));
        }
        if !c.empty && empty {
            if !c.default.is_empty() { run(db, &format!("UPDATE {table} SET {name} = {} WHERE {name} IS NULL", c.default)).await?; }
            let n = count(db, &format!("SELECT COUNT(*) FROM {table} WHERE {name} IS NULL")).await?;
            if n > 0 {
                p.stop.push(format!("{}: {label} is empty in {n} rows, and may not be empty any more. Fill them in, keep the ?, or add a default.", c.at));
                continue;
            }
            run(db, &format!("ALTER TABLE {table} ALTER COLUMN {name} SET NOT NULL")).await?;
            p.done.push(format!("{label} must now have a value"));
        }
        if !c.choices.is_empty() {
            let list: Vec<String> = c.choices.iter().map(|c| text(c)).collect();
            let from = if c.kind.ends_with("[]") { format!("(SELECT unnest({name}) AS {name} FROM {table}) x") } else { table.clone() };
            let gone: Vec<(String, i64)> = sqlx::query_as(&format!("SELECT {name}, COUNT(*) FROM {from} WHERE {name} NOT IN ({}) GROUP BY 1 ORDER BY 1 LIMIT 5", list.join(", "))).fetch_all(&mut *db).await?;
            if !gone.is_empty() {
                let said: Vec<String> = gone.iter().map(|(v, n)| format!("{n} row(s) hold {v:?}")).collect();
                p.stop.push(format!("{}: {label} does not have the choice any more, but {}. Keep the choice, or change those rows first.", c.at, said.join(" and ")));
            }
        }
        if !c.link.is_empty() && !p.stop.iter().any(|s| s.contains(&label)) {
            let to = c.link.split('"').nth(1).unwrap_or_default();
            let n = count(db, &format!("SELECT COUNT(*) FROM {table} WHERE {name} IS NOT NULL AND {name} NOT IN (SELECT id FROM {})", q(to))).await?;
            if n > 0 { p.stop.push(format!("{}: {label} links to {to}, but {n} rows hold something that is not there.", c.at)); }
        }
    }
    for (name, _, empty, _) in &have {
        if ["id", "created_at"].contains(&name.as_str()) || t.cols.iter().any(|c| c.name == name) { continue; }
        // The values stay. New rows leave them empty.
        if !empty { run(db, &format!("ALTER TABLE {table} ALTER COLUMN {} DROP NOT NULL", q(name))).await?; }
        p.unused.push(format!("{}.{name}", t.name));
        p.drops.push(format!("ALTER TABLE {table} DROP COLUMN {}", q(name)));
    }
    if p.stop.is_empty() {
        run(db, &format!("ALTER TABLE {table} {}", t.cols.iter().filter(|c| c.unique).map(|c| format!("DROP CONSTRAINT IF EXISTS {}", q(&format!("{}_{}_key", t.name, c.name)))).chain(["ALTER COLUMN id SET NOT NULL".into()]).collect::<Vec<_>>().join(", "))).await?;
        for c in t.cols { rules(db, t, c).await?; }
    }
    Ok(())
}

async fn unique(db: &mut PgConnection, t: &Table, p: &mut Plan) -> Res<()> {
    let name = format!("{}_unique", t.name);
    run(db, &format!("DROP INDEX IF EXISTS {}", q(&name))).await?;
    if t.unique.is_empty() || !p.stop.is_empty() { return Ok(()); }
    let cols: Vec<String> = t.unique.iter().map(|c| q(c)).collect();
    let cols = cols.join(", ");
    let n = count(db, &format!("SELECT COUNT(*) FROM (SELECT 1 FROM {} GROUP BY {cols} HAVING COUNT(*) > 1) x", q(t.name))).await?;
    if n > 0 {
        p.stop.push(format!("{}: .unique({}) does not fit, because {n} combinations are there more than once. Change those rows first.", t.at, t.unique.join(", ")));
        return Ok(());
    }
    run(db, &format!("CREATE UNIQUE INDEX {} ON {} ({cols})", q(&name), q(t.name))).await
}

/// `server` starts the app, `server data` shows what a start would change, and `server data delete` removes what is not used.
pub async fn migrate(db: &sqlx::PgPool, tables: &'static [Table], rest: &'static str, mark: &'static str, command: &str) -> Result<bool, Box<dyn std::error::Error>> {
    let mut tx = db.begin().await?;
    run(&mut tx, "SET LOCAL client_min_messages = warning; SELECT pg_advisory_xact_lock(7221001); CREATE TABLE IF NOT EXISTS vpp_schema (mark TEXT NOT NULL)").await?;
    let old: Option<String> = sqlx::query_scalar("SELECT mark FROM vpp_schema").fetch_optional(&mut *tx).await?;
    if command.is_empty() && old.as_deref() == Some(mark) { return Ok(true); }
    let p = match plan(&mut tx, tables).await { Ok(p) => p, Err(e) => return Err(format!("the database could not be changed, so nothing was: {e}").into()) };
    if !p.stop.is_empty() {
        eprintln!("The data does not fit the script, so nothing was changed:");
        for s in &p.stop { eprintln!("  {s}"); }
        return Ok(false);
    }
    run(&mut tx, rest).await?;
    if command == "show" || command == "delete" {
        for s in &p.done { println!("change: {s}"); }
        for s in &p.unused { println!("unused: {s}"); }
    } else {
        for s in &p.done { tracing::info!("data: {s}"); }
        for s in &p.unused { tracing::warn!("data: {s} is kept, but the script does not use it"); }
    }
    if command == "show" { return Ok(true); }
    if command == "delete" { for s in &p.drops { run(&mut tx, s).await?; } }
    run(&mut tx, "DELETE FROM vpp_schema").await?;
    sqlx::query("INSERT INTO vpp_schema (mark) VALUES ($1)").bind(mark).execute(&mut *tx).await?;
    tx.commit().await?;
    Ok(true)
}
