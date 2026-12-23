//! Renaming, deleting, making a project, and showing differences.

use std::collections::BTreeMap;
use std::fs;
use std::io::Read;

use serde_json::json;
use similar::TextDiff;

use super::setup::is_dir;
use super::sync::{at_change, look};
use super::{At, connected, here, workspace};
use crate::api::{Api, TreeProject};
use crate::error::{Error, Kind, Result, io};
use crate::out::Out;
use crate::workspace::is_heavy;

pub fn new(out: &Out, folder: &str) -> Result<()> {
    let mut ws = workspace()?;
    let rel = ws.locate(&here()?, folder)?;
    if rel.is_empty() || !is_dir(&ws.root.join(&rel)) {
        return Err(Error::failed(format!(
            "{folder} is not a folder of this clone."
        )));
    }
    if ws.ignored.is(&rel, true) {
        return Err(Error::failed(format!("{folder} is ignored by .pzignore.")));
    }
    let clash = ws
        .state
        .projects
        .values()
        .map(|p| &p.path)
        .chain(&ws.state.new)
        .find(|p| {
            **p == rel || rel.starts_with(&format!("{p}/")) || p.starts_with(&format!("{rel}/"))
        });
    if let Some(other) = clash {
        return Err(Error::failed(format!(
            "A project cannot be inside another, nor around it: {other}"
        )));
    }
    ws.state.new.insert(rel.clone());
    ws.save()?;
    out.say(format!("{rel} will be a project at the next push."));
    out.answer(&json!({ "path": rel }));
    Ok(())
}

pub fn mv(out: &Out, from: &str, to: &str) -> Result<()> {
    let mut ws = workspace()?;
    let cwd = here()?;
    let (old, mut new) = (ws.locate(&cwd, from)?, ws.locate(&cwd, to)?);
    if ws.id_at(&old).is_some() {
        drop(ws);
        return move_project(out, &old, &new);
    }
    let source = ws.root.join(&old);
    if ws.root.join(&new).is_dir() {
        let name = old.rsplit('/').next().expect("a name");
        new = format!("{new}/{name}");
    }
    let target = ws.root.join(&new);
    if !source.is_file() {
        return Err(Error::failed(format!("There is no file {from}.")));
    }
    if target.exists() {
        return Err(Error::failed(format!(
            "There is something at {new} already."
        )));
    }
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent).map_err(|e| io("create", parent, &e))?;
    }
    fs::rename(&source, &target).map_err(|e| io("rename", &source, &e))?;
    let owner = |rel: &str| {
        ws.project_of(rel)
            .map(|(id, inside)| (id.to_string(), inside.to_string()))
    };
    match (owner(&old), owner(&new)) {
        (Some((a, was)), Some((b, is))) if a == b => {
            let p = ws.state.projects.get_mut(&a).expect("found above");
            // Renamed twice is renamed once, from the first name.
            let origin = p.renames.remove(&was).unwrap_or(was);
            if p.files.contains_key(&origin) && origin != is {
                p.renames.insert(is, origin);
            }
        }
        (Some(_), _) | (_, Some(_)) => {
            out.note("From one project to another: one loses the file and the other gains it.");
        }
        (None, None) => {}
    }
    ws.save()?;
    out.say(format!("{old} -> {new}"));
    out.answer(&json!({"from": old, "to": new}));
    Ok(())
}

/// Moving a project is the server's to do, at once: kits and old addresses
/// follow it there.
fn move_project(out: &Out, old: &str, new: &str) -> Result<()> {
    let (mut ws, api) = connected()?;
    let id = ws.id_at(old).expect("found by the caller").to_string();
    if ws.root.join(new).exists() {
        return Err(Error::failed(format!(
            "There is something at {new} already."
        )));
    }
    let tree = api.tree(&ws.state.catalog_id, false)?;
    match tree.projects.iter().find(|p| p.id == id) {
        None => return Err(Error::failed(format!("{old} was deleted on the server."))),
        Some(p) if p.path != old => {
            return Err(Error::new(
                Kind::Behind,
                "OUT_OF_DATE",
                format!("{old} moved to {} on the server. Pull first.", p.path),
            ));
        }
        Some(_) => {}
    }
    #[derive(serde::Deserialize)]
    struct Moved {
        path: String,
    }
    let moved: Moved = api.patch(&format!("/projects/{id}"), &json!({ "path": new }))?;
    ws.move_folder(old, &moved.path)?;
    let p = ws.state.projects.get_mut(&id).expect("found above");
    p.path = moved.path.clone();
    ws.save()?;
    out.say(format!("{old} -> {}, for everybody", moved.path));
    out.answer(&json!({"from": old, "to": moved.path}));
    Ok(())
}

pub fn rm(out: &Out, files: &[String]) -> Result<()> {
    let mut ws = workspace()?;
    let cwd = here()?;
    let mut found = Vec::new();
    // All of them are looked at before the first is touched.
    for f in files {
        let rel = ws.locate(&cwd, f)?;
        let Some((id, inside)) = ws.project_of(&rel) else {
            return Err(Error::failed(format!("{f} is in no project.")));
        };
        if inside.is_empty() || ws.root.join(&rel).is_dir() {
            return Err(Error::failed(format!(
                "{f} is a folder. pz deletes files; a whole project is deleted on the web."
            )));
        }
        if !ws.root.join(&rel).is_file() {
            return Err(Error::failed(format!("There is no file {f}.")));
        }
        found.push((ws.state.projects[id].path.clone(), inside.to_string(), rel));
    }
    for (project, inside, _) in &found {
        ws.remove(project, inside)?;
    }
    ws.save()?;
    let gone: Vec<_> = found.iter().map(|f| &f.2).collect();
    for f in &gone {
        out.say(format!("deleted {f}; it stays in earlier changes"));
    }
    out.answer(&json!({ "deleted": gone }));
    Ok(())
}

