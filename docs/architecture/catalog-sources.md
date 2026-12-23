# Catalog Sources & Import

How a folder of projects becomes a browsable catalog — whether it
arrives from a GitHub repository or from a zip dragged into the browser
— and why the two paths must never produce different results.

This page is written for **catalog members and the people implementing
the importer**.

---

## The two source types

A catalog declares exactly one source type when it is created, and it
cannot change afterwards without being re-imported (FR-023).

| | `github` | `hosted` |
|---|---|---|
| Where README, frontmatter and scripts live | The repository | Our file store |
| Where printable files live | Our file store, uploaded per project | Our file store |
| Access | Public: anonymous clone. Private: a read-only token | Ours already |
| Who edits text | Members, via git | Members, in the browser |
| Text edits in the UI | Rejected — `CATALOG_IS_READ_ONLY` | Allowed |
| Work from a terminal | git, and a sync | [`pz`](changes-releases-and-cli.md): clone and push |
| History | The repository's | Numbered changes of each project, and releases |
| Typical use | The catalog already lives in a repository | A catalog of downloaded STLs with no scripts |

A **hosted** catalog may also **start from a copy** of a repository
(FR-324): see [below](#a-copy-made-once).

**Printable files come mostly from uploads**, whichever the source. A
repository carries the recipe — READMEs, generator scripts,
`catalog.yaml`, cover images — and the platform stores the `.3mf`,
`.stl` and `.gcode` files that members upload against each project
(FR-050). A repository that does commit an `.stl` gets it imported like
any other file; an uploaded file at the same path wins, and the sync
says so (`UPLOAD_SHADOWS_REPOSITORY_FILE`).

Every imported file is copied into the content-addressed file store, so
a page never depends on a clone existing: the clone lives in a scratch
directory for the length of one sync and is deleted after it.

**What must be identical:** the projects, the categories, the derived
titles and covers, the capability badges, the cost cards. If a feature
works for one source type and not the other, that is a bug.

---

## The core invariant

Both paths run the same walker over the same tree. It implements one
rule, inherited unchanged from the desktop app:

> **A folder with no non-output subfolders is a project. Its ancestor
> folders are its categories.**

with three qualifications that are all load-bearing:

- A folder is only a project if it holds **at least one visible file or
  one output folder**. An empty folder is nothing.
- Folders matching `output_dirs` belong to their **parent** and do not
  make it a category.
- Folders matching `exclude`, and any folder whose name starts with
  `.`, are neither projects nor categories, and their contents are never
  listed.

```mermaid
flowchart TD
    A[Enter folder] --> B{Excluded or dot-prefixed?}
    B -- yes --> Z[Skip entirely]
    B -- no --> C[List entries]
    C --> D[Partition subfolders:<br/>output vs category]
    D --> E{Any category subfolders?}
    E -- yes --> F[It is a CATEGORY<br/>recurse into each]
    E -- no --> G{Any visible file<br/>or output folder?}
    G -- no --> Z
    G -- yes --> H[It is a PROJECT<br/>read it]
    F --> A

    classDef project fill:#c2410c,stroke:#9a3412,color:#fff
    classDef skip fill:#475569,stroke:#334155,color:#fff
    class H project
    class Z skip
```

The `output_dirs` rule looks fussy and is not. In the reference catalog,
a generator script that drops meshes into `out/` would otherwise demote
the folder holding the script and the README into a mere category — and
its README, its cost card and its whole page would vanish, replaced by a
project called "Out". Every entry in that list was added after exactly
that happened.

### Pattern matching

Shared by `exclude` and `output_dirs`, case-insensitively:

- a plain name (`venv`) matches a folder of that name **at any depth**
- a `*` glob (`*.bak`) matches within **one path segment** — `*` never
  crosses a `/`
- a path (`pets/scratch`) matches that **one folder**, relative to the
  tree root

### One implementation, forever

In the desktop app this rule lived in two places — `walk()` in
TypeScript and `is_model_dir()` in the thumbnail script — which had to
be kept in sync by hand. Here it lives once, in
`app/imports/walker.py`, and the thumbnail job calls it. Any second
implementation is a defect, including a "quick" one in the frontend.

---

## What the importer reads

### `catalog.yaml`

Read from the tree root, and applied over the catalog's stored settings
(FR-048). Only these keys are read:

| Key | Effect |
|---|---|
| `models_dir` / `fonts_dir` / `icons_dir` | Where each tree starts, relative to the file |
| `supply_images_dir` | Where supply photos live |
| `exclude` | Noise folders |
| `output_dirs` | Folders belonging to the parent project |

A malformed `catalog.yaml` **falls back to defaults rather than failing
the sync**. Its `filaments:`, `supplies:` and `cost:` sections are imported by
the first sync that finds them, and after that the web UI owns the
inventory (FR-126): day-to-day price and supply changes happen on the
web, with no commit. Later syncs only **compare** the file with the
database and list the differences on the Sync tab, each with *take from
the file* or *keep the web's value* (FR-291). When there is time, a
member downloads a `catalog.yaml` carrying the web's values — comments
and the other keys untouched — and commits it, which clears the list
(FR-292). Taking a
catalog down because someone fat-fingered a colon
is the wrong trade.

The inventory sections are read the way the desktop app read them,
legacy spellings included: a supply's flat `price:` (or
`package_price:` and `package_qty:`) becomes one undated purchase
(FR-121), a filament's `type:` is its `material:`, `use_for_price:
false` marks a purchase that does not count, and a purchase link that is
not `http(s)` is dropped with a warning (FR-120). Identifiers are
normalized to lower-kebab (FR-127). Each supply's `image:` is read from
`supply_images_dir`, sniffed and stored by content; a missing or
non-image photo is a sync warning, not a failure. A section that is not
a list (or, for `cost:`, a mapping) is reported and never imported.

The comparison works on one canonical shape per item, so the file and
the database differ exactly when a member would see a different value;
purchases compare as a whole list, newest first. The exported file is
the last one read, edited in place through a round-trip YAML parser:
only the three sections change, entries keep their position and
comments, removed items go, new ones are appended, and legacy keys are
rewritten in the current spelling. A photo added on the web is exported
as `image: <key>.<ext>`; its file is downloaded from the supply's page
and committed beside the others.

A **hosted** catalog has no repository, so it uploads a `catalog.yaml`
instead: the first upload into an unseeded catalog imports it, later
ones only compare.

### Frontmatter

Twenty-four fields, plus legacy spellings, plus everything else. The
full list is FR-067; the rules that are easy to get wrong:

- `tags` are lower-cased, de-duplicated and **sorted**. `materials` and
  `printers` keep their case and order but de-duplicate
  case-insensitively (FR-068).
- `material`, `printer` and `profile` are accepted as singular aliases;
  `packaging_cost` is an alias for `shipping_cost` (FR-069).
- `failure_risk` accepts only `low`/`medium`/`high`; anything else is
  treated as unset, not as an error (FR-070).
- `yield` defaults to 1 and must be ≥ 1 (FR-072).
- An unquoted `date: 2026-07-08` parses as a **date object**, not a
  string, in every YAML library. Normalize it to `YYYY-MM-DD` on the way
  in — this bit the desktop app twice.
- **Every unrecognized key is preserved verbatim** into
  `extra_frontmatter` (FR-074). One real project carries a whole nested
  `revisions:` table that only its own Python script reads. Dropping it
  on import and writing it back out empty would destroy work.

### Derivation

Nothing below is ever declared; it is computed on import and stored.

| Derived | From |
|---|---|
| Categories | Ancestor folder names |
| Title | `title:` → folder name, `-`/`_` → spaces, first letter capitalized only |
| Description | `description:` → first README paragraph that is not a heading or an image, markdown stripped, 240 chars |
| Cover | `cover:` filename → first `cover.*` / `*preview*` / `*_render*` → first image → none |
| File kind | Last extension, per the FR-081 table |
| Capabilities | `printable` from print/mesh, `parametric` from script, `editable` from cad, `electronics`/`firmware` from those kinds, `assembly` from having non-printed parts, `kit` from having components |

---

---

## Repository access

A public repository needs nothing — an anonymous `git clone` over
HTTPS (FR-213).

A **private** repository is read with a **fine-grained personal access
token** that an **owner** of the catalog creates on GitHub and pastes
when linking the source (FR-204). Linking the repository and replacing
its token are owner-only; editors see the source and its status and can
press **Sync now**, but never handle the token:

- scoped to **that one repository**;
- permissions **Contents: read-only** and **Metadata: read-only**, and
  nothing else;
- with an expiry, which GitHub requires anyway.

The backend stores it encrypted with `SOURCE_TOKEN_KEY` from the
environment, never returns it after saving, and passes it only to the
one clone it authorizes (FR-205). When it expires, the next sync fails
with `SOURCE_TOKEN_INVALID` and the source page asks for a new one; the
imported catalog stays as it was (FR-208).

A GitHub App would avoid handling a token at all, but it needs a public
callback URL and webhook endpoint, and this platform is not reachable
from the internet (NFR-023). A read-only token for one repository, held
by a server only its owners can reach, is the proportionate choice.

---

## Printable files: uploads against a project

Almost every real 3D-model repository gitignores its geometry, and the
reference catalog says so in as many words:

```gitignore
# The catalog reads these off disk at runtime, so they work fine locally,
# but they are far too big for git.
*.stl
*.3mf
*.obj
*.step
*.gcode
```

So a fresh clone brings READMEs, scripts and cover images, and no
printable file. Each project's printable files are **uploaded** to it in
the browser and stored by the platform (FR-050). They keep their path
inside the project — `out/Pencil_PLA_5h45m.gcode.3mf` — so output-folder
rules, cost grouping and the customizer's inputs work exactly as they do
on disk.

Uploads belong to the project's ID, not its path, so they survive a
renamed folder (FR-220). A sync reports how many projects still have no
printable files (FR-046), which is the list of uploads left to do.

Only files inside an output folder are priced (FR-089), so a project's
cost card appears once its sliced `.3mf` is uploaded to `out/`.

---

## Sync: the lifecycle

```mermaid
stateDiagram-v2
    [*] --> never_run : source linked (FR-039)
    never_run --> running : sync requested
    ok --> running : manual or scheduled (FR-042)
    failed --> running : retry
    running --> ok : staged set swapped in
    running --> failed : clone / walk / parse error

    note right of failed
        The previously imported state
        is left completely intact (FR-044).
    end note
