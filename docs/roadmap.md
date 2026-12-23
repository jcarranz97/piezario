# Project Roadmap

Piezario's hosted version is an internal tool: the people who run the
catalog use it to find and download printable files, price prints, and
generate customized variants. Customers order elsewhere and never see
it. The ordering below follows that use — a catalog you can open and
download from first, then prices, then generation, then slicing and
printing, then the bot.

Requirements are numbered in [`requirements.md`](requirements.md) and
cited here as `FR-NNN`. The schema they imply is in
[`architecture/database-schema.md`](architecture/database-schema.md).

```mermaid
flowchart LR
    P0["Phase 0<br/>Design and Scaffold"]
    P1["Phase 1<br/>Accounts, Catalogs, Deploy"]
    P2["Phase 2<br/>Catalog Import"]
    P3["Phase 3<br/>Inventory and Cost"]
    P4["Phase 4<br/>Customizer"]
    P5["Phase 5<br/>Slicing, Lab, Printing"]
    P6["Phase 6<br/>MCP Server"]
    P7["Phase 7<br/>Polish"]
    P8["Phase 8<br/>Production"]
    P9["Phase 9<br/>Versions and pz"]

    P0 --> P1 --> P2
    P2 --> P3 --> P5
    P2 --> P4 --> P5
    P5 --> P6
    P6 --> P7
    P6 --> P8
    P5 --> P9
    P9 -. "tokens" .-> P6

    classDef done fill:#475569,stroke:#334155,color:#fff
    classDef now fill:#c2410c,stroke:#9a3412,color:#fff
    classDef core fill:#166534,stroke:#14532d,color:#fff
    class P0,P1 done
    class P2 now
    class P3,P4 core
```

Phases 3 and 4 depend only on Phase 2 and can run in either order.
Slicing comes after both: it prices with Phase 3's rates and slices what
Phase 4 generates. The MCP server comes after slicing, because its
useful tools are prices, customizer runs and printer status. Production needs the MCP server, because remote use
goes through the bot, but not the polish. Versions and `pz` need neither;
they come before the MCP server, and leave it the API tokens it needs.

## Guiding Constraints

- **Members only.** Every page and every endpoint requires an account,
  and catalog membership is the only access rule. Nothing is designed
  for, or defended against, strangers.
- **The catalog owns the business.** Projects, inventory, rates and
  generated files belong to the catalog; every member sees the same
  prices.
- **Printable files are uploaded, never read from git.** A GitHub
  repository carries READMEs, scripts and `catalog.yaml`; the platform
  stores the `.3mf` and `.stl` files.
- **Local network only.** The web app, API and MCP server are reachable
  from the local network. Remote use goes through the bot.
- **The desktop app keeps working throughout**, unchanged and unconnected.

## Phase 0: Design & Scaffold ✅

Goal: agree on the design before writing code.

- [x] `docs/` scaffold — MkDocs Material, nav, theme, stylesheet
- [x] Requirements, roadmap and architecture documents
- [x] Repository layout decision — `backend/`, `frontend/`,
      `mcp-server/` and `helm/` as new siblings; `web/` and `desktop/`
      untouched ([`architecture/repository-layout.md`](architecture/repository-layout.md))
- [x] Scope cut to an internal tool: no buyers, entitlements, public
      pages or social features (requirements §8)
- [x] Review and sign-off on the entity model, especially catalog
      membership and catalog-owned inventory
- [x] `backend/`, `frontend/` and `mcp-server/` scaffolds, Dockerfiles,
      compose file
- [x] CI: Ruff, Pyright, pytest, `tsc --noEmit`, frontend build — path
      filtered so `web/` and `desktop/` jobs stay independent
- [x] Alembic initialization + `0001_initial_users_audit_log`
- [x] Helm chart and the development deployment at
      `piezario-dev.dev.lan` (`scripts/deploy.sh dev`)

## Phase 1: Accounts, Catalogs & Deploy ✅

Goal: members can log in at `piezario-dev.dev.lan`, create a catalog
and see each other in it. Deploying this early means every later phase
ships to the cluster as it lands.

### Backend

- [x] `POST /auth/login`, `GET /auth/me`, `PUT /auth/me/password` — JWT
      in an httpOnly cookie, Argon2ID (FR-002 – FR-006)
