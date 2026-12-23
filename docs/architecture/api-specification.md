# Piezario API Specification

!!! note "Status"
    This document describes the **target** REST surface of the hosted
    platform. What is built follows the phases ticked in
    [`roadmap.md`](../roadmap.md).

## API Overview

- Base path: `/api/v1`
- All request and response bodies are JSON, snake_case, except file
  upload (`multipart/form-data`) and login (`x-www-form-urlencoded`, to
  match FastAPI's OAuth2 password form).
- Timestamps are RFC 3339 UTC (`2026-08-09T00:00:00Z`).
- Identifiers are UUIDs. Examples truncate them (`cat1-…`).

## Authentication

Two credentials, one identity model:

- **Session JWT** — issued by `POST /auth/login`, HS256, carrying `sub`
  and `exp`, valid 7 days. The frontend holds it in an httpOnly cookie
  and forwards it as a bearer token from the server side.
- **Personal API token** — `pz_…`, created in the web UI, used by the
  `pz` command line and the MCP server (FR-285). Sent as
  `Authorization: Bearer pz_…`.

```http
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
Authorization: Bearer pz_4f2a9c…
```

Both resolve to a user, and every request is then authorized by that
user's catalog memberships. Endpoints are marked **Member** (any owner
or editor of the catalog), **Owner** (catalog owner) or **Admin**.
Admin endpoints accept only the session JWT, and so do the token routes
and everything that moves a printer: sending, reordering, pausing,
resuming and cancelling a print, confirming a clear bed, and adding or
removing a printer. So do deleting a catalog, changing its members and
linking a repository. A token there gets
`403 TOKEN_NOT_ALLOWED` (FR-339). Login and `/health` are the only
unauthenticated routes.

## Response Format

### Success

Data is returned directly, with no wrapper. List endpoints return
`{ items, total, limit, offset }`.

### Errors

```json
{
  "success": false,
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error message.",
    "details": { }
  }
}
```

### The 404 rule

A caller who is not a member of a catalog gets `404` on everything
under it, as if it did not exist (FR-170). `403` is reserved for a
member attempting an owner-only action.

---

## API Endpoints

### 1. Authentication & Account

#### POST /auth/login

Exchange credentials for a token. Accepts username or email. Body is
`application/x-www-form-urlencoded`.

**Response:** `200 OK`

```json
{ "access_token": "eyJ…", "token_type": "bearer" }
```

**Errors:** `401 INVALID_CREDENTIALS`, `403 INACTIVE_USER`,
`429 RATE_LIMITED`

| Method | Path | Description |
|---|---|---|
| `GET`  | `/auth/me` | Current user and their catalog memberships. |
| `PUT`  | `/auth/me/password` | `{ "current_password", "new_password" }` (FR-006). |
| `PUT`  | `/users/me` | Display name, locale. |

### 2. Users (Admin)

| Method | Path | Description |
|---|---|---|
| `GET`  | `/users` | List users. **Admin.** |
| `POST` | `/users` | `{ "username", "email", "password", "role" }` (FR-282). **Admin.** |
| `POST` | `/users/{id}/password` | `{ "new_password" }` (FR-283). **Admin.** |
| `PUT`  | `/users/{id}/role` | `{ "role": "admin" }`. **Admin.** |
| `POST` | `/users/{id}/deactivate` | **Admin.** Blocked for the last active admin. |
| `POST` | `/users/{id}/activate` | Undo a deactivation. **Admin.** |

**Errors:** `403 ADMIN_REQUIRED` for a non-admin, `403
LOCKOUT_PROTECTION` when the change would leave no active admin
(FR-015), `409 USERNAME_TAKEN`, `409 EMAIL_TAKEN`, `400 WEAK_PASSWORD`,
`404 USER_NOT_FOUND`.

### 3. API Tokens

| Method | Path | Description |
|---|---|---|
| `GET`    | `/tokens` | The caller's tokens: name, prefix, last used. Session only. |
| `POST`   | `/tokens` | `{ "name": "laptop", "channel": "cli" }`; `mcp` for the bot. Session only. |
| `DELETE` | `/tokens/{id}` | Revoke. Session only. |

#### POST /tokens

**Response:** `201 Created`

```json
{
  "id": "tok1-…",
  "name": "laptop",
  "channel": "cli",
  "prefix": "pz_4f2a",
  "token": "pz_4f2a9c…",
  "created_at": "2026-12-20T18:00:00Z"
}
```

The answer also has `api_url`, where `pz` signs in, when the server knows
its public address. `token` appears in this response and never again; only its hash is
stored (FR-286). Tokens cannot create tokens.

### 4. Catalogs & Members

#### POST /catalogs

Create a catalog; the caller becomes its owner. Optionally imports
inventory and rates from an uploaded `catalog.yaml` (FR-126).

**Request Body:**

```json
{
  "slug": "piezas",
  "name": "Piezas",
  "description": "Llaveros, sellos y litofanías.",
  "source_type": "github"
}
```

**Response:** `201 Created`

```json
{
  "id": "cat1-…",
  "slug": "piezas",
  "name": "Piezas",
  "source_type": "github",
  "my_role": "owner",
  "project_count": 0,
  "file_count": 0,
  "total_bytes": 0,
  "created_at": "2026-12-20T00:00:00Z"
}
```

**Errors:** `409 CATALOG_SLUG_TAKEN` (a catalog or a user has the
name), `422 HANDLE_RESERVED`

A `hosted` catalog may carry `import_from` — `repo_url`, `branch`,
`subdirectory` and `token`, as in `PUT /catalogs/{id}/source` — to start
from a copy of a repository (FR-324). Its `parts` says what to bring:
any of `projects`, `fonts`, `icons`, `profiles`, `filaments`,
`supplies`, `rates` and `settings`, all when left out. The repository is checked first,
with that endpoint's errors; if it fails, no catalog is created.

