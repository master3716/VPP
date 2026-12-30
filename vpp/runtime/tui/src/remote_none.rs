//! This app keeps its rows in a file, so there is no server to talk to. Fixed code that ships with the V++ compiler.
#![allow(dead_code)]
use crate::engine::{Record, Spec};

pub struct Remote;

impl Remote {
    pub fn new(_: &'static Spec) -> Option<Self> { None }
    pub fn needs_sign_in(&self) -> bool { false }
    pub fn address(&self) -> &str { "" }
    pub fn fresh(&mut self) -> Option<Result<Vec<Vec<Record>>, String>> { None }
    pub fn put(&mut self, _: usize, _: Option<u64>, row: &Record) -> Result<Record, String> { Ok(row.clone()) }
    pub fn delete(&mut self, _: usize, _: u64) -> Result<(), String> { Ok(()) }
    pub fn sign_in(&mut self, _: &str, _: &str) -> Result<Vec<Vec<Record>>, String> { Ok(vec![]) }
    pub fn sign_out(&mut self) {}
}
