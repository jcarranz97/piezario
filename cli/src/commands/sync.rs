//! Status, push and pull.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::{Value, json};

use super::setup::bring;
use super::{connected, here, workspace};
use crate::api::{Api, Push, PushFile, TreeProject};
use crate::compare::{Changes, Step, local_changes, pull_steps};
use crate::error::{Error, Kind, Result};
use crate::out::{Out, count, size};
use crate::session;
use crate::workspace::{Base, Local, Project, Workspace, is_heavy};

/// A project's files and what was done to them; `None` when its folder is gone.
pub fn look(ws: &mut Workspace, id: &str) -> Result<Option<(BTreeMap<String, Local>, Changes)>> {
    let path = ws.state.projects[id].path.clone();
    if !ws.is_here(&path) {
        return Ok(None);
    }
    let local = ws.scan(&path)?;
    let project = &ws.state.projects[id];
    let changes = local_changes(project, &local, |rel| ws.leaves_out(&path, rel));
    Ok(Some((local, changes)))
}

fn show(out: &Out, local: &BTreeMap<String, Local>, c: &Changes) {
    let how_big = |path: &str| {
        local
            .get(path)
            .map(|l| format!("  {}", size(l.size)))
            .unwrap_or_default()
    };
    for p in &c.added {
        out.say(format!("  new       {p}{}", how_big(p)));
    }
    for p in &c.changed {
        out.say(format!("  changed   {p}{}", how_big(p)));
    }
    for r in &c.renamed {
        let also = if r.edited { " (and changed)" } else { "" };
        out.say(format!("  renamed   {} -> {}{also}", r.from, r.to));
    }
    for p in &c.deleted {
        out.say(format!("  deleted   {p}"));
    }
}

pub fn status(out: &Out, paths: &[String], offline: bool) -> Result<()> {
    let mut ws = workspace()?;
    let chosen = ws.choose(&here()?, paths)?;
    let tree = if offline {
        None
    } else {
        let api = session::open(&ws.state.server)?;
        match api.tree(&ws.state.catalog_id) {
            Ok(tree) => Some(tree),
            // What was done here can be told all the same.
            Err(e) if e.code == "UNREACHABLE" => {
                out.note(format!("{e} Showing only what changed here."));
                None
            }
            Err(e) => return Err(e),
        }
    };
    let remote: Option<BTreeMap<&str, &TreeProject>> = tree
        .as_ref()
        .map(|t| t.projects.iter().map(|p| (p.id.as_str(), p)).collect());
    let mut rows = Vec::new();
    let mut quiet = true;
    let mut order = chosen;
    order.sort_by_key(|id| ws.state.projects[id].path.clone());
    for id in order {
        let looked = look(&mut ws, &id)?;
        let p = &ws.state.projects[&id];
        let there = remote.as_ref().map(|r| r.get(id.as_str()));
        let server = match there {
            Some(None) => Some("deleted on the server".to_string()),
            Some(Some(t)) if t.version != p.version => {
                Some(format!("v{} on the server: pz pull", t.version))
            }
            _ => None,
        };
        let changed = looked.as_ref().is_none_or(|(_, c)| !c.is_empty());
        if changed || server.is_some() {
            quiet = false;
            let note = server
                .as_ref()
                .map(|s| format!("   ({s})"))
                .unwrap_or_default();
            out.say(format!("{}   v{}{note}", p.path, p.version));
            match &looked {
                Some((local, c)) => show(out, local, c),
                None => out.say("  its folder is gone; pz get brings it back"),
            }
            rows.push(json!({
                "path": p.path, "version": p.version,
                "server_version": there.flatten().map(|t| t.version),
                "deleted_on_server": matches!(there, Some(None)),
                "folder_missing": looked.is_none(),
                "changes": looked.map(|(_, c)| c)
            }));
        }
    }
    let new: Vec<_> = ws.state.new.iter().cloned().collect();
    for folder in &new {
        quiet = false;
        out.say(format!("{folder}   new project"));
        for (path, l) in ws.scan(folder)? {
            out.say(format!("  new       {path}  {}", size(l.size)));
        }
    }
    let strays = if paths.is_empty() {
        ws.strays()
    } else {
        Vec::new()
    };
    if !strays.is_empty() {
        quiet = false;
        out.say("In no project (pz new <folder> makes one):");
        for s in &strays {
            out.say(format!("  {s}"));
        }
    }
    let elsewhere: Vec<_> = tree
        .iter()
        .flat_map(|t| &t.projects)
        .filter(|p| ws.state.whole && !ws.state.projects.contains_key(&p.id))
        .map(|p| p.path.clone())
        .collect();
    if !elsewhere.is_empty() && paths.is_empty() {
        quiet = false;
        out.say("New on the server (pz pull brings them):");
        for p in &elsewhere {
            out.say(format!("  {p}"));
        }
    }
    if quiet {
        out.say("Nothing changed.");
    }
    ws.save()?; // what was read need not be read again
    out.answer(&json!({
        "projects": rows, "new_projects": new, "in_no_project": strays,
        "new_on_server": elsewhere, "asked_server": tree.is_some()
    }));
    Ok(())
}

