//! Undoing what was not pushed.

use std::fs;

use serde_json::json;

use super::sync::look;
use super::{connected, here};
use crate::api::Api;
use crate::error::{Result, io};
use crate::out::{Out, count};
use crate::workspace::Workspace;

/// What reverting does to one project.
#[derive(Default)]
struct Undo {
    id: String,
    path: String,
    version: u32,
    /// Edited or deleted here: they come back from the server.
    back: Vec<String>,
    /// Renamed and nothing more: old name, new name.
    unnamed: Vec<(String, String)>,
    /// New files, and new names of files that were edited as well.
    gone: Vec<String>,
    /// New files that stay, as nobody said to delete them.
    left: usize,
}

impl Undo {
    fn is_empty(&self) -> bool {
        self.back.is_empty() && self.unnamed.is_empty() && self.gone.is_empty()
    }
}

pub fn revert(out: &Out, paths: &[String], new: bool, dry_run: bool) -> Result<()> {
    let (mut ws, api) = connected()?;
    let cwd = here()?;
    let named: Vec<String> = paths
        .iter()
        .map(|p| ws.locate(&cwd, p))
        .collect::<Result<_>>()?;
    let within = |rel: &str| {
        named
            .iter()
            .any(|n| n.is_empty() || rel == n || rel.starts_with(&format!("{n}/")))
    };
    let mut work = Vec::new();
    let mut left = 0;
    for id in ws.choose(&cwd, paths)? {
        let Some((_, changes)) = look(&mut ws, &id)? else {
            let path = &ws.state.projects[&id].path;
            out.note(format!(
                "{path}: its folder is gone; pz get brings it back."
            ));
            continue;
        };
        let p = &ws.state.projects[&id];
        let asked = |file: &str| within(&format!("{}/{file}", p.path));
        let mut undo = Undo {
            path: p.path.clone(),
            version: p.version,
            ..Undo::default()
        };
        for f in changes.changed.iter().chain(&changes.deleted) {
            if asked(f) {
                undo.back.push(f.clone());
            }
        }
        for r in &changes.renamed {
            if !asked(&r.from) && !asked(&r.to) {
                continue;
            }
            if r.edited {
                undo.back.push(r.from.clone());
                undo.gone.push(r.to.clone());
            } else {
                undo.unnamed.push((r.from.clone(), r.to.clone()));
            }
        }
        for f in changes.added.iter().filter(|f| asked(f)) {
            if new {
                undo.gone.push(f.clone());
            } else {
                undo.left += 1;
            }
        }
        left += undo.left;
        undo.id = id;
        if !undo.is_empty() {
            work.push(undo);
        }
    }
    // A folder that was only going to be a project is not any more.
    let folders: Vec<String> = ws.state.new.iter().filter(|f| within(f)).cloned().collect();

    let mut rows = Vec::new();
    for u in &work {
        out.say(format!("{}   back to v{}", u.path, u.version));
        for f in &u.back {
            out.say(format!("  undo      {f}"));
        }
        for (from, to) in &u.unnamed {
            out.say(format!("  rename    {to} -> {from}"));
        }
        for f in &u.gone {
            out.say(format!("  delete    {f}"));
        }
        let unnamed: Vec<_> = u
            .unnamed
            .iter()
            .map(|(from, to)| json!({"from": to, "to": from}))
            .collect();
        rows.push(json!({
            "path": u.path, "version": u.version, "undone": u.back,
            "renamed_back": unnamed, "deleted": u.gone
        }));
    }
    for f in &folders {
        out.say(format!(
            "{f}   no longer to be a new project; its files stay"
        ));
    }
    if left > 0 {
        out.note(format!(
            "{} left alone. To delete them as well: --new",
            count(left, "new file")
        ));
    }
    if work.is_empty() && folders.is_empty() {
        out.say("Nothing to undo.");
    }
    let answer = json!({
        "dry_run": dry_run, "projects": rows, "not_new_any_more": folders, "new_files_left": left
    });
    if !dry_run {
        let lost: usize = work.iter().map(|u| u.back.len() + u.gone.len()).sum();
        if lost > 0 {
            out.confirm(&format!(
                "What was done to {} was never pushed and will be lost. Go ahead?",
                count(lost, "file")
            ))?;
        }
        for u in &work {
            undo_one(&api, &mut ws, u)?;
            ws.save()?;
        }
        for f in &folders {
            ws.state.new.remove(f);
        }
        if !work.is_empty() {
            out.say("Done.");
        }
    }
    out.answer(&answer);
    ws.save()
}

fn undo_one(api: &Api, ws: &mut Workspace, u: &Undo) -> Result<()> {
    // First what comes back, so nothing is deleted if the server cannot give it.
    for f in &u.back {
        let base = ws.state.projects[&u.id].files[f].clone();
        let mut source = api.content(&u.id, u.version, f)?;
        ws.place(&u.path, f, &base, &mut source, &mut |_| {})?;
    }
    for (from, to) in &u.unnamed {
        let (old, new) = (ws.abs(&u.path, from), ws.abs(&u.path, to));
        if let Some(parent) = old.parent() {
            fs::create_dir_all(parent).map_err(|e| io("create", parent, &e))?;
        }
        fs::rename(&new, &old).map_err(|e| io("rename", &new, &e))?;
        ws.remove(&u.path, to)?; // the folder it leaves empty
    }
    for f in &u.gone {
        ws.remove(&u.path, f)?;
    }
    let p = ws.state.projects.get_mut(&u.id).expect("chosen above");
    p.renames
        .retain(|to, _| !u.gone.contains(to) && !u.unnamed.iter().any(|(_, t)| t == to));
    Ok(())
}