```

A sync is **staged, then swapped**. It walks into a staging set, and
only when the whole walk succeeds does it diff against the live set and
apply. There is no window in which a member sees a half-imported
catalog (NFR-017).

```mermaid
sequenceDiagram
    autonumber
    actor Member
    participant API as FastAPI
    participant Job as Sync job
    participant Git as GitHub
    participant DB as PostgreSQL

    Member->>API: POST /catalogs/{id}/sync
    API->>DB: source.last_status = running
    API-->>Member: 202 Accepted + sync_id
    API->>Job: enqueue

    Job->>Git: shallow clone at branch
    Note right of Git: HTTPS, token if private,<br/>byte cap, wall-clock timeout (NFR-010)
    Git-->>Job: tree at commit b40d5f1

    Job->>Job: read catalog.yaml (defaults on error)
    Job->>Job: walk — the core invariant
    Job->>Job: parse frontmatter, derive, hash
    Job->>DB: write into a STAGING set

    alt any step failed
        Job->>DB: discard staging, last_status = failed, record the error
    else walk complete
        Job->>DB: diff live vs staging, swap in
        Note over DB: a vanished folder is marked removed,<br/>never deleted, so its uploads and<br/>kit references survive (FR-045)
        Job->>DB: last_status = ok, last_commit_sha = b40d5f1
    end