| Method | Path | Description |
|---|---|---|
| `GET`    | `/catalogs` | The caller's catalogs. |
| `GET`    | `/catalogs/by-slug/{slug}` | One catalog. **Member.** |
| `GET`    | `/catalogs/{id}` | One catalog. **Member.** |
| `PATCH`  | `/catalogs/{id}` | Name, description, exclude/output dirs. **Member.** |
| `DELETE` | `/catalogs/{id}` | Soft delete (FR-033). **Owner.** |
| `GET`    | `/catalogs/{id}/members` | **Member.** |
| `GET`    | `/catalogs/{id}/member-candidates?q=` | Up to 8 active non-members matching `q`: username by prefix, display name anywhere, case-insensitive. Returns `user_id`, `username`, `display_name` — no email. Feeds the add-member field. **Owner.** |
| `POST`   | `/catalogs/{id}/members` | `{ "username", "role": "editor" }` (FR-027). **Owner.** `404 USER_NOT_FOUND` for an unknown or deactivated user, `409 ALREADY_MEMBER`. |
| `PATCH`  | `/catalogs/{id}/members/{user_id}` | Change role. **Owner.** |
| `DELETE` | `/catalogs/{id}/members/{user_id}` | Remove. **Owner.** Refused for the last owner (FR-028). |
| `POST`   | `/catalogs/{id}/inventory/import` | Import `filaments:`, `supplies:`, `cost:` from an uploaded `catalog.yaml` — hosted catalogs; a GitHub catalog imports on its first sync (FR-126). **Member.** |
| `GET`    | `/catalogs/{id}/inventory/drift` | Where the repository's `catalog.yaml` and the database disagree, per item (FR-291). **Member.** |
| `POST`   | `/catalogs/{id}/inventory/drift/{key}/take-file` | Apply the file's version of one item (FR-291). **Member.** |
| `GET`    | `/catalogs/{id}/inventory/export` | The repository's `catalog.yaml` with the inventory sections replaced by the database's values, comments and other keys kept (FR-292). **Member.** |
| `GET`    | `/catalogs/{id}/audit` | Recent audit entries for the catalog. **Member.** |

### 5. Catalog Sources & Sync

#### PUT /catalogs/{id}/source

Link or update the GitHub repository. **Owner.** Only valid when
`source_type = "github"`. Editors read the link through
`GET /catalogs/{id}/source` (**Member**, `null` until linked) but never
change it: the token belongs to an owner, who creates it on GitHub.

**Request Body:**

```json
{
  "repo_url": "https://github.com/owner/3d-catalog",
  "branch": "main",
  "subdirectory": null,
  "token": "github_pat_…",
  "sync_interval_minutes": 60
}
```

`token` is optional for a public repository and write-only: it is
encrypted on save and never returned (FR-205). Omitting it keeps the
stored token, a new value replaces it, and `""` removes it.

**Response:** `200 OK`

```json
{
  "catalog_id": "cat1-…",
  "repo_url": "https://github.com/owner/3d-catalog",
  "repo_full_name": "owner/3d-catalog",
  "branch": "main",
  "subdirectory": null,
  "has_token": true,
  "token_expires_at": "2027-03-20",
  "sync_interval_minutes": 60,
  "last_commit_sha": null,
  "last_synced_at": null,
  "last_status": "never_run",
  "last_error": null
}
```

**Errors:** `403 NOT_CATALOG_OWNER`, `422 REPO_URL_INVALID`,
`404 REPO_UNREACHABLE`, `403 SOURCE_TOKEN_REQUIRED`,
`403 SOURCE_TOKEN_INVALID`, `422 BRANCH_NOT_FOUND` — the backend
performs an `ls-remote` before saving, so a bad token fails here rather
than at the first sync.

#### POST /catalogs/{id}/sync

Trigger a sync. **Member.** Returns immediately; the sync runs as a job
(NFR-003).

**Response:** `202 Accepted`

```json
{ "sync_id": "syn1-…", "status": "running" }
```

**Errors:** `409 SYNC_ALREADY_RUNNING`, `409 NOT_A_GITHUB_CATALOG`,
`409 SOURCE_NOT_LINKED`

#### POST /catalogs/{id}/import

Copy a repository into a hosted catalog, once (FR-324). **Owner.** The
body is `import_from`, above; leaving out `token` uses the one of a
failed attempt. **Response:** `202 Accepted`, as `POST /sync`.

**Errors:** those of `PUT /source`, and `409 IMPORT_NEEDS_HOSTED`,
`409 CATALOG_NOT_EMPTY`, `409 ALREADY_IMPORTED`,
`409 SYNC_ALREADY_RUNNING`

`GET /catalogs/{id}/import` (**Member**) returns the repository and
its latest `run`, shaped as a sync, or `null` if there was none.

#### GET /catalogs/{id}/syncs/{sync_id}

Poll a sync. **Member.** `GET /catalogs/{id}/syncs` lists recent ones.

**Response:** `200 OK`

```json
{
  "id": "syn1-…",
  "status": "ok",
  "trigger": "manual",
  "commit_sha": "b40d5f1…",
  "started_at": "2026-12-20T00:00:00Z",
  "finished_at": "2026-12-20T00:00:41Z",
  "stats": {
    "projects_created": 41,
    "projects_updated": 0,
    "projects_moved": 0,
    "projects_suspected_moved": 0,
    "projects_removed": 0,
    "projects_unchanged": 0,
    "files_imported": 388
  },
  "warnings": [
    {
      "code": "PROJECTS_WITHOUT_PRINTABLE_FILES",
      "message": "34 projects have no printable files yet. Upload their .3mf or .stl files to each project.",
      "details": { "count": 34 }
    }
  ],
  "error": null,
  "error_code": null
}
```

A failed run carries `error_code` — one of the source errors below, or
`CLONE_TOO_LARGE`, `CLONE_TIMEOUT`, `SUBDIRECTORY_MISSING`,
`SYNC_INTERRUPTED`, `SYNC_FAILED` — so the UI can explain it in the
user's language; `error` is the English text.

On a first sync of a repository that gitignores its geometry, the
warning is expected: it is the list of uploads still to do (FR-046).

#### GET /catalogs/{id}/sync-review

What the last sync changed, and which suspected moves await a decision.
**Member** (FR-223).

```json
{
  "sync": { "id": "syn1-…", "status": "ok", "…": "…" },
  "awaiting_review": [ { "id": "chg3-…", "kind": "suspected_move", "…": "…" } ],
  "changes": [
    { "kind": "created", "project_id": "prj9-…", "new_path": "keychains/halloween-bat" },
    {
      "kind": "moved",
      "project_id": "prj1-…",
      "previous_path": "keychains/mexico-jersey",
      "new_path": "keychains/mexico-2026",
      "match_confidence": 1.0,
      "resolved_at": "2026-12-20T00:00:41Z"
    },
    {
      "id": "chg3-…",
      "kind": "suspected_move",
      "candidate_project_id": "prj4-…",
      "previous_path": "stamps/leaf",
      "new_path": "stamps/leaf-v2",
      "match_confidence": 0.62
    }
  ]
}
```

| Method | Path | Description |
|---|---|---|
| `POST` | `/sync-changes/{id}/confirm-move` | Merge the new path into the candidate, carrying uploads and kit references (FR-220). **Member.** |
| `POST` | `/sync-changes/{id}/reject-move` | Treat it as a genuine removal plus a new project. **Member.** |

Both answer `404 SYNC_CHANGE_NOT_FOUND` for a change that is already
resolved.

### 6. Projects

#### GET /catalogs/{id}/projects