- [x] Default admin bootstrap from env (FR-009)
- [x] Admin: create users, reset passwords, deactivate, change roles;
      last-admin guard (FR-010, FR-013 – FR-015, FR-282, FR-283)
- [x] Catalog CRUD and membership — owner / editor (FR-021 – FR-028)
- [x] The single membership gate every read and write goes through
      (FR-016, FR-170)
- [x] Audit log (FR-186) — every Phase 1 mutation records to it, and
      members see their catalog's recent activity

### Frontend

- [x] `/login`, `/logout`, `/settings/account`
- [x] Catalog list and `/{catalog}` shell, empty state; members page
- [x] Admin users page
- [x] ES/EN dictionaries wired from the start (FR-201, NFR-020)

### Deploy

- [x] Helm chart in `helm/piezario`, modelled on colony's: backend,
      frontend, MCP, PostgreSQL, Traefik ingress
      ([`architecture/deployment.md`](architecture/deployment.md)); the
      worker and file-store PVC join in Phase 2
- [x] Images pushed to Harbor by `scripts/deploy.sh`
- [x] Secrets created out of band; refuse default secrets (NFR-013)

## Phase 2: Catalog Import ✅

Goal: point the platform at the catalog repository, upload the printable
files, and browse and download them.

### The importer

- [x] The core invariant, implemented **once**: a folder with no
      non-output subfolders is a project (§3.4)
- [x] `exclude` / `output_dirs` pattern matching, including the
      dot-prefix rule and the path-vs-name distinction (FR-032)
- [x] `catalog.yaml` parsing with fallback-to-defaults (FR-048)
- [x] Frontmatter parsing: every field, plus legacy singular spellings
      and `packaging_cost` (FR-067, FR-069)
- [x] Unknown-key preservation (FR-074)
- [x] Derivation rules: title, description, cover, categories, kinds,
      capabilities (FR-063 – FR-066, FR-076, FR-081)
- [x] `.3mf` slice-summary extraction as a background job (FR-087,
      NFR-003)
