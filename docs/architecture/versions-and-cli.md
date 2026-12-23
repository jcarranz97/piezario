# Versions and `pz`

How a project keeps its history, and how a member works on it from a
terminal: clone a catalog into a folder, change it with any tool, and
push the result back as a numbered version.

This page is written for **catalog members and the people implementing
it**.

!!! note "Status"
    Built, as [Phase 9](../roadmap.md#phase-9-versions-and-pz), and tried
    from a clean clone of the development catalog. Production has not
    been cloned yet.

---

## The problem

A catalog whose text lives on the server (*hosted*,
[`catalog-sources.md`](catalog-sources.md#the-two-source-types)) has no
history. Replacing a file loses the way back to the old one. Keeping the
scripts in git as well solves half of it: the `.3mf` files are too heavy
for git, so the two halves of one project live in two places and drift.

Most changes are made on a member's computer, often by an AI agent that
edits a generator and runs it. The way back to the server should be one
command, not a page of uploads.

## The model

**The server keeps the versions; the computer does not.** This is
Perforce's model rather than git's. There are no local commits: a member
has a copy of the catalog at known versions, changes it, and submits.

- Each **project** has its own numbers: v1, v2, v3…
- A **version** is the complete list of the project's files at that
  moment (path, content hash, size), with who made it, when, from where,
  and a description.
- The project's **current** version is what every page, price, customizer
  form and slice reads. Older versions are only ever read on purpose; a
  cost card is never computed from one.
- **Every change makes a version**, wherever it comes from (FR-326): a
  push, a README saved on the web, an upload, a deleted file, a slice
  saved into the project, a rename. What the web makes is described
  automatically ("README edited"): the version keeps what made it, its
  `event`, and each reader puts it into its own words.
- When versions began, each project got a v1 out of what it held that
  day. What had been replaced before was never written down.

A project in a catalog **synced from GitHub** has no versions here: git
is its history, and a second one would disagree with it. Projects the
server owns inside such a catalog (`server_only`) do have them.

### What a version costs

Nothing for a file that did not change. The store is content-addressed
(FR-084), so fifty versions that share a script share one stored copy;
a version adds only its rows and the files that are really new.

### Why not git underneath

| | Git on the server | What we do |
|---|---|---|
| Same file in many versions | Stored once | Stored once, already |
| Deltas between versions | Yes, for text | No. Text is a thousandth of a catalog's bytes; `.3mf`, `.blend` and PNG are compressed already and barely delta |
| Large files | Needs LFS and its own store | The store we have |
| Sources of truth | Two: repository and database | One (NFR-019) |
| Deleting old bytes | Rewriting history | Drop them, keep the record |

Git remains useful next to it: `pz` ignores `.git`, and `.piezario/`
keeps itself out of a repository, so a member may version the scripts of
a clone in git too.

---

## A push

```mermaid
sequenceDiagram
    autonumber
    participant W as Folder
    participant P as pz
    participant A as API
    participant S as File store

    P->>W: hash what changed since the last look
    P->>A: which of these hashes do you lack?
    A-->>P: two of them
    P->>A: upload the two, in chunks that resume
    A->>S: check each hash, store by content
    P->>A: push: base v3, message, the full list of files
    A->>A: lock the project, check that it is still at v3
    A-->>P: v4
```

- **All or nothing.** Bytes travel first and belong to nothing. The last
  step is one transaction: the files, the README's derived fields, the
  cover, the counters and the version appear together, or none does
  (NFR-017).
- **A push names the version it started from.** If the project has moved
  on, the answer is `409 OUT_OF_DATE` and nothing changes. The member
  pulls first (FR-332).
- **One version per project.** `pz push` in a clone with three changed
  projects makes one version in each, with the same description. One
  refused does not stop the others.
- **An identical push makes no version.**
- **Part of the changes can be sent.** There is no staging area: the files
  are named, or picked from a list, at the push itself. The version made
  is the one before with those changes and no other, and the rest stays
  as a local change for a later push. A name that has not changed is an
  error, not a silence.
- Bytes uploaded and never pushed are cleared after seven days.

### Deletions and renames

A deleted file is gone from the new version and still in the older ones
(FR-334). `status` and `push` list deletions by name, and a push that
would delete more than half of a project's files asks first.

A file that disappears while another with the **same content** appears is
recorded as a rename. When it was edited at the same time, that cannot be
known: `pz mv old new` says so.

### Files the push does not mention

A project whose whole folder is gone is not pushed: that is somebody
tidying up, and `pz get` brings it back. Two more kinds of file are on
the server and not in the folder without having been deleted: those **not downloaded** (`clone --no-binaries`) and those
**ignored**. `pz` knows both, and a push carries them over from the
version it started from.

## A pull

Files that changed on one side only are settled silently. A file that
changed on **both** is a conflict: `pz` writes nothing in that project,
names the files, and stops. The member chooses:

- `pz pull --theirs [file…]`: take the server's.
- `pz pull --mine [file…]`: keep the local ones. The next push replaces
  the server's, which stays in the history.

There is no line-by-line merge in this phase.

A project moved on the server moves here too, with what was changed in
it. One deleted there keeps its folder here, in no project: `pz` never
deletes a folder for somebody else.

## Going back

Restoring v3 of a project that is at v7 makes **v8**, with the files of
v3 (FR-329). Nothing after v3 is lost. One file can be restored alone.

---

## Freeing space

Everything is kept until an owner says otherwise. A **purge** chooses
versions: those before a date, all but the latest *n*, of one project or
of the catalog (FR-331). It always reports first what would go and how
much space that frees.

- It drops the versions' **heavy files**: everything but scripts and
  documents. `--all-files` drops those too.
- The version stays: number, date, author, description and the list of
  its files, marked as purged. It can no longer be restored whole.
- **Never touched:** the current version, versions marked **keep**, and
  any content still used by a version that was not chosen, a slice or a
  customizer run.
- A version purged once counts as chosen in every later purge, so bytes
  it shared with a newer version go when that one does.

This is the only operation in the platform that destroys a member's
files, and the one exception to NFR-018. Only an owner can do it. It has
to name the report it was shown: if the versions it would touch have
changed since, it is refused (`PURGE_CHANGED`) and reports again. It is
audited with the space it freed.

### What keeps a stored file alive

One function answers this for every caller that deletes bytes (slice and
customizer expiry, deleting a slice or a run, a purge). A stored file
stays while any of these refers to it:

- a version's file that was not purged;
- an active project file, or an inactive one in a project without
  versions (a GitHub-backed project's uploads outlive a removed folder,
  FR-045);
- a font or an icon;
- a slice or a customizer run that has not expired.

---

## The tool

`pz` is one program with nothing to install under it, written in Rust, in
[`cli/`](repository-layout.md). `scripts/install-cli.sh` builds it and puts
it in `~/.local/bin`. It holds no rules of its own about what a project is: the API refuses
what the web would refuse, with the same codes.

### Setting up

1. On the web: **Account → Access tokens**, for the terminal. It is shown
   once, with the line to sign in with.
2. `pz login http://api.<host>`, and paste it. A program can give it on
   the standard input, or in `PIEZARIO_TOKEN`.
3. `pz clone <catalog>`: a new folder named after the catalog.

The folders of a clone are the catalog's own paths:

```text
my-catalog/
├── .piezario/                  # what pz knows; never edit it
├── .pzignore
├── ducks/robot/
│   ├── README.md
│   ├── duck_robot.py
│   └── 1_complete.3mf
└── keychains/links/
```

### Commands

| Command | What it does |
|---|---|
| `pz login <url>` · `logout` | Connect this computer to a server, or forget it |
| `pz clone <catalog> [folder]` | Download a catalog into a new or empty folder. `--only <project>` (repeatable), `--no-binaries` |
| `pz list` | The catalog's projects, their versions, and which are here |
| `pz get <project…>` | Bring projects, or the heavy files, that were left out |
| `pz new <folder>` | Treat a folder of the clone as a new project; the first push creates it |
| `pz status [path…]` | What changed here, which projects moved on the server, and folders that are in no project. `--offline` does not ask the server |
| `pz diff [path…]` | The changes in text files. `--server` compares with the current version |
| `pz push -m "…" [path…]` | Send everything that changed, or only the projects, folders or files named. `--pick` shows the changes with numbers and asks which to send |
| `pz pull [path…]` | Bring newer versions. `--mine`, `--theirs` |
| `pz mv <from> <to>` · `pz rm <file…>` | Rename or delete files, on disk and in the next version. Given a project, `mv` moves it on the server at once |
| `pz revert <path…>` | Undo what was not pushed: files go back to the version the clone has. It lists them and asks first. New files stay, as the server has no copy of them, unless `--new` says to delete them |
| `pz log [project]` | Its versions. `pz log <project> v3` lists that version's files |
| `pz restore <project> v3 [file…]` | Go back; refused while the project has local changes |
| `pz purge` | Free space: `--before <date>`, `--keep-last <n>`, `--project`, `--all-files` |
| `pz guide` | How an agent should use it, to put in its instructions |

Every command takes `--json`; `push`, `pull`, `revert`, `restore` and
`purge` take `--dry-run`. A question is never asked when the input is not a terminal:
the command stops with code 5, and `--yes` answers it.

| Exit code | Meaning |
|---|---|
| 0 | Done, or nothing to do |
| 1 | It failed; the message says why |
| 2 | The command was written wrong |
| 3 | Out of date, or a conflict: pull, or choose a side |
| 4 | Not signed in, or the token was revoked |
| 5 | It needs a confirmation |

### What is ignored

`.pzignore` uses `.gitignore`'s syntax. A clone starts with:

```text
*.blend
*.blend1
__pycache__/
cache/
frames/
*.log
```

It is not `.gitignore` itself because the two disagree on purpose: git
must leave the `.3mf` files out, and `pz` exists to send them. `.git/`,
`.piezario/`, `.venv/`, `node_modules/` and symbolic links are always
ignored.

An ignored file is not downloaded, not sent and not deleted: whatever
the server has at that path stays.

### What it remembers

`.piezario/` holds the server's address, the catalog, and for each
project its version and each file's hash, size and modification time.
A file whose size and time have not changed is not read again, so
`status` does not go through gigabytes. Downloads are written aside and
renamed when whole, so an interrupted command is finished by running it
again. It carries a `.gitignore` of its own that hides it from git.

The token is kept in `~/.config/piezario/`, readable only by its user,
never inside the clone and never on the command line.

### For an AI agent

An agent in a clone edits files as in any folder, and then:

1. `pz status --json` to see what it is about to send;
2. `pz push -m "what changed and why"`;
3. on code 3, `pz pull` and look at the conflict; never choose a side
   that discards somebody's work without asking.

Its token acts as the member who made it, with less reach (FR-339): it
cannot manage accounts or tokens, and it cannot start, pause, resume or
cancel a print, nor say that a bed is clear. `pz guide` prints these
rules, for the clone's `CLAUDE.md` or `AGENTS.md`. It also says never to
purge unless asked to.

---

## Not in this phase

- Tying a folder that already exists somewhere else to a project.
- Cloning a catalog synced from GitHub: clone its repository.
- Branches, file locks and line-by-line merging.
- Fonts, icons, filaments, supplies and rates through `pz`.
- Windows and macOS builds.

## Related requirements

Versions and the tool: §3.17 (FR-326 – FR-339). Tokens: FR-285, FR-286.
Content-addressed storage: FR-084. Soft deletes and their exception:
NFR-018. Tables:
[`database-schema.md`](database-schema.md#project-versions). Endpoints:
[`api-specification.md`](api-specification.md#7a-versions-and-pushing).
