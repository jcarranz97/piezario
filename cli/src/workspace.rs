//! A clone: its folders, and what pz remembers of them in `.piezario/`.

use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::api::{TreeFile, TreeProject};
use crate::error::{Error, Result, io};
use crate::ignored::Ignored;

pub const DIR: &str = ".piezario";
const STATE: &str = "state.json";
/// 1 called a change a version, and knew nothing of releases.
const FORMAT: u32 = 2;

/// A file of the change a project is at here.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Base {
    pub sha256: String,
    pub size: u64,
    pub kind: String,
    /// Left on the server on purpose: missing here is not deleted.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub absent: bool,
}

impl Base {
    pub fn of(f: &TreeFile, absent: bool) -> Self {
        Self {
            sha256: f.sha256.clone(),
            size: f.size_bytes,
            kind: f.kind.clone(),
            absent,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Project {
    pub path: String,
    #[serde(alias = "version")]
    pub change: u32,
    /// The release that change is, when the project is at one.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub release: Option<u32>,
    pub files: BTreeMap<String, Base>,
    /// New path to old, as `pz mv` was told.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub renames: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct Seen {
    size: u64,
    mtime_ns: i128,
    sha256: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct State {
    format: u32,
    pub server: String,
    pub catalog_id: String,
    pub slug: String,
    /// The whole catalog: a project made elsewhere comes with a pull.
    pub whole: bool,
    pub no_binaries: bool,
    /// Still being cloned.
    #[serde(default)]
    pub cloning: bool,
    /// By id.
    pub projects: BTreeMap<String, Project>,
    /// Folders to make projects of at the next push.
    #[serde(default)]
    pub new: BTreeSet<String>,
    /// What each file held when last read, by path from the root.
    #[serde(default)]
    seen: BTreeMap<String, Seen>,
}

impl State {
    pub fn new(server: &str, catalog_id: &str, slug: &str, whole: bool, no_binaries: bool) -> Self {
        Self {
            format: FORMAT,
            server: server.into(),
            catalog_id: catalog_id.into(),
            slug: slug.into(),
            whole,
            no_binaries,
            cloning: true,
            projects: BTreeMap::new(),
            new: BTreeSet::new(),
            seen: BTreeMap::new(),
        }
    }
}

/// A file as it is on disk.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Local {
    pub sha256: String,
    pub size: u64,
}

pub struct Workspace {
    pub root: PathBuf,
    pub state: State,
    pub ignored: Ignored,
    /// Held while it lives: two pz at once would undo each other.
    _lock: File,
}

/// Whether it is left on the server when clones leave the heavy files out.
pub fn is_heavy(kind: &str) -> bool {
    !matches!(kind, "script" | "doc")
}

/// A path the server gave, if it stays inside the folder it is for.
pub fn safe(rel: &str) -> Result<&Path> {
    let path = Path::new(rel);
    let plain = !rel.is_empty()
        && !rel.contains('\\')
        && path.components().all(|c| match c {
            Component::Normal(name) => name != DIR && name != ".git",
            _ => false,
        });
    if plain {
        Ok(path)
    } else {
        Err(Error::failed(format!(
            "The server names a file pz will not write: {rel:?}"
        )))
    }
}

pub fn hash_file(path: &Path) -> std::io::Result<String> {
    let mut file = File::open(path)?;
    let mut digest = Sha256::new();
    let mut buffer = vec![0; 1024 * 1024];
    loop {
        let n = file.read(&mut buffer)?;
        if n == 0 {
            return Ok(format!("{:x}", digest.finalize()));
        }
        digest.update(&buffer[..n]);
    }
}

fn mtime_ns(meta: &fs::Metadata) -> i128 {
    i128::from(meta.mtime()) * 1_000_000_000 + i128::from(meta.mtime_nsec())
}

fn lock(dir: &Path) -> Result<File> {
    let path = dir.join("lock");
    let file = File::create(&path).map_err(|e| io("open", &path, &e))?;
    file.try_lock()
        .map_err(|_| Error::failed("Another pz is working in this clone."))?;
    Ok(file)
}

impl Workspace {
    /// Start a clone in a new or empty folder.
    pub fn create(root: &Path, state: State) -> Result<Self> {
        let dir = root.join(DIR);
        fs::create_dir_all(&dir).map_err(|e| io("create", &dir, &e))?;
        let write = |name: &Path, text: &str| {
            if name.exists() {
                return Ok(());
            }
            fs::write(name, text).map_err(|e| io("write", name, &e))
        };
        // Git, if the clone is also a repository, leaves this folder out.
        write(&dir.join(".gitignore"), "*\n")?;
        write(&root.join(crate::ignored::FILE), crate::ignored::DEFAULT)?;
        let ws = Self {
            ignored: Ignored::load(root)?,
            root: root.to_path_buf(),
            state,
            _lock: lock(&dir)?,
        };
        ws.save()?;
        Ok(ws)
    }

    /// The clone that `from` is in.
    pub fn find(from: &Path) -> Result<Self> {
        let root = from
            .ancestors()
            .find(|d| d.join(DIR).join(STATE).is_file())
            .ok_or_else(|| {
                Error::failed("This folder is not in a clone. Make one with: pz clone <catalog>")
            })?;
        Self::open(root)
    }

    pub fn open(root: &Path) -> Result<Self> {
        let dir = root.join(DIR);
        let held = lock(&dir)?;
        let path = dir.join(STATE);
        let text = fs::read_to_string(&path).map_err(|e| io("read", &path, &e))?;
        let mut state: State = serde_json::from_str(&text)
            .map_err(|e| Error::failed(format!("{} is damaged: {e}", path.display())))?;
        if !(1..=FORMAT).contains(&state.format) {
            return Err(Error::failed(
                "This clone was made by another version of pz. Update pz, or clone again.",
            ));
        }
        state.format = FORMAT;
        Ok(Self {
            ignored: Ignored::load(root)?,
            root: root.to_path_buf(),
            state,
            _lock: held,
        })
    }

    pub fn save(&self) -> Result<()> {
        let path = self.root.join(DIR).join(STATE);
        let text = serde_json::to_string(&self.state).expect("a state is plain data");
        self.write_whole(&path, |f| f.write_all(text.as_bytes()))
    }

    /// Write beside, then rename: a file is never seen half-written.
    fn write_whole(
        &self,
        path: &Path,
        fill: impl FnOnce(&mut File) -> std::io::Result<()>,
    ) -> Result<()> {
        let tmp = self.root.join(DIR).join("incoming");
        let work = || -> std::io::Result<()> {
            let mut file = File::create(&tmp)?;
            fill(&mut file)?;
            file.sync_data()?;
            fs::rename(&tmp, path)
        };
        work().map_err(|e| io("write", path, &e))
    }

    pub fn abs(&self, project: &str, rel: &str) -> PathBuf {
        self.root.join(project).join(rel)
    }

    /// No folder on the way may be a link: it could lead out of the clone.
    fn check_way(&self, target: &Path) -> Result<()> {
        let rel = target.strip_prefix(&self.root).expect("inside the clone");
        let mut at = self.root.clone();
        for part in rel.parent().into_iter().flat_map(Path::components) {
            at.push(part);
            if at.is_symlink() {
                return Err(Error::failed(format!(
                    "{} is a link; pz will not write through it.",
                    at.display()
                )));
            }
        }
        Ok(())
    }

    /// Put a file's bytes in place, if they are the ones promised.
    pub fn place(
        &mut self,
        project: &str,
        rel: &str,
        base: &Base,
        source: &mut dyn Read,
        progress: &mut dyn FnMut(u64),
    ) -> Result<()> {
        safe(project)?;
        safe(rel)?;
        let target = self.abs(project, rel);
        self.check_way(&target)?;
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|e| io("create", parent, &e))?;
        }
        let mut digest = Sha256::new();
        self.write_whole(&target, |out| {
            let mut buffer = vec![0; 256 * 1024];
            let mut total = 0;
            loop {
                let n = source.read(&mut buffer)?;
                if n == 0 {
                    break;
                }
                digest.update(&buffer[..n]);
                out.write_all(&buffer[..n])?;
                total += n as u64;
                progress(total);
            }
            if format!("{:x}", digest.finalize_reset()) == base.sha256 {
                Ok(())
            } else {
                Err(std::io::Error::other(
                    "what arrived is not what was asked for",
                ))
            }
        })?;
        if let Ok(meta) = fs::metadata(&target) {
            self.remember(project, rel, &meta, &base.sha256);
        }
        Ok(())
    }

    /// Delete a file, and the folders it leaves empty inside its project.
    pub fn remove(&mut self, project: &str, rel: &str) -> Result<()> {
        safe(rel)?;
        let path = self.abs(project, rel);
        self.check_way(&path)?;
        match fs::remove_file(&path) {
            Ok(()) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(io("delete", &path, &e)),
        }
        self.state.seen.remove(&format!("{project}/{rel}"));
        let top = self.root.join(project);
        for dir in path.ancestors().skip(1).take_while(|d| *d != top) {
            if fs::remove_dir(dir).is_err() {
                break; // not empty
            }
        }
        Ok(())
    }

    fn remember(&mut self, project: &str, rel: &str, meta: &fs::Metadata, sha256: &str) {
        self.state.seen.insert(
            format!("{project}/{rel}"),
            Seen {
                size: meta.len(),
                mtime_ns: mtime_ns(meta),
                sha256: sha256.into(),
            },
        );
    }

    /// The files in a project's folder, but for the ignored ones.
    pub fn scan(&mut self, project: &str) -> Result<BTreeMap<String, Local>> {
        let mut out = BTreeMap::new();
        let top = self.root.join(project);
        let mut folders = vec![top.clone()];
        while let Some(folder) = folders.pop() {
            let entries = match fs::read_dir(&folder) {
                Ok(entries) => entries,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound && folder == top => break,
                Err(e) => return Err(io("read", &folder, &e)),
            };
            for entry in entries {
                let entry = entry.map_err(|e| io("read", &folder, &e))?;
                let path = entry.path();
                let kind = entry.file_type().map_err(|e| io("read", &path, &e))?;
                let whole = path.strip_prefix(&self.root).expect("inside the clone");
                let Some(whole) = whole.to_str() else {
                    return Err(Error::failed(format!(
                        "{} has a name pz cannot send.",
                        path.display()
                    )));
                };
                if kind.is_symlink() || self.ignored.is(whole, kind.is_dir()) {
                    continue;
                }
                if kind.is_dir() {
                    folders.push(path);
                    continue;
                }
                if !kind.is_file() {
                    continue;
                }
                let rel = path
                    .strip_prefix(&top)
                    .expect("inside the project")
                    .to_str()
                    .expect("checked above")
                    .to_string();
                let meta = entry.metadata().map_err(|e| io("read", &path, &e))?;
                let known = self
                    .state
                    .seen
                    .get(whole)
                    .filter(|s| s.size == meta.len() && s.mtime_ns == mtime_ns(&meta));
                let sha256 = match known {
                    Some(s) => s.sha256.clone(),
                    None => {
                        let sha = hash_file(&path).map_err(|e| io("read", &path, &e))?;
                        self.remember(project, &rel, &meta, &sha);
                        sha
                    }
                };
                out.insert(
                    rel,
                    Local {
                        sha256,
                        size: meta.len(),
                    },
                );
            }
        }
        Ok(out)
    }

    /// Move a project's folder, and what is known of its files.
    pub fn move_folder(&mut self, from: &str, to: &str) -> Result<()> {
        safe(to)?;
        let (old, new) = (self.root.join(from), self.root.join(to));
        self.check_way(&new)?;
        if let Some(parent) = new.parent() {
            fs::create_dir_all(parent).map_err(|e| io("create", parent, &e))?;
        }
        fs::rename(&old, &new).map_err(|e| io("move", &old, &e))?;
        let prefix = format!("{from}/");
        self.state.seen = std::mem::take(&mut self.state.seen)
            .into_iter()
            .map(|(path, seen)| match path.strip_prefix(&prefix) {
                Some(rest) => (format!("{to}/{rest}"), seen),
                None => (path, seen),
            })
            .collect();
        for dir in old.ancestors().skip(1).take_while(|d| *d != self.root) {
            if fs::remove_dir(dir).is_err() {
                break; // a category other projects are in
            }
        }
        Ok(())
    }

    /// Whether a project's folder is here at all.
    pub fn is_here(&self, project: &str) -> bool {
        self.root.join(project).is_dir()
    }

    /// Whether a change's file is one this clone leaves alone.
    pub fn leaves_out(&self, project: &str, rel: &str) -> bool {
        self.ignored.is(&format!("{project}/{rel}"), false)
    }

    pub fn id_at(&self, path: &str) -> Option<&str> {
        self.state
            .projects
            .iter()
            .find(|(_, p)| p.path == path)
            .map(|(id, _)| id.as_str())
    }

    /// Where `given`, typed in folder `from`, is from the root of the clone.
    pub fn locate(&self, from: &Path, given: &str) -> Result<String> {
        let joined = from.join(given);
        let mut out = PathBuf::new();
        for part in joined.components() {
            match part {
                Component::ParentDir => {
                    out.pop();
                }
                Component::CurDir => {}
                other => out.push(other),
            }
        }
        let outside = || Error::failed(format!("{given} is outside this clone."));
        let rel = out.strip_prefix(&self.root).map_err(|_| outside())?;
        Ok(rel.to_str().ok_or_else(outside)?.to_string())
    }

    /// The project a path is in, and the rest of it.
    pub fn project_of<'a>(&'a self, rel: &'a str) -> Option<(&'a str, &'a str)> {
        self.state.projects.iter().find_map(|(id, p)| {
            if rel == p.path {
                return Some((id.as_str(), ""));
            }
            rel.strip_prefix(p.path.as_str())
                .and_then(|rest| rest.strip_prefix('/'))
                .map(|rest| (id.as_str(), rest))
        })
    }