// --- push ------------------------------------------------------------------------

struct Parcel {
    /// None for a project to be made.
    id: Option<String>,
    path: String,
    base: u32,
    local: BTreeMap<String, Local>,
    changes: Changes,
    files: BTreeMap<String, Base>,
}

/// The whole list of files a push names: what is here, and what the server
/// has that this clone leaves alone.
fn listing(
    project: Option<&Project>,
    local: &BTreeMap<String, Local>,
    left_out: impl Fn(&str) -> bool,
) -> BTreeMap<String, Base> {
    let mut out: BTreeMap<String, Base> = project
        .into_iter()
        .flat_map(|p| &p.files)
        .filter(|(path, base)| base.absent || left_out(path))
        .map(|(path, base)| (path.clone(), base.clone()))
        .collect();
    for (path, l) in local {
        out.insert(
            path.clone(),
            Base {
                sha256: l.sha256.clone(),
                size: l.size,
                // Until the server says; what is here is here either way.
                kind: String::new(),
                absent: false,
            },
        );
    }
    out
}

pub fn push(out: &Out, paths: &[String], message: &str, dry_run: bool) -> Result<()> {
    if message.trim().is_empty() {
        return Err(Error::failed("Say what changed: -m \"…\""));
    }
    let (mut ws, api) = connected()?;
    let from = here()?;
    let mut parcels = Vec::new();
    for id in ws.choose(&from, paths)? {
        let Some((local, changes)) = look(&mut ws, &id)? else {
            continue;
        };
        if changes.is_empty() {
            continue;
        }
        let p = &ws.state.projects[&id];
        parcels.push(Parcel {
            path: p.path.clone(),
            base: p.version,
            files: listing(Some(p), &local, |rel| ws.leaves_out(&p.path, rel)),
            id: Some(id),
            local,
            changes,
        });
    }
    let named: BTreeSet<String> = paths
        .iter()
        .map(|p| ws.locate(&from, p))
        .collect::<Result<_>>()?;
    let new: Vec<_> = ws
        .state
        .new
        .iter()
        .filter(|f| {
            named.is_empty()
                || named
                    .iter()
                    .any(|n| n.is_empty() || *f == n || f.starts_with(&format!("{n}/")))
        })
        .cloned()
        .collect();
    for folder in new {
        let local = ws.scan(&folder)?;
        if local.is_empty() {
            return Err(Error::failed(format!("{folder} has no files to send.")));
        }
        parcels.push(Parcel {
            id: None,
            base: 0,
            files: listing(None, &local, |_| false),
            changes: Changes {
                added: local.keys().cloned().collect(),
                ..Changes::default()
            },
            path: folder,
            local,
        });
    }
    parcels.sort_by(|a, b| a.path.cmp(&b.path));
    if parcels.is_empty() {
        out.say("Nothing to push.");
        out.answer(&json!({ "projects": [] }));
        return ws.save();
    }
    if dry_run {
        let mut rows = Vec::new();
        for p in &parcels {
            let state = if p.id.is_some() {
                format!("v{} -> v{}", p.base, p.base + 1)
            } else {
                "new project".into()
            };
            out.say(format!("{}   {state}", p.path));
            show(out, &p.local, &p.changes);
            rows.push(json!({"path": p.path, "base": p.base, "changes": p.changes}));
        }
        out.answer(&json!({"dry_run": true, "projects": rows}));
        return ws.save();
    }
    let emptied: Vec<_> = parcels
        .iter()
        .filter(|p| {
            let had = p.files.len() + p.changes.deleted.len() - p.changes.added.len();
            p.changes.deleted.len() > 1 && p.changes.deleted.len() * 2 > had
        })
        .map(|p| format!("{} ({} files)", p.path, p.changes.deleted.len()))
        .collect();
    if !emptied.is_empty() {
        out.confirm(&format!(
            "This deletes most of: {}. They stay in earlier versions.",
            emptied.join(", ")
        ))?;
    }

    let mut rows = Vec::new();
    let mut trouble: Option<Error> = None;
    for parcel in parcels {
        match send(out, &api, &mut ws, &parcel, message) {
            Ok(row) => rows.push(row),
            // The others are not to blame for this one.
            Err(e) if e.kind == Kind::SignedOut => return Err(e),
            Err(mut e) => {
                out.progress_end();
                if e.kind == Kind::Behind {
                    e.message = format!("{} Run: pz pull {}", e.message, parcel.path);
                }
                out.note(format!("{}: {e}", parcel.path));
                rows.push(json!({"path": parcel.path, "error": e.to_json()}));
                if trouble.as_ref().is_none_or(|t| t.kind == Kind::Behind) {
                    trouble = Some(e);
                }
            }
        }
        ws.save()?;
    }
    match trouble {
        None => {
            out.answer(&json!({ "projects": rows }));
            Ok(())
        }
        Some(e) => {
            let failed = rows.iter().filter(|r| r.get("error").is_some()).count();
            let mut whole = Error::new(
                e.kind,
                &e.code,
                format!("{} not pushed.", count(failed, "project")),
            );
            whole.details = json!({ "projects": rows });
            Err(whole)
        }
    }
}

