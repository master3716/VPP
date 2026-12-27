//! RabbitMQ. Fixed code that ships with the V++ compiler.
#![allow(dead_code)]
use std::{future::Future, sync::Arc, time::Duration};

use futures_util::StreamExt;
use lapin::{options::*, types::{AMQPValue, FieldTable}, BasicProperties, Channel, Connection, ConnectionProperties};
use serde::Serialize;
use serde_json::Value;
use tokio::sync::Mutex;

use crate::support::AppError;

#[derive(Clone)]
pub struct Mq {
    url: Arc<str>,
    open: Arc<Mutex<Option<(Connection, Channel)>>>,
}

/// Every queue survives a restart. Messages that fail go to "<queue>.dead".
async fn declare(ch: &Channel, queue: &str) -> lapin::Result<()> {
    let keep = QueueDeclareOptions { durable: true, ..Default::default() };
    let dead = format!("{queue}.dead");
    ch.queue_declare(&dead, keep, FieldTable::default()).await?;
    let mut args = FieldTable::default();
    args.insert("x-dead-letter-exchange".into(), AMQPValue::LongString("".into()));
    args.insert("x-dead-letter-routing-key".into(), AMQPValue::LongString(dead.into()));
    ch.queue_declare(queue, keep, args).await?;
    Ok(())
}

impl Mq {
    pub fn new(url: &str) -> Self {
        Self { url: url.into(), open: Arc::default() }
    }

    async fn send(&self, queue: &str, body: &[u8]) -> lapin::Result<()> {
        let mut slot = self.open.lock().await;
        if !slot.as_ref().is_some_and(|(_, ch)| ch.status().connected()) {
            let conn = Connection::connect(&self.url, ConnectionProperties::default()).await?;
            let ch = conn.create_channel().await?;
            ch.confirm_select(ConfirmSelectOptions::default()).await?;
            *slot = Some((conn, ch));
        }
        let ch = &slot.as_ref().expect("just opened").1;
        declare(ch, queue).await?;
        let props = BasicProperties::default().with_delivery_mode(2).with_content_type("application/json".into());
        ch.basic_publish("", queue, BasicPublishOptions::default(), body, props).await?.await?;
        Ok(())
    }

    pub async fn publish(&self, queue: &str, message: &impl Serialize) -> Result<(), AppError> {
        let body = serde_json::to_vec(message)?;
        if let Err(first) = self.send(queue, &body).await {
            tracing::warn!("publishing to {queue} failed, trying again: {first}");
            *self.open.lock().await = None;
            self.send(queue, &body).await.map_err(|e| AppError::Internal(format!("RabbitMQ: {e}")))?;
        }
        Ok(())
    }

    /// Handles messages forever, and reconnects when the connection drops.
    pub fn consume<F, Fut>(&self, queue: &'static str, handle: F)
    where
        F: Fn(Value) -> Fut + Send + Sync + 'static,
        Fut: Future<Output = Result<(), AppError>> + Send,
    {
        let url = self.url.clone();
        tokio::spawn(async move {
            loop {
                if let Err(e) = listen(&url, queue, &handle).await {
                    tracing::warn!("queue {queue}: {e}");
                }
                tokio::time::sleep(Duration::from_secs(3)).await;
            }
        });
    }
}

async fn listen<F, Fut>(url: &str, queue: &str, handle: &F) -> lapin::Result<()>
where
    F: Fn(Value) -> Fut,
    Fut: Future<Output = Result<(), AppError>>,
{
    let conn = Connection::connect(url, ConnectionProperties::default()).await?;
    let ch = conn.create_channel().await?;
    declare(&ch, queue).await?;
    ch.basic_qos(10, BasicQosOptions::default()).await?;
    let mut messages = ch.basic_consume(queue, "", BasicConsumeOptions::default(), FieldTable::default()).await?;
    tracing::info!("listening to {queue}");
    while let Some(delivery) = messages.next().await {
        let delivery = delivery?;
        let result = match serde_json::from_slice(&delivery.data) {
            Ok(v) => handle(v).await,
            Err(e) => Err(AppError::Internal(format!("not JSON: {e}"))),
        };
        match result {
            Ok(()) => delivery.ack(BasicAckOptions::default()).await?,
            Err(e) => {
                tracing::error!("a message in {queue} failed and moved to {queue}.dead: {e}");
                delivery.reject(BasicRejectOptions { requeue: false }).await?;
            }
        }
    }
    Ok(())
}
