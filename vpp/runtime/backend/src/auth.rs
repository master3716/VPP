//! Accounts and sessions. Fixed code that ships with the V++ compiler.
use std::net::{IpAddr, SocketAddr};

use argon2::{
    password_hash::{rand_core::{OsRng, RngCore}, PasswordHash, PasswordHasher, PasswordVerifier, SaltString},
    Argon2,
};
use axum::{
    extract::{ConnectInfo, FromRequestParts, State},
    http::{header, request::Parts, HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    Json,
};
use sha2::{Digest, Sha256};

use crate::support::{env, AppError, Body};
use crate::{model::{@@USER@@, @@USER@@SignUp}, App};

const SESSION_SECONDS: i64 = @@SESSION@@;
const LIMIT: i64 = @@LIMIT@@;
const LIMIT_SECONDS: f64 = @@WINDOW@@.0;

/// The signed-in user. Asking for this in a handler makes the route private.
#[derive(Clone, Copy)]
pub struct Session {
    pub user_id: i64,
}

pub fn token_hash(token: &str) -> String {
    Sha256::digest(token.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

#[allow(dead_code)]
pub fn new_token() -> String {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

pub fn cookie<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    headers.get_all(header::COOKIE).iter().filter_map(|v| v.to_str().ok()).flat_map(|v| v.split(';'))
        .find_map(|p| p.trim().strip_prefix(name)?.strip_prefix('='))
}

impl FromRequestParts<App> for Session {
    type Rejection = AppError;
    async fn from_request_parts(parts: &mut Parts, app: &App) -> Result<Self, AppError> {
        let token = cookie(&parts.headers, "session").ok_or(AppError::SignIn)?;
        let row: Option<(i64,)> = sqlx::query_as("SELECT user_id FROM sessions WHERE token_hash = $1 AND expires_at > now()")
            .bind(token_hash(token)).fetch_optional(&app.db).await?;
        row.map(|(user_id,)| Session { user_id }).ok_or(AppError::SignIn)
    }
}

/// Where a request comes from. Behind a proxy that is the last address in X-Forwarded-For, which the proxy itself wrote.
pub struct Visitor(pub IpAddr);

impl FromRequestParts<App> for Visitor {
    type Rejection = AppError;
    async fn from_request_parts(parts: &mut Parts, app: &App) -> Result<Self, AppError> {
        if env("TRUST_PROXY", "") == "1" {
            let last = parts.headers.get_all("x-forwarded-for").iter().next_back().and_then(|v| v.to_str().ok()).and_then(|v| v.rsplit(',').next()?.trim().parse().ok());
            if let Some(ip) = last { return Ok(Self(ip)); }
        }
        let ConnectInfo(addr) = ConnectInfo::<SocketAddr>::from_request_parts(parts, app).await.map_err(|e| AppError::Internal(e.to_string()))?;
        Ok(Self(addr.ip()))
    }
}

/// One connection. IPv6 gives every home 2^64 addresses, so only the part that names the connection counts.
fn place(from: IpAddr) -> String {
    match from.to_canonical() {
        IpAddr::V6(a) => a.segments()[..4].iter().map(|s| format!("{s:x}:")).collect(),
        a => a.to_string(),
    }
}

fn set_cookie(value: &str, seconds: i64) -> String {
    // Browsers accept Secure cookies on localhost over plain HTTP. INSECURE_COOKIES=1 is for other plain HTTP hosts.
    let secure = if env("INSECURE_COOKIES", "") == "1" { "" } else { "; Secure" };
    format!("session={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={seconds}{secure}")
}

/// Starts a session, and returns its cookie.
pub async fn session(app: &App, user_id: i64) -> Result<String, AppError> {
    let token = new_token();
    sqlx::query("DELETE FROM sessions WHERE expires_at <= now()").execute(&app.db).await?;
    sqlx::query("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, now() + make_interval(secs => $3))")
        .bind(token_hash(&token)).bind(user_id).bind(SESSION_SECONDS as f64).execute(&app.db).await?;
    Ok(set_cookie(&token, SESSION_SECONDS))
}

pub async fn start(app: &App, user: @@USER@@, status: StatusCode) -> Result<Response, AppError> {
    let cookie = session(app, user.id).await?;
    Ok((status, [(header::SET_COOKIE, cookie)], Json(user)).into_response())
}

pub fn strong(password: &str) -> Result<(), AppError> {
    match password.chars().count() {
        0..=7 => Err(AppError::bad("Use a password with at least 8 characters")),
        8..=1000 => Ok(()),
        _ => Err(AppError::bad("That password is too long")),
    }
}

/// Each hash takes 19 MB on purpose. A crowd of sign-ins waits in line, so it cannot use up the memory.
static AT_ONCE: tokio::sync::Semaphore = tokio::sync::Semaphore::const_new(8);

pub async fn hash(password: String) -> Result<String, AppError> {
    let _turn = AT_ONCE.acquire().await;
    tokio::task::spawn_blocking(move || {
        Argon2::default().hash_password(password.as_bytes(), &SaltString::generate(&mut OsRng)).map(|h| h.to_string())
    }).await.map_err(|e| AppError::Internal(e.to_string()))?.map_err(|e| AppError::Internal(e.to_string()))
}

async fn matches(password: String, hash: String) -> Result<bool, AppError> {
    let _turn = AT_ONCE.acquire().await;
    tokio::task::spawn_blocking(move || {
        PasswordHash::new(&hash).map(|h| Argon2::default().verify_password(password.as_bytes(), &h).is_ok())
    }).await.map_err(|e| AppError::Internal(e.to_string()))?.map_err(|e| AppError::Internal(e.to_string()))
}

/// Counts attempts in the database, so the limit holds across every running copy.
pub async fn slow_down(app: &App, email: &str, from: IpAddr) -> Result<(), AppError> {
    let from = place(from);
    let key = token_hash(&format!("{email}|{from}"));
    sqlx::query("DELETE FROM login_attempts WHERE at < now() - make_interval(secs => $1)").bind(LIMIT_SECONDS).execute(&app.db).await?;
    sqlx::query("INSERT INTO login_attempts (key) VALUES ($1)").bind(&key).execute(&app.db).await?;
    let (n,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM login_attempts WHERE key = $1").bind(&key).fetch_one(&app.db).await?;
    // Someone who tries many accounts from one place is stopped too. Others there may share the address, so this limit is higher.
    let place = token_hash(&format!("|{from}"));
    sqlx::query("INSERT INTO login_attempts (key) VALUES ($1)").bind(&place).execute(&app.db).await?;
    let (all,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM login_attempts WHERE key = $1").bind(&place).fetch_one(&app.db).await?;
    if n > LIMIT || all > LIMIT * 20 { Err(AppError::TooMany) } else { Ok(()) }
}

#[derive(serde::Deserialize)]
pub struct SignIn {
    email: String,
    password: String,
}

pub async fn sign_in(State(app): State<App>, Visitor(from): Visitor, Body(input): Body<SignIn>) -> Result<Response, AppError> {
    let email = input.email.trim().to_lowercase();
    slow_down(&app, &email, from).await?;
    let row: Option<(i64, String@@BOOL@@)> = sqlx::query_as("SELECT id, password_hash@@EMAIL_OK@@ FROM @@TABLE@@ WHERE email = $1")
        .bind(&email).fetch_optional(&app.db).await?;
    let Some((id, stored@@OK@@)) = row.filter(|r| r.1 != "!") else {
        // Do the same work for unknown emails, so timing does not reveal which emails exist.
        hash(input.password).await?;
        return Err(AppError::bad("Wrong email or password"));
    };
    if !matches(input.password, stored).await? {
        return Err(AppError::bad("Wrong email or password"));
    }@@UNCONFIRMED@@
    start(&app, @@USER@@::find(&app, id).await?, StatusCode::OK).await
}

#[allow(dead_code)]
pub async fn sign_up(State(app): State<App>, Visitor(from): Visitor, Body(mut input): Body<@@USER@@SignUp>) -> Result<Response, AppError> {
    input.email = input.email.trim().to_lowercase();
    input.check()?;
    slow_down(&app, &input.email, from).await?;
    strong(&input.password)?;
    let hashed = hash(std::mem::take(&mut input.password)).await?;
    let user = input.insert(&app, hashed).await?;
    @@SIGNED_UP@@
}

pub async fn sign_out(State(app): State<App>, headers: HeaderMap) -> Result<Response, AppError> {
    if let Some(token) = cookie(&headers, "session") {
        sqlx::query("DELETE FROM sessions WHERE token_hash = $1").bind(token_hash(token)).execute(&app.db).await?;
    }
    Ok((StatusCode::NO_CONTENT, [(header::SET_COOKIE, set_cookie("", 0))]).into_response())
}

pub async fn me(State(app): State<App>, session: Session) -> Result<Json<@@USER@@>, AppError> {
    Ok(Json(@@USER@@::find(&app, session.user_id).await?))
}