List a catalog's projects. **Member.**

**Query:** `category` (path prefix), `tag`, `capability` (repeatable,
ANDed), `search`, `archived` (`true` adds the archived ones, left out by
default), `limit`, `offset`. Order: declared `date`
descending (undated last), then `content_updated_at`, then title. The
response carries `facets` — category, tag and capability counts across
the projects it may show — for the filter controls, and
`archived_count`.

```json
{
  "items": [
    {
      "id": "prj1-…",
      "path": "pencil-container/custom-name",
      "title": "Pencil container (custom name)",
      "description": "The multi-colour pencil container with a name…",
      "categories": ["pencil-container"],
      "tags": ["container", "parametric", "personalised"],
      "capabilities": ["parametric", "printable"],
      "cover_file_id": "fil9-…",
      "has_readme": true,
      "has_printable_files": true,
      "declared_date": "2026-11-14",
      "content_updated_at": "2026-11-14T11:02:00Z",
      "server_only": false,
      "archived": false
    }
  ],
  "archived_count": 2,
  "total": 41,
  "limit": 24,
  "offset": 0
}
```

#### GET /catalogs/{id}/projects/by-path

`?path=keychains/ysisi` → `{ "project": {…}, "redirect_to": null }`, or
`{ "project": null, "redirect_to": "keychains/ysisi-v2" }` for a path a
project has since left (FR-062). **Member.** `404 PROJECT_NOT_FOUND` for
a path no project ever had. With `change=16` or `release=2`, the project as
it was then; without either, its release, or its latest change if it was
never released.

#### GET /projects/{id}

Full project detail. **Member.** Returns the README body, facts,
components, supply lines, files grouped by kind (each with `origin`:
`github`, `upload` or `generated`), and, for a parametric project, the
`customize_schema` and `customize_enabled` flag. `editable` says whether
the server owns its text: true for a server-only project and for every
project of a hosted catalog; and false for one of its older changes, which
are only read. `change` is the one shown, `head` the latest, and
`released_change` and `release` what everybody uses; `origin_id` is the
project itself when `id` is that of a change. Each file has a `change` too:
the one that last altered it, up to the one shown (FR-343).

The grid, `GET /catalogs/{id}/projects`, leaves unreleased projects out and
counts them in `unreleased_count`; `unreleased=true` includes them.

#### PUT /projects/{id}/archived

`{ "archived": true }` puts a project away, `false` brings it back
(FR-325). **Member; any project.** Returns the project's detail.

#### Projects the server owns

A member can create a project in any catalog (FR-055, FR-293). In a
GitHub-backed catalog it is **server-only** (`server_only: true`) until a
sync finds its folder in the repository and adopts it (FR-295). Its
README is a stored `README.md` like any other file, re-read with the
importer's own parser after every write.

| Method | Path | Description |
|---|---|---|
| `POST`   | `/catalogs/{id}/projects` | `{ "path": "keychains/clip", "title": "Clip" }` → `201` with the project detail. Writes a README with the title. **Member.** |
| `GET`    | `/projects/{id}/readme` | The README in three parts: `fields` (title, description, status, source, license, date, tags, materials, printers, profiles), `other_yaml` (every other frontmatter key, verbatim) and `body`. **Member; editable projects.** |
| `PUT`    | `/projects/{id}/readme` | The same three parts; writes the README and returns the project detail. **Member; editable projects.** It takes the `change` it was read at, and answers `409 OUT_OF_DATE` when the project has moved on. |
| `PATCH`  | `/projects/{id}` | `{ "path": "tools/big-clip" }`: rename or move, at once and for every change of it, leaving a redirect (FR-062). **Member; editable projects.** |
| `DELETE` | `/projects/{id}` | Soft delete; its files stay stored. **Member; editable projects.** |

`POST /projects/{id}/archive/link` on a server-only project produces the
folder to commit: every entry under the project's full path, so
unpacking it in `models/` puts it in place (FR-294).

**Errors:** `409 PROJECT_IS_READ_ONLY` for a project whose text comes
from the repository (FR-043); `422 INVALID_PROJECT_PATH` for a segment
the walker would not produce, or one the catalog excludes or treats as
output; `409 PROJECT_PATH_TAKEN` with `details.conflicts_with` when the
path is a project, inside one, or contains one (the core invariant);
`422 INVALID_FRONTMATTER` when `other_yaml` is not a mapping or repeats
a form field.

### 7. Files, Uploads & Downloads

#### Uploading into a project

A file travels in chunks so a dropped connection resumes instead of
restarting (FR-054). Every route is **Member**; an upload belongs to the
user who opened it, and anyone else gets `404`.