- [x] Content-hash dedupe on stored files (FR-084)
- [x] **Shared invariant fixture corpus** — pathological trees plus the
      expected projects and categories, run in CI against the backend
      importer **and** `web/lib/catalog.ts` **and**
      `web/scripts/thumbnail.py`, so the three cannot drift apart
      ([repository layout](architecture/repository-layout.md#the-invariant-problem))

### Uploads

- [x] Resumable, chunked multi-file upload into a project, and `.zip`
      expansion into it (FR-052, FR-054)
- [x] Archive hardening: traversal, absolute paths, symlinks, bombs
      (NFR-009)
- [x] Extension allowlist and per-file cap (FR-060)
- [x] Attaching uploaded files to a project of a GitHub-backed catalog
      (FR-050); capabilities and cover recomputed from every file

### GitHub sync

- [x] Link a repo, public or with a fine-grained read-only token stored
      encrypted (FR-039, FR-204, FR-205, FR-213)
- [x] Clone at a ref with size and time caps (FR-040, NFR-010)
- [x] Sync records: commit SHA, outcome, per-project diff (FR-041)
- [x] Manual sync + scheduled sync (FR-042)
- [x] Move detection by content hash, ambiguous matches held as suspected
      moves (FR-220, FR-221)
- [x] Sync review surface (FR-223)
- [x] Failed sync leaves prior state intact; expired token reported
      plainly (FR-044, FR-208, NFR-017)
- [x] Removed-project detection without deletion (FR-045)
- [x] Projects with no printable files counted on every sync (FR-046)

### Downloads and pages

- [x] Signed, short-lived download URLs; project archive (FR-167 –
      FR-171, FR-175)
- [x] Catalog grid: cover, categories, capability filter, tag filter,
      search (FR-030, FR-031, FR-078)
- [x] Project detail: README, facts, files grouped by kind, gallery
      (FR-083, FR-198)
- [x] Upload UI with progress; sync status panel with the last error in
      plain language (NFR-015)
- [x] Fonts and icons tabs, including the online icon search (FR-103 –
      FR-112)
- [x] Fonts and icons imported by a sync and added on the server, in
      either kind of catalog (FR-296 – FR-298)

### Backups

- [x] Scheduled PostgreSQL dump and file-store copy off the node, with a
      tested restore (NFR-024): an rclone remote of any kind, encrypted
      with `crypt`, run and restored by `scripts/backup.sh`

### Server-only projects

- [x] Create a project in a GitHub-backed catalog that lives only on the
      server; edit its README and frontmatter, add images, rename, move,
      delete (FR-293, FR-055)
- [x] Download it as a folder to commit (FR-294)
- [x] A sync adopts it when its folder appears in the repository, keeping
      its URL and uploads, and reports a README that differs (FR-295)
- [x] Never marked removed by a sync (FR-045)
- [x] The same editing for hosted catalogs (FR-055)

## Phase 3: Inventory & Cost Model 📅

Goal: the desktop app's pricing, on the web, shared by the catalog's
members.

- [x] Catalog cost settings (FR-129 – FR-131)
- [x] Filaments and colors (FR-113 – FR-115)
- [x] Supplies with purchase history and the quantity-weighted derived
      unit price (FR-116 – FR-121, FR-123 – FR-125)
- [x] Import `filaments:`, `supplies:` and `cost:` on the first sync
      that finds them; from then on the database owns them and members
      edit them on the web without touching the repository (FR-121,
      FR-126)
- [x] Differences between the repository's `catalog.yaml` and the
      database listed on the Sync tab after every sync, each with *take
      from the file* or *keep the web's value* (FR-291)
- [x] Download a `catalog.yaml` carrying the web's values, comments and
      other keys preserved, to commit when there is time (FR-292)
- [x] A supply's page lists the projects that use it, from their
      supply and packaging lines (FR-122)
- [x] Per-file costing: per-material filament pricing, machine rate,
      risk buffer, yield division (FR-132 – FR-135)
- [x] Output-group batching — Estimate vs named batches (FR-136)
- [x] Project supply and packaging lines priced from the inventory;
      lines it cannot price listed by name (FR-128)
- [x] Kits: component resolution by ID, include-sets, cycle/depth/count
      caps, per-line explanatory notes (FR-095 – FR-102)
- [x] Landed → profit → discount → tax, in that order (FR-137 –
      FR-140)
- [x] Per-project markup, discount and shipping overrides (FR-141)
- [x] Back-solved price for a part, saved to the README the server owns
      or kept on the web for a repository project and listed on the Sync
      tab until the README agrees (FR-142)
- [x] Back-solved price for a kit: discount below the parts and kit
      markup above them, with confirmation (FR-142)
- [x] Expandable per-row breakdowns; missing inputs hide their rows
      (FR-143, FR-144)
- [x] Blended kit markup (FR-146)

## Phase 4: Customizer ✅

Goal: fill a form on a parametric project and download the variant,
generated on the server. Design:
[`architecture/customizer.md`](architecture/customizer.md).

- [x] Sandbox runner: separate container, unprivileged, read-only, no
      network, CPU / memory / time caps (NFR-011)
- [x] Runtime images `cad-py312` and `freecad`, with pinned libraries
      (FR-275)
- [x] Introspection at sync and upload; schema stored on the project
      (FR-272)
- [x] `customize.inputs` resolution, including another project's
      uploaded file; missing inputs reported at sync (FR-274)
- [x] Port `toArgv`: schema validation, `from_catalog` ids (FR-273)
- [x] Run queue, polling, cache by key (FR-276, FR-277)
- [x] Generated files under their run, expiry (FR-278, FR-279)
- [x] Customizer form on the project page, ported from
      `web/components/model/customizer.tsx`, with the 3MF preview
- [x] Disable switch and run history (FR-280)
- [x] Saved form values per project, offered after a generation

## Phase 5: Slicing, Lab & Printing ✅

Goal: open any printable file — synced, uploaded or just generated — in
the browser, slice it on the server with the catalog's own presets, see
exactly how it will print, and send it to a printer in the house. No
slicer installed anywhere. Design:
[`architecture/slicing-and-printing.md`](architecture/slicing-and-printing.md).

Slicing:

- [x] Spike: Snapmaker Orca slicing headless in a container, resolving
      `inherits` against its vendor profiles, exporting `.gcode.3mf`
- [x] Multi-filament files: a filament per slot, the ones a process
      prints with, and the prime tower
- [x] The same spike for Bambu Studio; OrcaSlicer dropped, as nothing
      in the house needs it
- [x] `slicer-base` image; versions unpacked into the file store
      (FR-301, FR-318)
- [x] **Admin → Slicers**: install from upstream releases, checksum,
      reference-slice test, activate, roll back, remove (FR-319)
- [x] Snapmaker Orca 2.4.3 (2.3.5 crashes on files with plates) and
      Bambu Studio 2.9.2.65 as the first versions
- [x] `profiles_dir` import and preset resolution, with errors for
      presets whose parent is missing (FR-299)
- [x] Slice jobs: queue, cache, result storage, expiry (FR-302, FR-308)
- [x] "Save to project" (FR-307), and a price guessed from the Lab's
      slices until one is saved (FR-322)
- [x] Slice summary and filament + machine cost from the result
      (FR-303)
- [x] Default presets from the file's own settings (FR-300)
- [x] Each catalog chooses the slicer presets it offers
- [x] Saved slicing defaults, per project and per catalog (FR-300)
- [x] A project's `profiles:` (FR-300)

Lab:

- [x] Our own three.js renderer (extrusions as instanced beads), no
      viewer library; permissive licences only (NFR-029)
- [x] Measured on the largest G-code in the catalog and on 110 MB
      (NFR-027)
- [x] **Lab** tab, file picker, recent slices, and **Open in the Lab**
      on project and generated files (FR-304)
- [x] Plate switcher and options panel with slot-to-filament mapping
      (FR-300)
- [x] A spool from the inventory for each slot (FR-300)
- [x] G-code preview: layers, moves, colour by feature or filament,
      per-filament totals (FR-305)
- [x] Playback, colour by speed, travel, retractions and filament
      changes, time and grams by line type (FR-305)
- [x] Change process settings in the Lab, from the file, per project or
      per slice (FR-321)

Printers:

The Snapmaker U1 only; Bambu Lab printers are in Phase 7.

- [x] The U1's Moonraker API on the LAN: status, toolheads, sending,
      starting with a toolhead for each filament
- [x] Printer bridge: one Deployment, a probe of the local subnet, and a
      network policy that keeps everything else off it (FR-309, NFR-025)
- [x] Add printers, found or by address, and remove them; credentials
      encrypted (FR-310, NFR-026)
- [x] Live status; **Printers** tab (FR-311, NFR-028)
- [x] Send to print from the Lab with model, nozzle, material and bed
      temperature checks (FR-312)
- [x] Per-printer queue with the bed-clear gate; pause, resume, cancel,
      reorder (FR-313, FR-314)
- [x] What members ask of a printer, and each start, audited (FR-315)
- [x] Print history per printer and per project, with the real time
      (FR-316)
- [x] A picture of each print, and the way back to its slice (FR-311)
- [x] Watch a Snapmaker U1 through its camera (FR-320)

## Phase 6: MCP Server 📅

Goal: the bot can answer "what does the pencil with a name cost" and
"make one that says Sofia" from outside the house. Design:
[`architecture/mcp-server.md`](architecture/mcp-server.md).

- [x] Personal API tokens (FR-285, FR-286): came with
      [Phase 9](#phase-9-changes-releases-and-pz)
- [ ] `mcp-server/` over streamable HTTP, a thin client of the backend
      API (FR-284)
- [ ] Read tools: catalogs, search, project, cost card, inventory,
      customizer form (FR-287)
- [ ] Write tools: record a purchase, set a filament price, set a target
      price, start and poll a customizer run — audited as MCP (FR-288,
      FR-289)
- [ ] Printer status, queues and slice results as read tools; no
      print control from the bot (FR-317)
- [ ] Compact textual results; signed links for files (FR-290)
- [ ] Wire the bot to the in-cluster service, with a network policy that
      lets it reach the MCP server and nothing else (IR-006)

## Phase 7: Polish 💫

- [ ] S3-compatible storage backend (MinIO) if the disk volume becomes
      limiting (§5)
- [ ] Cross-catalog kits, if a second catalog ever appears
- [ ] Rename a printer and change its address or key from the page; the
      API already takes it (FR-310)
- [ ] Warn when a loaded filament's colour differs from its slot's; it is
      shown, not said (FR-312)
- [x] Bambu Lab printers: found on the network, added with their access
      code, and watched over MQTT (FR-309 – FR-311)
- [x] Bambu Lab printers: sending over FTPS, with the AMS mapping, and
      their camera (FR-312 – FR-314, FR-320)
- [ ] Bambu Lab printers: printing from the spool holder, without an AMS
- [ ] Deduct a finished print's grams from the spools it used
- [ ] Editing slicer presets in the browser, written back as uploads

## Phase 8: Production 🚧

Goal: the real catalog moves off the desktop app onto
`piezario.dev.lan`. It has been
running, empty, since December 2026; `piezario-dev` is for trying things
and its data is disposable.

- [x] `values-prod.yaml`: namespace `piezario`, release `piezario`,
      hosts `piezario.dev.lan`, `api.…` and `mcp.…`
- [ ] The production Secret, created out of band, and DNS records for
      the three hosts
- [x] Deployed only from `main` (`scripts/deploy.sh prod`)
- [ ] Backups running and one restore rehearsed before real data goes
      in (NFR-024)
- [ ] The catalog imported, every project's files uploaded, and the
      inventory and rates imported from `catalog.yaml`; prices checked
      against the desktop app for a sample of projects
- [ ] The bot pointed at the production MCP server
- [ ] The desktop app kept as a read-only fallback until the hosted
      prices and files have been trusted for a while

## Phase 9: Changes, releases and pz 🚧

Goal: work on the catalog in a normal folder, run `pz push -m "wider
beak"`, try that change in Piezario without anybody else getting it, and
release it when it is right, with the way back to every one before it.
Design:
[`architecture/changes-releases-and-cli.md`](architecture/changes-releases-and-cli.md).

The order is part of the design: history first, because it is useful by
itself and everything else writes to it; deleting last, because it is the
only part that cannot be undone.

Design:

- [x] The model, the protocol and the tool, in these documents

History:

- [x] Whatever alters a project's files makes a change, wherever it
      comes from (FR-326, FR-327)
- [x] The first change of every existing project, from what it holds
- [x] What a change needs is never deleted by an expiry
- [x] **Changes and releases** from the project page: who, when, from where, what
      changed; read, compare and download (FR-328)
- [x] Go back to a change, whole or one file (FR-329)
- [x] Edit a description; mark a change to keep (FR-330)

Releases:

- [x] A change reaches the others only when somebody releases it; a new
      project stays out of the grid until then (FR-340)
- [x] Pick any change and use it in full: form, price, Lab, printing
      (FR-341)
- [x] Release with notes, seeing what goes in; several projects at once;
      an older change, to take a release back (FR-342)
- [x] What was generated, sliced and printed while trying comes along
- [x] Each file shows the change that last altered it (FR-343)

Tokens and pushing:

- [x] Personal API tokens: create, list, revoke, hashed; what they may
      not do (FR-285, FR-286, FR-339)
- [x] Send only the bytes the catalog lacks, resumable (FR-333)
- [x] Push a change in one step, refused when out of date (FR-332)
- [x] Deletions and renames recorded as such (FR-334)

The tool:

- [x] `cli/`: `login`, `clone`, `list`, `get`, `new` (FR-335)
- [x] `status`, `diff`, `push`, `pull`, `mv`, `rm`, `revert`, `log`,
      `restore`, `release` (FR-335, FR-336, FR-342)
- [x] `.pzignore` (FR-337)
- [x] `--json`, `--dry-run`, exit codes, and a guide for agents (FR-338)
- [x] Checked in CI, and installed by a script
- [x] Every command tried on the development catalog, from a clean clone

In use:

- [ ] The production catalog cloned, and a first real push

Freeing space:

- [x] Purge old changes, by date or by number, from the web and from
      `pz`, with a report first (FR-331)
- [ ] Used on production only once it has backups (Phase 8)

---

**Legend:**

- ✅ Completed
- 🚧 In Progress
- 📅 Planned
- 💫 Polish Phase