fn send(out: &Out, api: &Api, ws: &mut Workspace, parcel: &Parcel, message: &str) -> Result<Value> {
    // By content: two files alike go once.
    let by_hash: BTreeMap<&str, &str> = parcel
        .local
        .iter()
        .map(|(path, l)| (l.sha256.as_str(), path.as_str()))
        .collect();
    let hashes: Vec<&str> = by_hash.keys().copied().collect();
    let missing = api.missing(&ws.state.catalog_id, &hashes)?;
    let total: u64 = missing
        .iter()
        .map(|h| parcel.local[by_hash[h.as_str()]].size)
        .sum();
    let mut sent = 0;
    for hash in &missing {
        let path = by_hash[hash.as_str()];
        let bytes = parcel.local[path].size;
        let mut show = |n: u64| {
            out.progress(&format!(
                "{} of {}  {}/{path}",
                size(sent + n),
                size(total),
                parcel.path
            ));
        };
        show(0);
        api.upload(
            &ws.state.catalog_id,
            &ws.abs(&parcel.path, path),
            hash,
            bytes,
            &mut show,
        )?;
        sent += bytes;
    }
    out.progress_end();
    let renames: BTreeMap<&str, &str> = parcel
        .changes
        .renamed
        .iter()
        .map(|r| (r.to.as_str(), r.from.as_str()))
        .collect();
    let body = Push {
        project_id: parcel.id.clone(),
        path: parcel.id.is_none().then(|| parcel.path.clone()),
        base: parcel.base,
        message: message.into(),
        files: parcel
            .files
            .iter()
            .map(|(path, b)| PushFile {
                path: path.clone(),
                sha256: b.sha256.clone(),
                renamed_from: renames.get(path.as_str()).map(|s| (*s).into()),
            })
            .collect(),
    };
    let done: crate::api::Pushed =
        api.post(&format!("/catalogs/{}/push", ws.state.catalog_id), &body)?;
    ws.state.new.remove(&parcel.path);
    ws.state.projects.insert(
        done.project_id.clone(),
        Project {
            path: done.path.clone(),
            version: done.version,
            files: parcel.files.clone(),
            renames: BTreeMap::new(),
        },
    );
    let what = if done.created {
        format!("{} sent, {}", count(missing.len(), "file"), size(total))
    } else {
        "the server had all of it already".into()
    };
    out.say(format!("{}   v{}   {what}", done.path, done.version));
    Ok(json!({
        "path": done.path, "version": done.version, "created": done.created,
        "files_sent": missing.len(), "bytes_sent": total, "changes": parcel.changes
    }))
}

