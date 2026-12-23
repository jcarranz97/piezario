//! Making a change the one everybody uses.

use serde::Deserialize;
use serde_json::{Value, json};

use super::history::words;
use super::sync::look;
use super::{At, connected, here};
use crate::api::{Api, Preview, PreviewChange};
use crate::error::{Error, Result};
use crate::out::Out;

/// Nobody's tests are published without somebody saying so.
pub fn confirm_others(out: &Out, api: &Api, waiting: &[Preview]) -> Result<()> {
    // The history names people as the web does.
    let me = api.me()?;
    let me = me
        .display_name
        .filter(|n| !n.is_empty())
        .unwrap_or(me.username);
    let of_others: Vec<&PreviewChange> = waiting
        .iter()
        .flat_map(|p| &p.changes)
        .filter(|c| c.author.as_deref() != Some(me.as_str()))
        .collect();
    if of_others.is_empty() {
        return Ok(());
    }
    let list: Vec<String> = of_others
        .iter()
        .map(|c| {
            format!(
                "#{} by {}",
                c.number,
                c.author.as_deref().unwrap_or("somebody")
            )
        })
        .collect();
    out.confirm(&format!(
        "This also releases changes of others: {}. Go ahead?",
        list.join(", ")
    ))
}

pub fn release(
    out: &Out,
    paths: &[String],
    notes: &str,
    change: Option<&str>,
    dry_run: bool,
) -> Result<()> {
    let (mut ws, api) = connected()?;
    let chosen = ws.choose(&here()?, paths)?;
    let change = change.map(At::parse).transpose()?;
    if change.is_some() && chosen.len() != 1 {
        return Err(Error::failed("--change is for one project. Name it."));
    }
    let tree = api.tree(&ws.state.catalog_id, false)?;
    let mut work: Vec<(String, String, Preview)> = Vec::new();
    for id in chosen {
        let path = ws.state.projects[&id].path.clone();
        let Some(there) = tree.projects.iter().find(|p| p.id == id) else {
            return Err(Error::failed(format!("{path} was deleted on the server.")));
        };
        let number = match change {
            Some(at) => at.change(&api, &id)?,
            None => there.head,
        };
        if there.released_change != Some(number) {
            // The number that was looked at, whatever is pushed meanwhile.
            let seen = api.preview(&id, Some(number))?;
            work.push((id, there.path.clone(), seen));
        }
    }
    work.sort_by(|a, b| a.1.cmp(&b.1));
    if work.is_empty() {
        out.say("Nothing to release: everybody has it already.");
        out.answer(&json!({ "released": [] }));
        return Ok(());
    }
    let mut rows = Vec::new();
    for (id, path, p) in &work {
        out.say(format!("{path}   v{} would be #{}", p.release, p.change));
        for c in &p.changes {
            out.say(format!(
                "  #{:<4} {}  {}",
                c.number,
                c.author.as_deref().unwrap_or("-"),
                words(&c.message, &c.event, c.restored_from)
            ));
        }
        if look(&mut ws, id)?.is_some_and(|(_, c)| !c.is_empty()) {
            out.note(format!(
                "{path}: what was not pushed from here is not in it."
            ));
        }
        let left: Vec<&str> = p
            .unreleased_neighbours
            .iter()
            .filter(|n| !work.iter().any(|w| w.0 == n.project_id))
            .map(|n| n.path.as_str())
            .collect();
        if !left.is_empty() {
            out.note(format!(
                "{path} uses files of projects with something unreleased: {}. If they were tried \
                 together, release them together.",
                left.join(", ")
            ));
        }
        rows.push(json!({
            "path": path, "release": p.release, "change": p.change,
            "changes": p.changes.iter().map(|c| c.number).collect::<Vec<_>>(),
            "unreleased_neighbours": left
        }));
    }
    ws.save()?;
    if dry_run {
        out.answer(&json!({"dry_run": true, "projects": rows}));
        return Ok(());
    }
    let (ids, seen): (Vec<String>, Vec<Preview>) =
        work.into_iter().map(|(id, _, seen)| (id, seen)).unzip();
    confirm_others(out, &api, &seen)?;

    #[derive(Deserialize)]
    struct One {
        project_id: String,
        path: String,
        release: u32,
        change: u32,
    }
    let body = json!({
        "notes": notes,
        "projects": ids
            .iter()
            .zip(&seen)
            .map(|(id, p)| json!({"project_id": id, "change": p.change}))
            .collect::<Vec<_>>()
    });
    let mut done: Value = api.post(&format!("/catalogs/{}/release", ws.state.catalog_id), &body)?;
    let all: Vec<One> = serde_json::from_value(done["released"].take())
        .map_err(|e| Error::failed(format!("The server's answer makes no sense: {e}")))?;
    let mut rows = Vec::new();
    for r in &all {
        out.say(format!("{}   v{} is #{}", r.path, r.release, r.change));
        // One at another change keeps what it knows, so that a pull moves it.
        if let Some(p) = ws.state.projects.get_mut(&r.project_id)
            && p.change == r.change
        {
            p.release = Some(r.release);
        }
        rows.push(json!({"path": r.path, "release": r.release, "change": r.change}));
    }
    out.answer(&json!({ "released": rows }));
    ws.save()
}
