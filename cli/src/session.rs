//! The tokens, kept for this user alone and never inside a clone.

use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::PathBuf;

use crate::api::Api;
use crate::error::{Error, Kind, Result, io};

fn file() -> Result<PathBuf> {
    let config = std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| std::env::home_dir().map(|h| h.join(".config")))
        .ok_or_else(|| Error::failed("There is no home folder to keep the token in."))?;
    Ok(config.join("piezario").join("tokens.json"))
}

fn load() -> Result<BTreeMap<String, String>> {
    let path = file()?;
    match fs::read_to_string(&path) {
        Ok(text) => serde_json::from_str(&text)
            .map_err(|e| Error::failed(format!("{} is damaged: {e}", path.display()))),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(BTreeMap::new()),
        Err(e) => Err(io("read", &path, &e)),
    }
}

fn save(tokens: &BTreeMap<String, String>) -> Result<()> {
    let path = file()?;
    let dir = path.parent().expect("a file in a folder");
    let text = serde_json::to_string_pretty(tokens).expect("plain text");
    let tmp = path.with_extension("new");
    let work = || -> std::io::Result<()> {
        fs::create_dir_all(dir)?;
        fs::set_permissions(dir, fs::Permissions::from_mode(0o700))?;
        let _ = fs::remove_file(&tmp);
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&tmp)?
            .write_all(text.as_bytes())?;
        fs::rename(&tmp, &path)
    };
    work().map_err(|e| io("write", &path, &e))
}

pub fn remember(server: &str, token: &str) -> Result<()> {
    let mut tokens = load()?;
    tokens.insert(server.into(), token.into());
    save(&tokens)
}

/// Forget a server's token, or all of them. How many went.
pub fn forget(server: Option<&str>) -> Result<usize> {
    let mut tokens = load()?;
    let before = tokens.len();
    match server {
        Some(s) => {
            tokens.remove(s);
        }
        None => tokens.clear(),
    }
    save(&tokens)?;
    Ok(before - tokens.len())
}

/// The API of a server, signed in. `PIEZARIO_TOKEN` wins over what is kept.
pub fn open(server: &str) -> Result<Api> {
    let given = std::env::var("PIEZARIO_TOKEN")
        .ok()
        .filter(|t| !t.is_empty());
    let token = match given {
        Some(t) => t,
        None => load()?.remove(server).ok_or_else(|| {
            Error::new(
                Kind::SignedOut,
                "SIGNED_OUT",
                format!("Not signed in. Run: pz login {server}"),
            )
        })?,
    };
    Ok(Api::new(server, &token))
}

/// The one server signed in to, for a clone that names none.
pub fn only_server() -> Result<String> {
    let servers: Vec<_> = load()?.into_keys().collect();
    match servers.as_slice() {
        [one] => Ok(one.clone()),
        [] => Err(Error::new(
            Kind::SignedOut,
            "SIGNED_OUT",
            "Not signed in. Make a token on the web, in your account, and run: pz login <address>",
        )),
        many => Err(Error::failed(format!(
            "Signed in to several servers; say which with --server: {}",
            many.join(", ")
        ))),
    }
}
