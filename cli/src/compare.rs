//! What differs: the folder from its change, and that from the server's.

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;

use crate::workspace::{Base, Local, Project};

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Rename {
    pub from: String,
    pub to: String,
    /// It was changed as well.
    pub edited: bool,
}

#[derive(Debug, Default, Clone, PartialEq, Eq, Serialize)]
pub struct Changes {
    pub added: Vec<String>,
    pub changed: Vec<String>,
    pub renamed: Vec<Rename>,
    pub deleted: Vec<String>,
}

impl Changes {
    /// Every path it speaks of; a rename by its new name.
    pub fn paths(&self) -> impl Iterator<Item = &String> {
        self.added
            .iter()
            .chain(&self.changed)
            .chain(self.renamed.iter().map(|r| &r.to))
            .chain(&self.deleted)
    }

    /// Only those asked for. A rename is one thing: either name brings it.
    pub fn only(&self, asked: impl Fn(&str) -> bool) -> Self {
        let pick = |v: &[String]| v.iter().filter(|p| asked(p)).cloned().collect();
        Self {
            added: pick(&self.added),
            changed: pick(&self.changed),
            renamed: self
                .renamed
                .iter()
                .filter(|r| asked(&r.from) || asked(&r.to))
                .cloned()
                .collect(),
            deleted: pick(&self.deleted),
        }
    }

    pub fn is_empty(&self) -> bool {
        self.added.is_empty()
            && self.changed.is_empty()
            && self.renamed.is_empty()
            && self.deleted.is_empty()
    }
}

/// What was done in a project's folder since its change.
///
/// `left_out` says whether a path is ignored: such a file is the server's
/// business alone, as is one that was never downloaded.
pub fn local_changes(
    project: &Project,
    local: &BTreeMap<String, Local>,
    left_out: impl Fn(&str) -> bool,
) -> Changes {
    let mut out = Changes::default();
    let mut deleted: BTreeSet<&str> = BTreeSet::new();
    for (path, base) in &project.files {
        match local.get(path) {
            Some(l) if l.sha256 != base.sha256 => out.changed.push(path.clone()),
            Some(_) => {}
            None if base.absent || left_out(path) => {}
            None => {
                deleted.insert(path);
            }
        }
    }
    let mut added: BTreeSet<&str> = local
        .keys()
        .filter(|p| !project.files.contains_key(*p))
        .map(String::as_str)
        .collect();
    // First what pz mv was told, then what the content gives away.
    for (to, from) in &project.renames {
        if added.contains(to.as_str()) && deleted.remove(from.as_str()) {
            added.remove(to.as_str());
            out.renamed.push(Rename {
                from: from.clone(),
                to: to.clone(),
                edited: local[to].sha256 != project.files[from].sha256,
            });
        }
    }
    for from in deleted.clone() {
        let same = added
            .iter()
            .find(|to| local[**to].sha256 == project.files[from].sha256)
            .copied();
        if let Some(to) = same {
            added.remove(to);
            deleted.remove(from);
            out.renamed.push(Rename {
                from: from.into(),
                to: to.into(),
                edited: false,
            });
        }
    }
    out.renamed.sort_by(|a, b| a.to.cmp(&b.to));
    out.added = added.into_iter().map(String::from).collect();
    out.deleted = deleted.into_iter().map(String::from).collect();
    out
}

/// What a pull does to one file.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Step {
    /// Write the server's.
    Take,
    /// Delete it here: the server did.
    Drop,
    /// Changed on both sides, differently.
    Conflict,
}

