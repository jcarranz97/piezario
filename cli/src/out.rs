//! Talking: to a person on the screen, or to a program in JSON.

use std::io::{BufRead, IsTerminal, Write};

use serde_json::Value;

use crate::error::{Error, Kind, Result};

pub struct Out {
    pub json: bool,
    pub yes: bool,
    /// Part of another command, which gives the answer.
    pub silent: bool,
}

impl Out {
    /// A line for a person; a program gets the answer instead.
    pub fn say(&self, line: impl AsRef<str>) {
        if !self.json && !self.silent {
            println!("{}", line.as_ref());
        }
    }

    /// Something worth knowing that is not the answer.
    pub fn note(&self, line: impl AsRef<str>) {
        eprintln!("{}", line.as_ref());
    }

    /// The whole answer, once, for a program.
    pub fn answer(&self, value: &Value) {
        if self.json && !self.silent {
            println!("{value}");
        }
    }

    /// How far a transfer is, on one line that is written over.
    pub fn progress(&self, line: &str) {
        if !self.json && std::io::stderr().is_terminal() {
            eprint!("\r\x1b[K{line}");
            let _ = std::io::stderr().flush();
        }
    }

    pub fn progress_end(&self) {
        self.progress("");
    }

    /// Whether a person is there to answer.
    pub fn can_ask(&self) -> bool {
        !self.json && std::io::stdin().is_terminal()
    }

    /// What a person types on one line.
    pub fn ask(&self, question: &str) -> Result<String> {
        eprint!("{question}");
        let _ = std::io::stderr().flush();
        let mut line = String::new();
        let read = std::io::stdin()
            .lock()
            .read_line(&mut line)
            .map_err(|e| Error::failed(format!("Could not read the answer: {e}")))?;
        // The end of the input is a no, never an empty answer.
        Ok(if read == 0 { "q".into() } else { line })
    }

    /// A yes, from `--yes` or from a person. Never asked of a program.
    pub fn confirm(&self, question: &str) -> Result<()> {
        if self.yes {
            return Ok(());
        }
        let needed = |why: &str| {
            Error::new(
                Kind::Confirm,
                "NEEDS_CONFIRMATION",
                format!("{question} {why}"),
            )
        };
        if !self.can_ask() {
            return Err(needed("Add --yes to go ahead."));
        }
        let line = self.ask(&format!("{question} [y/N] "))?;
        if matches!(
            line.trim().to_lowercase().as_str(),
            "y" | "yes" | "s" | "si" | "sí"
        ) {
            Ok(())
        } else {
            Err(needed("Nothing was done."))
        }
    }
}

pub fn size(bytes: u64) -> String {
    const UNITS: [&str; 4] = ["B", "KB", "MB", "GB"];
    let mut value = bytes as f64;
    let mut unit = 0;
    while value >= 1000.0 && unit < UNITS.len() - 1 {
        value /= 1000.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{bytes} B")
    } else {
        format!("{value:.1} {}", UNITS[unit])
    }
}

pub fn count(n: usize, one: &str) -> String {
    if n == 1 {
        format!("1 {one}")
    } else {
        format!("{n} {one}s")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_program_is_never_asked() {
        let out = Out {
            json: true,
            yes: false,
            silent: false,
        };
        assert_eq!(out.confirm("Sure?").unwrap_err().exit_code(), 5);
        let out = Out {
            json: true,
            yes: true,
            silent: false,
        };
        assert!(out.confirm("Sure?").is_ok());
    }

    #[test]
    fn sizes_are_short() {
        assert_eq!(size(12), "12 B");
        assert_eq!(size(24_162_719), "24.2 MB");
    }
}