```

The diff produces six outcomes per project:

- **created** — a path that matches nothing existing.
- **updated** — same project, changed text or frontmatter.
- **moved** — the folder was renamed or relocated. Same project, new
  path, uploads and kit references intact (FR-220).
- **suspected move** — an ambiguous match, held for a member to
  confirm; both rows survive meanwhile (FR-221).
- **removed** — the folder is genuinely gone. The row is marked
  removed, **not deleted** (FR-045).
- **adopted** — the folder of a server-only project arrived (see below).

The sync review lists all six for the last sync (FR-223).

### Fonts and icons

A sync also imports the repository's `fonts_dir` and `icons_dir` trees,
with the same exclusions as projects (FR-297). Members can add fonts and
icons on the server too, in either kind of catalog (FR-296); those are
listed beside the repository's, marked as added on the server, and a
sync never removes them. When a commit brings the same file at the same
path, the repository takes it over quietly; a different file at that
path leaves the server's copy in place and the sync warns
`ASSET_UPLOAD_SHADOWS_REPOSITORY_FILE`.

### Server-only projects

Sometimes a project starts as nothing but a `.3mf` or a `.zip` from
somewhere else, and nobody wants to open the repository just to give it
a README. So a member can create a project in a GitHub-backed catalog
that exists **only on the server** (FR-293): it gets a path, a README
written from a form, images and print files, and it shows on the grid
with an *Only on the server* badge.

It is the one exception to git owning a project's text. Its README is
stored as an uploaded `README.md` and re-read with the importer's own
parser after every edit, so it derives exactly as it would from the
repository. Its path obeys the same invariant as any folder: no project
at it, inside it or around it, and no segment the catalog excludes or
treats as output.

A sync never treats it as gone or as a move candidate: it is not in the
repository by definition (FR-045). Its **Download folder** button
produces a zip whose entries sit under the full project path, so
unpacking it into `models/` and committing puts it exactly where the
project already is (FR-294).

When a sync finds that folder in the repository, it **adopts** the
project instead of creating a new one (FR-295): same id, same URL, same
uploads and kit references, and from then on git owns its text. The
README written on the server steps aside for the repository's; if the
two differ the sync warns `ADOPTED_README_DIFFERS`, because the server's
may hold edits nobody committed, and if the folder arrived without one
it warns `ADOPTED_WITHOUT_README`.

### Staying up to date

| Trigger | When |
|---|---|
| **Scheduled** | Every `sync_interval_minutes`, if set (FR-042) |
| **Manual "Sync now"** | A member clicks, or after pushing (FR-042) |

There is no push webhook: GitHub cannot reach a server on the home
network, and the schedule plus a button covers a catalog edited by two
people.

### Why move detection matters

Without it, renaming `keychains/mexico-jersey` to
`keychains/mexico-2026` is a removal plus an unrelated creation. The new
row would arrive with no uploaded files and no price, and every kit line
would still point at the removed one.

So a sync matches disappeared folders against newly appeared ones by
their **file content hashes**: the score is the Jaccard similarity of
the two sets of `(rel_path, content_hash)` pairs. A score of at least
0.8 that is each side's unique best match is a move, and carries
everything forward (FR-220). A score of at least 0.3 — a folder renamed
while half its files changed — is held as a *suspected move*: the old
project stays alive until a member confirms the rename or rejects it on
the Sync tab (FR-221). Anything lower is a removal plus a creation.

### Safety

A clone is HTTPS only, shallow at one ref, capped in bytes
(`GIT_CLONE_MAX_BYTES`) and time (`GIT_CLONE_TIMEOUT_SECONDS`), and its
tree is input to the importer, never executed by it (NFR-010). Scripts
run only in the customizer's sandbox, and only when asked.

The token is passed to that one command as an `http.extraHeader` in
`GIT_CONFIG_*` environment variables — never in the remote URL or the
argument list — so neither a process listing nor the `git` command
echoed on a failure can leak it (FR-205). Host git config, credential
helpers and prompts are disabled, and Git LFS pointers are left as
pointers.

---

## A copy made once

An owner can fill a hosted catalog from a repository when creating it,
or later while it has no projects (FR-324). It is an ordinary sync, with
the same importer, followed in the **same transaction** by letting go:

- every file and asset it brought becomes the server's own (`upload`),
  so it is edited, replaced and deleted there;
- the catalog takes `exclude` and `output_dirs` from `catalog.yaml`,
  as later uploads read them from the catalog;
- the inventory is no longer compared with the file, though a downloaded
  `catalog.yaml` keeps its comments and other keys;
- the token is erased and the source deactivated. The row stays, to say
  on **Settings** which repository and commit it came from.

The owner chooses what to bring (`parts`): projects, fonts, icons,
slicer profiles, filaments, supplies, rates, and the folder settings.
What is left out is as if the repository did not have it. Projects
always bring the folder settings, as files uploaded to them later must
be sorted by the same folders.

A linked source on a hosted catalog is what marks a copy; it is never
scheduled, and `POST /sync` refuses it. The address, branch and token
are checked before a new catalog is saved, so a wrong one leaves none
behind. If a project appears while the copy is on its way, it stops with
`CATALOG_NOT_EMPTY` and touches nothing. Files the repository ignores,
usually `.stl` and `.3mf`, are not in the copy either and are uploaded
afterwards.

---

## Upload: the pipeline

```mermaid
sequenceDiagram
    autonumber
    actor Member
    participant UI as Browser
    participant API as FastAPI
    participant FS as File store
    participant Job as Ingest job

    Member->>UI: drags projects.zip, or files onto a project
    UI->>API: POST /catalogs/{id}/uploads
    API->>FS: stream to a staging prefix
    API-->>UI: 202 Accepted + upload_id
    API->>Job: enqueue ingest
    Job->>Job: expand archive (hardened, NFR-009)
    Job->>Job: walk the tree — same walker as sync
    Job->>Job: parse frontmatter, derive, hash
    Job->>FS: move blobs to content-addressed keys
    Job->>API: upsert projects, files, slice summaries
    Job-->>UI: progress + final summary
