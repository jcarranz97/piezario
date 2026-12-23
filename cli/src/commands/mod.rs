//! What each command does.

pub mod files;
pub mod history;
pub mod release;
pub mod revert;
pub mod setup;
pub mod sync;

use std::path::PathBuf;

use crate::api::{Api, TreeProject};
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

/// One of a project's changes: `16`, or `v2` for the change release 2 is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum At {
    Change(u32),
    Release(u32),
}

impl At {
    pub fn parse(text: &str) -> Result<Self> {
        let (number, make): (_, fn(u32) -> Self) = match text.strip_prefix('v') {
            Some(rest) => (rest, Self::Release),
            None => (text.strip_prefix('#').unwrap_or(text), Self::Change),
        };
        number
            .parse()
            .ok()
            .filter(|n| *n > 0)
            .map(make)
            .ok_or_else(|| {
                Error::failed(format!(
                    "'{text}' is neither a change, such as 16, nor a release, such as v2."
                ))
            })
    }

    /// Its change, asking the server which one a release is.
    pub fn change(self, api: &Api, project: &str) -> Result<u32> {
        #[derive(serde::Deserialize)]
        struct Release {
            number: u32,
            change: u32,
        }
        match self {
            Self::Change(n) => Ok(n),
            Self::Release(n) => {
                let all: Vec<Release> = api.get(&format!("/projects/{project}/releases"))?;
                all.iter()
                    .find(|r| r.number == n)
                    .map(|r| r.change)
                    .ok_or_else(|| Error::failed(format!("There is no release v{n}.")))
            }
        }
    }
}

/// "#17", or "#17, v3" when it is a release.
pub fn named(change: u32, release: Option<u32>) -> String {
    match release {
        Some(r) => format!("#{change}, v{r}"),
        None => format!("#{change}"),
    }
}

/// What the server has: "#17 (v2 is #15)", "#15, v2" or "#1 (unreleased)".
pub fn standing(p: &TreeProject) -> String {
    match (p.release, p.released_change) {
        (Some(r), Some(c)) if c == p.head => named(p.head, Some(r)),
        (Some(r), Some(c)) => format!("#{} (v{r} is #{c})", p.head),
        _ => format!("#{} (unreleased)", p.head),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_change_and_a_release_are_told_apart() {
        assert_eq!(At::parse("12").unwrap(), At::Change(12));
        assert_eq!(At::parse("#12").unwrap(), At::Change(12));
        assert_eq!(At::parse("v3").unwrap(), At::Release(3));
        for bad in ["v0", "0", "latest", "", "v", "-1"] {
            assert!(At::parse(bad).is_err(), "{bad}");
        }
    }
}
