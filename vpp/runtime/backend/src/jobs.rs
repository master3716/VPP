//! Timed jobs. Fixed code that ships with the V++ compiler.
use std::{future::Future, time::Duration};

use crate::{support::AppError, App};

/// Runs a job on a timer. The database decides which running copy does it, so it runs once.
pub fn every<F, Fut>(app: App, name: &'static str, seconds: i64, job: F)
where
    F: Fn(App) -> Fut + Send + 'static,
    Fut: Future<Output = Result<(), AppError>> + Send,
{
    if crate::support::env("VPP_TEST", "") == "1" {
        return; // tests start jobs themselves
    }
    tokio::spawn(async move {
        let mut tick = tokio::time::interval(Duration::from_secs(seconds.clamp(1, 30) as u64));
        loop {
            tick.tick().await;
            let mine = sqlx::query(
                "INSERT INTO job_runs (name, last_run) VALUES ($1, now()) ON CONFLICT (name) DO UPDATE SET last_run = now() \
                 WHERE job_runs.last_run <= now() - make_interval(secs => $2)")
                .bind(name).bind(seconds as f64).execute(&app.db).await;
            match mine {
                Ok(r) if r.rows_affected() == 1 => {
                    if let Err(e) = job(app.clone()).await {
                        tracing::error!("job {name}: {e}");
                    }
                }
                Ok(_) => {}
                Err(e) => tracing::error!("job {name}: {e}"),
            }
        }
    });
}