| Method | Path | Description |
|---|---|---|
| `POST`   | `/projects/{id}/uploads/check` | Before sending: `{ "files": [{ "filename", "target_dir", "sha256" }] }` → per file `new`, `identical` (the same bytes are already at that path; don't send) or `replaces` (different bytes are there, with their origin, size and date; ask first). |
| `POST`   | `/projects/{id}/uploads` | Announce a file: `{ "filename", "size_bytes", "target_dir", "sha256" }`. The optional `sha256` is checked against the bytes that arrive; a mismatch fails the upload with `UPLOAD_CORRUPTED`. `target_dir` is a folder inside the project, `""` (the default) for its root. Announcing the same file again while it is unfinished returns the open upload, which is how a reload resumes. `201`. |
| `PUT`    | `/uploads/{id}/content` | Raw bytes, with an `Upload-Offset` header that must equal `received_bytes`. The last chunk moves the upload to `processing` and queues an `ingest_upload` job. |
| `GET`    | `/uploads/{id}` | Where it stands; poll it until `done` or `failed`. |
| `DELETE` | `/uploads/{id}` | Cancel an unfinished upload and drop its bytes. `204`. |

```json
{
  "id": "upl1-…",
  "project_id": "prj1-…",
  "filename": "leaf-files.zip",
  "target_dir": "",
  "size_bytes": 48211934,
  "received_bytes": 48211934,
  "status": "done",
  "error_code": null,
  "error": null,
  "result": {
    "files": ["parts/leaf.stl", "out/plate.3mf"],
    "replaced": [],
    "unchanged": [],
    "skipped": ["notes.md"]
  },
  "chunk_bytes": 8388608
}
```

A `.zip` unpacks into the project, keeping its folders; entries whose
type is not accepted are listed under `skipped` rather than failing the
archive. A file whose bytes are already at its path is left untouched
and listed under `unchanged`, whether it came alone or inside a zip.

The web client hashes every file before sending it, asks `/check`, sends
nothing for an identical file, and holds a replacement until the member
confirms it. An uploaded file at a path the repository also has replaces it
until the upload is deleted, and the sync then warns
`UPLOAD_SHADOWS_REPOSITORY_FILE`. Capabilities and the cover are
recomputed from every file the project has, so a `.3mf` uploaded to a
project whose repository has none makes it *printable*.

**Errors:** `413 FILE_TOO_LARGE`, `415 EXTENSION_NOT_ALLOWED`,
`409 CATALOG_IS_READ_ONLY` for READMEs and scripts into a GitHub-backed
catalog, `422 INVALID_UPLOAD_PATH`, `409 UPLOAD_OFFSET_MISMATCH` with
`details.received_bytes` to resume from, `409 UPLOAD_NOT_RECEIVING`.
An archive that fails the hardening checks (NFR-009) fails the upload
with `error_code: "ARCHIVE_UNSAFE"`.

#### DELETE /files/{id}

Remove an uploaded file. **Member.** A repository file answers
`409 FILE_NOT_DELETABLE`: it goes away when git drops it.

#### GET /files/{id}/content

Serve one file straight from the store. **Member.** Images and text are
inline unless `?download=true`; everything else is an attachment. Every
response carries `Content-Security-Policy: sandbox` and `nosniff`, so a
hostile SVG or HTML file renders inert. The frontend proxies it at
`/api/files/{id}` with the session's token for what a page shows
inline; a download goes through a signed link instead.

#### Download links

A download is authorized when its link is issued (FR-167) and the link
carries that decision for five minutes (FR-169). Following a link needs
no session, which is what lets a browser or the bot fetch the bytes
straight from the API's own host instead of through the frontend
(FR-168).

| Method | Path | Description |
|---|---|---|
| `POST` | `/files/{id}/link` | A signed link to one file. **Member.** |
| `GET`  | `/files/signed/{token}` | Follow a file link. Always an attachment. No other auth. |
| `POST` | `/projects/{id}/archive/link` | A signed link to every file of the project as one `.zip` (FR-171). **Member.** |
| `GET`  | `/projects/archive/{token}` | Follow an archive link; the zip is built while it streams. No other auth. |

```json
{
  "url": "http://api.piezario.dev.lan/api/v1/files/signed/eyJ0Ijoi….Qx3…",
  "expires_at": "2026-12-21T06:15:00Z",
  "filename": "plate.3mf",
  "size_bytes": 4823311
}
```

The URL is absolute when the backend knows its public address
(`PUBLIC_API_URL`), and relative otherwise; the frontend then relays it
under `/api/signed/…`. A file link is bound to the file **and its
content hash**, an archive link to the project **and its last content
change**, so a link issued before a file was replaced does not serve
the new bytes. A link that has expired, was altered, or has gone stale
answers `410 DOWNLOAD_LINK_INVALID`.

An archive over the ceiling is refused when its link is asked for, not
after the click: `413 ARCHIVE_TOO_LARGE` (FR-175).

### 7a. Changes, Releases and Pushing

The model is in [`changes-releases-and-cli.md`](changes-releases-and-cli.md).
Only projects the server owns have changes; on any other these answer
`409 PROJECT_IS_READ_ONLY`. All of them are for a **member**, but the
purge.

| Method | Path | Description |
|---|---|---|
| `GET`   | `/projects/{id}/changes` | The history, latest first, a page at a time (`limit`, `offset`), with `head`, `released_change` and `release`. Of each change: number, description, what made it (`event`), author, channel, time, its `releases`, its `differences` (files added, changed, renamed and removed), `kept`, `purged_at`. |
| `GET`   | `/projects/{id}/changes/{n}` | One change: its files, and what changed from the one before. |
| `POST`  | `/projects/{id}/changes/{n}/open` | `{ "project_id", "change" }`: the project as that change had it. Its id works wherever a project's does (FR-341). |
| `GET`   | `/projects/{id}/changes/{n}/compare?to={m}` | The files that differ, with a unified diff for text. |
| `GET`   | `/projects/{id}/changes/{n}/content?path=…` | One file's bytes, served as `/files/{id}/content` serves them. |
| `POST`  | `/projects/{id}/changes/{n}/link?path=…` | A signed link to one file of it, followed at `/changes/signed/{token}`. |
| `POST`  | `/projects/{id}/changes/{n}/archive/link` | A signed link to the change as a `.zip`, followed at `/changes/archive/{token}`. |
| `PATCH` | `/projects/{id}/changes/{n}` | `{ "message", "kept" }` (FR-330). |
| `POST`  | `/projects/{id}/changes/{n}/restore` | `{ "paths": […] }`, or nothing for all of it: makes a new change (FR-329). |
| `GET`   | `/projects/{id}/releases` | Its releases, latest first: number, change, notes, author, time. |
| `GET`   | `/projects/{id}/release-preview?change={n}` | What a release would bring: its number, every change that goes in, and `unreleased_neighbours`. |
| `POST`  | `/catalogs/{id}/release` | Release one project or several (FR-342). |
| `GET`   | `/catalogs/{id}/tree?latest=false` | Every project the server owns with its latest change, its release and its files (path, hash, size, kind): those released, or with `latest=true` those of the latest change. What a clone or a pull compares with. |
| `POST`  | `/catalogs/{id}/blobs/missing` | `{ "hashes": […] }` → those the catalog lacks. |
| `POST`  | `/catalogs/{id}/blobs` | `{ "sha256", "size_bytes" }`: open an upload that belongs to no project; its bytes go to `PUT /uploads/{id}/content`. |
| `POST`  | `/catalogs/{id}/push` | Make a change (FR-332). |
| `POST`  | `/catalogs/{id}/purge` | Report or purge old changes (FR-331). **Owner.** |

**Every write to a project the server owns makes a change and leaves the
release as it was.** Its answer says which: `change` in the project detail
of a README, in the cost card of a price, in the `result` of an upload and
in the answer of a deleted file; `saved_change` in a slice saved into its
project. A write through the id of an older change answers
`409 OUT_OF_DATE`.

#### POST /catalogs/{id}/release

```json
{
  "notes": "Wider beak",
  "projects": [
    { "project_id": "prj1-…", "change": 17 },
    { "project_id": "prj2-…" }
  ]
}
```

Without a `change`, the latest one. **Response:** `201 Created` with each
project's `release` and `change`. All of them or none:
`409 ALREADY_RELEASED` when one is what everybody uses already, and
`410 CHANGE_PURGED` when its files are gone.

#### POST /catalogs/{id}/push

```json
{
  "project_id": "prj1-…",
  "base": 3,
  "message": "Wider beak",
  "files": [
    { "path": "duck_robot.py", "sha256": "9f2c…" },
    { "path": "front.png", "sha256": "41aa…", "renamed_from": "view_front.png" }
  ]
}
```

`files` is the project's whole list: a file left out is deleted. `base`
is the change it started from, and `"release": true` releases it in the same
step. A project that does not exist yet has no
`project_id`, but a `path` and base `0`, and is created. **Response:** `201 Created` with the change,
or `200 OK` with the latest one when nothing was different.

**Errors:** `409 OUT_OF_DATE` with `details.change`, the latest number;
`409 CONTENT_MISSING` with the hashes that were never uploaded;
`422 INVALID_PUSH` for a list that contradicts itself;
`409 PROJECT_PATH_TAKEN`, `415 EXTENSION_NOT_ALLOWED` and
`422 INVALID_UPLOAD_PATH` as anywhere else. Any error leaves the project
as it was.

#### POST /catalogs/{id}/purge

```json
{ "before": "2026-01-01", "keep_last": null, "project_id": null, "all_files": false }
```

At least one of `before` and `keep_last` is required. Without `plan` it
only reports: the changes it would purge, the bytes it would free, and a
`plan`. The same body with that `plan` does it; if the changes it covers
are not the same any more, `409 PURGE_CHANGED` and nothing is deleted.

### 8. Inventory & Cost

All of it belongs to the catalog and is shared by its members.

| Method | Path | Description |
|---|---|---|
| `GET` / `PUT` | `/catalogs/{id}/cost-settings` | The whole cost configuration (FR-129); the defaults, with `seeded: false`, until the first import or edit. |
| `GET` / `POST` | `/catalogs/{id}/filaments` | List / create (FR-113). The key defaults to the name, normalized (FR-127). |
| `PATCH` / `DELETE` | `/catalogs/{id}/filaments/{key}` | Only the fields sent change. |
| `GET` / `POST` | `/catalogs/{id}/supplies` | List (with derived unit prices) / create, with any first purchases (FR-116). |
| `GET` / `PATCH` / `DELETE` | `/catalogs/{id}/supplies/{key}` | One supply with its whole purchase history. Deleting takes its purchases and photo (FR-125). |
| `POST` | `/catalogs/{id}/supplies/{key}/purchases` | Record a purchase (FR-117). |
| `PATCH` / `DELETE` | `/purchases/{id}` | |
| `GET` / `PUT` / `DELETE` | `/catalogs/{id}/supplies/{key}/photo` | The photo inline; `PUT` takes the image as the raw body, sniffed and capped at 2 MB (FR-123), and drops the previous one (FR-124). |
| `GET` | `/catalogs/{id}/inventory/differences` | Where the last `catalog.yaml` read and the database disagree (FR-291). |
| `POST` | `/inventory-diffs/{id}/take-file` | Apply the file's side of one difference. |
| `POST` | `/inventory-diffs/{id}/keep-web` | Keep the web's value; it stays listed until the two agree. |
| `POST` | `/catalogs/{id}/inventory/import` | A hosted catalog's `catalog.yaml` as the raw body: imported while unseeded, compared after (FR-126). |
| `GET` | `/catalogs/{id}/inventory/catalog.yaml` | The repository's file with the three sections replaced by the web's values, every other key and comment kept (FR-292). |
| `GET` | `/catalogs/{id}/supplies/{key}/uses` | The projects whose `supplies:` or `packaging:` name the supply, with the quantity (FR-122). |
| `GET` | `/projects/{id}/cost` | The cost card (FR-132 – FR-144). |
| `PUT` | `/projects/{id}/pricing` | Set a markup, a discount or a target price (FR-141, FR-142). |
| `GET` | `/catalogs/{id}/pricing-differences` | Projects priced on the web differently from their README. |

Every value is a member's to change; there is no owner-only setting
here. Money travels as decimal strings (`"27.99"`), never floats.

#### GET /catalogs/{id}/inventory/differences

```json
{
  "seeded": true,
  "compared": true,
  "differences": [
    {
      "id": "dif1-…",
      "section": "filaments",
      "item_key": "pla-basic",
      "field": "price_per_kg",
      "kind": "changed",
      "file_value": 14.5,
      "web_value": 12.99,
      "kept": false
    },
    {
      "id": "dif2-…",
      "section": "supplies",
      "item_key": "glue-stick",
      "field": "",
      "kind": "only_in_web",
      "file_value": null,
      "web_value": { "name": "Glue stick", "unit": "piece", "…": "…" },
      "kept": true
    }
  ]
}
```

`kind` is `only_in_file`, `only_in_web` or `changed`; `field` is empty
for a whole item. `take-file` on an `only_in_web` item removes it from
the web. A difference keeps its id while it persists, through edits and
syncs, and is recomputed after every write, so it disappears the moment
the two agree. `compared` is false when no file has been read yet.

#### GET /projects/{id}/cost

Compute the cost card. **Member.**

**Query:** `filament_key` — price at this filament instead of the
project's preferred one; a key that names no filament (the UI sends
`-`) prices each material by the rate table.

