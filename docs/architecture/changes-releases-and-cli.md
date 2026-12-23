# Changes, releases and `pz`

How a project keeps its history, how something is tried before everybody
gets it, and how a member works on a catalog from a terminal: clone it
into a folder, change it with any tool, and push the result back.

This page is written for **catalog members and the people implementing
it**.

!!! note "Status"
    Built, as [Phase 9](../roadmap.md#phase-9-changes-releases-and-pz).
    Production has not been cloned yet.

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

And testing often happens **on the server**: a generator is run there,
its result sliced in the Lab and printed. Work has to reach the server to
be tried, without reaching the other members until it is right.

## The model

**The server keeps the history; the computer does not.** This is
Perforce's model rather than git's. There are no local commits: a member
has a copy of the catalog at known changes, edits it, and submits.

| | Change | Release |
|---|---|---|
| Made by | Every push, README, price, upload, deletion or restore (FR-326) | A member who decides to (FR-340) |
| Named | `#14`: one series per project, like a changelist | `v2`, with its own notes |
| Holds | The project's complete list of files, who, when, from where, a description | Points at one change |
| Who gets it | Whoever asks for it | Everybody |

- **Everything uses the latest release by default**: the grid, the page,
  the price, the generator, the Lab, kits, `pz clone` and `pz pull`.
- **Any member can pick any change** (FR-341), and it works in full: its
  form, its price, slicing and printing. The page says that it is not
  what the others have.
- **Any member can release** (FR-342), after seeing every change that
  goes in. A bad release is taken back by releasing the change before it,
  which makes a new release; nothing is erased.
- A **new project is unreleased**: out of the grid, except for who asks to
  include those.
- What the web makes is described automatically ("README edited"): the
  change keeps what made it, its `event`, and each reader puts it into its
  own words.
- When the history began, each project got a `#1` out of what it held that
  day, and that was its `v1`.

A project in a catalog **synced from GitHub** has neither here: git is its
history, and a second one would disagree with it. Projects the server owns
inside such a catalog (`server_only`) do have them. When a sync adopts one
of those, it continues from its latest change.

### What is not part of a change

Some things are about the project and not about what it is made of. They
are one for all its changes, and take effect at once for everybody:
moving, archiving or deleting it, its shop links, and the saved defaults
of its form and of its slicing.

### Where each one lives

```mermaid
flowchart LR
    C["project_changes<br/>every change, full list of files"]
    R["project_releases<br/>v1, v2… → a change"]
    P["projects + project_files<br/>the latest release"]
    W["working copy<br/>a hidden projects row"]
    C --> R --> P
    C -->|"opened by somebody"| W
    P --> U["page · price · form · Lab · printing"]
    W --> U
```

Everything that reads a project works from a `projects` row and its files.
Rather than teach each reader to read an old list, **opening a change makes
a working copy**: a hidden row whose files point at the bytes already
stored. So a change is used by the same code as a release, and takes no
space in the store.

- The same change always gives the same copy, and a copy is never edited.
- **It appears in no listing.** Whatever looks for projects starts from
  `Project.listed()`, which leaves copies out; a test goes through every
  listing with one open.
- It goes away 30 days after its last use, unless a slice, a run or a
  print hangs from it, and is made again when asked for.
- Every edit works on a new copy of the latest change, which is then
  written down as the next one. The project itself moves only with a
  release.

Editing always starts from the latest change; an older one is only read.
To go on from it, go back to it, which makes a new change.

### What was tried comes along

What was generated, sliced and printed while trying a change is the
project's as soon as that change is released: its price and its "Printed"
marks are there from the start. Nothing is moved. The released project
looks for them in its working copies up to the released change, and by
content where a file is concerned. What was made with a later change stays
out until that one is released.

### Projects that use each other

A generator may read the files of the project next door
([`customizer.md`](customizer.md)). The released one gets its neighbours'
release. While a change is being tried it gets their **latest change**, or
two projects changed together could not be tried together. Releasing one
points out the neighbours with something unreleased, and several projects
can be released in one step, all or none.

### What a change costs

Nothing for a file that did not change. The store is content-addressed
(FR-084), so fifty changes that share a script share one stored copy; a
change adds only its rows and the files that are really new.

### Why not git underneath

| | Git on the server | What we do |
|---|---|---|
| Same file in many changes | Stored once | Stored once, already |
| Deltas between changes | Yes, for text | No. Text is a thousandth of a catalog's bytes; `.3mf`, `.blend` and PNG are compressed already and barely delta |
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
    P->>A: push: base #3, message, the full list of files
    A->>A: lock the project, check that #3 is still the latest
    A-->>P: #4
```

- **All or nothing.** Bytes travel first and belong to nothing. The last
  step is one transaction: the files, the README's derived fields, the
  cover, the counters and the change appear together, or none does
  (NFR-017).
- **A push names the change it started from**, which has to be the latest,
  released or not. If there is a newer one, the answer is
  `409 OUT_OF_DATE` and nothing changes (FR-332). A clone at the release,
  while somebody is trying something newer, is told so: bring that with
  `pz pull --latest`, or wait for the release.
- **One change per project.** `pz push` in a clone with three changed
  projects makes one in each, with the same description. One refused does
  not stop the others.
- **An identical push makes no change.**
- **`--release` does both at once**, in the same transaction.
- **Part of the changes can be sent.** There is no staging area: the files
  are named, or picked from a list, at the push itself. The change made
  is the one before with those edits and no other, and the rest stays
  as a local change for a later push. A name that has not changed is an
  error, not a silence.
- Bytes uploaded and never pushed are cleared after seven days.

### Deletions and renames

A deleted file is gone from the new change and still in the older ones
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
change it started from.

## A pull

`pz pull` brings the latest **release**; `--latest` brings the latest
change instead, and `pz pull ducks/robot@16` or `@v2` exactly that one.

After a push the clone stays at the change it made. A plain pull moves it
only when a newer release exists, and never back from what is being tried.
A clone that was at a release follows the next one wherever it points, so
it also follows a release that was taken back.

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

Restoring `#3` of a project that is at `#7` makes **`#8`**, with the files
of `#3` (FR-329). Nothing after `#3` is lost. One file can be restored
alone. Like any change, it reaches the others when it is released.

To undo a **release** there is no need for that: release the change that
was released before. Those who had the bad one get it with their next
pull.

---

## Freeing space

Everything is kept until an owner says otherwise. A **purge** chooses
changes: those before a date, all but the latest *n*, of one project or
of the catalog (FR-331). It always reports first what would go and how
much space that frees.

- It drops the changes' **heavy files**: everything but scripts and
  documents. `--all-files` drops those too.
- The change stays: number, date, author, description and the list of
  its files, marked as purged. It can no longer be restored whole.
- **Never touched:** the latest change, any change that is or was a
  release, those marked **keep**, and any content still used by a change
  that was not chosen, a slice or a customizer run.
- A change purged once counts as chosen in every later purge, so bytes it
  shared with a newer one go when that one does.

This is the only operation in the platform that destroys a member's
files, and the one exception to NFR-018. Only an owner can do it. It has
to name the report it was shown: if the changes it would touch are
not the same any more, it is refused (`PURGE_CHANGED`) and reports again. It is
audited with the space it freed.

### What keeps a stored file alive

One function answers this for every caller that deletes bytes (slice and
customizer expiry, deleting a slice or a run, a purge). A stored file
stays while any of these refers to it:

- a change's file that was not purged;
- an active project file, or an inactive one in a project without
  a history here (a GitHub-backed project's uploads outlive a removed folder,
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

A change is written `16` and a release `v2`. The `#` is only shown, never
typed: the shell takes it for a comment.

| Command | What it does |
|---|---|
| `pz login <url>` · `logout` | Connect this computer to a server, or forget it |
| `pz clone <catalog> [folder]` | Download a catalog's releases into a new or empty folder. `--latest`, `--only <project>` (repeatable), `--no-binaries` |
| `pz list` | The catalog's projects, each one's latest change and release, and which are here |
| `pz get <project…>` | Bring projects, or the heavy files, that were left out |
| `pz new <folder>` | Treat a folder of the clone as a new project; the first push creates it |
| `pz status [path…]` | What was edited here, what there is to pull or to try, and folders that are in no project. `--offline` does not ask the server |
| `pz diff [path…]` | The edits in text files. `--server` compares with the latest change, `--with 16` or `--with v2` with that one |
| `pz push -m "…" [path…]` | Send everything edited, or only the projects, folders or files named, as a new change. `--pick` shows the edits with numbers and asks which to send. `--release` also releases it |
| `pz release <project…> -m "…"` | Make the latest change everybody's; `--change 16` or `--change v1`, another one. Several go together or not at all |
| `pz pull [path…]` | Bring newer releases. `--latest`, `project@16`, `--mine`, `--theirs` |
| `pz mv <from> <to>` · `pz rm <file…>` | Rename or delete files, on disk and in the next push. Given a project, `mv` moves it on the server at once, for everybody |
| `pz revert <path…>` | Undo what was not pushed: files go back to the change the clone has. It lists them and asks first. New files stay, as the server has no copy of them, unless `--new` says to delete them |
| `pz log [project]` | Its changes, with the releases marked. `pz log <project> 16` lists that change's files |
| `pz restore <project> 16 [file…]` | Go back, as a new change; refused while the project has local edits |
| `pz purge` | Free space: `--before <date>`, `--keep-last <n>`, `--project`, `--all-files` |
| `pz guide` | How an agent should use it, to put in its instructions |

`pz release` lists every change that goes in, and points out neighbours
with something unreleased. When some of those changes are **another
member's**, it asks first, and so does `push --release`: nobody publishes
somebody else's tests by accident.

Every command takes `--json`; `push`, `release`, `pull`, `revert`,
`restore` and `purge` take `--dry-run`. A question is never asked when the input is not a terminal:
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
project its change, its release and each file's hash, size and
modification time.
A file whose size and time have not changed is not read again, so
`status` does not go through gigabytes. Downloads are written aside and
renamed when whole, so an interrupted command is finished by running it
again. It carries a `.gitignore` of its own that hides it from git. A clone
made by a `pz` from before releases is read and converted.

The token is kept in `~/.config/piezario/`, readable only by its user,
never inside the clone and never on the command line.

### For an AI agent

An agent in a clone edits files as in any folder, and then:

1. `pz status --json` to see what it is about to send;
2. `pz push -m "what changed and why"`;
3. tell which changes it made, and **never release unless asked to**;
4. on code 3, `pz pull --latest` and look at the conflict; never choose a
   side that discards somebody's work without asking.

Its token acts as the member who made it, with less reach (FR-339): it
cannot manage accounts or tokens, and it cannot start, pause, resume or
cancel a print, nor say that a bed is clear. `pz guide` prints these
rules, for the clone's `CLAUDE.md` or `AGENTS.md`. It also says never to
purge unless asked to.

---

## Not in this phase

- Tying a folder that already exists somewhere else to a project.
- Cloning a catalog synced from GitHub: clone its repository.
- Several lines of work at once on one project: its changes are one series.
- Branches, file locks and line-by-line merging.
- Fonts, icons, filaments, supplies and rates through `pz`.
- Windows and macOS builds.

## Related requirements

Changes, releases and the tool: §3.17 (FR-326 – FR-342). Tokens: FR-285, FR-286.
Content-addressed storage: FR-084. Soft deletes and their exception:
NFR-018. Tables:
[`database-schema.md`](database-schema.md#changes-and-releases). Endpoints:
[`api-specification.md`](api-specification.md#7a-changes-releases-and-pushing).