// --- pull ------------------------------------------------------------------------

/// Which side wins where both changed a file.
struct Sides {
    mine: Option<BTreeSet<String>>,
    theirs: Option<BTreeSet<String>>,
}

#[derive(Clone, Copy, PartialEq)]
enum Side {
    Mine,
    Theirs,
}

impl Sides {
    /// By path from the root. A side with no names is for all the rest.
    fn of(&self, path: &str) -> Option<Side> {
        let named = |s: &Option<BTreeSet<String>>| s.as_ref().is_some_and(|s| s.contains(path));
        let all = |s: &Option<BTreeSet<String>>| s.as_ref().is_some_and(BTreeSet::is_empty);
        if named(&self.mine) {
            Some(Side::Mine)
        } else if named(&self.theirs) {
            Some(Side::Theirs)
        } else if all(&self.mine) {
            Some(Side::Mine)
        } else if all(&self.theirs) {
            Some(Side::Theirs)
        } else {
            None
        }
    }
}

pub fn pull(
    out: &Out,
    paths: &[String],
    mine: Option<Vec<String>>,
    theirs: Option<Vec<String>>,
    dry_run: bool,
) -> Result<()> {
    let (mut ws, api) = connected()?;
    let from = here()?;
    let from_root = |files: Option<Vec<String>>| -> Result<Option<BTreeSet<String>>> {
        files
            .map(|v| v.iter().map(|f| ws.locate(&from, f)).collect())
            .transpose()
    };
    let sides = Sides {
        mine: from_root(mine)?,
        theirs: from_root(theirs)?,
    };
    if let (Some(a), Some(b)) = (&sides.mine, &sides.theirs)
        && (a.is_empty() && b.is_empty() || a.intersection(b).next().is_some())
    {
        return Err(Error::failed("A file cannot be both --mine and --theirs."));
    }
    let chosen = ws.choose(&from, paths)?;
    let tree = api.tree(&ws.state.catalog_id)?;
    let remote: BTreeMap<&str, &TreeProject> =
        tree.projects.iter().map(|p| (p.id.as_str(), p)).collect();
    let mut rows = Vec::new();
    let mut conflicts = Vec::new();
    for id in chosen {
        let Some(there) = remote.get(id.as_str()) else {
            let path = ws.state.projects[&id].path.clone();
            out.say(format!(
                "{path}   deleted on the server; its folder is left here, in no project"
            ));
            rows.push(json!({"path": path, "deleted_on_server": true}));
            if !dry_run {
                ws.state.projects.remove(&id);
            }
            continue;
        };
        if there.version == ws.state.projects[&id].version {
            continue;
        }
        let row = pull_one(out, &api, &mut ws, &id, there, &sides, dry_run)?;
        if let Some(found) = row.get("conflicts").and_then(Value::as_array)
            && !found.is_empty()
        {
            conflicts.extend(found.iter().cloned());
        }
        rows.push(row);
        ws.save()?;
    }
    if ws.state.whole && paths.is_empty() {
        let fresh: Vec<_> = tree
            .projects
            .iter()
            .filter(|p| !ws.state.projects.contains_key(&p.id))
            .collect();
        for p in &fresh {
            // Work of somebody here is at that very place.
            let taken = ws.root.join(&p.path).exists();
            if taken {
                out.note(format!(
                    "{}: new on the server, but there is a folder there already. Move yours away \
                     and pull again.",
                    p.path
                ));
                rows.push(json!({"path": p.path, "folder_in_the_way": true}));
                continue;
            }
            out.say(format!("{}   v{}   new", p.path, p.version));
            rows.push(json!({"path": p.path, "version": p.version, "new": true}));
            if !dry_run {
                let no_binaries = ws.state.no_binaries;
                bring(out, &api, &mut ws, &[p], no_binaries)?;
            }
        }
    }
    ws.save()?;
    if !conflicts.is_empty() {
        let mut e = Error::new(
            Kind::Behind,
            "CONFLICT",
            format!(
                "{} changed on both sides. Choose with --mine or --theirs, all or by name.",
                count(conflicts.len(), "file")
            ),
        );
        e.details = json!({ "projects": rows });
        return Err(e);
    }
    if rows.is_empty() {
        out.say("Up to date.");
    }
    out.answer(&json!({"dry_run": dry_run, "projects": rows}));
    Ok(())
}

