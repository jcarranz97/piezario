//! `pz`: work on a Piezario catalog in a folder, and push it back.
//!
//! The server keeps every change; this keeps a copy at known ones, says what
//! changed, and sends it. See docs/architecture/changes-releases-and-cli.md.

mod api;
mod commands;
mod compare;
mod error;
mod ignored;
mod out;
mod session;
mod workspace;

use std::process::ExitCode;

use clap::{Parser, Subcommand};
use serde_json::json;

use crate::out::Out;

#[derive(Parser)]
#[command(
    name = "pz",
    version,
    about = "Work on a Piezario catalog in a folder, and push it back",
    after_help = "Exit codes: 0 done, 1 failed, 2 written wrong, 3 out of date or a conflict, \
                  4 not signed in, 5 needs a confirmation.\nFor an AI agent: pz guide"
)]
struct Cli {
    /// Answer in JSON
    #[arg(long, global = true)]
    json: bool,
    /// Go ahead without asking
    #[arg(long, short, global = true)]
    yes: bool,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Connect this computer to a server, with a token made on the web
    Login {
        /// Its API, such as http://api.example.lan
        server: String,
    },
    /// Forget a server's token, or all of them
    Logout { server: Option<String> },
    /// Download a catalog into a new folder
    Clone {
        /// The catalog's name in its address
        catalog: String,
        /// Where to; a folder named as the catalog if left out
        folder: Option<String>,
        /// Only this project, or those under this folder. Repeat for more
        #[arg(long, value_name = "PROJECT")]
        only: Vec<String>,
        /// Only scripts and documents
        #[arg(long)]
        no_binaries: bool,
        /// The latest changes, released or not
        #[arg(long)]
        latest: bool,
        /// Which server, when signed in to several
        #[arg(long)]
        server: Option<String>,
    },
    /// The catalog's projects, and which are here
    List,
    /// Bring projects, or the heavy files, that were left out
    Get {
        #[arg(required = true)]
        projects: Vec<String>,
        /// Only scripts and documents
        #[arg(long)]
        no_binaries: bool,
    },
    /// Make a new project of a folder, at the next push
    New { folder: String },
    /// What changed here, and what moved on the server
    Status {
        paths: Vec<String>,
        /// Do not ask the server
        #[arg(long)]
        offline: bool,
    },
    /// The changes in text files
    Diff {
        paths: Vec<String>,
        /// Compare with the server's latest change
        #[arg(long)]
        server: bool,
        /// Compare one project with one of its changes, such as 16 or v2
        #[arg(long, value_name = "CHANGE", conflicts_with = "server")]
        with: Option<String>,
    },
    /// Send what changed, as a new change of each project, to try
    Push {
        /// Only these files, folders or projects; everything if left out
        paths: Vec<String>,
        /// Show what changed and ask which files to send
        #[arg(long, short)]
        pick: bool,
        /// What changed and why
        #[arg(long, short)]
        message: String,
        /// Release it as well: everybody gets it at once
        #[arg(long)]
        release: bool,
        #[arg(long)]
        dry_run: bool,
    },
    /// Make what was pushed the one everybody uses
    Release {
        /// Projects or folders of them, all released together
        #[arg(required = true)]
        projects: Vec<String>,
        /// What is new, for the others
        #[arg(long, short, default_value = "")]
        message: String,
        /// Not the latest change but this one, such as 16 or v2
        #[arg(long)]
        change: Option<String>,
        /// Show what would be released
        #[arg(long)]
        dry_run: bool,
    },
    /// Bring newer releases
    Pull {
        /// A project may name one change: ducks/robot@16, ducks/robot@v2
        paths: Vec<String>,
        /// The latest changes, released or not
        #[arg(long)]
        latest: bool,
        /// Keep the files changed here where both sides did; all, or those named
        #[arg(long, num_args = 0.., value_name = "FILE")]
        mine: Option<Vec<String>>,
        /// Take the server's where both sides changed; all, or those named
        #[arg(long, num_args = 0.., value_name = "FILE")]
        theirs: Option<Vec<String>>,
        #[arg(long)]
        dry_run: bool,
    },
    /// Rename a file, or move a project
    Mv { from: String, to: String },
    /// Delete files, here and in the next push
    Rm {
        #[arg(required = true)]
        files: Vec<String>,
    },
    /// Undo what was not pushed: files go back to the change this clone has
    Revert {
        /// Files, folders or projects; "." for all from here down
        #[arg(required = true)]
        paths: Vec<String>,
        /// Delete new files too. The server has no copy of them
        #[arg(long)]
        new: bool,
        #[arg(long)]
        dry_run: bool,
    },
    /// A project's changes and releases, or the files of one
    Log {
        /// The project; the one this folder is in if left out
        project: Option<String>,
        /// Such as 16, or v2 for a release
        change: Option<String>,
        #[arg(long, short = 'n', default_value_t = 20)]
        limit: u32,
    },
    /// Go back to a change, or bring back some of its files, as a new one
    Restore {
        project: String,
        /// Such as 16, or v2 for a release
        change: String,
        files: Vec<String>,
        #[arg(long)]
        dry_run: bool,
    },
    /// Delete old changes' heavy files for good, to free space
    Purge {
        /// Changes made before this day, such as 2026-01-31
        #[arg(long, value_name = "DATE")]
        before: Option<String>,
        /// All but the latest ones
        #[arg(long, value_name = "N")]
        keep_last: Option<u32>,
        /// Of this project alone
        #[arg(long)]
        project: Option<String>,
        /// Scripts and documents too
        #[arg(long)]
        all_files: bool,
        #[arg(long)]
        dry_run: bool,
    },
    /// How an AI agent should use pz, to put in its instructions
    Guide,
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    let out = Out {
        json: cli.json,
        yes: cli.yes,
        silent: false,
    };
    use commands::{files, history, release, revert, setup, sync};
    let done = match cli.command {
        Command::Login { server } => setup::login(&out, &server),
        Command::Logout { server } => setup::logout(&out, server.as_deref()),
        Command::Clone {
            catalog,
            folder,
            only,
            no_binaries,
            latest,
            server,
        } => setup::clone(
            &out,
            &catalog,
            folder.as_deref(),
            &only,
            no_binaries,
            latest,
            server.as_deref(),
        ),
        Command::List => setup::list(&out),
        Command::Get {
            projects,
            no_binaries,
        } => setup::get(&out, &projects, no_binaries),
        Command::New { folder } => files::new(&out, &folder),
        Command::Status { paths, offline } => sync::status(&out, &paths, offline),
        Command::Diff {
            paths,
            server,
            with,
        } => files::diff(&out, &paths, server, with.as_deref()),
        Command::Push {
            paths,
            pick,
            message,
            release,
            dry_run,
        } => sync::push(
            &out,
            &paths,
            &message,
            &sync::Pushing {
                choose: pick,
                release,
                dry_run,
            },
        ),
        Command::Release {
            projects,
            message,
            change,
            dry_run,
        } => release::release(&out, &projects, &message, change.as_deref(), dry_run),
        Command::Pull {
            paths,
            latest,
            mine,
            theirs,
            dry_run,
        } => sync::pull(&out, &paths, mine, theirs, latest, dry_run),
        Command::Mv { from, to } => files::mv(&out, &from, &to),
        Command::Rm { files } => files::rm(&out, &files),
        Command::Revert {
            paths,
            new,
            dry_run,
        } => revert::revert(&out, &paths, new, dry_run),
        Command::Log {
            project,
            change,
            limit,
        } => history::log(&out, project.as_deref(), change.as_deref(), limit),
        Command::Restore {
            project,
            change,
            files,
            dry_run,
        } => history::restore(&out, &project, &change, &files, dry_run),
        Command::Purge {
            before,
            keep_last,
            project,
            all_files,
            dry_run,
        } => history::purge(
            &out,
            before,
            keep_last,
            project.as_deref(),
            all_files,
            dry_run,
        ),
        Command::Guide => {
            print!("{}", include_str!("../GUIDE.md"));
            Ok(())
        }
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            out.progress_end();
            if out.json {
                println!("{}", json!({ "error": e.to_json() }));
            } else {
                eprintln!("pz: {e}");
            }
            ExitCode::from(e.exit_code())
        }
    }
}
