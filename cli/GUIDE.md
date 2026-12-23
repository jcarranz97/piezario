# Working in a Piezario clone with pz

This folder is a clone of a Piezario catalog. Each project is a folder with its
`README.md`, scripts and print files. The server keeps every version; there are
no local commits. Edit files as in any folder, then push.

1. Before starting: `pz pull`.
2. See what you are about to send: `pz status --json`, `pz diff`.
3. Send it: `pz push -m "What changed and why"`. Add paths to send
   only those projects, folders or files.
   Each changed project gets a new version with that description.
4. Exit code 3 means the server moved on. Run `pz pull` and push again. If a
   file changed on both sides, look at both (`pz diff --server <file>`) and ask
   before discarding anybody's work with `--mine` or `--theirs`.

- A new project: make its folder, `pz new <folder>`, push.
- Rename a file with `pz mv <from> <to>`, so its history follows it.
- Undo what was not pushed: `pz revert <path> --dry-run`, then without it. It
  loses those changes for good: ask before reverting work that is not yours.
- Going back: `pz log <project>`, then `pz restore <project> v3 [file]`. It makes
  a new version; nothing is lost.
- `.pzignore` lists what is never sent, such as `.blend` files. If the server
  refuses a kind of file, add it there.
- The front matter of `README.md` (title, description, cover, materials) is what
  the web shows. Keep it.
- Never run `pz purge`, nor add `--yes`, unless you were asked to.

Exit codes: 0 done, 1 failed, 2 written wrong, 3 out of date or a conflict,
4 not signed in (ask for `pz login`), 5 needs a confirmation.