**Response:** `200 OK`

```json
{
  "currency": "$",
  "filament_key": "pla-basic",
  "filament_options": [
    { "key": "pla-basic", "name": "PLA Basic", "material": "PLA", "price_per_kg": "12.99" }
  ],
  "groups": [
    {
      "name": "Estimate",
      "is_estimate": true,
      "file_count": 1,
      "files": [
        {
          "file_id": "f1-…",
          "rel_path": "out/plate.3mf",
          "grams": "5.1",
          "seconds": "312",
          "filament": "0.0142",
          "machine": "0.0091",
          "per_material": true,
          "materials": [{ "type": "PLA", "grams": "5.1", "rate": "12.99", "cost": "0.0142" }]
        }
      ],
      "rows": {
        "components": null,
        "filament": "0.0142",
        "machine": "0.0091",
        "supplies": "0.1421",
        "packaging": "0.04",
        "shipping": null,
        "labor": "0.0321"
      },
      "own_landed": "0.2375",
      "landed": "0.2375",
      "markup_percent": "70",
      "profit": "0.1663",
      "components_profit": "0",
      "discount_percent": null,
      "discount": "0",
      "total": "0.4038",
      "tax_percent": "8",
      "tax": "0.0323",
      "price": "0.4361",
      "effective_markup_percent": "70"
    }
  ],
  "lines": [
    { "kind": "supply", "key": "jump-ring", "name": "Jump ring", "unit": "piece",
      "quantity": "1", "unit_price": "0.1421", "line_total": "0.1421" }
  ],
  "components": [
    { "reference": "clickers/mx-clicker-keycap", "project_id": "p2-…",
      "path": "clickers/mx-clicker-keycap", "title": "MX clicker keycap",
      "cover_file_id": "f9-…", "quantity": 3, "include": ["supplies", "labor"],
      "group": "Estimate", "file_count": 1, "unit_cost": "0.0962",
      "unit_profit": "0.0481", "line_cost": "0.2886", "line_profit": "0.1443",
      "issue": null }
  ],
  "unresolved_supplies": ["kit-de-placa-de-retroiluminacion-led"],
  "rates": { "risk_level": "medium", "risk_factor": "1.3", "machine": { "…": "…" },
             "labor_per_hour": "20", "labor_minutes": "5", "labor_basis": "plate",
             "yield_units": 52, "…": "…" },
  "pricing": { "markup": "web", "discount": "none",
               "readme_markup_percent": "60", "readme_discount_percent": null,
               "editable_readme": false },
  "notes": []
}
```

