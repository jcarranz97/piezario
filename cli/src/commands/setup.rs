//! Signing in, cloning, and bringing what was left out.

use std::io::{IsTerminal, Read};
use std::path::Path;

use serde_json::json;

use super::{connected, here, standing};
use crate::api::{self, Api, Tree, TreeProject};
use crate::error::{Error, Result, io};
use crate::out::{Out, count, size};
use crate::session;
use crate::workspace::{self, State, Workspace, is_heavy};

pub fn login(out: &Out, server: &str) -> Result<()> {
    let server = api::clean_server(server)?;
    // Never an argument: those are seen by others and kept in the history.
    let token = if std::io::stdin().is_terminal() {
        rpassword::prompt_password("Token (made on the web, in your account): ")
    } else {
        let mut text = String::new();
        std::io::stdin().read_to_string(&mut text).map(|_| text)
    }
    .map_err(|e| Error::failed(format!("Could not read the token: {e}")))?;
    let token = token.trim();
    if !token.starts_with("pz_") || token.contains(char::is_whitespace) {
        return Err(Error::failed("That is not a token: one starts with pz_."));
    }
    let me = Api::new(&server, token).me()?;
    session::remember(&server, token)?;
    out.say(format!("Signed in to {server} as {}.", me.username));
    for m in &me.memberships {
        out.say(format!("  {}  {}", m.slug, m.name));
    }
    let catalogs: Vec<_> = me.memberships.iter().map(|m| &m.slug).collect();
    out.answer(&json!({"server": server, "user": me.username, "catalogs": catalogs}));
    Ok(())
}

pub fn logout(out: &Out, server: Option<&str>) -> Result<()> {
    let server = server.map(api::clean_server).transpose()?;
    let gone = session::forget(server.as_deref())?;
    out.say(if gone == 0 {
        "There was nothing to forget."
    } else {
        "Forgotten here. To stop the token from working at all, revoke it on the web."
    });
    out.answer(&json!({ "forgotten": gone }));
    Ok(())
}

/// Whether a project is one of those asked for, by itself or by its folder.
fn asked_for(path: &str, wanted: &[String]) -> bool {
    wanted.is_empty()
        || wanted.iter().any(|w| {
            let w = w.trim_matches('/');
            path == w || path.starts_with(&format!("{w}/"))
        })
}

fn check_all_exist(tree: &Tree, wanted: &[String]) -> Result<()> {
    for w in wanted {
        if !tree
            .projects
            .iter()
            .any(|p| asked_for(&p.path, std::slice::from_ref(w)))
        {
            return Err(Error::failed(format!("The catalog has no project at {w}.")));
        }
    }
    Ok(())
}

pub fn clone(
    out: &Out,
    catalog: &str,
    folder: Option<&str>,
    only: &[String],
    no_binaries: bool,
    latest: bool,
    server: Option<&str>,
) -> Result<()> {
    let server = match server {
        Some(s) => api::clean_server(s)?,
        None => session::only_server()?,
    };
    let api = session::open(&server)?;
    let me = api.me()?;
    let Some(found) = me.memberships.iter().find(|m| m.slug == catalog) else {
        return Err(Error::failed(format!(
            "There is no catalog '{catalog}' for {} at {server}.",
            me.username
        )));
    };
    let tree = api.tree(&found.catalog_id, latest)?;
    check_all_exist(&tree, only)?;

    let root = here()?.join(folder.unwrap_or(catalog));
    let mut ws = if root.join(workspace::DIR).is_dir() {
        let ws = Workspace::open(&root)?;
        if !ws.state.cloning || ws.state.catalog_id != found.catalog_id || ws.state.server != server
        {
            return Err(Error::failed(format!(
                "{} is a clone already. To bring what is new: pz pull",
                root.display()
            )));
        }
        out.note("Going on with the clone that was interrupted.");
        ws
    } else {
        let taken = std::fs::read_dir(&root).is_ok_and(|mut d| d.next().is_some());
        if taken || root.is_file() {
            return Err(Error::failed(format!(
                "{} is not empty. Clone into a new folder.",
                root.display()
            )));
        }
        std::fs::create_dir_all(&root).map_err(|e| io("create", &root, &e))?;
        let state = State::new(
            &server,
            &found.catalog_id,
            &found.slug,
            only.is_empty(),
            no_binaries,
        );
        Workspace::create(&root, state)?
    };
    let (chosen, unreleased): (Vec<_>, Vec<_>) = tree
        .projects
        .iter()
        .filter(|p| asked_for(&p.path, only))
        .partition(|p| p.change > 0);
    let no_binaries = ws.state.no_binaries;
    let got = bring(out, &api, &mut ws, &chosen, no_binaries)?;
    ws.state.cloning = false;
    ws.save()?;
    out.say(format!(
        "{}: {}, {}, {}.",
        root.display(),
        count(chosen.len(), "project"),
        count(got.files, "file"),
        size(got.bytes)
    ));
    if !unreleased.is_empty() {
        out.note(format!(
            "{} never released, left out. To bring them: pz pull --latest",
            count(unreleased.len(), "project")
        ));
    }
    if tree.projects.is_empty() {
        out.note(
            "The catalog has no project of its own on the server. One synced from GitHub is \
             cloned with git.",
        );
    }
    out.answer(&json!({
        "folder": root, "projects": chosen.len(), "files": got.files, "bytes": got.bytes,
        "unreleased": unreleased.len()
    }));
    Ok(())
}