    /// The projects meant by some paths: each, those under a folder, or the
    /// one a path is inside of. No path at all means every project.
    pub fn choose(&self, from: &Path, given: &[String]) -> Result<Vec<String>> {
        if given.is_empty() {
            return Ok(self.state.projects.keys().cloned().collect());
        }
        let mut out = BTreeSet::new();
        for text in given {
            let rel = self.locate(from, text)?;
            if let Some((id, _)) = self.project_of(&rel) {
                out.insert(id.to_string());
                continue;
            }
            let under: Vec<_> = self
                .state
                .projects
                .iter()
                .filter(|(_, p)| rel.is_empty() || p.path.starts_with(&format!("{rel}/")))
                .map(|(id, _)| id.clone())
                .collect();
            let new = self.state.new.iter().any(|f| {
                *f == rel || f.starts_with(&format!("{rel}/")) || rel.starts_with(&format!("{f}/"))
            });
            if under.is_empty() && !new {
                return Err(Error::failed(format!("There is no project at {text}.")));
            }
            out.extend(under);
        }
        Ok(out.into_iter().collect())
    }

    /// Folders with files that no project has: work pz would not send.
    pub fn strays(&self) -> Vec<String> {
        let mut out = Vec::new();
        let mut folders = vec![self.root.clone()];
        while let Some(folder) = folders.pop() {
            let Ok(entries) = fs::read_dir(&folder) else {
                continue;
            };
            let (mut inside, mut has_files) = (Vec::new(), false);
            for entry in entries.flatten() {
                let path = entry.path();
                let (Ok(kind), Ok(rel)) = (entry.file_type(), path.strip_prefix(&self.root)) else {
                    continue;
                };
                let rel = rel.to_string_lossy().into_owned();
                if kind.is_symlink() || self.ignored.is(&rel, kind.is_dir()) {
                    continue;
                }
                if kind.is_dir() {
                    if self.project_of(&rel).is_none() && !self.state.new.contains(&rel) {
                        inside.push(path);
                    }
                } else {
                    has_files = true;
                }
            }
            if has_files && folder != self.root {
                let rel = folder.strip_prefix(&self.root).expect("inside the clone");
                out.push(rel.to_string_lossy().into_owned());
            } else {
                folders.extend(inside);
            }
        }
        out.sort();
        out
    }