```

### Archive hardening

Every zip entry is rejected unless it passes all of:

- no absolute path, no `..` segment, no drive letter
- not a symlink or a hardlink
- resolved destination still inside the target prefix, checked **after**
  resolution, not before
- per-entry and total uncompressed size under the cap
- compression ratio under the bomb threshold
- extension on the allowlist (FR-060)

A rejected archive fails whole with `ARCHIVE_UNSAFE`.

### Storage

There is no quota. The catalog shows its total stored bytes (FR-035),
and the cluster's disk alerting covers the volume. Identical files are
stored once (FR-084).

---

## Where do I do what?

| I want to… | Go to | Look for |
|---|---|---|
| Link the catalog repository (owners) | Catalog → **Sync** | Repo URL, branch, and a token if it is private |
| Replace an expired token (owners) | Catalog → **Sync** | Paste a new token, **Save and check** |
| Add printable files to a project | Project → **Files** | **Upload**; keep sliced files under `out/` |
| Leave git, keeping what a repository has | New catalog → **Uploaded here, starting from a copy** | The repository, and a token if it is private |
| Start a catalog without git | New catalog → **Hosted** | **Upload files** or drop a `.zip` |
| See which projects still lack files | Catalog → **Sync** | The count of projects with no printable files |
| Pull a commit in now | Catalog → **Sync** | **Sync now** |
| Rename a project without breaking kits | Rename the folder in git | The sync detects the move (FR-220) |
| Edit a hosted catalog in a folder, with any tool | A terminal | `pz clone`, then `pz push -m "…"` |
| Undo a change in a hosted catalog | Project → **Changes and releases** | **Go back to this change**, then **Release** |
| Try something before the others get it | Project → the selector beside its title | Pick the change; **Release** when it is right |
| Add a font or icon without a commit | Catalog → **Fonts** / **Icons** | **Add fonts** / **Add icons**, or **Search online** and **Save** |

### Everyday problems

**"I pushed to GitHub and nothing changed."** Syncs run on a schedule.
Hit **Sync now**; the commit SHA on the status panel tells you what was
actually imported.

**"My project turned into a category."** It has a subfolder the importer
does not know is output. Add that folder's name to `output_dirs`.

**"Everything says 0 g and the price is blank."** No sliced `.3mf` in
an output folder. Upload it under `out/`; a `.3mf` at the project root
is a *source* file and prices at nothing (FR-089).

---

## Failure modes

| Situation | What the platform does |
|---|---|
| Repository unreachable | `REPO_UNREACHABLE`, live catalog untouched |
| Private repo, no token | `SOURCE_TOKEN_REQUIRED` |
| Token expired or revoked | `SOURCE_TOKEN_INVALID`; imported catalog stays readable (FR-208) |
| Clone exceeds size or time cap | Sync fails, cap named in the error, live catalog untouched |
| Malformed `catalog.yaml` | Defaults used, warning on the sync record |
| Malformed frontmatter in one project | That project imports with derived values, warning listed; the sync still succeeds |
| Project folder disappeared | Marked removed, row and uploads retained (FR-045) |
| Zip contains a traversal entry | `ARCHIVE_UNSAFE`, nothing extracted |
| Two files with identical content | Stored once, referenced twice |
| `.3mf` present but unparseable | File imports, slice summary absent, cost row hidden |

## Related requirements

Source types and sync: §3.4. Projects and derivation: §3.5 (FR-061 –
FR-080). Files and slice summaries: §3.6 (FR-081 – FR-094). The storage
and archive hardening rules are NFR-008 through NFR-010. The schema all
of this writes into is in [`database-schema.md`](database-schema.md);
the endpoints are in [`api-specification.md`](api-specification.md).