Every figure is per unit and unrounded; the UI rounds. A row is `null`
when its input is missing, and the UI hides it rather than showing a
zero (FR-144). Only sliced `.3mf` files inside an output folder count
(FR-089): files directly in it are the Estimate, each subfolder its own
batch (FR-136). `unresolved_supplies` lists the lines with no price —
no such supply in the inventory, or no counted purchase (FR-119,
FR-128). `notes` may hold `NO_SLICED_OUTPUT` (never for a kit) and `BELOW_COST`.
`components` is empty unless the project is a kit; a line's `issue` is
`missing`, `cycle`, `depth`, `limit`, `no-print`, `unpriceable` or
`below-cost` (FR-099, FR-100).
`204 No Content` when there is nothing to price at all.

#### PUT /projects/{id}/pricing

`{ "markup_percent" }`, `{ "discount_percent" }`, `{ "target_price",
"group"? }` or `{ "reset": true }`, each with an optional
`filament_key` as on the card. **Member.** Answers with the repriced
card (or `204`).

A target back-solves at the shown filament and the named group (the
Estimate by default) and saves (FR-142): for a part the markup, keeping
its discount; a part that costs nothing on its own answers
`409 NOTHING_TO_PRICE`. For a kit priced above its components the first
call returns `409 PRICE_ABOVE_PARTS_NEEDS_CONFIRM` with the new price,
the extra profit and the resulting markup in `details`; repeating it
with `"confirm": true` writes it and clears the kit discount. A kit that
adds no cost of its own answers `409 KIT_ADDS_NOTHING`.

**Where it is saved.** A project whose README the server owns (hosted
catalogs, server-only projects) gets it written into the README's
frontmatter. A repository project's README is read-only on the web, so
the value goes to `projects.web_pricing` instead and overrides the
README's — a sync never overwrites it, and drops it once the README
says the same. `reset` clears it. Those projects are listed by
`GET /catalogs/{id}/pricing-differences` and on the Sync tab:

```json
[
  { "project_id": "p1-…", "path": "keychains/ysisi", "title": "Ysisi nametag",
    "field": "markup_percent", "readme_value": "60", "web_value": "143.61" }
]
```

### 9. Customizer

| Method | Path | Description |
|---|---|---|
| `GET`   | `/projects/{id}/customizer` | The form schema, defaults, `from_catalog` options and last introspection error (FR-272). **Member.** |
| `PATCH` | `/projects/{id}/customizer` | `{ "enabled": false }` (FR-280). **Member.** |
| `PUT`   | `/projects/{id}/customizer/defaults` | `{ "params": {…} }`: save these values as where the form starts, for every member. Checked as a run would be (`422 CUSTOMIZER_PARAM_INVALID`); returned as the form's `saved`. **Member.** |
| `DELETE` | `/projects/{id}/customizer/defaults` | Forget them; the form starts from the script's defaults again. **Member.** |
| `POST`  | `/projects/{id}/customizer/runs` | Start a run. **Member.** |
| `GET`   | `/projects/{id}/customizer/runs` | Recent runs with parameters, requester, channel and status. **Member.** |
| `GET`   | `/customizer-runs/{id}` | Poll one run; its files once `done`. **Member.** |
| `POST`  | `/customizer-files/{id}/link` | A short-lived signed link to one generated file. **Member.** |
| `GET`   | `/customizer-files/signed/{token}` | Follow it; counts as a download for expiry (FR-279). No session. |

#### POST /projects/{id}/customizer/runs

```json
{ "params": { "name_text": "Sofia", "font_path": "font:Lobster/Lobster-Regular", "name_style": "part" } }
```

**Response:** `202 Accepted` for a new run, or `200 OK` with the
finished run when the same parameters were already generated (FR-276).

```json
{
  "id": "run1-…",
  "status": "queued",
  "cache_hit": false,
  "position": 0
}
```

**Errors:** `422 CUSTOMIZER_PARAM_INVALID` with the field and reason
(FR-273), `409 CUSTOMIZER_DISABLED`, `409 CUSTOMIZER_UNAVAILABLE` when
introspection failed, `422 CUSTOMIZER_INPUT_MISSING` when a declared
input has no file (FR-274).

Values are keyed by field `name`. Fields the README gives a `defaults:`
entry are filled in when not sent, so a caller without the form gets
what the form starts from; unknown names are ignored. A font or icon is
sent as the id the form lists, never as a path. Argv follows the form's
field order, so the same values in any order are the same run.

