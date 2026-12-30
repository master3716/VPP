//! Links in emails: a new password, and proof that an address is yours. Fixed code that ships with the V++ compiler.
use axum::{extract::State, http::StatusCode, response::Response};

use crate::{auth, model::@@USER@@, support::{AppError, Body}, App};

const APP: &str = @@APP@@;

/// Makes a link that works once, for an hour. At most three are open for one person, so nobody can fill a mailbox.
async fn send(app: &App, user_id: i64, email: &str, kind: &str) -> Result<(), AppError> {
    sqlx::query("DELETE FROM links WHERE expires_at <= now()").execute(&app.db).await?;
    // Requests for one person take turns, or many at once would all count too few.
    let mut tx = app.db.begin().await?;
    sqlx::query("SELECT 1 FROM @@TABLE@@ WHERE id = $1 FOR UPDATE").bind(user_id).execute(&mut *tx).await?;
    let (open,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM links WHERE user_id = $1 AND kind = $2").bind(user_id).bind(kind).fetch_one(&mut *tx).await?;
    if open >= 3 {
        return Ok(());
    }
    let token = auth::new_token();
    sqlx::query("INSERT INTO links (token_hash, user_id, kind, expires_at) VALUES ($1, $2, $3, now() + interval '1 hour')")
        .bind(auth::token_hash(&token)).bind(user_id).bind(kind).execute(&mut *tx).await?;
    tx.commit().await?;
    // The token is behind a #, so it never reaches a log on the way.
    let link = app.mail.link(&format!("/{kind}#{token}"));
    let (subject, text) = if kind == "reset-password" {
        (format!("Choose a new password for {APP}"), format!("Open this link to choose a new password for {APP}:\n\n{link}\n\nIt works once, for an hour. If you did not ask for this, ignore this email. Your password stays the same."))
    } else {
        (format!("Confirm your email for {APP}"), format!("Open this link to finish making your account for {APP}:\n\n{link}\n\nIt works once, for an hour. If you did not make an account, ignore this email."))
    };
    app.mail.send(email, &subject, &text).await
}

/// Uses a link up, and returns whose it was.
async fn take(app: &App, token: &str, kind: &str) -> Result<i64, AppError> {
    let row: Option<(i64,)> = sqlx::query_as("DELETE FROM links WHERE token_hash = $1 AND kind = $2 AND expires_at > now() RETURNING user_id")
        .bind(auth::token_hash(token)).bind(kind).fetch_optional(&app.db).await?;
    row.map(|(id,)| id).ok_or(AppError::Bad("This link was used already, or is too old. Ask for a new one".into()))
}

#[allow(dead_code)]
pub async fn confirm_later(app: &App, user_id: i64, email: &str) -> Result<(), AppError> {
    send(app, user_id, email, "confirm-email").await
}

#[derive(serde::Deserialize)]
pub struct Forgot {
    email: String,
}

/// Always gives the same answer, at the same speed, so it does not tell who has an account.
pub async fn forgot(State(app): State<App>, auth::Visitor(from): auth::Visitor, Body(input): Body<Forgot>) -> Result<StatusCode, AppError> {
    let email = input.email.trim().to_lowercase();
    auth::slow_down(&app, &email, from).await?;
    tokio::spawn(async move {
        let found: Result<Option<(i64,)>, _> = sqlx::query_as("SELECT id FROM @@TABLE@@ WHERE email = $1").bind(&email).fetch_optional(&app.db).await;
        let sent = match found {
            Ok(Some((id,))) => send(&app, id, &email, "reset-password").await,
            Ok(None) => Ok(()),
            Err(e) => Err(e.into()),
        };
        if let Err(e) = sent {
            tracing::error!("a link for a new password was not sent: {e}");
        }
    });
    Ok(StatusCode::NO_CONTENT)
}

#[derive(serde::Deserialize)]
pub struct Reset {
    token: String,
    password: String,
}

/// Sets the new password and signs out every other device.
pub async fn reset(State(app): State<App>, Body(input): Body<Reset>) -> Result<Response, AppError> {
    auth::strong(&input.password)?;
    let hash = auth::hash(input.password).await?;
    let id = take(&app, &input.token, "reset-password").await?;
    let mut tx = app.db.begin().await?;
    sqlx::query("UPDATE @@TABLE@@ SET password_hash = $1@@NOW_OK@@ WHERE id = $2").bind(hash).bind(id).execute(&mut *tx).await?;
    sqlx::query("DELETE FROM sessions WHERE user_id = $1").bind(id).execute(&mut *tx).await?;
    sqlx::query("DELETE FROM links WHERE user_id = $1").bind(id).execute(&mut *tx).await?;
    tx.commit().await?;
    auth::start(&app, @@USER@@::find(&app, id).await?, StatusCode::OK).await
}
@@CONFIRM@@
