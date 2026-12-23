//! The changes a project had, going back to one, and purging.

use serde::Deserialize;
use serde_json::{Value, json};

use super::sync::{look, pull_change};
use super::{At, connected, here};
use crate::error::{Error, Kind, Result};
use crate::out::{Out, count, size};

#[derive(Deserialize)]
struct Change {
    number: u32,
    event: String,
    message: String,
    author: Option<String>,
    channel: String,
    restored_from: Option<u32>,
    releases: Vec<u32>,
    kept: bool,
    purged_at: Option<String>,
    created_at: String,
    differences: Changed,
}

#[derive(Deserialize)]
struct Changed {
    added: Vec<String>,
    changed: Vec<String>,
    renamed: Vec<Value>,
    removed: Vec<String>,
}

/// A change the web made has no description: its event says what it was.
pub fn words(message: &str, event: &str, restored_from: Option<u32>) -> String {
    if !message.is_empty() {
        return message.lines().next().unwrap_or_default().to_string();
    }
    match (event, restored_from) {
        ("restore", Some(n)) => format!("back to #{n}"),
        ("restore_file", Some(n)) => format!("files brought back from #{n}"),
        ("first", _) => "what was there when the history began".into(),
        ("import", _) => "copied from GitHub".into(),
        ("create", _) => "project created".into(),
        ("readme", _) => "README edited".into(),
        ("price", _) => "price changed".into(),
        ("upload", _) => "files uploaded".into(),
        ("delete", _) => "file deleted".into(),
        ("slice", _) => "slice saved".into(),
        ("move", _) => "renamed or moved".into(),
        (other, _) => other.into(),
    }
}

/// "2026-12-23T04:05:06…Z" to "2026-12-23 04:05 UTC".
fn when(iso: &str) -> String {
    match (iso.get(..10), iso.get(11..16)) {
        (Some(day), Some(time)) => format!("{day} {time} UTC"),
        _ => iso.into(),
    }
}

pub fn log(out: &Out, project: Option<&str>, number: Option<&str>, limit: u32) -> Result<()> {
    let (ws, api) = connected()?;
    let rel = ws.locate(&here()?, project.unwrap_or("."))?;
    let Some((id, _)) = ws.project_of(&rel) else {
        return Err(Error::failed(match project {
            Some(p) => format!("There is no project at {p}."),
            None => "Say which project.".into(),
        }));
    };
    let base = format!("/projects/{id}/changes");
    if let Some(text) = number {
        let raw: Value = api.get(&format!("{base}/{}", At::parse(text)?.change(&api, id)?))?;
        for f in raw["listing"].as_array().into_iter().flatten() {
            let gone = if f["purged"] == true { "  purged" } else { "" };
            out.say(format!(
                "{:>9}  {}{gone}",
                size(f["size_bytes"].as_u64().unwrap_or(0)),
                f["path"].as_str().unwrap_or("?")
            ));
        }
        out.answer(&raw);
        return Ok(());
    }
    let raw: Value = api.get(&format!("{base}?limit={}", limit.clamp(1, 200)))?;
    let items: Vec<Change> = serde_json::from_value(raw["items"].clone())
        .map_err(|e| Error::failed(format!("The server's answer makes no sense: {e}")))?;
    let at = ws.state.projects[id].change;
    for v in &items {
        let mut marks: Vec<String> = v.releases.iter().map(|r| format!("v{r}")).collect();
        let mut mark = |on: bool, word: &str| {
            if on {
                marks.push(word.into());
            }
        };
        mark(v.number == at, "here");
        mark(v.channel == "cli", "terminal");
        mark(v.kept, "keep");
        mark(v.purged_at.is_some(), "purged");
        let marks = if marks.is_empty() {
            String::new()
        } else {
            format!("  [{}]", marks.join(", "))
        };
        out.say(format!(
            "#{:<4} {}  {}  {}{marks}",
            v.number,
            when(&v.created_at),
            v.author.as_deref().unwrap_or("-"),
            words(&v.message, &v.event, v.restored_from)
        ));
        let c = &v.differences;
        let parts: Vec<_> = [
            (c.added.len(), "new"),
            (c.changed.len(), "changed"),
            (c.renamed.len(), "renamed"),
            (c.removed.len(), "deleted"),
        ]
        .iter()
        .filter(|(n, _)| *n > 0)
        .map(|(n, w)| format!("{n} {w}"))
        .collect();
        if !parts.is_empty() && v.event != "first" {
            out.say(format!("      {}", parts.join(", ")));
        }
    }
    out.answer(&raw);
    Ok(())
}

