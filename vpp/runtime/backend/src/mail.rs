//! Sends email. Fixed code that ships with the V++ compiler.
#![allow(dead_code)]
use lettre::{message::{header::ContentType, Mailbox}, AsyncSmtpTransport, AsyncTransport, Message, Tokio1Executor};

use crate::support::AppError;

const FROM: &str = @@FROM@@;

#[derive(Clone)]
enum Way {
    Smtp(AsyncSmtpTransport<Tokio1Executor>),
    Print,
    Folder(String),
}

#[derive(Clone)]
pub struct Mail {
    way: Way,
    site: String,
}

impl Mail {
    /// SMTP_URL is the address of the mail server, such as smtps://name:password@smtp.example.com. APP_URL is what people open.
    pub fn new() -> Result<Self, String> {
        let set = |name: &str| std::env::var(name).ok().filter(|v| !v.is_empty());
        let site = set("APP_URL").ok_or("set APP_URL to the address that people open, such as https://app.example.com. Links in emails start with it")?;
        if !site.starts_with("https://") && !site.starts_with("http://") {
            return Err("APP_URL must start with https:// or http://".into());
        }
        let way = if let Some(folder) = set("MAIL_DIR") {
            Way::Folder(folder)
        } else if let Some(mut url) = set("SMTP_URL") {
            // smtp:// alone would send the password as plain text. With one, the server has to offer encryption first.
            if url.starts_with("smtp://") && url.contains('@') && !url.contains("tls=") {
                url += if url.contains('?') { "&tls=required" } else { "?tls=required" };
            }
            Way::Smtp(AsyncSmtpTransport::<Tokio1Executor>::from_url(&url).map_err(|e| format!("SMTP_URL is not valid: {e}"))?.build())
        } else if set("MAIL_PRINT").is_some() {
            Way::Print
        } else {
            return Err("set SMTP_URL to the address of a mail server, such as smtps://name:password@smtp.example.com".into());
        };
        Ok(Self { way, site: site.trim_end_matches('/').to_string() })
    }

    /// The address of a page of this app. It never comes from the request, because a visitor could change that.
    pub fn link(&self, path: &str) -> String {
        format!("{}{path}", self.site)
    }

    /// Sends one email in plain text.
    pub async fn send(&self, to: &str, subject: &str, text: &str) -> Result<(), AppError> {
        let to: Mailbox = to.parse().map_err(|_| AppError::bad("That is not an email address"))?;
        let subject = subject.replace(['\r', '\n'], " ");
        match &self.way {
            Way::Print => println!("\n--- email to {to} ---\nSubject: {subject}\n\n{text}\n--- end of email (set SMTP_URL to send real ones) ---\n"),
            Way::Folder(folder) => {
                static NUMBER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
                let n = NUMBER.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                let body = serde_json::json!({ "to": to.email.to_string(), "subject": subject, "text": text }).to_string();
                let path = format!("{folder}/{}-{n:06}", std::process::id());
                std::fs::write(format!("{path}.new"), body).and_then(|_| std::fs::rename(format!("{path}.new"), format!("{path}.json"))).map_err(|e| AppError::Internal(e.to_string()))?;
            }
            Way::Smtp(smtp) => {
                let mail = Message::builder().from(FROM.parse().map_err(|_| AppError::Internal("the sender in mail(...) is not an address".into()))?)
                    .to(to).subject(subject).message_id(None).header(ContentType::TEXT_PLAIN).body(text.to_string()).map_err(|e| AppError::Internal(e.to_string()))?;
                smtp.send(mail).await.map_err(|e| AppError::Internal(format!("the mail server said: {e}")))?;
            }
        }
        Ok(())
    }
}
