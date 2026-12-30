//! Sign-in with Google. Fixed code that ships with the V++ compiler.
use axum::{
    extract::{Query, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::{auth, model::@@USER@@SignUp, support::{env, AppError}, App};

fn needed(name: &str, what: &str) -> Result<String, String> {
    std::env::var(name).ok().filter(|v| !v.is_empty()).ok_or(format!("set {name} {what}"))
}

/// Everything from outside that this needs, so that the server says at the start what is missing.
#[derive(Clone)]
pub struct Google {
    id: String,
    secret: String,
    site: String,
}

impl Google {
    pub fn new() -> Result<Self, String> {
        let site = needed("APP_URL", "to the address that people open, such as https://app.example.com")?.trim_end_matches('/').to_string();
        if std::env::var("VPP_TEST").is_ok() {
            return Ok(Self { id: env("GOOGLE_CLIENT_ID", "test"), secret: env("GOOGLE_CLIENT_SECRET", "test"), site });
        }
        let how = "from https://console.cloud.google.com/apis/credentials";
        Ok(Self { id: needed("GOOGLE_CLIENT_ID", how)?, secret: needed("GOOGLE_CLIENT_SECRET", how)?, site })
    }

    fn back(&self) -> String {
        format!("{}/api/auth/google/back", self.site)
    }
}

/// Bytes as base64 for addresses, without padding.
fn base64(bytes: &[u8]) -> String {
    const LETTERS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut out = String::new();
    for c in bytes.chunks(3) {
        let n = (c[0] as u32) << 16 | (*c.get(1).unwrap_or(&0) as u32) << 8 | *c.get(2).unwrap_or(&0) as u32;
        for i in 0..=c.len() {
            out.push(LETTERS[(n >> (18 - 6 * i) & 63) as usize] as char);
        }
    }
    out
}

fn unbase64(text: &str) -> Option<Vec<u8>> {
    let (mut out, mut n, mut bits) = (Vec::new(), 0u32, 0);
    for c in text.trim_end_matches('=').bytes() {
        let v = match c { b'A'..=b'Z' => c - b'A', b'a'..=b'z' => c - b'a' + 26, b'0'..=b'9' => c - b'0' + 52, b'-' => 62, b'_' => 63, _ => return None };
        n = n << 6 | v as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((n >> bits) as u8);
            n &= (1 << bits) - 1;
        }
    }
    Some(out)
}

fn word(text: &str) -> String {
    text.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect()
}

/// This cookie proves that whoever comes back from Google is the one who left.
fn memory(value: &str, seconds: u32) -> String {
    let secure = if env("INSECURE_COOKIES", "") == "1" { "" } else { "; Secure" };
    format!("google={value}; Path=/api/auth/google; HttpOnly; SameSite=Lax; Max-Age={seconds}{secure}")
}

pub async fn leave(State(app): State<App>) -> Response {
    let (state, secret) = (auth::new_token(), auth::new_token());
    let to = format!(
        "{}?response_type=code&scope=openid%20email%20profile&prompt=select_account&client_id={}&redirect_uri={}&state={state}&code_challenge={}&code_challenge_method=S256",
        env("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth"), word(&app.google.id), word(&app.google.back()), base64(&Sha256::digest(secret.as_bytes())));
    (StatusCode::SEE_OTHER, [(header::LOCATION, to), (header::SET_COOKIE, memory(&format!("{state}.{secret}"), 600))]).into_response()
}

#[derive(serde::Deserialize)]
pub struct Back {
    code: Option<String>,
    state: Option<String>,
}

pub async fn back(State(app): State<App>, headers: HeaderMap, Query(back): Query<Back>) -> Response {
    let (to, cookie) = match sign_in(&app, &headers, back).await {
        Ok(cookie) => ("/".to_string(), cookie),
        Err(e) => {
            let said = match e { AppError::Bad(m) => m, AppError::Conflict(m) => m, e => { tracing::error!("Google: {e}"); "Google sign-in did not work. Try again".into() } };
            (format!("/google-problem#{}", word(&said)), String::new())
        }
    };
    let mut r = (StatusCode::SEE_OTHER, [(header::LOCATION, to)]).into_response();
    for c in [memory("", 0), cookie] {
        if let (false, Ok(v)) = (c.is_empty(), c.parse()) {
            r.headers_mut().append(header::SET_COOKIE, v);
        }
    }
    r
}

async fn sign_in(app: &App, headers: &HeaderMap, back: Back) -> Result<String, AppError> {
    let again = || AppError::bad("The sign-in was not finished. Try again");
    let (code, state) = (back.code.ok_or_else(again)?, back.state.ok_or_else(again)?);
    let (want, secret) = auth::cookie(headers, "google").and_then(|c| c.split_once('.')).ok_or_else(again)?;
    if want.len() != 64 || want != state {
        return Err(again());
    }
    let (g, secret) = (app.google.clone(), secret.to_string());
    let answer: Value = tokio::task::spawn_blocking(move || {
        let agent: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(std::time::Duration::from_secs(15))).build().into();
        agent.post(env("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token"))
            .send_form([("code", code.as_str()), ("client_id", &g.id), ("client_secret", &g.secret), ("redirect_uri", &g.back()), ("grant_type", "authorization_code"), ("code_verifier", &secret)])
            .and_then(|mut r| r.body_mut().read_json::<Value>()).map_err(|e| e.to_string())
    }).await.map_err(|e| AppError::Internal(e.to_string()))?.map_err(AppError::Internal)?;
    // The token comes straight from Google over HTTPS, so its signature adds nothing (OpenID Connect Core 3.1.3.7).
    let who: Value = answer["id_token"].as_str().and_then(|t| t.split('.').nth(1)).and_then(unbase64).and_then(|b| serde_json::from_slice(&b).ok())
        .ok_or_else(|| AppError::Internal("no id_token".into()))?;
    let now = chrono::Utc::now().timestamp();
    if who["aud"] != json!(app.google.id) || who["exp"].as_i64().unwrap_or(0) < now || !["https://accounts.google.com", "accounts.google.com"].contains(&who["iss"].as_str().unwrap_or("")) {
        return Err(AppError::Internal("the id_token is not for this app".into()));
    }
    let (Some(sub), Some(email)) = (who["sub"].as_str(), who["email"].as_str()) else { return Err(AppError::Internal("no sub or email".into())) };
    if who["email_verified"] != json!(true) {
        return Err(AppError::bad("Google has not checked that email address yet"));
    }
    let email = email.trim().to_lowercase();
    let known: Option<(i64,)> = sqlx::query_as("SELECT id FROM @@TABLE@@ WHERE google_id = $1").bind(sub).fetch_optional(&app.db).await?;
    if let Some((id,)) = known {
        return auth::session(app, id).await;
    }
    let there: Option<(i64, bool, Option<String>)> = sqlx::query_as("SELECT id, email_ok, google_id FROM @@TABLE@@ WHERE email = $1").bind(&email).fetch_optional(&app.db).await?;
    let id = match there {
        Some((_, _, Some(_))) => return Err(AppError::bad("That email belongs to another Google account here")),
        Some((id, ok, None)) => {
            let mut tx = app.db.begin().await?;
            if !ok {
                // Someone may have made this account with an address that is not theirs. The owner is here now, so their password stops working.
                sqlx::query("UPDATE @@TABLE@@ SET password_hash = '!' WHERE id = $1").bind(id).execute(&mut *tx).await?;
                sqlx::query("DELETE FROM sessions WHERE user_id = $1").bind(id).execute(&mut *tx).await?;
            }
            sqlx::query("UPDATE @@TABLE@@ SET google_id = $1, email_ok = true WHERE id = $2").bind(sub).bind(id).execute(&mut *tx).await?;
            tx.commit().await?;
            id
        }
        None => {
            if @@CLOSED@@ {
                return Err(AppError::bad("There is no account for that email"));
            }
            let name: String = who["name"].as_str().filter(|n| !n.trim().is_empty()).unwrap_or(&email).chars().take(200).collect();
            let new: @@USER@@SignUp = serde_json::from_value(json!({ @@NAME@@ "email": email, "password": "" }))?;
            new.check()?;
            let user = new.insert(app, "!".into()).await?;
            sqlx::query("UPDATE @@TABLE@@ SET google_id = $1, email_ok = true WHERE id = $2").bind(sub).bind(user.id).execute(&app.db).await?;
            user.id
        }
    };
    auth::session(app, id).await
}