pub fn restore(
    out: &Out,
    project: &str,
    number: &str,
    files: &[String],
    dry_run: bool,
) -> Result<()> {
    let asked = At::parse(number)?;
    let (mut ws, api) = connected()?;
    let rel = ws.locate(&here()?, project)?;
    let Some(id) = ws.id_at(&rel).map(String::from) else {
        return Err(Error::failed(format!("There is no project at {project}.")));
    };
    if let Some((_, changes)) = look(&mut ws, &id)?
        && !changes.is_empty()
    {
        return Err(Error::new(
            Kind::Behind,
            "LOCAL_CHANGES",
            format!("{rel} has changes that were not pushed. Push them first, or undo them."),
        ));
    }
    // Named as the project has them, or as seen from here.
    let inside: Vec<String> = files
        .iter()
        .map(|f| {
            f.strip_prefix(&format!("{rel}/"))
                .unwrap_or(f)
                .trim_start_matches("./")
                .to_string()
        })
        .collect();
    let number = asked.change(&api, &id)?;
    let page: Value = api.get(&format!("/projects/{id}/changes?limit=1"))?;
    let head = page["head"].as_u64().unwrap_or(0);
    let target: Value = api.get(&format!("/projects/{id}/changes/{number}"))?;
    if dry_run {
        let seen: Value = api.get(&format!(
            "/projects/{id}/changes/{head}/compare?to={number}"
        ))?;
        for f in seen["files"].as_array().into_iter().flatten() {
            let path = f["path"].as_str().unwrap_or("?");
            if inside.is_empty() || inside.iter().any(|i| i == path) {
                let from = f["from_path"]
                    .as_str()
                    .map(|old| format!("{old} -> "))
                    .unwrap_or_default();
                let status = f["status"].as_str().unwrap_or("?");
                out.say(format!("  {status:<8}  {from}{path}"));
            }
        }
        out.answer(&json!({"dry_run": true, "change": number, "files": seen["files"]}));
        return Ok(());
    }
    let known: Vec<_> = target["listing"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|f| f["path"].as_str())
        .collect();
    if let Some(lost) = inside.iter().find(|i| !known.contains(&i.as_str())) {
        return Err(Error::failed(format!("#{number} has no file {lost}.")));
    }
    let body = if inside.is_empty() {
        json!({})
    } else {
        json!({ "paths": inside })
    };
    let made: Value = api.post(&format!("/projects/{id}/changes/{number}/restore"), &body)?;
    let now = made["number"].as_u64().unwrap_or(0);
    if now == head {
        out.say(format!("{rel} is already like that."));
        out.answer(&json!({"path": rel, "change": now, "created": false}));
        return ws.save();
    }
    out.say(if inside.is_empty() {
        format!("{rel}: #{now} is #{number} again.")
    } else {
        format!(
            "{rel}: #{now} has {} back from #{number}.",
            inside.join(", ")
        )
    });
    let quiet = Out {
        json: out.json,
        yes: out.yes,
        silent: out.json,
    };
    // Whatever else was newer there comes with it: this change has it.
    pull_change(&quiet, &api, &mut ws, &id, now as u32)?;
    ws.save()?;
    out.say("The others get it once released: pz release");
    out.answer(&json!({"path": rel, "change": now, "created": true, "restored_from": number}));
    Ok(())
}

#[derive(Deserialize)]
struct Report {
    plan: String,
    changes: usize,
    files: usize,
    freed_bytes: u64,
    projects: Vec<ReportProject>,
}

#[derive(Deserialize)]
struct ReportProject {
    path: String,
    changes: Vec<u32>,
}

pub fn purge(
    out: &Out,
    before: Option<String>,
    keep_last: Option<u32>,
    project: Option<&str>,
    all_files: bool,
    dry_run: bool,
) -> Result<()> {
    if before.is_none() && keep_last.is_none() {
        return Err(Error::failed(
            "Say which changes: --before <date>, --keep-last <n>, or both.",
        ));
    }
    let (ws, api) = connected()?;
    let id = match project {
        None => None,
        Some(p) => {
            let rel = ws.locate(&here()?, p)?;
            let id = ws.id_at(&rel).map(String::from);
            Some(id.ok_or_else(|| Error::failed(format!("There is no project at {p}.")))?)
        }
    };
    let mut body = json!({
        "before": before, "keep_last": keep_last, "project_id": id, "all_files": all_files
    });
    let url = format!("/catalogs/{}/purge", ws.state.catalog_id);
    let raw: Value = api.post(&url, &body)?;
    let report: Report = serde_json::from_value(raw.clone())
        .map_err(|e| Error::failed(format!("The server's answer makes no sense: {e}")))?;
    if report.changes == 0 {
        out.say("There is nothing to purge.");
        out.answer(&raw);
        return Ok(());
    }
    for p in &report.projects {
        let numbers: Vec<_> = p.changes.iter().map(|n| format!("#{n}")).collect();
        out.say(format!("  {}: {}", p.path, numbers.join(", ")));
    }
    let sum = format!(
        "{} of {}, freeing {}",
        count(report.files, "file"),
        count(report.changes, "change"),
        size(report.freed_bytes)
    );
    if dry_run {
        out.say(format!("Would delete {sum}."));
        out.answer(&raw);
        return Ok(());
    }
    out.confirm(&format!(
        "Delete {sum}? It cannot be undone; the record of each change stays."
    ))?;
    body["plan"] = json!(report.plan);
    let done: Value = api.post(&url, &body)?;
    out.say(format!("Deleted {sum}."));
    out.answer(&done);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_time_is_short() {
        assert_eq!(when("2026-12-23T04:05:06.7Z"), "2026-12-23 04:05 UTC");
        assert_eq!(when("odd"), "odd");
    }
}