A finished run lists its files (`id`, `rel_path`, `size_bytes`); a
download link comes from `/customizer-files/{id}/link`. A `failed` run
carries `error` (the script's last line) and `log_tail`. An `expired`
run keeps its `params` and lists no files.

### 9a. Slicing, Lab & Printers (Phase 5)

| Method | Path | Purpose |
|---|---|---|
| `GET`   | `/catalogs/{id}/slicer-presets` | Presets by family and kind, with their resolved facts or error (FR-299). **Member.** |
| `POST`  | `/slices` | `{ "file": …, "family", "machine", "process", "filaments": [...], "spools": [...], "plate" }`: start a slice (FR-300 – FR-302). **Member.** |
| `GET`   | `/slices/{id}` | Poll; its result files and slice summary once `done`. **Member.** |
| `GET`   | `/catalogs/{id}/slices` | Recent slices, for the Lab's landing page (FR-304). **Member.** |
| `POST`  | `/slices/{id}/save` | Save the result into its project (FR-307). **Member.** |
| `GET`   | `/admin/slicers` | Families, installed versions, the active one, newer upstream releases (FR-318, FR-319). **Admin.** |
| `POST`  | `/admin/slicers/{family}/versions` | `{ "version" }` or `{ "url" }`: install and test a release. **Admin.** |
| `POST`  | `/admin/slicer-versions/{id}/activate` | Activate it (rolling back is activating an older one). **Admin.** |
| `DELETE` | `/admin/slicer-versions/{id}` | Remove a version nothing refers to. **Admin.** |
| `GET`   | `/catalogs/{id}/printers/discovered` | Printers the bridge sees that are not added yet (FR-309). **Owner.** |
| `POST`  | `/catalogs/{id}/printers` | Add a printer; credentials write-only (FR-310). **Owner.** |
| `PATCH` / `DELETE` | `/printers/{id}` | Edit or remove it. **Owner.** |
| `GET`   | `/catalogs/{id}/printers` | Printers with live status (FR-311). **Member.** |
| `POST`  | `/printers/{id}/jobs` | `{ "slice": …, "plate", "slot_mapping" }`: queue a print, after the model, nozzle and filament checks (FR-312). **Member.** |
| `POST`  | `/printers/{id}/bed-clear` | Confirm the bed is clear (FR-313). **Member.** |
| `POST`  | `/print-jobs/{id}/pause` · `/resume` · `/cancel` | Control the current print (FR-314). **Member.** |
| `PATCH` / `DELETE` | `/print-jobs/{id}` | Reorder or remove a queued job. **Member.** |
| `GET`   | `/printers/{id}/history` · `/projects/{id}/prints` | Print history (FR-316). **Member.** |

### 10. Fonts & Icons

A catalog's `fonts/` and `icons/` trees come from two places: a sync
imports the repository's (FR-297), and members add files directly on the
server in either kind of catalog (FR-296). Every file carries `origin`:
`github` or `upload`. Only uploads can be removed here.

| Method | Path | Description |
|---|---|---|
| `GET`    | `/catalogs/{id}/fonts` | Every font with `family`, `style`, `format`, `css_id`, `categories` (single-font folders flattened, FR-105) and its folder's `license`. **Member.** |
| `GET`    | `/catalogs/{id}/icons` | Every icon, and every folder with its README's `description`, `tags`, `source`, `license` (FR-108). **Member.** |
| `POST`   | `/catalogs/{id}/assets/{fonts\|icons}?path=social/x.svg` | Add one file; the body is its bytes. `replace=true` replaces a file added on the server. Returns `{ asset, outcome }`, `outcome` being `created`, `replaced` or `unchanged`. **Member.** |
| `DELETE` | `/assets/{id}` | Remove a file added on the server. **Member.** |
| `GET`    | `/assets/{id}/content` | The bytes, inline, for `@font-face` and `<img>` (FR-106). **Member.** |
| `GET`    | `/icons/search?term=&start=` | One page of svgapi.com's public-domain library (FR-109). The API key (`SVGAPI_KEY`) stays on the server. |
| `POST`   | `/catalogs/{id}/icons/import` | `{ "url": "https://cdn.svgapi.com/…", "folder": "social" }`: download from that CDN only and save under a new name, never overwriting (FR-110). **Member.** |

The fonts tree keeps `.ttf`, `.otf`, `.woff`, `.woff2` and `LICENSE`
files; the icons tree keeps `.svg`, a folder's `README.md` and
`LICENSE` files. A font must start with a font's magic number and an SVG
must contain `<svg` (FR-298). Content is served with
`Content-Security-Policy: default-src 'none'`, so a script inside an
SVG cannot run even when the file is opened directly.

**Errors:** `409 ASSET_EXISTS` (different content at that path; resend
with `replace=true`), `409 ASSET_FROM_REPOSITORY` (the repository owns
it), `415 ASSET_TYPE_NOT_ALLOWED`, `422 ASSET_CONTENT_INVALID`,
`422 INVALID_UPLOAD_PATH`, `413 FILE_TOO_LARGE` (20 MB for a font, 2 MB
for anything else), `502 ICON_SOURCE_FAILED`.

### 11. System

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness and database reachability. No auth. |
| `GET` | `/version` | Build info. |

---

## Error Codes

| Code | HTTP | Description |
|---|---|---|
| `VALIDATION_ERROR` | 422 | Request validation failed; `details.errors` lists `{ field, message, type }` |
| `WEAK_PASSWORD` | 400 | Fails the password policy (FR-002) |
| `INVALID_CREDENTIALS` | 401 | Bad username/email or password |
| `INVALID_TOKEN` | 401 | Missing, malformed, expired or revoked JWT or API token |
| `INACTIVE_USER` | 403 | Account deactivated |
| `ADMIN_REQUIRED` | 403 | Account administration by a non-admin |
| `WRONG_PASSWORD` | 400 | Current password wrong on a password change |
| `USER_NOT_FOUND` | 404 | |
| `USERNAME_TAKEN` | 409 | |
| `EMAIL_TAKEN` | 409 | |
| `LOCKOUT_PROTECTION` | 403 | Would leave no active admin (FR-015) |
| `CATALOG_NOT_FOUND` | 404 | Missing **or** the caller is not a member (FR-170) |
| `CATALOG_SLUG_TAKEN` | 409 | |
| `HANDLE_RESERVED` | 422 | A username or catalog slug that is an application route or system word |
| `NOT_CATALOG_OWNER` | 403 | Owner-only action attempted by an editor |
| `LAST_OWNER` | 409 | Would leave the catalog with no owner (FR-028) |
| `ALREADY_MEMBER` | 409 | |
| `MEMBER_NOT_FOUND` | 404 | The user is not a member of the catalog |
| `CATALOG_IS_READ_ONLY` | 409 | GitHub-backed text edited in the UI (FR-043) |
| `NOT_A_GITHUB_CATALOG` | 409 | Sync requested on a hosted catalog |
| `REPO_URL_INVALID` | 422 | |
| `REPO_UNREACHABLE` | 404 | Clone failed at the network level |
| `SOURCE_TOKEN_REQUIRED` | 403 | Private repository and no token (FR-204) |
| `SOURCE_TOKEN_INVALID` | 403 | Token expired, revoked or lacks access (FR-208) |
| `BRANCH_NOT_FOUND` | 422 | The repository has no such branch |
| `CLONE_TOO_LARGE` | 422 | The clone passed the size cap (NFR-010) |
| `CLONE_TIMEOUT` | 422 | The clone passed the time cap (NFR-010) |
| `SOURCE_NOT_LINKED` | 409 | Sync requested before a repository is linked |
| `SYNC_ALREADY_RUNNING` | 409 | |
| `SYNC_CHANGE_NOT_FOUND` | 404 | Already resolved, or not in the caller's catalogs |
| `PROJECT_NOT_FOUND` | 404 | |
| `PROJECT_REFERENCED_BY_KIT` | 409 | Delete blocked (FR-080) |
| `PROJECT_IS_READ_ONLY` | 409 | Its text comes from the repository (FR-043) |
| `ASSET_NOT_FOUND` | 404 | |
| `ASSET_EXISTS` | 409 | A different font or icon is at that path |
| `ASSET_FROM_REPOSITORY` | 409 | The repository owns that font or icon |
| `ASSET_TYPE_NOT_ALLOWED` | 415 | Not a file the fonts or icons tree keeps |
| `ASSET_CONTENT_INVALID` | 422 | The bytes are not what the name says (FR-298) |
| `ICON_SOURCE_FAILED` | 502 | The online icon library could not be used |
| `INVALID_PROJECT_PATH` | 422 | Not a folder path the walker would produce |
| `PROJECT_PATH_TAKEN` | 409 | `details.conflicts_with`: the project it collides with |
| `INVALID_FRONTMATTER` | 422 | The README's other fields are not a YAML mapping |
| `PRICE_ABOVE_PARTS_NEEDS_CONFIRM` | 409 | Kit target above its components (FR-142) |
| `FILE_NOT_FOUND` | 404 | |
| `FILE_TOO_LARGE` | 413 | Over the per-file cap |
| `EXTENSION_NOT_ALLOWED` | 415 | |
| `ARCHIVE_UNSAFE` | 422 | Traversal, symlink or decompression bomb |
| `INVALID_UPLOAD_PATH` | 422 | A file or folder name that is not a plain relative path |
| `UPLOAD_OFFSET_MISMATCH` | 409 | The chunk does not continue the upload; `details.received_bytes` |
| `UPLOAD_NOT_RECEIVING` | 409 | The upload is complete, processing or cancelled |
| `FILE_NOT_DELETABLE` | 409 | A repository file; remove it in git |
| `UPLOAD_CORRUPTED` | 422 | The bytes that arrived do not match the announced sha256 |
| `DOWNLOAD_LINK_INVALID` | 410 | Expired, altered, or the file has changed since |
| `ARCHIVE_TOO_LARGE` | 413 | Over the per-archive size or file-count ceiling |
| `INVENTORY_ITEM_NOT_FOUND` | 404 | No such filament, supply, purchase or photo |
| `INVENTORY_KEY_EXISTS` | 409 | Another live item has that identifier |
| `INVENTORY_KEY_INVALID` | 422 | Nothing left of the identifier once normalized (FR-127) |
| `PURCHASE_URL_INVALID` | 422 | Not an `http`/`https` link (FR-120) |
| `SUPPLY_PHOTO_INVALID` | 415 | Not a PNG, JPEG, WebP or GIF by its bytes (FR-123) |
| `INVENTORY_FILE_INVALID` | 422 | An uploaded `catalog.yaml` that cannot be read |
| `NOT_A_HOSTED_CATALOG` | 409 | A GitHub catalog reads `catalog.yaml` by syncing |
| `INVENTORY_DIFF_NOT_FOUND` | 404 | The difference is already settled |
| `CUSTOMIZER_PARAM_INVALID` | 422 | (FR-273) |
| `CUSTOMIZER_DISABLED` | 409 | (FR-280) |
| `CUSTOMIZER_UNAVAILABLE` | 409 | Introspection failed; `details.error` says why |
| `CUSTOMIZER_INPUT_MISSING` | 422 | (FR-274) |
| `TOKEN_NOT_ALLOWED` | 403 | An API token on a route that takes a session only (FR-339) |
| `OUT_OF_DATE` | 409 | The project moved on since what was read or pushed from; `details.change` |
| `CONTENT_MISSING` | 409 | A push names bytes the catalog does not have; `details.hashes` |
| `INVALID_PUSH` | 422 | A file listed twice, or neither a project nor a new path |
| `CHANGE_NOT_FOUND` | 404 | |
| `ALREADY_RELEASED` | 409 | That change is the latest release already |
| `TOKEN_NOT_FOUND` | 404 | Not one of the caller's, or revoked already |
| `CHANGE_PURGED` | 410 | The change, or that file of it, was purged |
| `PURGE_CHANGED` | 409 | What the purge would touch is not what was reported |
| `RATE_LIMITED` | 429 | |
| `INTERNAL_SERVER_ERROR` | 500 | |

## Rate Limiting

Only `POST /auth/login` is limited: 10/minute per IP (NFR-012). The
customizer is limited by its queue, not by a rate.

## Data Validation Rules

**Handles.** Usernames and catalog slugs are one namespace, because
both may be served at `/{name}` (a catalog now, a member page later).
A handle is 3–50 characters of lowercase letters and digits, with
single `-` or `_` separators that are never at either end or doubled
(`^[a-z0-9]+(?:[-_][a-z0-9]+)*$`). It must not be on the reserved list
in `app/handles.py` — application routes and system words — and must
not be used by any user (deactivated ones included) or any live
catalog. Inventory keys are
normalized to lower-kebab on write (FR-127).

**Paths.** A project path is `/`-joined segments, each 1–100 characters,
with no `.` or `..` segment and no leading slash. File paths may contain
spaces and `+` and are encoded per segment (FR-094).

**Quantities.** Component quantities are integers ≥ 1. Supply-line
quantities are decimals > 0. `yield` is an integer ≥ 1. Percentages are
decimals ≥ 0 and are not capped — a 300% markup is legitimate.

**URLs.** `source_url` and purchase URLs must be absolute `http(s)`.

---

## API Usage Examples

### An order with a name on it

A customer orders the pencil with "Sofia" on the storefront. A member
generates and downloads the file:

```http
POST /api/v1/projects/prj1-…/customizer/runs
{ "params": { "name_text": "Sofia", "name_style": "part" } }

→ 202 { "id": "run7-…", "status": "queued", "cache_hit": false }

GET /api/v1/customizer-runs/run7-…
→ 200 {
    "status": "done",
    "files": [
      { "rel_path": "pencil-name.3mf", "size_bytes": 4831022,
        "download_url": "/api/v1/files/fil42-…/download" }
    ],
    "cost_estimate": { "price": 7.85, "estimated": true }
  }
```

### Recording a purchase from the bot

The MCP server's `record_purchase` tool, called with an API token:

```http
POST /api/v1/catalogs/cat1-…/supplies/argolla-25mm/purchases
Authorization: Bearer pz_4f2a9c…
{ "package_price": 85, "package_quantity": 100, "purchased_on": "2026-12-20" }

→ 201 { "id": "pur9-…", "supply_unit_price": 0.83, … }
```

The audit entry records channel `mcp` (FR-186).

### Linking the catalog repository

```http
POST /api/v1/catalogs
{ "slug": "piezas", "name": "Piezas", "source_type": "github" }

PUT /api/v1/catalogs/cat1-…/source
{ "repo_url": "https://github.com/owner/3d-catalog", "branch": "main",
  "token": "github_pat_…", "sync_interval_minutes": 60 }

POST /api/v1/catalogs/cat1-…/inventory/import    (multipart: catalog.yaml)
POST /api/v1/catalogs/cat1-…/sync
```

Then upload each project's printable files with
`POST /projects/{id}/uploads`.
