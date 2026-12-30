//! Uploads. Fixed code that ships with the V++ compiler.
use axum::{
    body::Bytes,
    extract::{Path, Query, State},
    http::{header, HeaderName, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use sqlx::Row;

use crate::{support::AppError, App};
@@USE@@
pub const LARGEST: usize = 10 << 20;

/// What the bytes really are. The name of a file and what a browser says about it are never trusted.
fn picture(data: &[u8]) -> &'static str {
    match data {
        [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, ..] => "image/png",
        [0xFF, 0xD8, 0xFF, ..] => "image/jpeg",
        [b'G', b'I', b'F', b'8', b'7' | b'9', b'a', ..] => "image/gif",
        [b'R', b'I', b'F', b'F', _, _, _, _, b'W', b'E', b'B', b'P', ..] => "image/webp",
        _ => "",
    }
}

#[derive(serde::Deserialize)]
pub struct Name {
    name: String,
}

/// Takes one file, and answers with the value for a field: a key that cannot be guessed, and the name.
pub async fn add(State(app): State<App>, @@WRITER@@Query(given): Query<Name>, data: Bytes) -> Result<Response, AppError> {
    if data.is_empty() {
        return Err(AppError::bad("The file is empty"));
    }
    let last = given.name.rsplit(['/', '\\']).next().unwrap_or("");
    let name: String = last.chars().filter(|c| !c.is_control() && !"<>:\"|?*#%&".contains(*c)).take(120).collect();
    let name = match name.trim().trim_matches('.') { "" => "file".to_string(), n => n.to_string() };
    let mut bytes = [0u8; 20];
    argon2::password_hash::rand_core::RngCore::fill_bytes(&mut argon2::password_hash::rand_core::OsRng, &mut bytes);
    let key: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    sqlx::query("INSERT INTO files (key, name, kind, data) VALUES ($1, $2, $3, $4)")
        .bind(&key).bind(&name).bind(picture(&data)).bind(&data[..]).execute(&app.db).await?;
    if bytes[0] < 16 {
        if let Err(e) = tidy(&app).await { tracing::warn!("old files were not removed: {e}"); }
    }
    Ok((StatusCode::CREATED, Json(serde_json::json!({ "file": format!("{key}/{name}") }))).into_response())
}

/// Removes files that were uploaded over a day ago, and that no text in any table names. Tables and fields that the script no longer uses count too.
async fn tidy(app: &App) -> Result<(), AppError> {
    let places = sqlx::query("SELECT quote_ident(c.table_name), quote_ident(c.column_name) FROM information_schema.columns c \
        JOIN information_schema.tables t USING (table_schema, table_name) WHERE c.table_schema = current_schema() AND t.table_type = 'BASE TABLE' AND c.data_type = 'text' AND c.table_name <> 'files'")
        .fetch_all(&app.db).await?;
    let used: String = places.iter().map(|p| format!(" AND NOT EXISTS (SELECT 1 FROM {} x WHERE x.{} = f.key || '/' || f.name)", p.get::<String, _>(0), p.get::<String, _>(1))).collect();
    sqlx::query(&format!("DELETE FROM files f WHERE f.created_at < now() - interval '1 day'{used}")).execute(&app.db).await?;
    Ok(())
}

/// Checks a value before a row keeps it.
pub async fn known(app: &App, value: &str, image: bool, label: &str) -> Result<(), AppError> {
    let (key, name) = value.split_once('/').unwrap_or((value, ""));
    let kind: Option<(String,)> = sqlx::query_as("SELECT kind FROM files WHERE key = $1 AND name = $2").bind(key).bind(name).fetch_optional(&app.db).await?;
    match kind {
        None => Err(AppError::bad(format!("{label}: upload the file first"))),
        Some((k,)) if image && k.is_empty() => Err(AppError::bad(format!("{label}: use a PNG, JPEG, GIF or WebP picture"))),
        Some(_) => Ok(()),
    }
}

pub async fn get(State(app): State<App>, @@READER@@Path((key, name)): Path<(String, String)>) -> Result<Response, AppError> {
    let (kind, data): (String, Vec<u8>) = sqlx::query_as("SELECT kind, data FROM files WHERE key = $1 AND name = $2").bind(key).bind(&name).fetch_one(&app.db).await?;
    // Only real pictures open in the browser. Anything else could hold a script, so it is always a download.
    let quoted: String = name.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-_.".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect();
    let (kind, how) = if kind.is_empty() { ("application/octet-stream".to_string(), "attachment") } else { (kind, "inline") };
    Ok(([
        (header::CONTENT_TYPE, kind),
        (header::CONTENT_DISPOSITION, format!("{how}; filename*=UTF-8''{quoted}")),
        (header::CONTENT_SECURITY_POLICY, "default-src 'none'; sandbox".into()),
        (header::CACHE_CONTROL, "private, max-age=31536000, immutable".into()),
        (HeaderName::from_static("cross-origin-resource-policy"), "same-origin".into()),
    ], data).into_response())
}
