//! What can go wrong, and the exit code that says so.

use std::fmt;

use serde_json::{Value, json};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// It failed; the message says why.
    Failed = 1,
    /// Out of date, or a conflict.
    Behind = 3,
    /// Not signed in, or the token is no good.
    SignedOut = 4,
    /// It needs a yes.
    Confirm = 5,
}

#[derive(Debug, Clone)]
pub struct Error {
    pub kind: Kind,
    /// The server's own code, or one of ours.
    pub code: String,
    pub message: String,
    pub details: Value,
}

pub type Result<T> = std::result::Result<T, Error>;

impl Error {
    pub fn new(kind: Kind, code: &str, message: impl Into<String>) -> Self {
        Self {
            kind,
            code: code.into(),
            message: message.into(),
            details: Value::Null,
        }
    }

    pub fn failed(message: impl Into<String>) -> Self {
        Self::new(Kind::Failed, "FAILED", message)
    }

    pub fn exit_code(&self) -> u8 {
        self.kind as u8
    }

    pub fn to_json(&self) -> Value {
        json!({"code": self.code, "message": self.message, "details": self.details})
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

/// An I/O error, with what was being done to what.
pub fn io(doing: &str, path: &std::path::Path, error: &std::io::Error) -> Error {
    Error::failed(format!("Could not {doing} {}: {error}", path.display()))
}
