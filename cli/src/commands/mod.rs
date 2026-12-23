//! What each command does.

pub mod files;
pub mod history;
pub mod revert;
pub mod setup;
pub mod sync;

use std::path::PathBuf;

use crate::api::Api;
use crate::error::{Error, Result};
use crate::session;
use crate::workspace::Workspace;

fn here() -> Result<PathBuf> {
    std::env::current_dir().map_err(|e| Error::failed(format!("This folder is gone: {e}")))
}

/// The clone around this folder, whole.
fn workspace() -> Result<Workspace> {
    let ws = Workspace::find(&here()?)?;
    if ws.state.cloning {
        return Err(Error::failed(format!(
            "This clone was interrupted. Finish it with: pz clone {} {}",
            ws.state.slug,
            ws.root.display()
        )));
    }
    Ok(ws)
}

/// The same, and its server.
fn connected() -> Result<(Workspace, Api)> {
    let ws = workspace()?;
    let api = session::open(&ws.state.server)?;
    Ok((ws, api))
}

/// "v3" or "3".
fn version(text: &str) -> Result<u32> {
    text.strip_prefix('v')
        .unwrap_or(text)
        .parse()
        .ok()
        .filter(|n| *n > 0)
        .ok_or_else(|| Error::failed(format!("'{text}' is not a version, such as v3.")))
}
