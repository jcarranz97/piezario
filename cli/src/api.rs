//! The backend's API, and nothing else: pz has no other way to a catalog.

use std::io::Read;
use std::time::Duration;

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use ureq::http::Response;
use ureq::{Agent, Body};

use crate::error::{Error, Kind, Result};

pub struct Api {
    agent: Agent,
    /// Without a trailing slash, and without `/api/v1`.
    pub server: String,
    token: String,
}

#[derive(Debug, Deserialize)]
pub struct Me {
    pub username: String,
    #[serde(default)]
    pub display_name: Option<String>,
    pub memberships: Vec<Membership>,
}

#[derive(Debug, Deserialize)]
pub struct Membership {
    pub catalog_id: String,
    pub slug: String,
    pub name: String,
}

#[derive(Debug, Deserialize)]
pub struct Tree {
    pub projects: Vec<TreeProject>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct TreeProject {
    pub id: String,
    pub path: String,
    pub title: String,
    pub archived: bool,
    /// Its latest change, and the one everybody uses, with its release.
    pub head: u32,
    pub released_change: Option<u32>,
    pub release: Option<u32>,
    /// The one `files` are of. 0 when only what is released was asked for,
    /// and nothing is.
    pub change: u32,
    pub files: Vec<TreeFile>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct TreeFile {
    pub path: String,
    pub sha256: String,
    pub size_bytes: u64,
    pub kind: String,
}

#[derive(Debug, Serialize)]
pub struct PushFile {
    pub path: String,
    pub sha256: String,
    pub renamed_from: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct Push {
    pub project_id: Option<String>,
    pub path: Option<String>,
    pub base: u32,
    pub message: String,
    pub release: bool,
    pub files: Vec<PushFile>,
}

#[derive(Debug, Deserialize)]
pub struct Pushed {
    pub project_id: String,
    pub path: String,
    pub change: u32,
    pub release: Option<u32>,
    pub created: bool,
}

/// What releasing a change would bring to everybody.
#[derive(Debug, Deserialize)]
pub struct Preview {
    pub release: u32,
    pub change: u32,
    pub changes: Vec<PreviewChange>,
    pub unreleased_neighbours: Vec<Neighbour>,
}

#[derive(Debug, Deserialize)]
pub struct PreviewChange {
    pub number: u32,
    pub event: String,
    pub message: String,
    pub author: Option<String>,
    pub restored_from: Option<u32>,
}

#[derive(Debug, Deserialize)]
pub struct Neighbour {
    pub project_id: String,
    pub path: String,
}

#[derive(Debug, Deserialize)]
struct Missing {
    missing: Vec<String>,
}

#[derive(Debug, Deserialize)]
struct Upload {
    id: String,
    received_bytes: u64,
    status: String,
    error: Option<String>,
    chunk_bytes: usize,
}

#[derive(Debug, Deserialize)]
struct Envelope {
    error: ApiErrorBody,
}

#[derive(Debug, Deserialize)]
struct ApiErrorBody {
    code: String,
    message: String,
    #[serde(default)]
    details: Value,
}

/// `http://host/` or `http://host/api/v1` to `http://host`.
pub fn clean_server(url: &str) -> Result<String> {
    let url = url.trim().trim_end_matches('/');
    let url = url.strip_suffix("/api/v1").unwrap_or(url);
    let with_scheme = if url.contains("://") {
        url.to_string()
    } else {
        format!("http://{url}")
    };
    let host = with_scheme
        .strip_prefix("http://")
        .or_else(|| with_scheme.strip_prefix("https://"))
        .unwrap_or_default();
    let (name, port) = host.split_once(':').unwrap_or((host, "80"));
    let named = !name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-');
    if named && port.parse::<u16>().is_ok() {
        Ok(with_scheme)
    } else {
        Err(Error::failed(format!(
            "'{url}' is not a server's address, such as http://api.example.lan"
        )))
    }
}

/// A query value, or one segment of a path.
pub fn encode(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for b in text.bytes() {
        if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

impl Api {
    pub fn new(server: &str, token: &str) -> Self {
        let agent = Agent::config_builder()
            // The API answers errors with a body that says more than a status.
            .http_status_as_error(false)
            .timeout_connect(Some(Duration::from_secs(10)))
            // A large file takes as long as it takes; silence does not.
            .timeout_recv_response(Some(Duration::from_secs(300)))
            .user_agent(concat!("pz/", env!("CARGO_PKG_VERSION")))
            // The token is for this server alone.
            .max_redirects(0)
            .build()
            .into();
        Self {
            agent,
            server: server.to_string(),
            token: token.to_string(),
        }
    }

    fn url(&self, path: &str) -> String {
        format!("{}/api/v1{path}", self.server)
    }

    fn bearer(&self) -> String {
        format!("Bearer {}", self.token)
    }

    fn unreachable(&self, error: &ureq::Error) -> Error {
        Error::new(
            Kind::Failed,
            "UNREACHABLE",
            format!("{} does not answer: {error}", self.server),
        )
    }

    fn check(
        &self,
        sent: std::result::Result<Response<Body>, ureq::Error>,
    ) -> Result<Response<Body>> {
        let mut res = sent.map_err(|e| self.unreachable(&e))?;
        let status = res.status().as_u16();
        if (200..300).contains(&status) {
            return Ok(res);
        }
        let text = res.body_mut().read_to_string().unwrap_or_default();
        let Ok(Envelope { error }) = serde_json::from_str::<Envelope>(&text) else {
            return Err(Error::failed(format!(
                "{} answered {status}. Is it a Piezario API?",
                self.server
            )));
        };
        let (kind, message) = match (status, error.code.as_str()) {
            (401, _) => (
                Kind::SignedOut,
                format!(
                    "The token is not good any more. Run: pz login {}",
                    self.server
                ),
            ),
            (_, "OUT_OF_DATE") => (Kind::Behind, error.message),
            _ => (Kind::Failed, error.message),
        };
        Err(Error {
            kind,
            code: error.code,
            message,
            details: error.details,
        })
    }

    fn read<T: DeserializeOwned>(&self, res: Response<Body>) -> Result<T> {
        res.into_body()
            .with_config()
            // A whole catalog's list of files fits many times over.
            .limit(256 * 1024 * 1024)
            .read_json()
            .map_err(|e| Error::failed(format!("The server's answer makes no sense: {e}")))
    }

    pub fn get<T: DeserializeOwned>(&self, path: &str) -> Result<T> {
        let res = self.check(
            self.agent
                .get(self.url(path))
                .header("Authorization", self.bearer())
                .call(),
        )?;
        self.read(res)
    }

    pub fn post<T: DeserializeOwned>(&self, path: &str, body: &impl Serialize) -> Result<T> {
        let res = self.check(
            self.agent
                .post(self.url(path))
                .header("Authorization", self.bearer())
                .send_json(body),
        )?;
        self.read(res)
    }

    pub fn patch<T: DeserializeOwned>(&self, path: &str, body: &impl Serialize) -> Result<T> {
        let res = self.check(
            self.agent
                .patch(self.url(path))
                .header("Authorization", self.bearer())
                .send_json(body),
        )?;
        self.read(res)
    }

    pub fn me(&self) -> Result<Me> {
        self.get("/auth/me")
    }

    /// Every project with its files: those released, or of the latest changes.
    pub fn tree(&self, catalog: &str, latest: bool) -> Result<Tree> {
        self.get(&format!("/catalogs/{catalog}/tree?latest={latest}"))
    }

    pub fn preview(&self, project: &str, change: Option<u32>) -> Result<Preview> {
        let at = change.map(|n| format!("?change={n}")).unwrap_or_default();
        self.get(&format!("/projects/{project}/release-preview{at}"))
    }

    /// A file as a change had it, to be read as it comes.
    pub fn content(&self, project: &str, change: u32, path: &str) -> Result<impl Read + use<>> {
        let url = self.url(&format!(
            "/projects/{project}/changes/{change}/content?path={}",
            encode(path)
        ));
        let res = self.check(
            self.agent
                .get(url)
                .header("Authorization", self.bearer())
                .call(),
        )?;
        Ok(res.into_body().into_with_config().limit(u64::MAX).reader())
    }

    pub fn missing(&self, catalog: &str, hashes: &[&str]) -> Result<Vec<String>> {
        let mut out = Vec::new();
        for some in hashes.chunks(5000) {
            let body = serde_json::json!({ "hashes": some });
            let m: Missing = self.post(&format!("/catalogs/{catalog}/blobs/missing"), &body)?;
            out.extend(m.missing);
        }
        Ok(out)
    }

    /// Send a file's bytes for a push, from where an earlier attempt stopped.
    pub fn upload(
        &self,
        catalog: &str,
        file: &std::path::Path,
        sha256: &str,
        size: u64,
        progress: &mut dyn FnMut(u64),
    ) -> Result<()> {
        use std::io::{Seek, SeekFrom};
        let body = serde_json::json!({ "sha256": sha256, "size_bytes": size });
        let mut up: Upload = self.post(&format!("/catalogs/{catalog}/blobs"), &body)?;
        let mut source =
            std::fs::File::open(file).map_err(|e| crate::error::io("read", file, &e))?;
        source
            .seek(SeekFrom::Start(up.received_bytes))
            .map_err(|e| crate::error::io("read", file, &e))?;
        let changed = || {
            Error::failed(format!(
                "{} changed while it was being sent. Push again.",
                file.display()
            ))
        };
        while up.status == "receiving" {
            let mut chunk = Vec::with_capacity(up.chunk_bytes);
            source
                .by_ref()
                .take(up.chunk_bytes as u64)
                .read_to_end(&mut chunk)
                .map_err(|e| crate::error::io("read", file, &e))?;
            if chunk.is_empty() {
                return Err(changed());
            }
            let res = self.check(
                self.agent
                    .put(self.url(&format!("/uploads/{}/content", up.id)))
                    .header("Authorization", self.bearer())
                    .header("Upload-Offset", up.received_bytes.to_string())
                    .send(&chunk[..]),
            )?;
            up = self.read(res)?;
            progress(up.received_bytes);
        }
        match up.status.as_str() {
            "done" => Ok(()),
            "failed" => Err(changed()),
            other => Err(Error::failed(
                up.error
                    .unwrap_or_else(|| format!("The upload is {other}.")),
            )),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_server_is_an_address_and_nothing_more() {
        for given in ["http://api.x.lan/", "api.x.lan", "http://api.x.lan/api/v1/"] {
            assert_eq!(clean_server(given).unwrap(), "http://api.x.lan");
        }
        assert_eq!(
            clean_server("localhost:8100").unwrap(),
            "http://localhost:8100"
        );
        for bad in [
            "",
            "ftp://x",
            "http://",
            "http://me:pw@x",
            "http://x/y",
            "x:y",
        ] {
            assert!(clean_server(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn a_path_goes_whole_into_a_query() {
        assert_eq!(encode("out/a b+ñ.3mf"), "out%2Fa%20b%2B%C3%B1.3mf");
    }
}