/// Longest text compared.
const TEXT_BYTES: u64 = 2 * 1024 * 1024;

fn fetch_text(api: &Api, id: &str, change: u32, path: &str) -> Result<Option<String>> {
    let mut bytes = Vec::new();
    api.content(id, change, path)?
        .take(TEXT_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| Error::failed(format!("Could not download {path}: {e}")))?;
    Ok((bytes.len() as u64 <= TEXT_BYTES)
        .then(|| String::from_utf8(bytes).ok())
        .flatten())
}

pub fn diff(out: &Out, paths: &[String], server: bool, with: Option<&str>) -> Result<()> {
    let (mut ws, api) = connected()?;
    let cwd = here()?;
    let named: Vec<String> = paths
        .iter()
        .map(|p| ws.locate(&cwd, p))
        .collect::<Result<_>>()?;
    let chosen = ws.choose(&cwd, paths)?;
    let tree = if let Some(text) = with {
        let [id] = chosen.as_slice() else {
            return Err(Error::failed(
                "--with is for one project. Name it, or a file in it.",
            ));
        };
        let change = At::parse(text)?.change(&api, id)?;
        let path = ws.state.projects[id].path.clone();
        Some(crate::api::Tree {
            projects: vec![at_change(&api, id, &path, change)?],
        })
    } else if server {
        Some(api.tree(&ws.state.catalog_id, true)?)
    } else {
        None
    };
    let there: BTreeMap<&str, &TreeProject> = tree
        .iter()
        .flat_map(|t| &t.projects)
        .map(|p| (p.id.as_str(), p))
        .collect();
    let mut rows = Vec::new();
    for id in chosen {
        let Some((local, changes)) = look(&mut ws, &id)? else {
            continue;
        };
        let p = &ws.state.projects[&id];
        // What to compare with: old name, kind, and change, by new name.
        let (change, pairs): (u32, Vec<(String, Option<String>)>) = if tree.is_some() {
            let Some(t) = there.get(id.as_str()) else {
                continue;
            };
            let remote: BTreeMap<_, _> = t.files.iter().map(|f| (f.path.as_str(), f)).collect();
            let mut pairs: Vec<_> = local
                .iter()
                .filter(|(path, l)| {
                    remote
                        .get(path.as_str())
                        .is_none_or(|f| f.sha256 != l.sha256)
                })
                .map(|(path, _)| {
                    let old = remote.contains_key(path.as_str()).then(|| path.clone());
                    (path.clone(), old)
                })
                .collect();
            pairs.extend(
                remote
                    .values()
                    .filter(|f| {
                        !local.contains_key(&f.path)
                            && !ws.leaves_out(&p.path, &f.path)
                            && !p.files.get(&f.path).is_some_and(|b| b.absent)
                    })
                    .map(|f| (String::new(), Some(f.path.clone()))),
            );
            (t.change, pairs)
        } else {
            let mut pairs: Vec<_> = changes.added.iter().map(|a| (a.clone(), None)).collect();
            pairs.extend(changes.changed.iter().map(|c| (c.clone(), Some(c.clone()))));
            pairs.extend(
                changes
                    .renamed
                    .iter()
                    .map(|r| (r.to.clone(), Some(r.from.clone()))),
            );
            pairs.extend(
                changes
                    .deleted
                    .iter()
                    .map(|d| (String::new(), Some(d.clone()))),
            );
            (p.change, pairs)
        };
        for (new, old) in pairs {
            let shown = if new.is_empty() {
                old.as_ref().expect("one side is")
            } else {
                &new
            };
            let whole = format!("{}/{shown}", p.path);
            let wanted = named.is_empty()
                || named
                    .iter()
                    .any(|n| n.is_empty() || whole == *n || whole.starts_with(&format!("{n}/")));
            if !wanted {
                continue;
            }
            let before = match &old {
                None => Some(String::new()),
                Some(old) if heavy(p, old) => None,
                Some(old) => fetch_text(&api, &id, change, old)?,
            };
            let after = if new.is_empty() {
                Some(String::new())
            } else {
                let path = ws.abs(&p.path, &new);
                let small = local[&new].size <= TEXT_BYTES;
                small.then(|| fs::read_to_string(&path).ok()).flatten()
            };
            let text = before.zip(after).map(|(a, b)| {
                TextDiff::from_lines(&a, &b)
                    .unified_diff()
                    .header(
                        &old.as_ref()
                            .map_or("/dev/null".into(), |o| format!("#{change}/{}/{o}", p.path)),
                        &if new.is_empty() {
                            "/dev/null".to_string()
                        } else {
                            format!("here/{}/{new}", p.path)
                        },
                    )
                    .to_string()
            });
            match &text {
                Some(t) if t.is_empty() => {}
                Some(t) => out.say(t.trim_end_matches('\n')),
                None => out.say(format!("{whole}: not text")),
            }
            rows.push(json!({"path": whole, "from": old, "diff": text}));
        }
    }
    ws.save()?;
    if rows.is_empty() {
        out.say("No differences.");
    }
    out.answer(&json!({ "files": rows }));
    Ok(())
}

/// Known not to be text, so not worth downloading.
fn heavy(p: &crate::workspace::Project, path: &str) -> bool {
    p.files
        .get(path)
        .is_some_and(|b| !b.kind.is_empty() && is_heavy(&b.kind))
}