    /// Start keeping a project, with none of its files here yet.
    pub fn adopt(&mut self, p: &TreeProject) {
        self.state.projects.insert(
            p.id.clone(),
            Project {
                path: p.path.clone(),
                change: p.change,
                release: p.release.filter(|_| p.released_change == Some(p.change)),
                files: p
                    .files
                    .iter()
                    .map(|f| (f.path.clone(), Base::of(f, true)))
                    .collect(),
                renames: BTreeMap::new(),
            },
        );
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;

    pub fn sha(text: &str) -> String {
        format!("{:x}", Sha256::digest(text.as_bytes()))
    }

    pub fn clone_with(files: &[(&str, &str)]) -> (tempfile::TempDir, Workspace) {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path().join("c");
        fs::create_dir(&root).unwrap();
        let mut ws =
            Workspace::create(&root, State::new("http://x", "cat", "c", true, false)).unwrap();
        let files: BTreeMap<_, _> = files
            .iter()
            .map(|(path, text)| {
                let base = Base {
                    sha256: sha(text),
                    size: text.len() as u64,
                    kind: "script".into(),
                    absent: false,
                };
                ws.place(
                    "ducks/robot",
                    path,
                    &base,
                    &mut text.as_bytes(),
                    &mut |_| {},
                )
                .unwrap();
                (path.to_string(), base)
            })
            .collect();
        ws.state.projects.insert(
            "id1".into(),
            Project {
                path: "ducks/robot".into(),
                change: 3,
                release: None,
                files,
                renames: BTreeMap::new(),
            },
        );
        (dir, ws)
    }

    #[test]
    fn the_server_cannot_name_a_file_outside() {
        for bad in [
            "",
            "../x",
            "/etc/x",
            "a/../../x",
            ".piezario/state.json",
            "a/.git/x",
            "a\\b",
        ] {
            assert!(safe(bad).is_err(), "{bad}");
        }
        assert!(safe("out/plate 1.gcode.3mf").is_ok());
    }

    #[test]
    fn a_link_does_not_lead_out_of_the_clone() {
        let (dir, mut ws) = clone_with(&[("a.py", "a")]);
        let away = dir.path().join("away");
        fs::create_dir(&away).unwrap();
        std::os::unix::fs::symlink(&away, ws.abs("ducks/robot", "out")).unwrap();
        let base = Base {
            sha256: sha("x"),
            size: 1,
            kind: "print".into(),
            absent: false,
        };
        let refused = ws.place(
            "ducks/robot",
            "out/x.3mf",
            &base,
            &mut &b"x"[..],
            &mut |_| {},
        );
        assert!(refused.is_err());
        assert!(fs::read_dir(&away).unwrap().next().is_none());
        // Nor is what it leads to taken for the project's.
        assert_eq!(ws.scan("ducks/robot").unwrap().len(), 1);
    }

    #[test]
    fn wrong_bytes_leave_the_file_as_it_was() {
        let (_dir, mut ws) = clone_with(&[("a.py", "a")]);
        let base = Base {
            sha256: sha("other"),
            size: 5,
            kind: "script".into(),
            absent: false,
        };
        let refused = ws.place("ducks/robot", "a.py", &base, &mut &b"cut"[..], &mut |_| {});
        assert!(refused.is_err());
        assert_eq!(
            fs::read_to_string(ws.abs("ducks/robot", "a.py")).unwrap(),
            "a"
        );
    }

    #[test]
    fn paths_are_found_from_any_folder() {
        let (_dir, ws) = clone_with(&[("out/a.py", "a")]);
        let inside = ws.root.join("ducks/robot/out");
        assert_eq!(ws.locate(&inside, "../b.py").unwrap(), "ducks/robot/b.py");
        assert_eq!(
            ws.project_of("ducks/robot/out/a.py"),
            Some(("id1", "out/a.py"))
        );
        assert_eq!(ws.project_of("ducks/robotic/a.py"), None);
        assert!(ws.locate(&inside, "../../../../x").is_err());
        assert_eq!(ws.choose(&ws.root, &["ducks".into()]).unwrap(), ["id1"]);
        assert_eq!(ws.choose(&inside, &[".".into()]).unwrap(), ["id1"]);
        assert!(ws.choose(&ws.root, &["cats".into()]).is_err());
    }

    #[test]
    fn a_folder_no_project_has_is_told() {
        let (_dir, ws) = clone_with(&[("a.py", "a")]);
        fs::create_dir_all(ws.root.join("ducks/new/out")).unwrap();
        fs::write(ws.root.join("ducks/new/n.py"), "n").unwrap();
        fs::write(ws.root.join("ducks/new/out/n.3mf"), "n").unwrap();
        fs::create_dir_all(ws.root.join("cache")).unwrap();
        fs::write(ws.root.join("cache/x.png"), "n").unwrap();
        assert_eq!(ws.strays(), ["ducks/new"]);
    }

    #[test]
    fn a_clone_of_an_older_pz_is_read() {
        let (_dir, ws) = clone_with(&[("a.py", "a")]);
        let path = ws.root.join(DIR).join(STATE);
        let root = ws.root.clone();
        ws.save().unwrap();
        drop(ws);
        let old = fs::read_to_string(&path)
            .unwrap()
            .replace("\"format\":2", "\"format\":1")
            .replace("\"change\"", "\"version\"");
        assert!(old.contains("\"version\":3"));
        fs::write(&path, old).unwrap();
        let ws = Workspace::open(&root).unwrap();
        assert_eq!(ws.state.projects["id1"].change, 3);
        assert_eq!(ws.state.projects["id1"].release, None);
        ws.save().unwrap();
        assert!(fs::read_to_string(&path).unwrap().contains("\"format\":2"));
    }

    #[test]
    fn two_at_once_are_refused() {
        let (_dir, ws) = clone_with(&[]);
        assert!(Workspace::open(&ws.root).is_err());
        let root = ws.root.clone();
        drop(ws);
        assert!(Workspace::open(&root).is_ok());
    }
}