/// What a pull has to do, file by file; those not named stay as they are.
pub fn pull_steps(
    project: &Project,
    remote: &BTreeMap<String, Base>,
    local: &BTreeMap<String, Local>,
    left_out: impl Fn(&str) -> bool,
) -> BTreeMap<String, Step> {
    let mut out = BTreeMap::new();
    let paths: BTreeSet<&String> = project.files.keys().chain(remote.keys()).collect();
    for path in paths {
        let base = project.files.get(path);
        let theirs = remote.get(path).map(|b| &b.sha256);
        let mine = local.get(path).map(|l| &l.sha256);
        if left_out(path)
            || theirs == base.map(|b| &b.sha256)
            || theirs == mine
            || (mine.is_none() && remote.get(path).is_some_and(|b| b.absent))
        {
            continue;
        }
        let untouched = match base {
            Some(b) => mine == Some(&b.sha256) || (mine.is_none() && b.absent),
            None => mine.is_none(),
        };
        let step = match (untouched, theirs) {
            (true, Some(_)) => Step::Take,
            (true, None) => Step::Drop,
            (false, _) => Step::Conflict,
        };
        if mine.is_some() || step != Step::Drop {
            out.insert(path.clone(), step);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn base(sha: &str) -> Base {
        Base {
            sha256: sha.into(),
            size: 1,
            kind: "script".into(),
            absent: false,
        }
    }

    fn project(files: &[(&str, &str)]) -> Project {
        Project {
            path: "p".into(),
            change: 1,
            release: None,
            files: files
                .iter()
                .map(|(p, s)| (p.to_string(), base(s)))
                .collect(),
            renames: BTreeMap::new(),
        }
    }

    fn local(files: &[(&str, &str)]) -> BTreeMap<String, Local> {
        files
            .iter()
            .map(|(p, s)| {
                let l = Local {
                    sha256: s.to_string(),
                    size: 1,
                };
                (p.to_string(), l)
            })
            .collect()
    }

    fn remote(files: &[(&str, &str)]) -> BTreeMap<String, Base> {
        project(files).files
    }

    const NONE: fn(&str) -> bool = |_| false;

    #[test]
    fn each_kind_of_change_is_told() {
        let p = project(&[("same", "1"), ("edited", "2"), ("gone", "3"), ("old", "4")]);
        let l = local(&[("same", "1"), ("edited", "x"), ("new", "4"), ("fresh", "5")]);
        let c = local_changes(&p, &l, NONE);
        assert_eq!(c.changed, ["edited"]);
        assert_eq!(c.deleted, ["gone"]);
        assert_eq!(c.added, ["fresh"]);
        assert_eq!(
            (c.renamed[0].from.as_str(), c.renamed[0].to.as_str()),
            ("old", "new")
        );
        assert!(!c.renamed[0].edited);
        assert!(
            local_changes(
                &p,
                &local(&[("same", "1"), ("edited", "2"), ("gone", "3"), ("old", "4")]),
                NONE
            )
            .is_empty()
        );
    }

    #[test]
    fn a_rename_with_an_edit_is_one_only_when_told() {
        let mut p = project(&[("old", "1")]);
        let l = local(&[("new", "2")]);
        assert_eq!(local_changes(&p, &l, NONE).deleted, ["old"]);
        p.renames.insert("new".into(), "old".into());
        let c = local_changes(&p, &l, NONE);
        assert!(c.renamed[0].edited && c.deleted.is_empty() && c.added.is_empty());
        // Told, and then the old one came back: a copy, not a rename.
        let c = local_changes(&p, &local(&[("new", "2"), ("old", "1")]), NONE);
        assert_eq!((c.added.len(), c.renamed.len()), (1, 0));
    }

    #[test]
    fn what_is_ignored_or_was_left_behind_is_not_deleted() {
        let mut p = project(&[("a.blend", "1"), ("b.3mf", "2"), ("c.py", "3")]);
        p.files.get_mut("b.3mf").unwrap().absent = true;
        let c = local_changes(&p, &local(&[]), |path| path.ends_with(".blend"));
        assert_eq!(c.deleted, ["c.py"]);
        // Made here since, it is a change like any other.
        let c = local_changes(&p, &local(&[("b.3mf", "9"), ("c.py", "3")]), NONE);
        assert_eq!(c.changed, ["b.3mf"]);
    }

    #[test]
    fn a_pull_only_takes_what_nobody_touched_here() {
        let p = project(&[
            ("a", "1"),
            ("b", "1"),
            ("c", "1"),
            ("d", "1"),
            ("e", "1"),
            ("f", "1"),
        ]);
        let l = local(&[
            ("a", "1"),
            ("b", "2"),
            ("c", "2"),
            ("d", "1"),
            ("e", "2"),
            ("n", "7"),
        ]);
        let r = remote(&[
            ("a", "9"),
            ("b", "9"),
            ("c", "2"),
            ("f", "9"),
            ("n", "8"),
            ("m", "1"),
        ]);
        let steps = pull_steps(&p, &r, &l, NONE);
        let expected = [
            ("a", Step::Take),
            ("b", Step::Conflict),
            // c: the same edit on both sides
            ("d", Step::Drop),
            ("e", Step::Conflict), // edited here, deleted there
            ("f", Step::Conflict), // deleted here, edited there
            ("m", Step::Take),
            ("n", Step::Conflict), // made on both, differently
        ];
        assert_eq!(
            steps,
            expected.iter().map(|(p, s)| (p.to_string(), *s)).collect()
        );
    }

    #[test]
    fn a_pull_leaves_out_what_the_clone_does() {
        let mut p = project(&[("a.3mf", "1"), ("b.blend", "1")]);
        p.files.get_mut("a.3mf").unwrap().absent = true;
        let mut r = remote(&[("a.3mf", "2"), ("b.blend", "2"), ("c.3mf", "2")]);
        r.get_mut("a.3mf").unwrap().absent = true;
        r.get_mut("c.3mf").unwrap().absent = true;
        let steps = pull_steps(&p, &r, &local(&[]), |x| x.ends_with(".blend"));
        assert!(steps.is_empty(), "{steps:?}");
    }
}