fn pull_one(
    out: &Out,
    api: &Api,
    ws: &mut Workspace,
    id: &str,
    there: &TreeProject,
    sides: &Sides,
    dry_run: bool,
) -> Result<Value> {
    let project = ws.state.projects[id].clone();
    crate::workspace::safe(&there.path)?;
    if !ws.is_here(&project.path) {
        // Deleted here whole, or never brought: pz get brings it at the new
        // version, and there is nothing here to lose.
        if !dry_run {
            ws.adopt(there);
        }
        out.say(format!("{}   v{}   not here", there.path, there.version));
        return Ok(json!({"path": there.path, "version": there.version, "not_here": true}));
    }
    let local = ws.scan(&project.path)?;
    let remote: BTreeMap<String, Base> = there
        .files
        .iter()
        .map(|f| {
            let left_behind = project.files.get(&f.path).map_or_else(
                || ws.state.no_binaries && is_heavy(&f.kind),
                |b| b.absent && !local.contains_key(&f.path),
            );
            (f.path.clone(), Base::of(f, left_behind))
        })
        .collect();
    let steps = pull_steps(&project, &remote, &local, |rel| {
        ws.leaves_out(&project.path, rel)
    });
    let mut work = Vec::new();
    let mut conflicts = Vec::new();
    for (path, step) in steps {
        let whole = format!("{}/{path}", project.path);
        match (step, sides.of(&whole)) {
            (Step::Conflict, None) => conflicts.push(whole),
            (Step::Conflict, Some(Side::Mine)) => {}
            (Step::Conflict, Some(Side::Theirs)) if remote.contains_key(&path) => {
                work.push((path, Step::Take));
            }
            (Step::Conflict, Some(Side::Theirs)) => work.push((path, Step::Drop)),
            (step, _) => work.push((path, step)),
        }
    }
    if !conflicts.is_empty() {
        out.say(format!(
            "{}   v{} -> v{}   not pulled",
            project.path, project.version, there.version
        ));
        for c in &conflicts {
            out.say(format!("  changed on both sides   {c}"));
        }
        return Ok(json!({
            "path": project.path, "version": project.version,
            "server_version": there.version, "conflicts": conflicts
        }));
    }
    let moved = there.path != project.path;
    if moved && ws.root.join(&there.path).exists() {
        return Err(Error::failed(format!(
            "{} moved to {} on the server, but there is a folder there already.",
            project.path, there.path
        )));
    }
    let from = if moved {
        format!("   was {}", project.path)
    } else {
        String::new()
    };
    out.say(format!(
        "{}   v{} -> v{}{from}",
        there.path, project.version, there.version
    ));
    for (path, step) in &work {
        let word = if *step == Step::Drop {
            "deleted"
        } else {
            "taken  "
        };
        out.say(format!("  {word}   {path}"));
    }
    let row = json!({
        "path": there.path, "from_version": project.version, "version": there.version,
        "was": moved.then_some(&project.path),
        "taken": work.iter().filter(|w| w.1 == Step::Take).map(|w| &w.0).collect::<Vec<_>>(),
        "deleted": work.iter().filter(|w| w.1 == Step::Drop).map(|w| &w.0).collect::<Vec<_>>()
    });
    if dry_run {
        return Ok(row);
    }
    for (path, step) in &work {
        if *step == Step::Drop {
            ws.remove(&project.path, path)?;
            continue;
        }
        let base = &remote[path];
        let mut source = api.content(id, there.version, path)?;
        let mut show = |n: u64| {
            out.progress(&format!("{} of {}  {path}", size(n), size(base.size)));
        };
        ws.place(&project.path, path, base, &mut source, &mut show)?;
    }
    out.progress_end();
    if moved {
        ws.move_folder(&project.path, &there.path)?;
    }
    ws.state.projects.insert(
        id.into(),
        Project {
            path: there.path.clone(),
            version: there.version,
            // Renames told of and not pushed yet, whose old name still is.
            renames: project
                .renames
                .into_iter()
                .filter(|(_, old)| remote.contains_key(old))
                .collect(),
            files: remote,
        },
    );
    Ok(row)
}
