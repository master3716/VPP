//! Accounts and sessions. Fixed code that ships with the V++ compiler.
use std::net::SocketAddr;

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

fn token_hash(token: &str) -> String {
    Sha256::digest(token.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
}

fn cookie(headers: &HeaderMap) -> Option<&str> {
    headers.get_all(header::COOKIE).iter().filter_map(|v| v.to_str().ok()).flat_map(|v| v.split(';'))
        .find_map(|p| p.trim().strip_prefix("session="))
}

impl FromRequestParts<App> for Session {
    type Rejection = AppError;
    async fn from_request_parts(parts: &mut Parts, app: &App) -> Result<Self, AppError> {
        let token = cookie(&parts.headers).ok_or(AppError::SignIn)?;
        let row: Option<(i64,)> = sqlx::query_as("SELECT user_id FROM sessions WHERE token_hash = $1 AND expires_at > now()")
            .bind(token_hash(token)).fetch_optional(&app.db).await?;
        row.map(|(user_id,)| Session { user_id }).ok_or(AppError::SignIn)
    }
}

fn set_cookie(value: &str, seconds: i64) -> String {
    // Browsers accept Secure cookies on localhost over plain HTTP. INSECURE_COOKIES=1 is for other plain HTTP hosts.
    let secure = if env("INSECURE_COOKIES", "") == "1" { "" } else { "; Secure" };
    format!("session={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={seconds}{secure}")
}

async fn start(app: &App, user: @@USER@@, status: StatusCode) -> Result<Response, AppError> {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    let token: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    sqlx::query("DELETE FROM sessions WHERE expires_at <= now()").execute(&app.db).await?;
    sqlx::query("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, now() + make_interval(secs => $3))")
        .bind(token_hash(&token)).bind(user.id).bind(SESSION_SECONDS as f64).execute(&app.db).await?;
    Ok((status, [(header::SET_COOKIE, set_cookie(&token, SESSION_SECONDS))], Json(user)).into_response())
}

async fn hash(password: String) -> Result<String, AppError> {
    tokio::task::spawn_blocking(move || {
        Argon2::default().hash_password(password.as_bytes(), &SaltString::generate(&mut OsRng)).map(|h| h.to_string())
    }).await.map_err(|e| AppError::Internal(e.to_string()))?.map_err(|e| AppError::Internal(e.to_string()))
}

async fn matches(password: String, hash: String) -> Result<bool, AppError> {
    tokio::task::spawn_blocking(move || {
        PasswordHash::new(&hash).map(|h| Argon2::default().verify_password(password.as_bytes(), &h).is_ok())
    }).await.map_err(|e| AppError::Internal(e.to_string()))?.map_err(|e| AppError::Internal(e.to_string()))
}

/// Counts attempts in the database, so the limit holds across every running copy.
async fn slow_down(app: &App, email: &str, addr: SocketAddr) -> Result<(), AppError> {
    let key = token_hash(&format!("{email}|{}", addr.ip()));
    sqlx::query("DELETE FROM login_attempts WHERE at < now() - make_interval(secs => $1)").bind(LIMIT_SECONDS).execute(&app.db).await?;
    sqlx::query("INSERT INTO login_attempts (key) VALUES ($1)").bind(&key).execute(&app.db).await?;
    let (n,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM login_attempts WHERE key = $1").bind(&key).fetch_one(&app.db).await?;
    if n > LIMIT { Err(AppError::TooMany) } else { Ok(()) }
}

#[derive(serde::Deserialize)]
pub struct SignIn {
    email: String,
    password: String,
}

pub async fn sign_in(State(app): State<App>, ConnectInfo(addr): ConnectInfo<SocketAddr>, Body(input): Body<SignIn>) -> Result<Response, AppError> {
    let email = input.email.trim().to_lowercase();
    slow_down(&app, &email, addr).await?;
    let row: Option<(i64, String)> = sqlx::query_as("SELECT id, password_hash FROM @@TABLE@@ WHERE email = $1")
        .bind(&email).fetch_optional(&app.db).await?;
    let Some((id, stored)) = row else {
        // Do the same work for unknown emails, so timing does not reveal which emails exist.
        hash(input.password).await?;
        return Err(AppError::bad("Wrong email or password"));
    };
    if !matches(input.password, stored).await? {
        return Err(AppError::bad("Wrong email or password"));
    }
    start(&app, @@USER@@::find(&app, id).await?, StatusCode::OK).await
}

#[allow(dead_code)]
pub async fn sign_up(State(app): State<App>, ConnectInfo(addr): ConnectInfo<SocketAddr>, Body(mut input): Body<@@USER@@SignUp>) -> Result<Response, AppError> {
    input.email = input.email.trim().to_lowercase();
    input.check()?;
    slow_down(&app, &input.email, addr).await?;
    if input.password.chars().count() < 8 {
        return Err(AppError::bad("Use a password with at least 8 characters"));
    }
    let hashed = hash(std::mem::take(&mut input.password)).await?;
    let user = input.insert(&app, hashed).await?;
    start(&app, user, StatusCode::CREATED).await
}

pub async fn sign_out(State(app): State<App>, headers: HeaderMap) -> Result<Response, AppError> {
    if let Some(token) = cookie(&headers) {
        sqlx::query("DELETE FROM sessions WHERE token_hash = $1").bind(token_hash(token)).execute(&app.db).await?;
    }
    Ok((StatusCode::NO_CONTENT, [(header::SET_COOKIE, set_cookie("", 0))]).into_response())
}

pub async fn me(State(app): State<App>, session: Session) -> Result<Json<@@USER@@>, AppError> {
    Ok(Json(@@USER@@::find(&app, session.user_id).await?))
}