#[derive(Default)]
pub struct Got {
    pub files: usize,
    pub bytes: u64,
}

/// Download projects at the change they are at here, but for what is here.
pub fn bring(
    out: &Out,
    api: &Api,
    ws: &mut Workspace,
    projects: &[&TreeProject],
    no_binaries: bool,
) -> Result<Got> {
    let mut got = Got::default();
    let total: u64 = projects
        .iter()
        .flat_map(|p| p.files.iter().map(move |f| (p, f)))
        .filter(|(p, f)| !(no_binaries && is_heavy(&f.kind)) && !ws.leaves_out(&p.path, &f.path))
        .map(|(_, f)| f.size_bytes)
        .sum();
    let mut done = 0;
    for p in projects {
        workspace::safe(&p.path)?;
        if !ws.state.projects.contains_key(&p.id) {
            ws.adopt(p);
        }
        let local = ws.scan(&p.path)?;
        let change = ws.state.projects[&p.id].change;
        let wanted: Vec<_> = ws.state.projects[&p.id]
            .files
            .iter()
            .filter(|(path, base)| {
                base.absent
                    && !(no_binaries && is_heavy(&base.kind))
                    && !ws.leaves_out(&p.path, path)
            })
            .map(|(path, base)| (path.clone(), base.clone()))
            .collect();
        for (path, base) in wanted {
            // Something is there: the same, from before an interruption, or
            // somebody's own, which is left for status to tell.
            if !local.contains_key(&path) {
                let mut source = api.content(&p.id, change, &path)?;
                let mut show = |n: u64| {
                    out.progress(&format!(
                        "{} of {}  {}/{path}",
                        size(done + n),
                        size(total),
                        p.path
                    ));
                };
                ws.place(&p.path, &path, &base, &mut source, &mut show)?;
                got.files += 1;
                got.bytes += base.size;
            }
            done += base.size;
            let kept = ws.state.projects.get_mut(&p.id).expect("adopted above");
            kept.files.get_mut(&path).expect("listed above").absent = false;
        }
        ws.save()?;
    }
    out.progress_end();
    Ok(got)
}

pub fn list(out: &Out) -> Result<()> {
    let (ws, api) = connected()?;
    let tree = api.tree(&ws.state.catalog_id, true)?;
    let mut rows = Vec::new();
    for p in &tree.projects {
        let mine = ws.state.projects.get(&p.id);
        let bytes: u64 = p.files.iter().map(|f| f.size_bytes).sum();
        let state = match mine {
            None => "not here".to_string(),
            Some(m) if m.change < p.head => format!("here at #{}", m.change),
            Some(_) => "here".to_string(),
        };
        out.say(format!(
            "{:<44} {:<18} {:>9}  {state}{}",
            p.path,
            standing(p),
            size(bytes),
            if p.archived { ", archived" } else { "" }
        ));
        rows.push(json!({
            "path": p.path, "title": p.title, "change": p.head, "release": p.release,
            "released_change": p.released_change, "archived": p.archived,
            "files": p.files.len(), "bytes": bytes, "here": mine.map(|m| m.change)
        }));
    }
    out.answer(&json!({ "projects": rows }));
    Ok(())
}

pub fn get(out: &Out, projects: &[String], no_binaries: bool) -> Result<()> {
    let (mut ws, api) = connected()?;
    let mut tree = api.tree(&ws.state.catalog_id, false)?;
    let from = here()?;
    let wanted: Vec<String> = projects
        .iter()
        .map(|p| ws.locate(&from, p))
        .collect::<Result<_>>()?;
    // The top of the clone is every project.
    let wanted = if wanted.iter().any(String::is_empty) {
        Vec::new()
    } else {
        wanted
    };
    check_all_exist(&tree, &wanted)?;
    // One named that nobody released comes as it is being tried.
    if !wanted.is_empty()
        && tree
            .projects
            .iter()
            .any(|p| p.change == 0 && asked_for(&p.path, &wanted))
    {
        let mut latest = api.tree(&ws.state.catalog_id, true)?.projects;
        for p in tree.projects.iter_mut().filter(|p| p.change == 0) {
            if let Some(n) = latest.iter().position(|l| l.id == p.id) {
                *p = latest.swap_remove(n);
            }
        }
    }
    let chosen: Vec<_> = tree
        .projects
        .iter()
        .filter(|p| p.change > 0 && asked_for(&p.path, &wanted))
        .collect();
    for p in &chosen {
        // A project whose folder was deleted whole comes back whole.
        if !ws.is_here(&p.path)
            && let Some(kept) = ws.state.projects.get_mut(&p.id)
        {
            for base in kept.files.values_mut() {
                base.absent = true;
            }
        }
    }
    let got = bring(out, &api, &mut ws, &chosen, no_binaries)?;
    out.say(if got.files == 0 {
        "Everything was here.".to_string()
    } else {
        format!("{}, {}.", count(got.files, "file"), size(got.bytes))
    });
    out.answer(&json!({"files": got.files, "bytes": got.bytes}));
    Ok(())
}

/// Whether `path` is a folder to work in.
pub fn is_dir(path: &Path) -> bool {
    path.is_dir() && !path.is_symlink()
}
