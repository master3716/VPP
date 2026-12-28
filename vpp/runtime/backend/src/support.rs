//! Fixed support code that ships with the V++ compiler.
#![allow(dead_code)]
use axum::{
    extract::{FromRequest, Request},
    http::StatusCode,
    response::{IntoResponse, Response},
    Json,
};
use serde::{de::DeserializeOwned, Serialize};
use serde_json::{json, Value};

#[derive(Debug)]
pub enum AppError {
    Bad(String),
    SignIn,
    NotFound,
    NotAllowed,
    TooMany,
    Conflict(String),
    Internal(String),
}

impl AppError {
    pub fn bad(message: impl Into<String>) -> Self {
        Self::Bad(message.into())
    }
}

impl std::fmt::Display for AppError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{self:?}")
    }
}

impl From<sqlx::Error> for AppError {
    fn from(e: sqlx::Error) -> Self {
        if matches!(e, sqlx::Error::RowNotFound) {
            return Self::NotFound;
        }
        if let Some(db) = e.as_database_error() {
            if db.is_unique_violation() {
                return Self::Conflict("That already exists".into());
            }
            if db.is_foreign_key_violation() {
                return Self::Conflict("Other rows depend on this one, or the linked row is gone".into());
            }
            if db.is_check_violation() {
                return Self::bad("A value is not allowed");
            }
        }
        Self::Internal(e.to_string())
    }
}

impl From<serde_json::Error> for AppError {
    fn from(e: serde_json::Error) -> Self {
        Self::Internal(e.to_string())
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        let (status, message) = match self {
            Self::Bad(m) => (StatusCode::BAD_REQUEST, m),
            Self::SignIn => (StatusCode::UNAUTHORIZED, "Sign in first".into()),
            Self::NotFound => (StatusCode::NOT_FOUND, "Not found".into()),
            Self::NotAllowed => (StatusCode::FORBIDDEN, "Only admins can do this".into()),
            Self::TooMany => (StatusCode::TOO_MANY_REQUESTS, "Too many attempts. Wait a little and try again".into()),
            Self::Conflict(m) => (StatusCode::CONFLICT, m),
            Self::Internal(m) => {
                tracing::error!("{m}");
                (StatusCode::INTERNAL_SERVER_ERROR, "Something went wrong".into())
            }
        };
        (status, Json(json!({ "error": message }))).into_response()
    }
}

/// JSON body whose errors look like every other error.
pub struct Body<T>(pub T);

impl<S: Send + Sync, T: DeserializeOwned> FromRequest<S> for Body<T> {
    type Rejection = AppError;
    async fn from_request(req: Request, state: &S) -> Result<Self, AppError> {
        match Json::<T>::from_request(req, state).await {
            Ok(Json(v)) => Ok(Self(v)),
            Err(e) => Err(AppError::Bad(e.body_text())),
        }
    }
}

#[derive(Serialize)]
pub struct Page<T> {
    pub items: Vec<T>,
    pub total: i64,
    pub page: i64,
    pub size: i64,
}

/// Checks that a hand-described route answered with everything it promised.
pub fn promised(value: Value, keys: &[&str]) -> Result<Json<Value>, AppError> {
    for k in keys {
        if value.get(k).is_none() {
            return Err(AppError::Internal(format!("the route did not return {k:?}")));
        }
    }
    Ok(Json(value))
}

pub fn env(name: &str, default: &str) -> String {
    std::env::var(name).unwrap_or_else(|_| default.to_string())
}

/// Makes % and _ in a search mean themselves.
pub fn like(q: &str) -> String {
    format!("%{}%", q.replace('\\', "\\\\").replace('%', "\\%").replace('_', "\\_"))
}

pub fn looks_like_email(s: &str) -> bool {
    match s.split_once('@') {
        Some((a, b)) => !a.is_empty() && b.contains('.') && !b.starts_with('.') && !b.ends_with('.') && !s.contains(char::is_whitespace),
        None => false,
    }
}

pub fn looks_like_url(s: &str) -> bool {
    s.starts_with("https://") || s.starts_with("http://")
}
