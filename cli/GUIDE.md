# Working in a Piezario clone with pz

This folder is a clone of a Piezario catalog. Each project is a folder with its
`README.md`, scripts and print files. Edit files as in any folder, then push;
there are no local commits.

The server knows two things of each project:

- **Changes**, `#1`, `#2`…: every push or edit makes one. It is there to be
  tried, on the web too, and nobody else gets it.
- **Releases**, `v1`, `v2`…: a change somebody decided everybody should use.

1. Before starting: `pz pull`. It brings the latest releases. With
   `pz pull --latest` you get what is being tried as well.
2. See what you are about to send: `pz status --json`, `pz diff`.
3. Send it: `pz push -m "What changed and why"`. Add paths to send
   only those projects, folders or files.
   Each changed project gets a new change with that description.
4. Say which changes you made, so that they can be tried and released.
   **Never run `pz release`, nor `pz push --release`, unless you were asked
   to**: it is what everybody prints from.
5. Exit code 3 means there is something newer. A push starts from the latest
   change, released or not: run `pz pull --latest <project>` and push again. If
   a file changed on both sides, look at both (`pz diff --server <file>`) and
   ask before discarding anybody's work with `--mine` or `--theirs`.

- Write a change as `16` and a release as `v2`, without the `#`, which the shell
  takes for a comment.
- One change exactly: `pz pull ducks/robot@16`, `pz pull ducks/robot@v2`.
- Releasing, when asked: `pz release <projects> -m "What is new" --dry-run`
  shows what goes in; then without it. Projects tried together are released
  together, in one command. A bad release is taken back by releasing the one
  before: `pz release <project> --change v1`.
- A new project: make its folder, `pz new <folder>`, push. It is out of the
  catalog until it is released.
- Rename a file with `pz mv <from> <to>`, so its history follows it. Moving a
  whole project is for everybody at once.
- Undo what was not pushed: `pz revert <path> --dry-run`, then without it. It
  loses those changes for good: ask before reverting work that is not yours.
- Going back: `pz log <project>`, then `pz restore <project> 16 [file]`. It makes
  a new change; nothing is lost.
- `.pzignore` lists what is never sent, such as `.blend` files. If the server
  refuses a kind of file, add it there.
- The front matter of `README.md` (title, description, cover, materials) is what
  the web shows. Keep it.
- Never run `pz purge`, nor add `--yes`, unless you were asked to.

Exit codes: 0 done, 1 failed, 2 written wrong, 3 out of date or a conflict,
4 not signed in (ask for `pz login`), 5 needs a confirmation.
