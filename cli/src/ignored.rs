//! `.pzignore`: what stays on this computer.

use std::path::Path;

use ignore::gitignore::{Gitignore, GitignoreBuilder};

use crate::error::{Error, Result};

pub const FILE: &str = ".pzignore";

/// Never a catalog's, whatever the file says: a repository, what pz itself
/// remembers, and the libraries a script was run with.
const ALWAYS: [&str; 4] = [".git", ".piezario", ".venv", "node_modules"];

/// What a clone starts with.
pub const DEFAULT: &str = "\
# What pz neither sends, downloads nor deletes. Same rules as .gitignore.

# Every scene is rebuilt by its script
*.blend
*.blend1

# Python
__pycache__/

# Renders under way
cache/
frames/
*.log
";

pub struct Ignored(Gitignore);

impl Ignored {
    pub fn load(root: &Path) -> Result<Self> {
        let mut builder = GitignoreBuilder::new(root);
        let file = root.join(FILE);
        if file.is_file()
            && let Some(e) = builder.add(&file)
        {
            return Err(Error::failed(format!("{FILE}: {e}")));
        }
        builder
            .build()
            .map(Self)
            .map_err(|e| Error::failed(format!("{FILE}: {e}")))
    }

    /// `rel` is from the root of the clone, with `/`.
    pub fn is(&self, rel: &str, is_dir: bool) -> bool {
        rel.split('/').any(|part| ALWAYS.contains(&part))
            || self.0.matched_path_or_any_parents(rel, is_dir).is_ignore()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_default_leaves_out_what_a_script_rebuilds() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(FILE), DEFAULT).unwrap();
        let ignored = Ignored::load(dir.path()).unwrap();
        for out in [
            "ducks/robot/robot.blend",
            "robot/robot.blend1",
            "robot/__pycache__/x.pyc",
            "robot/cache/deep/x.png",
            ".git/config",
            "robot/.git/config",
            ".piezario/state.json",
            "robot/.venv/lib/site-packages/x.py",
        ] {
            assert!(ignored.is(out, false), "{out}");
        }
        for kept in ["robot/robot.py", "robot/1_complete.3mf", "robot/cached.png"] {
            assert!(!ignored.is(kept, false), "{kept}");
        }
    }

    #[test]
    fn without_the_file_only_our_own_folders_are_left_out() {
        let dir = tempfile::tempdir().unwrap();
        let ignored = Ignored::load(dir.path()).unwrap();
        assert!(!ignored.is("a/a.blend", false));
        assert!(ignored.is("a/.piezario", true));
        assert!(ignored.is("a/.venv", true));
        assert!(!ignored.is("a/venv.py", false));
    }
}
