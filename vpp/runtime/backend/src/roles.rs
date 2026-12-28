//! Admins. Fixed code that ships with the V++ compiler.
use axum::{extract::{Path, State}, http::StatusCode, Json};

use crate::{auth::Session, support::{AppError, Body}, App};

/// Held while a role changes, so two changes at once cannot leave the app without an admin.
pub const LOCK: &str = "SELECT pg_advisory_xact_lock(7221002)";

impl Session {
    pub async fn is_admin(&self, app: &App) -> Result<bool, AppError> {
        let row: Option<(bool,)> = sqlx::query_as("SELECT is_admin FROM @@TABLE@@ WHERE id = $1").bind(self.user_id).fetch_optional(&app.db).await?;
        Ok(row.is_some_and(|(admin,)| admin))
    }

    pub async fn must_be_admin(&self, app: &App) -> Result<(), AppError> {
        if self.is_admin(app).await? { Ok(()) } else { Err(AppError::NotAllowed) }
    }
}

#[derive(serde::Serialize, sqlx::FromRow)]
pub struct Person {
    id: i64,
    name: String,
    email: String,
    is_admin: bool,
}

pub async fn people(State(app): State<App>, session: Session) -> Result<Json<Vec<Person>>, AppError> {
    session.must_be_admin(&app).await?;
    Ok(Json(sqlx::query_as("SELECT id, COALESCE(@@NAME@@, '') AS name, email, is_admin FROM @@TABLE@@ ORDER BY 2, id").fetch_all(&app.db).await?))
}

#[derive(serde::Deserialize)]
pub struct Role {
    admin: bool,
}

pub async fn set_admin(State(app): State<App>, session: Session, Path(id): Path<i64>, Body(role): Body<Role>) -> Result<StatusCode, AppError> {
    if id == session.user_id {
        return Err(AppError::bad("Ask another admin to change your own role"));
    }
    let mut tx = app.db.begin().await?;
    sqlx::query(LOCK).execute(&mut *tx).await?;
    let mine: Option<(bool,)> = sqlx::query_as("SELECT is_admin FROM @@TABLE@@ WHERE id = $1").bind(session.user_id).fetch_optional(&mut *tx).await?;
    if !mine.is_some_and(|(admin,)| admin) {
        return Err(AppError::NotAllowed);
    }
    let done = sqlx::query("UPDATE @@TABLE@@ SET is_admin = $1 WHERE id = $2").bind(role.admin).bind(id).execute(&mut *tx).await?;
    tx.commit().await?;
    if done.rows_affected() == 0 { Err(AppError::NotFound) } else { Ok(StatusCode::NO_CONTENT) }
}
