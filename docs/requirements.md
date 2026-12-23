# Software Requirements Specification

## 1. Introduction

### 1.1 Purpose

This document specifies the hosted version of **Piezario**: an internal
web tool for the people who run a 3D-printing catalog. It defines what
the platform must do, for whom, and under which constraints. Every
requirement carries a stable identifier (`FR-NNN`, `NFR-NNN`, `IR-NNN`)
that the architecture documents cite back.

Identifiers are allocated from one flat sequence per prefix and are
**never renumbered**. A new requirement takes the next free number and
is then filed into the topically correct section, so section numbering
is not contiguous. Requirements withdrawn when the platform stopped
serving customers, or later found unnecessary, are listed in §8 rather
than reused.

### 1.2 Scope

Piezario holds **catalogs of projects** and the inventory and prices of
the business that prints them. It is used only by that business's own
members — a few people, each with their own account, maintaining the
same catalog. It does four jobs:

- **Find and download** a project's printable files.
- **Price** a print from its sliced geometry, its supplies and the
  business's own rates.
- **Generate** a customized variant from a project's generator script —
  a name on a part, a size on a box.
- **Slice and print** any of those files on the server with the
  catalog's own slicer presets, preview the G-code in the browser, and
  queue it on a printer in the house (§3.15, §3.16).

A member works on it in the browser, or from a terminal with **`pz`**,
which clones a catalog into a folder and pushes changes back as numbered
versions (§3.17).

Customers never use Piezario. They order and pay on a separate
storefront; Piezario is where the order is then fulfilled. There are
therefore no buyers, no paid access, no public pages and no social
features, and nothing in the design exists to defend against strangers.

A **project** is one buildable thing. Most of the time that is a single
printable part — a keychain, a stamp, a lithophane — but it may also be
a whole build combining printed parts, purchased hardware, electronics
and firmware. What a project *is* stays derived from what it contains
(§3.5): its capability badges from the kinds of files present, its
printed cost from its sliced geometry, and its non-printed parts from
its supply lines.

!!! note "Naming"
    "Piezario" and the word "project" are provisional. Entities are
    `Catalog`, `Project`, `ProjectFile`, never `Model3D` or `Print`, so
    renaming the product does not require renaming the schema.

Outside the local network, the catalog is reached through a chat bot
that talks to
Piezario's **MCP server** on the local network (§3.14). The web
application itself is never exposed to the internet.

Out of scope: customer accounts, payments, entitlements, public
catalogs, comments and notifications, automatic print-farm scheduling
(Piezario never picks a printer or reorders a queue by itself), and
PCB or firmware *validation* of any kind (electronics files are stored,
listed and priced, never parsed).

### 1.3 Background

Piezario began as an Electron app wrapped around a Next.js reader that
walked a folder on disk. The filesystem *was* the schema: a folder with
no subfolders is a project, its parents are its categories, and a
README's YAML frontmatter carries everything conventions cannot infer.
That design is documented in the repository's `AGENTS.md` and remains
authoritative for the desktop app.

What it cannot do is be shared. Two people maintaining one catalog from
two machines, one of them off the network, need one copy of the truth
that both can read and edit, and somewhere for the printable files that
git is the wrong place for. The hosted version therefore turns the
filesystem from the schema into an *import format*: a folder tree is
still how the catalog is organized, and the platform reads one exactly
as the desktop app does — but what it produces is rows in PostgreSQL,
not a render.

## 2. Overall Description

### 2.1 Product Perspective

Piezario is a self-hosted web application: a FastAPI backend over
PostgreSQL, a Next.js frontend, a background worker, file storage for
geometry, and an MCP server. It is intended to run on a self-hosted k3s cluster
(§5) and is reachable only from the local network. It integrates with
GitHub read-only, to mirror repositories the catalog already lives in.
The existing Electron desktop app is unaffected and does not talk to it.

### 2.2 User Classes

- **Member** (`role = user`) — the default. Belongs to one or more
  catalogs, as their **owner** or as an **editor**, and does everything
  the product does inside them.
- **Admin** (`role = admin`) — everything a member can do, plus creating
  accounts, resetting passwords and changing roles.

There are no guests. Every page and every endpoint except login requires
an account.

### 2.3 Domain Overview

```mermaid
flowchart TB
    U["User"]

    subgraph Cat["Catalog — everything a member can see"]
        C["Catalog"]
        MEM["Membership<br/>owner · editor"]
        M["Project<br/>grams, seconds, quantities"]
        F["ProjectFile"]
        SS["SliceSummary"]
        KC["Components<br/>kits"]
        SL["SupplyLine"]
        CS["CostSettings<br/>rates, markup, tax"]
        FIL["Filaments"]
        SUP["Supplies + purchases"]
        RUN["CustomizerRun"]
    end

    U -- "member of" --> MEM --> C
    C --> M
    M --> F
    F --> SS
    M --> KC
    KC -- "references by id" --> M
    M --> SL
    C --> CS
    C --> FIL
    C --> SUP
    SL -. "resolved against" .-> SUP
    M --> RUN
```

The catalog is the only boundary. Its projects, its inventory and its
rates belong to it, and every member of it sees all of them. Two people
running one business enter each spool once and see the same price for
the same piece.

## 3. Functional Requirements

### 3.1 Accounts & Authentication

- **FR-002**: Passwords must be at least 8 characters and contain at
  least one letter and one digit.
- **FR-003**: Users must be able to log in with either their username or
  their email address, case-insensitively.
- **FR-004**: A successful login must issue a signed JWT with a 7-day
  expiry, held in an httpOnly cookie.
- **FR-005**: Passwords must be stored as Argon2ID hashes and never in
  any recoverable form.
- **FR-006**: Users must be able to change their own password by
  supplying the current one.
- **FR-009**: The system must bootstrap a default admin account from
  `DEFAULT_ADMIN_USERNAME` / `DEFAULT_ADMIN_PASSWORD` on first start.
- **FR-010**: An admin must be able to deactivate an account. A
  deactivated account cannot log in, and its API tokens stop working.
- **FR-282**: There must be no self-registration. Accounts are created by
  an admin, with a username, an email address and an initial password.
- **FR-283**: An admin must be able to reset another user's password.
  There is no reset-by-email flow, because the platform sends no email.

### 3.2 Roles & Permissions

- **FR-013**: The system must support exactly two platform roles:
  `user` and `admin`.
- **FR-014**: Only admins may change another user's role.
- **FR-015**: The system must prevent the last active admin from being
  demoted or deactivated.
- **FR-016**: Every operation must be authorized server-side against the
  caller's membership of the target catalog. Hiding a control in the UI
  is never the enforcement.

#### Permission Matrix

| Action | Not a member | Catalog editor | Catalog owner | Admin |
|---|---|---|---|---|
| See a catalog, its projects, files and prices | — | ✓ | ✓ | — |
| Download files, run the customizer | — | ✓ | ✓ | — |
| Edit projects, upload files | — | ✓ | ✓ | — |
| Read a project's versions, go back to one, push | — | ✓ | ✓ | — |
| Edit inventory and cost settings | — | ✓ | ✓ | — |
| Link a GitHub source, trigger a sync | — | ✓ | ✓ | — |
| Add or remove members | — | — | ✓ | — |
| Purge old versions | — | — | ✓ | — |
| Delete the catalog | — | — | ✓ | — |
| Create accounts, reset passwords | — | — | — | ✓ |

An admin's role grants no access to a catalog's content; an admin who
uses a catalog is a member of it like anyone else.

### 3.3 Catalogs

A **Catalog** is the unit of membership, inventory and pricing.
Everything else in the product — projects, files, fonts, icons,
filaments, supplies, rates — hangs off exactly one catalog.

- **FR-021**: Any user must be able to create a catalog with a name, a
  URL slug and an optional description, becoming its owner.
- **FR-022**: A catalog's slug must be unique across the platform, so a
  catalog's address is `/{catalog-slug}`.
- **FR-023**: A catalog must declare exactly one **source type**:
  `github` or `hosted`. See §3.4.
- **FR-027**: A catalog owner must be able to add existing users as
  **editors** or as further **owners**, and to remove them. An editor
  may do everything except manage members and delete the catalog.
- **FR-028**: A catalog must always keep at least one owner.
- **FR-030**: A catalog must expose the category tree derived from its
  projects' paths, and browsing must be filterable by any category
  prefix.
- **FR-031**: A catalog must be searchable over project titles,
  descriptions, slugs, tags, materials, printers and file names.
- **FR-032**: A catalog must carry an `exclude` list and an
  `output_dirs` list that govern import (§3.4), defaulting to
  `["node_modules", "__pycache__", "venv", "build", "dist"]` and
  `["out", "output"]` respectively.
- **FR-033**: Deleting a catalog must be a soft delete. Its rows and its
  objects must survive for a documented retention window.
- **FR-035**: A catalog must record aggregate counters — project count,
  file count, total bytes stored — maintained incrementally rather than
  recomputed per request, and must show the total to its members.
- **FR-186**: Every consequential action must write an append-only audit
  entry recording the actor, whether it came from the web or the MCP
  server, the target and what changed. Entries are never edited or
  deleted.

### 3.4 Catalog Sources: GitHub and Hosted Upload

Both source types must produce the **same** database rows and the same
rendered catalog; they differ only in where the text comes from.
Printable files (`.3mf`, `.stl`, `.gcode`) are never read from git: they
are always uploaded and stored by the platform, whichever the source
type.

The import rule is the desktop app's core invariant, unchanged:
**a folder with no non-output subfolders is a project, and its ancestor
folders are its categories**, provided it holds at least one visible
file or one output folder. Excluded and dot-prefixed folders are
neither.

#### GitHub-backed catalogs

- **FR-039**: A catalog member must be able to back a catalog with a
  GitHub repository — public or private — by supplying its URL, a branch
  and an optional subdirectory.
- **FR-040**: The platform must import a GitHub-backed catalog by
  cloning the repository at the named ref and walking it with the import
  rule above.
- **FR-041**: A sync must record the commit SHA it imported, its start
  and end time, its outcome, and a per-project summary of what was
  created, updated, moved and removed.
- **FR-042**: A member must be able to trigger a sync manually, and the
  platform must additionally sync on a configurable schedule. There are
  no push webhooks: the platform is not reachable from GitHub.
- **FR-043**: Imported text — README, frontmatter, scripts — must be
  read-only in the web UI for a GitHub-backed catalog. Editing it is done
  in the repository; the UI must say so rather than silently discarding
  the edit on next sync. The one exception is a **server-only project**
  (FR-293), whose text has no repository to come from.
- **FR-044**: A sync that fails must leave the previously imported state
  intact and show the error to the catalog's members.
- **FR-045**: A sync must detect a project whose folder disappeared and
  mark it removed rather than deleting its row, so its uploaded files
  and every kit reference survive. A server-only project (FR-293) was
  never in the repository and must never be marked removed by a sync.
- **FR-220**: A sync must **detect a moved or renamed project** rather
  than reporting it as a removal plus an unrelated creation. Matching is
  by the set of file content hashes, with path similarity as a
  tiebreaker. A detected move must preserve the project's identity, its
  uploaded files and every kit reference to it, and must record the old
  path in the redirect history (FR-062).
- **FR-221**: When the match is ambiguous, the sync must record it as a
  **suspected move awaiting confirmation** rather than guessing, and
  must leave both the old and the new row intact until a member confirms
  or rejects it.
- **FR-223**: The platform must present a **sync review** listing what
  the last sync created, updated, moved, removed and suspects was moved,
  with a member able to confirm or reject suspected moves.
- **FR-048**: The platform must respect a `catalog.yaml` at the root of
  the imported tree for `models_dir`, `fonts_dir`, `icons_dir`,
  `supply_images_dir`, `exclude` and `output_dirs`. A malformed
  `catalog.yaml` must fall back to defaults rather than failing the sync.
- **FR-324**: An owner must be able to fill a hosted catalog **once**
  from a GitHub repository, when creating it or while it has no
  projects. The owner must be able to choose what it brings — projects,
  fonts, icons, slicer profiles, filaments, supplies, rates and folder
  settings, all by default — so that a catalog can start with no
  projects. From then on what it brought must belong to the server: every file editable there, nothing compared with or read
  from the repository again, and its token erased. A copy that fails
  must leave the catalog empty and say why, and allow another try.
- **FR-050**: A member must be able to **attach uploaded files** to a
  project in a GitHub-backed catalog, so the repository carries the text
  and the platform carries the printable files. This is the normal way a
  GitHub-backed catalog gets geometry.
- **FR-046**: A sync that imports projects with no printable files must
  say how many, so the gap is visible rather than discovered later.

#### Repository access

- **FR-204**: Access to a private repository must use a **fine-grained
  personal access token** scoped to that one repository with read-only
  `contents` and `metadata` permissions, supplied by a member when the
  source is linked.
- **FR-205**: The token must be stored encrypted with a key from the
  environment, must never be returned by any API response after it is
  saved, and must never be written to a log line or a job record —
  including the command echoed on failure.
- **FR-208**: If the token expires or is revoked, the next sync must fail
  with an error saying so and how to replace it. The previously imported
  catalog must remain intact.
- **FR-213**: A public repository must remain usable with **no token at
  all** — an anonymous clone.

#### Server-only projects in a GitHub-backed catalog

A project sometimes arrives as nothing but a `.3mf` or a `.zip`, with no
folder in the repository yet. Waiting for a commit before it can be
shared is the wrong order of work.

- **FR-293**: A member must be able to create a project in a
  GitHub-backed catalog that exists only on the server, and edit its
  README and every frontmatter field (§3.5), add images and files, and
  rename, move or delete it, as in a hosted catalog (FR-055). Its page
  must say plainly that it lives only on the server and is not in the
  repository.
- **FR-294**: A member must be able to download a server-only project as
  a folder — its README with frontmatter, and its files at their paths —
  ready to commit to the repository at the project's path.
- **FR-295**: When a sync finds a repository folder at the path of a
  server-only project, it must **adopt** that project rather than create
  a second one: same row, same URL, uploads and kit references kept. From
  then on the repository owns its text (FR-043), and the sync must report
  the adoption, including whether the README the repository brought
  differs from the one on the server.

#### Hosted catalogs

- **FR-052**: A member must be able to upload files directly through the
  browser: individual files, a multi-file selection, or a `.zip` archive
  of a folder tree.
- **FR-054**: Uploads must be resumable and must report progress, since
  a single `.3mf` can exceed 50 MB.
- **FR-055**: A member must be able to create, rename, move and delete
  projects and files directly in the web UI, and to edit every metadata
  field the frontmatter schema defines (§3.5).
- **FR-060**: The platform must enforce a per-file size cap and an
  extension allowlist on upload, both configurable, and must reject
  anything else with a specific error.

### 3.5 Projects

A **Project** is one buildable thing: the unit that has a page, a cover and a
cost card. Its identity is a surrogate ID; its
`path` within the catalog is a mutable, unique field. This is a
deliberate departure from the desktop app, where the folder path *was*
the identity and renaming a folder silently broke every kit that
referenced it.

- **FR-061**: A project must belong to exactly one catalog and carry a
  `path` unique within it, plus a stable surrogate ID that never changes.
- **FR-062**: Renaming or moving a project must preserve its ID, its
  uploaded files and every kit reference to it, and
  must leave a redirect from the old path.
- **FR-325**: A member must be able to **archive** any project, a
  repository's included, and bring it back. An archived project must be
  left out of the grid, its filters and the Lab's file picker unless
  asked for, and otherwise keep working: its page, files, prices,
  history and the kits that use it. A sync must not change it.
- **FR-063**: A project must derive its **categories** from its path's
  ancestor segments.
- **FR-064**: A project's **title** must come from the `title` field, or
  else be derived from its folder name by replacing `-`/`_` with spaces
  and capitalizing the first character only.
- **FR-065**: A project's **description** must come from the
  `description` field, or else from the README's first paragraph that is
  neither a heading nor an image, with markdown punctuation stripped and
  truncated to 240 characters.
- **FR-066**: A project's **cover image** must resolve in this order: the
  declared `cover` filename; else the first image matching
  `cover.*`, `*preview*` or `*_render*`; else the first image by name;
  else none.
- **FR-067**: A project must carry the full metadata field set the desktop
  frontmatter defines: `title`, `description`, `tags`, `status`, `date`,
  `materials`, `printers`, `profiles`, `source`, `license`, `cover`,
  `supplies`, `packaging`, `components`, `failure_risk`,
  `labor_minutes`, `labor_basis`, `shipping_cost`, `markup_percent`,
  `cost_filament`, `yield`, `discount_percent`, `customize`.
- **FR-068**: `tags` must be lower-cased, de-duplicated and sorted on
  write. `materials` and `printers` must preserve case and order while
  de-duplicating case-insensitively.
- **FR-069**: The importer must accept the legacy singular spellings
  `material`, `printer` and `profile`, and the legacy `packaging_cost`
  as an alias for `shipping_cost`.
- **FR-070**: `failure_risk` must accept only `low`, `medium` or `high`;
  anything else must be treated as unset.
- **FR-071**: `labor_basis` must be `part` or `plate`, defaulting to
  `part`.
- **FR-072**: `yield` must default to 1 and must be an integer of at
  least 1.
- **FR-073**: A project must retain its README body as markdown, rendered
  with relative links rewritten to the platform's file routes.
- **FR-074**: Unrecognized frontmatter keys must be preserved verbatim
  on import and on export, so a generator script's private configuration
  survives a round trip.
- **FR-075**: A project must record `created_at`, `updated_at` and a
  content timestamp derived from its files, and the default catalog
  ordering must be by declared `date` descending, then content
  timestamp descending, then title.
- **FR-076**: A project must expose derived **capability badges** —
  `printable`, `parametric`, `editable`, `electronics`, `firmware`,
  `assembly`, `kit` — computed from the kinds of files present, from
  whether it has non-printed parts, and from whether it has components.
  Badges are how a browser distinguishes a keychain from a whole build
  without either declaring what it is.
- **FR-227**: A project must be able to carry **non-printed parts** —
  hardware, electronics, consumables — as supply lines, using the same
  mechanism and the same per-unit pricing that already covers rings,
  chains and glue (§3.9). A project's bill of materials is its supply
  lines plus its components; there must be no separate BOM entity.
- **FR-228**: A project carrying non-printed parts must render a
  **bill of materials** listing each part, its quantity and its unit,
  with costed totals for the parts the catalog's inventory prices.

- **FR-078**: The catalog browser must filter by capability, with
  multiple selected capabilities combined with AND.
- **FR-079**: A project with no README must be flagged as such in the
  browser, since an unwritten README is the most common gap in an
  imported catalog.
- **FR-080**: Deleting a project must be a soft delete, and must be
  blocked with an explanatory error while any kit in the same catalog
  still references it.

### 3.6 Files & Assets

- **FR-081**: Every file must be classified into a **kind** from its
  last extension: `print` (`.3mf`, `.gcode`), `mesh` (`.stl`, `.obj`,
  `.ply`, `.glb`), `cad` (`.step`, `.stp`, `.fcstd`, `.f3d`, `.blend`,
  `.scad`), `script` (`.py`, `.sh`, `.js`, `.ts`), `electronics`
  (`.kicad_pcb`, `.kicad_sch`, `.kicad_pro`, `.sch`, `.brd`, `.fzz`,
  `.gbr`, `.drl`), `firmware` (`.ino`, `.hex`, `.bin`, `.uf2`, `.elf`),
  `image` (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`), `doc`
  (`.md`, `.txt`, `.pdf`, `.csv`), or `other`.
- **FR-226**: Electronics and firmware files must be stored, listed and
  served exactly like any other kind. The platform must **not** parse,
  render, validate or compile them. A schematic is a file to be
  downloaded, not a document the platform understands.
- **FR-082**: A file whose path lies inside one of the catalog's
  `output_dirs` must be marked as an **output** file and must be listed
  under its own heading, not treated as a project of its own.
- **FR-083**: File listings must be grouped by kind in the order
  `print`, `mesh`, `cad`, `script`, `image`, `doc`, `other`, with
  output files in a trailing group.
- **FR-084**: Every stored file must record its size, its content hash
  and its object-storage key, and identical content must be stored once
  and referenced many times.
- **FR-085**: File downloads must be served through a route that
  enforces catalog membership (§3.11), never by exposing a bucket URL that
  bypasses it.
- **FR-086**: Images, fonts and text files must be served inline; every
  other kind, and any request that explicitly asks, must be served as an
  attachment.
- **FR-087**: The platform must parse each uploaded or imported `.3mf`
  and extract a **slice summary** — grams, seconds, per-filament type
  and weight breakdown, printer, nozzle — and store it as structured
  data alongside the file.

- **FR-089**: A `.3mf` that is not inside an output directory must be
  treated as a source file and must not contribute to print cost.
- **FR-090**: The platform must generate a cover thumbnail from a
  project's mesh when the project has no image, using an offscreen renderer
  that requires no display.
- **FR-091**: Generated thumbnails must be regenerable and must be
  marked as derived, so they can be purged and rebuilt without data loss.
- **FR-092**: Uploaded images must be re-encoded on ingest — which
  strips EXIF and other metadata — normalized to a supported format, and
  downscaled to a maximum dimension.
- **FR-093**: The platform must detect a `LICENSE`, `LICENCE`,
  `COPYING` or `OFL` file in a project, font or icon folder and surface it
  as that item's license, taking precedence over a declared `license`
  field while keeping the declared value as context.
- **FR-094**: File names must be treated as opaque and URL-encoded per
  path segment. Real catalog files contain spaces and `+`, and a
  hand-built URL breaks on both.

### 3.7 Kits & Components

A **kit** is a project whose `components` list is non-empty. It usually
prints nothing itself: it is a bag holding three clickers and a lip balm
holder, and its price is assembled from theirs. This is the one place
where the catalog is a graph rather than a tree, and it is the reason
project identity had to stop being a path.

- **FR-095**: A project must be able to declare components, each naming
  another project, a quantity, and which of that project's cost parts to
  include from `supplies`, `labor`, `packaging`, `shipping`.
- **FR-096**: A component's print cost must always be included. The
  default include set must be `["supplies", "labor"]`; an explicitly
  empty set must mean print-only and must not be replaced by the default.
- **FR-097**: Duplicate component lines naming the same project must merge,
  summing quantities and taking the union of their include sets.
- **FR-098**: Component references must be resolved by project ID, so a
  referenced project can be renamed or moved without breaking the kit
  (FR-062).
- **FR-099**: A component reference that cannot be resolved must render
  as a visible, explained placeholder rather than failing the page.
- **FR-100**: Component resolution must detect cycles, must cap nesting
  depth, and must cap the total number of component projects resolved for
  one page. Each cap must produce a distinct, human-readable note on the
  offending line.
- **FR-101**: Components may only reference projects in the same catalog
  Cross-catalog kits are out of scope.
- **FR-102**: A kit must carry the `kit` capability badge, derived from
  having components rather than from any file kind.

### 3.8 Fonts & Icons

- **FR-103**: A catalog must be able to carry a **fonts** tree of
  `.ttf`, `.otf`, `.woff` and `.woff2` files, browsable as a specimen
  gallery.
- **FR-104**: A font's family and style must be derived from its
  filename, and its categories from its ancestor folders.
- **FR-105**: A folder whose entire subtree contains exactly one font
  must contribute no category, applied repeatedly, so a single-font
  package folder does not create a category of one.
- **FR-106**: Every font must be served with a stable, tree-unique
  identifier usable as a CSS font-family name, and must be served inline
  so `@font-face` works.
- **FR-107**: A catalog must be able to carry an **icons** tree of
  `.svg` files, browsable at an adjustable preview size.
- **FR-108**: Icon folders must **not** be flattened, and a folder's
  `README.md` frontmatter (`description`, `tags`, `source`, `license`)
  must describe the icons directly inside it and no deeper.
- **FR-109**: The icons browser must be able to search a third-party
  public-domain SVG library and save a chosen icon into a folder of the
  catalog.
- **FR-110**: An icon imported from an external library must be fetched
  only from that library's own CDN over HTTPS, must be verified to
  contain SVG markup, must land inside the target catalog's icons tree,
  and must be given a unique filename rather than overwriting an
  existing icon.
- **FR-112**: Fonts and icons must be readable only by the catalog's
  members.
- **FR-296**: In any catalog, GitHub-backed or hosted, a member must be
  able to add fonts and icons directly on the server: upload font files,
  SVGs, a folder's `README.md` or a `LICENSE` into a folder of the fonts
  or icons tree, and delete what was added that way. Files added on the
  server are listed together with the repository's, marked as such.
- **FR-297**: A sync must import the repository's fonts and icons trees
  with the same exclusions as projects. It must never remove a file
  added on the server. When the repository brings a file at the path of
  one added on the server, identical content makes it the repository's;
  different content keeps the server's copy and the sync reports it.
- **FR-298**: Uploaded fonts must be verified to be font files and
  uploaded icons to contain SVG markup, and icons must be served so that
  any script inside them cannot run.

### 3.9 Inventory: Filaments & Supplies

Inventory belongs to the **catalog**, not to a user. The spools on the
shelf and the bag of rings in the drawer are the business's, and every
member prices with the same ones.

- **FR-113**: A catalog must record **filament products**, each with an
  id, a name, a material, an optional brand, an optional price per
  kilogram, optional notes, and a list of colors.
- **FR-114**: A filament color must carry a name, a hex value, or both.
- **FR-115**: A filament's own price per kilogram must override the
  per-material rate table, which in turn overrides the default rate.
- **FR-116**: A catalog must record **supplies** — rings, chains, bags,
  LED kits — each with an id, a name, a unit label, an optional
  category, an optional description and an optional photo.
- **FR-117**: A supply must carry a list of **purchases**, each with an
  optional date, an optional URL, optional notes, a package price, a
  package quantity, and a flag for whether it counts toward the price.
- **FR-118**: A supply's unit price must be **derived, never stored**,
  as total spent divided by total units across every purchase flagged as
  counting. It must be quantity-weighted, not an average of rates.
- **FR-119**: A supply with no qualifying purchase must have a null unit
  price, must contribute zero to any cost line that uses it, and must be
  listed as unresolved on that project's cost card.
- **FR-120**: A supply purchase URL must be accepted only over `http` or
  `https`, and must be rejected at parse time otherwise.
- **FR-121**: The importer must accept the legacy flat form of a supply
  — a bare `price`, `package_price`, `package_qty`, `url` and `notes` on
  the supply itself — and convert it to a single undated purchase.
- **FR-122**: A supply detail view must show which projects use it, as a
  supply and as packaging, with quantities.
- **FR-123**: A supply photo must be validated by content sniffing
  rather than by extension, must be size-capped, and must be stored
  under a name derived from the supply's id.
- **FR-124**: Replacing a supply photo must remove the previous file, so
  a `.png` replaced by a `.webp` does not linger.
- **FR-125**: Deleting a supply must delete its photo.
- **FR-126**: A catalog's inventory and cost settings must be imported
  from the `filaments:`, `supplies:` and `cost:` sections of its
  `catalog.yaml` by the first sync that finds them while the catalog's
  inventory is still empty — or, for a hosted catalog, by uploading a
  `catalog.yaml`. After that the database is authoritative: members add
  and edit supplies, filaments and rates in the web UI without touching
  the repository, and a sync never overwrites them.
- **FR-291**: Every later sync must compare those sections of
  `catalog.yaml` with the database, item by item on the normalized keys
  (FR-127), and show the differences on the Sync tab without applying
  them: items only in the file, items only in the database, and changed
  fields with both values. Each difference must offer **take from the
  file** and **keep the web's value**; a kept difference stays listed
  until the two agree. A malformed section is reported, never imported.
- **FR-292**: A member must be able to download a `catalog.yaml` with the
  inventory sections replaced by the database's values and every other
  key and comment of the repository's file preserved, so committing it
  brings the repository back in line and clears the differences
  (FR-291) on the next sync.
- **FR-127**: Inventory identifiers must be normalized to lower-kebab
  form on write.
- **FR-128**: A project's supply and packaging lines must reference
  supplies **by identifier**, and an identifier that resolves to nothing
  in the catalog's inventory must degrade to a zero-cost, explicitly
  unresolved line rather than an error.

### 3.10 Cost Model & Pricing

The cost model is the desktop app's, carried over whole. Its inputs are
the project's facts (grams, seconds, quantities) and the catalog's rates
(spool prices, machine rates, labor rate, markup). Both belong to the
same business, so every member sees the same price.

- **FR-129**: Every catalog must have one **cost settings** record:
  currency symbol, default filament price per kilogram, a per-material
  rate table, three failure-risk factors, printer price, maintenance
  cost, lifespan hours, power draw in watts, electricity price per kWh,
  labor rate per hour, default shipping cost, default markup percent and
  tax percent.
- **FR-130**: Failure-risk factors must default to 1.1 / 1.3 / 1.7 for
  low / medium / high.
- **FR-131**: The labor rate must fall back to 20 per hour when unset.
- **FR-132**: A print's **filament cost** must be computed per filament
  when the slice summary breaks weight down by material, and from the
  plate total otherwise. A two-material print must not be priced at one
  blended rate.
- **FR-133**: The **machine rate per hour** must be
  `(printer_price + maintenance_cost) / lifespan_hours` plus
  `(power_watts / 1000) × electricity_per_kwh`, and must be null when
  neither half is configured.
- **FR-134**: The failure-risk factor must scale **both** filament and
  machine cost, because a reprint wastes both.
- **FR-135**: Filament and machine cost must be divided by the project's
  `yield`. Labor must be divided by `yield` only when
  `labor_basis = plate`. Supplies, packaging and shipping must never be
  divided, because they are per finished piece by nature.
- **FR-136**: Printed files must be grouped for costing: files directly
  in an output directory form the reference **Estimate** group, and each
  named subdirectory beneath it forms its own batch group, summed
  independently.
- **FR-137**: **Landed cost** must be the sum of filament, machine,
  supplies, packaging, shipping, labor, and the cost of any components.
- **FR-138**: **Profit** must be the project's own landed cost times its
  markup, plus each component's own profit. A price back-solved on a
  part must survive being sold inside a kit.
- **FR-139**: A **discount** must be taken out of profit, never out of
  cost, so a discount deeper than the margin shows as a negative profit
  rather than as a cheaper part.
- **FR-140**: **Tax** must be applied exactly once, to the whole pre-tax
  total, after markup and discount.
- **FR-141**: A project must be able to override the default markup,
  shipping cost and preferred filament. Tax must have no per-project
  override.
- **FR-142**: A member must be able to type a **target price** and have
  it back-solved and saved: the markup for a part; for a kit, the
  discount when the target is below the sum of its components, and the
  kit's own markup on what it adds itself (its labor and supplies) when
  the target is above it. Raising a kit above its parts must show the new
  price, the extra profit and the resulting markup and wait for
  confirmation, and must clear any kit discount in the same write. A kit
  that adds no cost of its own must say it has nothing to mark up.
- **FR-143**: Every cost row must be expandable to the per-file or
  per-line arithmetic that produced it.
- **FR-144**: A missing input must hide its row, never fail the page. A
  project with no rate, no slice data and no priced supplies must render
  with no cost card at all.
- **FR-146**: A member must be able to see the effective blended markup
  for a kit, distinguishing the kit's own margin from the margins its
  components carry.

### 3.11 Downloads

- **FR-167**: Every file download must be authorized at request time
  against the caller's membership of the file's catalog.
- **FR-168**: An authorized download must be served through a
  short-lived, single-purpose signed URL rather than by streaming the
  bytes through the API process indefinitely.
- **FR-169**: A signed download URL must expire and must be bound to the
  file it was issued for.
- **FR-170**: A request for a catalog the caller is not a member of must
  return `404`, as if it did not exist.
- **FR-171**: A member must be able to download every file of a project
  as a single archive.
- **FR-175**: The platform must apply a per-file and per-request size
  ceiling on archive generation, and must refuse rather than time out.

### 3.12 Navigation

- **FR-198**: The web app must present a project's page with its README,
  its facts, its files grouped by kind, its cost card, its gallery and,
  for a parametric project, its customizer.
- **FR-199**: Navigation must retain the six-tab shape of the desktop
  app — Projects, Fonts, Icons, Filaments, Supplies, Settings — all
  scoped to the active catalog.
- **FR-200**: Every list view must paginate server-side.
- **FR-201**: The UI must be bilingual, English and Spanish, with the
  locale resolved from an explicit choice, then the `Accept-Language`
  header, then a default.
- **FR-202**: A parametric project's **customizer** must be able to run
  its generator server-side, in a sandbox, and return the generated
  files. Specified in §3.13.

### 3.13 Customizer

A project whose README carries a `customize:` block is generated by a
script. A member fills a form and downloads the variant; see
[`architecture/customizer.md`](architecture/customizer.md).

- **FR-271**: Any member of a catalog must be able to generate from a
  project's customizer.
- **FR-272**: The form must be derived by introspecting the generator's
  `click` parameters, in the sandbox, on every sync or upload of the
  project, and stored with it. The `customize:` block orders and labels
  fields; `DEPENDENT_DEFAULTS` and `MULTI_FIELDS` keep their desktop
  meaning.
- **FR-273**: Submitted values must be validated against the stored
  schema. Undeclared parameters must be refused, and no filesystem path
  may come from the client: a `from_catalog:` parameter receives an id
  resolved server-side.
- **FR-274**: Each run must execute in a freshly assembled directory
  holding the project's files, the inputs declared in
  `customize.inputs` (paths relative to the project, which may name
  uploaded files of other projects), and the fonts and filaments the
  form can select. Inputs that escape the catalog root must be refused;
  declared inputs that are missing must be reported at sync.
- **FR-275**: A generator must name a platform-provided runtime image
  with pinned libraries. Runs must never install dependencies.
- **FR-276**: Runs must be asynchronous — started, then polled — and
  cached by project revision, input hashes, runtime digest and argv, so
  identical parameters reuse the finished run.
- **FR-277**: Each run must be limited in wall clock, memory and output
  size, and must fail with a stated reason rather than hang. Runs are
  queued and executed one at a time per worker.
- **FR-278**: Generated files must be visible to the catalog's members,
  listed under the run that produced them, and never written into the
  catalog's own files.
- **FR-279**: Generated files must expire 30 days after their last
  download; the run's parameters are kept so it can be regenerated.
- **FR-280**: A member must be able to disable a project's customizer,
  see its recent runs and their outcome, and read introspection and run
  errors in plain language.

### 3.14 MCP Server

An MCP server exposes the catalog to an assistant — in practice, a chat
bot members use from outside the local network. It is a thin client of the
backend's own API, not a second implementation; see
[`architecture/mcp-server.md`](architecture/mcp-server.md).

- **FR-284**: The platform must ship an MCP server, deployed beside the
  backend, speaking the MCP streamable HTTP transport.
- **FR-285**: Every request from the MCP server or from `pz` must
  authenticate with a **personal API token** belonging to a user, and
  must act as that user, with exactly that user's catalog memberships. There must be no token that bypasses
  membership.
- **FR-286**: A user must be able to create, name, list and revoke their
  own API tokens in the web UI, saying whether each is for the terminal
  or for the bot. A token must be shown in full exactly once, at
  creation, and stored hashed.
- **FR-287**: The MCP server must offer read tools for: listing the
  user's catalogs; searching projects; reading a project's facts, files
  and cost card; listing filaments and supplies with their unit prices;
  and reading a customizer's form.
- **FR-288**: The MCP server must offer write tools for: recording a
  supply purchase; adjusting a filament's price; setting a project's
  target price (FR-142); and starting a customizer run and reading its
  status. Every write must be audited as coming from MCP (FR-186).
- **FR-289**: The MCP server must not offer tools that delete anything,
  change memberships, or change a GitHub source.
- **FR-317**: The MCP server must offer read tools for printer status,
  print queues and slice results, and must not start, pause, resume or
  cancel a print: a physical action needs someone at the printer to
  confirm the bed (FR-313).
- **FR-290**: Tool results must be compact and textual — a cost card as
  a short table, a file as its name, kind and size — so a chat reply
  stays readable. A file the bot needs to hand over must be returned as a
  signed download link (FR-168), not as bytes.

### 3.15 Slicing & Lab

Any printable file — synced, uploaded or generated — can be sliced on
the server with the catalog's own presets, and the result inspected in
the browser; see
[`architecture/slicing-and-printing.md`](architecture/slicing-and-printing.md).

- **FR-299**: Sync must import the catalog's slicer presets from
  `profiles_dir` (default `profiles/`), one tree per slicer family
  (`snapmaker-orca`, `bambu-studio`), each preset with
  its kind (machine, process, filament), name and `inherits`. Presets
  must be resolved against the vendor profiles of the family's pinned
  slicer, in the sandbox, and their facts stored — printer model,
  nozzle, layer height, filament type and colour. A preset whose parent
  the slicer does not ship must be listed with that error.
- **FR-300**: A member must be able to slice any `.3mf` or `.stl` in a
  catalog, including files produced by a customizer run, choosing a
  machine preset, a process preset and, per filament slot, a filament
  preset and optionally an inventory spool. Presets must come from one
  family. Defaults come from the file's own recorded settings, then the
  project's saved slicing defaults, then the README's `profiles:`.
- **FR-321**: A member must be able to change the process's settings for a
  slice, and keep the changes for a project. The changes a `.3mf` was
  saved with must be used and shown as such: a setting is what the member
  changed, else what the file says, else what the project keeps, else the
  preset's. Settings that hold G-code or run programs must not be
  changeable, and a value the slicer did not take must be told.
- **FR-301**: Slicing must run in the sandbox (NFR-011) with the
  unmodified upstream slicer of the preset's family — Snapmaker Orca or
  Bambu Studio — at the version an admin activated
  (FR-319). Piezario must not reimplement slicing.
- **FR-302**: Slice jobs must be asynchronous and cached by the input
  file's hash, the resolved presets' hashes, the plate, the slot mapping
  and the slicer family and version, so identical requests reuse the
  finished result.
- **FR-303**: A slice's result (`.gcode.3mf` or `.gcode`) must be stored
  under its job, and its slice summary extracted (FR-087), so its cost
  card shows real grams per filament and real time, labelled with the
  presets used.
- **FR-304**: The web application must have a **Lab** tab listing recent
  slices and a picker over the catalog's printable files, and every
  printable file and every generated file must offer **Open in the
  Lab**.
- **FR-305**: The Lab must preview G-code in the browser, without
  installing anything: a layer slider, a move slider with playback,
  colouring by feature, filament or speed, toggles for travel,
  retraction and tool changes, and time and grams per feature and per
  filament. Before slicing it must show the file's plates.
- **FR-306**: A member must be able to slice one plate or all of them;
  each plate's result is shown and sent separately.
- **FR-322**: A project with no slice saved in it must be priced by the
  dearest its members made in the Lab, said to be a guess and which
  slice it is from, with the way to save it. Saving one must reprice the
  project at once.
- **FR-323**: A slot given an inventory filament in the Lab must be
  priced by it on the project's cost card too, also once the slice is
  saved. A project that declares no materials must take them from its
  slices, each priced by a filament of its own material. A filament
  picked on the card must come before both.
- **FR-307**: Slice results must expire as generated files do (FR-279),
  unless a member saves one into its project, where it becomes the
  project's slice data like any uploaded slice.
- **FR-308**: Slicer failures — nothing to print, an object off the bed,
  a preset with no parent — must be shown in plain language with the
  slicer's log.
- **FR-318**: Every slice must record the slicer family and version that
  produced it, and the Lab must show it with the result. The versions
  in use must be listed on the admin's **Slicers** page and documented
  in `architecture/slicing-and-printing.md`.
- **FR-319**: An admin must be able to manage slicer versions from the
  web UI, per family: list the upstream releases newer than the active
  one; install a release (download, verify its checksum where upstream
  publishes one, extract); test it against a reference slice beside the
  active version; activate it; roll back to a previous installed
  version; and remove a version no unexpired slice refers to. No
  redeploy may be needed, and every step must be audited.

### 3.16 Printers & Print Queue

The catalog's printers, found on the local network, with their live
status and a queue each. Printing starts only from a slice the printer
can take, and never onto a bed nobody has cleared.

- **FR-309**: The platform must discover printers on the local network:
  Bambu Lab printers by a probe of the local subnet, Klipper / Moonraker
  printers (the Snapmaker U1) by mDNS and a probe of the local subnet.
  A printer must also be addable by address.
- **FR-310**: A catalog owner must be able to add a found printer to the
  catalog, with its name, model, nozzle and credentials (a Bambu
  printer's serial and access code; a Moonraker API key when set), and
  remove it.
- **FR-311**: A **Printers** tab must list the catalog's printers with
  their live state (idle, printing, paused, finished, error, offline),
  current job, progress, layer, remaining time, nozzle and bed
  temperatures, loaded filaments when the printer reports them, and the
  last error. What it is printing must be shown with a picture, and lead
  to its slice in the Lab when it was sent from there.
- **FR-312**: A member must be able to send a slice from the Lab to a
  printer. It must be refused when the slice's printer model or nozzle
  does not match the printer, and warned, with the slot mapping
  editable, when a loaded filament's material or colour differs from
  its slot.
- **FR-313**: Each printer must have a queue that prints one job at a
  time. A job must start only when the printer is idle **and** a member
  has confirmed, since the last print ended, that the bed is clear. The
  platform must never start a print on its own after a finish.
- **FR-314**: Members must be able to pause, resume and cancel the
  current print and reorder or remove queued jobs; cancelling asks for
  confirmation. No G-code console, temperature or motion command may be
  exposed.
- **FR-315**: Every print start, pause, resume, cancel and bed-clear
  confirmation must be audited (FR-186) with the job's file, presets and
  member.
- **FR-316**: Finished, failed and cancelled jobs must stay in the
  printer's and the project's print history with the real duration the
  printer reported.
- **FR-320**: A member must be able to watch a printer through its camera
  from the Printers tab, where the printer has one. Pictures are fetched
  only while somebody watches and none is kept afterwards.

### 3.17 Changes, Releases & Command Line

A project the server owns keeps its history, is tried before everybody
gets it, and can be worked on from a folder on a member's computer; see
[`architecture/changes-releases-and-cli.md`](architecture/changes-releases-and-cli.md).

- **FR-326**: Whatever alters the files of a project the server owns must
  make a new **change**, wherever it comes from: a push, a README or a
  price saved, an upload, a deletion, a slice saved into the project. A
  project whose text a repository owns must have none: git is its history.
- **FR-327**: A change must hold the project's complete list of files,
  its number within the project, its author, its time, where it came
  from and a description. What the web makes must be described
  automatically. A file that did not change must not take more space.
- **FR-328**: The project page must lead to its changes and releases, with
  what each change added, changed, renamed and removed, and must let a
  member read a text file of any change, compare it with another's, and
  download a file or the whole change.
- **FR-329**: A member must be able to go back to a change, or bring
  back one of its files. It must make a new change and discard none.
- **FR-330**: A member must be able to edit a change's description, and
  mark a change to be **kept**.
- **FR-331**: An owner must be able to **purge** old changes, chosen by
  date, by how many to leave, and by project. It must report what would
  go and the space freed before doing it. It must delete the heavy files
  and, only when asked, scripts and documents; the change's record and
  file list must stay. It must never touch the latest change, one that is
  or was released, a kept one, or content anything else still uses.
- **FR-332**: A push must name the change it started from, and must be
  refused, changing nothing, when there is a newer one. It must take
  effect whole or not at all.
- **FR-333**: A push must send only the content the catalog lacks, and
  an interrupted transfer must resume. A member must be able to push only
  some of the files they changed.
- **FR-334**: A file deleted or renamed must be recorded as such. It must
  stay in the changes that had it.
- **FR-335**: The platform must ship a command-line tool that clones a
  catalog the server owns, whole or in part, into a folder; creates
  projects; pushes and pulls; undoes what was not pushed; and reads,
  compares, restores and releases changes.
- **FR-336**: The tool must never overwrite work silently: a file changed
  on both sides must stop a pull until the member chooses a side. A file
  that was not downloaded must not be taken for a deleted one.
- **FR-337**: The tool must leave out files matching the clone's
  `.pzignore`. An ignored file must be neither sent nor deleted on the
  server.
- **FR-338**: The tool must be usable by an AI agent: machine-readable
  output, a dry run, documented exit codes, no question when nobody is
  there to answer, and a confirmation before a push that deletes most of
  a project.
- **FR-339**: An API token must not manage accounts, passwords or tokens,
  and must not start, pause, resume or cancel a print, nor confirm that a
  bed is clear.
- **FR-340**: A change must reach nobody but those who ask for it until a
  member makes a **release** of it, with its own number and notes. The
  grid, the project page, prices, kits, generators, the Lab and the
  command line must use the latest release by default. A project never
  released must stay out of the grid unless asked for. Moving, archiving
  and deleting a project, its shop links and its saved defaults must take
  effect at once.
- **FR-341**: A member must be able to pick any change or release of a
  project and use it in full: its page, price, generator, slicing and
  printing. Its page must say that it is not what the others have. It
  must appear in no listing. What was generated, sliced and printed with
  it must be the project's once it is released.
- **FR-342**: Releasing must show every change that goes in, and the
  projects it reads files from that have something unreleased. It must
  accept any change, an older one included, and several projects at once,
  all or none.
- **FR-343**: Each file on a project's page must show the change that last
  altered it, up to the change shown, and lead to it.

## 4. Non-Functional Requirements

### 4.1 Performance

- **NFR-001**: A catalog page of 100 projects must render server-side in
  under 500 ms at the 95th percentile, excluding image transfer.
- **NFR-002**: Cost computation for a project, including a kit resolved
  to the depth cap, must complete in under 200 ms.
- **NFR-003**: Slice-summary extraction, thumbnail generation,
  repository sync and customizer runs must run as background jobs and
  must never block a request.
- **NFR-027**: A slice of a typical single-plate 3MF must finish within
  two minutes on the cluster, and the Lab's G-code preview must stay
  interactive on a 100 MB G-code on a recent laptop, parsing off the
  page's main thread.
- **NFR-028**: Printer status shown in the UI must be at most five
  seconds old while the page is open, and a printer silent for thirty
  seconds must be shown offline.
- **NFR-004**: The platform must never read a project's binary geometry
  to render its page. Everything a page shows must come from the
  database.

### 4.2 Security

The threat model is a private local network with a handful of known
users. The
controls below protect against mistakes — a bad zip, a script that runs
away, a leaked token — not against hostile tenants.

- **NFR-005**: Passwords must be hashed with Argon2ID.
- **NFR-006**: Every endpoint must enforce catalog membership
  server-side. The frontend hiding a control is UX only.
- **NFR-007**: Stored files must not be publicly readable. Every file
  must be reachable only through a signed URL the platform issued after
  a membership check.
- **NFR-008**: All file writes must be confined to the target catalog's
  own storage prefix, verified after path resolution, so a crafted
  filename cannot escape it.
- **NFR-009**: Archive extraction must be hardened against path
  traversal, absolute paths, symlinks and decompression bombs.
- **NFR-010**: Repository cloning must run with a size cap and a time
  cap, and must treat the repository's contents as untrusted input to
  the importer. Nothing in a cloned tree is executed during import.
- **NFR-011**: Any server-side execution of a catalog's own scripts
  (FR-202, FR-271 – FR-280), slicing (FR-299 – FR-308) — introspection
  and preset resolution included — must run in a
  separate container as an unprivileged user, with a read-only root
  filesystem, no network access, no filesystem access outside its own
  run directory, and CPU, memory and time limits.
- **NFR-025**: Only the printer bridge may reach the printers' network;
  a network policy must keep every other component, the slicer sandbox
  included, off it.
- **NFR-026**: Printer credentials must be encrypted at rest with a key
  from the environment, accepted by the API but never returned, and
  never logged.
- **NFR-012**: Login must be rate-limited.
- **NFR-013**: Secrets must come from the environment and must never be
  committed. The application must refuse to start with a default secret
  outside debug mode.
- **NFR-023**: The web application, the API and the MCP server must be
  reachable only from the local network. Nothing is exposed to the
  internet; remote use goes through the bot that calls the MCP server.

### 4.3 Usability

- **NFR-014**: A member with no git knowledge must be able to add a
  project — upload, title, description, cover — without leaving the
  browser.
- **NFR-015**: Every error surfaced to a user must say what happened and
  what to do about it. Sync and upload errors especially must name the
  actual file, number or limit involved.
- **NFR-016**: The UI must be usable on a phone, since the cost of a
  print is often checked while standing at the printer.

### 4.4 Reliability

- **NFR-017**: A failed sync, a failed upload or a failed job must never
  leave a catalog in a partially imported state.
- **NFR-018**: Deletes must be soft throughout, with two exceptions:
  generated output that expires or that a member deletes (FR-279,
  FR-307), and an owner's purge of old changes (FR-331).
- **NFR-019**: The database must be the single source of truth for what
  a catalog contains. File storage holds bytes; it is never scanned to
  answer a question.
- **NFR-024**: The database and the file store must be backed up on a
  schedule to a location off the cluster node, and a restore must be
  documented and tested. Uploaded printable files exist nowhere else.

### 4.5 Internationalization

- **NFR-020**: All user-facing copy must live in a translation layer,
  with English and Spanish shipped. Code identifiers, table names, enum
  values, URL segments and documentation must be English-only.

### 4.6 Licensing

- **NFR-029**: Code included in Piezario — its own and every library it
  imports or bundles — must be under a permissive licence (MIT, BSD,
  Apache-2.0 or similar), so the project can be published. GPL-family
  programs, the slicers among them, may be used only unmodified, as
  separate processes, and are downloaded from their upstream rather than
  redistributed.

## 5. Technical Constraints

- Must use FastAPI on Python 3.13, with PostgreSQL 16 and SQLAlchemy 2.
- Must use Next.js 16 with the App Router, React 19, Tailwind v4 and
  HeroUI v3.
- Must store files behind a storage interface with a local-disk
  implementation (the default, on a persistent volume) and an
  S3-compatible one, so moving to object storage is a configuration
  change.
- Must run every schema migration through Alembic.
- Must run locally with Docker Compose, and must deploy to the owner's
  self-hosted k3s cluster with a Helm chart: images pushed to the cluster's
  Harbor registry, Traefik ingress on `.dev.lan` hostnames, PostgreSQL on
  a persistent volume. See
  [`architecture/deployment.md`](architecture/deployment.md).
- Must keep the existing Electron desktop app buildable throughout. The
  desktop app does not talk to the hosted platform.

## 6. Data Requirements

### 6.1 User Schema

```text
- id: UUID
- username: String (unique, case-insensitive)
- email: String (unique, case-insensitive)
- password_hash: String
- display_name: String (nullable)
- role: Enum (user, admin)
- preferred_locale: String (default 'es')
- active: Boolean
- created_at: DateTime
- updated_at: DateTime
```

Invariants:

- At least one active user with `role = 'admin'` at all times (FR-015).

### 6.2 Catalog Schema

```text
- id: UUID
- slug: String (unique)
- name: String
- description: Text (nullable)
- source_type: Enum (github, hosted)
- exclude: String[] (default the five noise folders)
- output_dirs: String[] (default ['out', 'output'])
- project_count: Integer (default 0)
- file_count: Integer (default 0)
- total_bytes: BigInt (default 0)
- active: Boolean
- created_at: DateTime
- updated_at: DateTime
```

Invariants:

- A `github` catalog has exactly one active CatalogSource row (§6.4).

### 6.3 Catalog Member Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- user_id: UUID (FK User, required)
- role: Enum (owner, editor)
- active: Boolean
- created_at: DateTime
```

Invariants:

- Unique active row per `(catalog_id, user_id)`.
- Every active catalog has at least one active `owner` row (FR-028).

### 6.4 Catalog Source Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, unique among active)
- repo_url: String
- branch: String (default 'main')
- subdirectory: String (nullable)
- token_ciphertext: Bytes (nullable; null for a public repository)
- sync_interval_minutes: Integer (nullable; null = manual only)
- last_commit_sha: String (nullable)
- last_synced_at: DateTime (nullable)
- last_status: Enum (never_run, running, ok, failed)
- last_error: Text (nullable)
- active: Boolean
```

Invariants:

- The token is encrypted with a key from the environment and never
  leaves the backend in plaintext except into the clone it authorizes
  (FR-205).

### 6.5 Project Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- path: String (unique per catalog)
- title: String
- description: Text (nullable)
- body: Text (README markdown, frontmatter stripped)
- tags: String[]
- status: String (nullable)
- declared_date: Date (nullable)
- materials: String[]
- printers: String[]
- profiles: String[]
- source_url: String (nullable)
- license: String (nullable)
- cover_file_id: UUID (FK ProjectFile, nullable)
- failure_risk: Enum (low, medium, high; nullable)
- labor_minutes: Numeric (nullable)
- labor_basis: Enum (part, plate; default 'part')
- shipping_cost: Numeric (nullable)
- markup_percent: Numeric (nullable)
- discount_percent: Numeric (nullable)
- yield_units: Integer (default 1)
- preferred_filament_key: String (nullable)
- customize: JSONB (nullable)
- extra_frontmatter: JSONB (unrecognized keys, preserved; FR-074)
- content_updated_at: DateTime
- active: Boolean
- created_at: DateTime
- updated_at: DateTime
```

Invariants:

- `yield_units >= 1` (FR-072).
- `path` unique per catalog among active projects; superseded paths live
  in ProjectPathHistory (FR-062).
- Cost fields are **catalog-side facts only**. Rates and prices live on
  the catalog's cost settings (§6.10), never here.

### 6.6 Project File Schema

```text
- id: UUID
- project_id: UUID (FK Project, required)
- rel_path: String (unique per project)
- kind: Enum (print, mesh, cad, script, electronics, firmware, image, doc, other)
- is_output: Boolean
- is_derived: Boolean (thumbnails and other generated assets)
- size_bytes: BigInt
- content_hash: String (sha256)
- storage_key: String (nullable; null for text that lives in git)
- origin: Enum (upload, github, generated)
- active: Boolean
- created_at: DateTime
- updated_at: DateTime
```

Invariants:

- `(project_id, rel_path)` unique among active rows.
- Rows with the same `content_hash` share one stored object (FR-084).

### 6.6a Project Change and Release Schema

```text
change:
- id: UUID
- project_id: UUID (FK Project, required)
- number: Integer (from 1, unique per project)
- path: String (the project's path then)
- event: String (what made it)
- message: Text
- author_user_id: UUID (FK User, nullable)
- channel: Enum (web, cli, mcp, sync, system)
- restored_from: Integer (nullable)
- kept: Boolean
- purged_at: DateTime (nullable)
- created_at: DateTime

files, one per file of the project:
- rel_path: String (unique per change)
- kind, is_output, size_bytes, content_hash, storage_key: as Project File
- renamed_from: String (nullable)
- purged: Boolean

release:
- id: UUID
- project_id: UUID (FK Project, required)
- number: Integer (from 1, unique per project)
- change: Integer (a number of the same project)
- notes: Text
- author_user_id, channel, created_at: as a change
```

Invariants:

- A project's `head` is the highest change it has. Its active files are
  exactly those of its `released_change`, and it has none while that is
  null.
- Only a change's `message`, `kept` and the purge marks ever change. A
  release never does.

### 6.7 Slice Summary Schema

```text
- id: UUID
- project_file_id: UUID (FK ProjectFile, required)
- project_id: UUID (FK Project, required)
- rel_path: String
- grams: Numeric (nullable)
- seconds: Integer (nullable)
- filaments: JSONB  [{ type, grams, color }]
- printer: String (nullable)
- nozzle: String (nullable)
- active: Boolean
```

Invariants:

- At most one active row per `(project_id, rel_path)`.

### 6.8 Project Component Schema

```text
- id: UUID
- parent_project_id: UUID (FK Project, required)
- component_project_id: UUID (FK Project, required)
- quantity: Integer (>= 1)
- include_parts: String[] (subset of supplies, labor, packaging, shipping)
- active: Boolean
```

Invariants:

- `parent_project_id != component_project_id`.
- Unique active row per `(parent_project_id, component_project_id)`;
  duplicates merge on import (FR-097).
- Both projects belong to the same catalog (FR-101).

### 6.9 Project Supply Line Schema

```text
- id: UUID
- project_id: UUID (FK Project, required)
- supply_key: String (the identifier, resolved against the catalog)
- quantity: Numeric (> 0)
- line_kind: Enum (supply, packaging)
- active: Boolean
```

Invariants:

- Unique active row per `(project_id, supply_key, line_kind)`.
- `supply_key` is deliberately **not** a foreign key: an imported
  README may name a supply the catalog has not recorded yet, and that
  must degrade to an unresolved line, not fail (FR-128).

### 6.10 Cost Settings Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, unique)
- currency: String (default '$')
- filament_per_kg: Numeric (nullable)
- filament_per_kg_by_type: JSONB (uppercased material -> rate)
- failure_risk_low / _medium / _high: Numeric (1.1 / 1.3 / 1.7)
- printer_price: Numeric (nullable)
- maintenance_cost: Numeric (nullable)
- lifespan_hours: Numeric (nullable)
- power_watts: Numeric (nullable)
- electricity_per_kwh: Numeric (nullable)
- labor_per_hour: Numeric (nullable; falls back to 20 at use)
- shipping_cost: Numeric (nullable)
- markup_percent: Numeric (nullable)
- tax_percent: Numeric (nullable)
- updated_at: DateTime
```

### 6.11 Filament Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- key: String (lower-kebab, unique per catalog)
- name: String
- material: String (nullable)
- brand: String (nullable)
- price_per_kg: Numeric (nullable)
- notes: Text (nullable)
- colors: JSONB  [{ name, hex }]
- active: Boolean
```

### 6.12 Supply Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- key: String (lower-kebab, unique per catalog)
- name: String
- unit: String (default 'piece')
- category: String (nullable)
- description: Text (nullable)
- image_asset_id: UUID (nullable)
- active: Boolean
```

Invariants:

- The unit price is **derived from purchases and never stored**
  (FR-118).

### 6.13 Supply Purchase Schema

```text
- id: UUID
- supply_id: UUID (FK Supply, required)
- purchased_on: Date (nullable)
- url: String (nullable; http/https only)
- notes: Text (nullable)
- package_price: Numeric (nullable)
- package_quantity: Numeric (nullable, > 0)
- counts_toward_price: Boolean (default true)
- active: Boolean
```

### 6.14 Audit Log Schema

```text
- id: UUID
- actor_user_id: UUID (FK User, nullable)
- catalog_id: UUID (FK Catalog, nullable)
- channel: Enum (web, cli, mcp, sync, system)
- action: String
- target_type: String
- target_id: UUID
- details: JSONB
- created_at: DateTime
```

Append-only. No `active`, no `updated_at`, never edited or deleted.

### 6.15 API Token Schema

```text
- id: UUID
- user_id: UUID (FK User, required)
- name: String
- token_hash: String (sha256; the token itself is shown once)
- prefix: String (first characters, for recognizing it in a list)
- channel: Enum (cli, mcp): what it is for, and how its writes are audited
- last_used_at: DateTime (nullable)
- revoked_at: DateTime (nullable)
- created_at: DateTime
```

### 6.16 Customizer Run Schema

```text
- id: UUID
- project_id: UUID (FK Project, required)
- requested_by: UUID (FK User, required)
- channel: Enum (web, mcp)
- cache_key: String (sha256 of revision, input hashes, runtime, argv)
- params: JSONB
- status: Enum (queued, running, done, failed)
- error: Text (nullable)
- started_at: DateTime (nullable)
- finished_at: DateTime (nullable)
- last_downloaded_at: DateTime (nullable)
- created_at: DateTime
```

Invariants:

- Outputs are `ProjectFile` rows with `origin = generated`, linked to the
  run, never listed among the project's own files.
- One `done` run per `cache_key`; later requests reuse it.

### 6.17 Slicer Preset Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- family: Enum (snapmaker-orca, bambu-studio)
- kind: Enum (machine, process, filament)
- name: String
- scope: String (the folder under the family: default, account)
- inherits: String (nullable)
- asset_id: UUID (FK CatalogAsset in the profiles tree; null for a slicer's system preset)
- resolved: JSONB (nullable; printer model, nozzle, layer height, filament type, colour)
- resolve_error: Text (nullable)
- active: Boolean
```

### 6.18 Slice Job Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- input: project file or customizer run file (one of, required)
- slicer_version_id: UUID (FK SlicerVersion, required)
- requested_by: UUID (FK User, required)
- family: Enum
- presets: JSONB (machine, process, filament per slot, spool per slot)
- plate: Integer (0 = all)
- cache_key: String
- status: Enum (queued, running, done, failed)
- error: Text (nullable)
- log_tail: Text (nullable)
- summary_id: UUID (FK SliceSummary, nullable)
- started_at, finished_at, last_used_at, expired_at: DateTime (nullable)
```

### 6.18a Slicer Version Schema

```text
- id: UUID
- family: Enum (snapmaker-orca, bambu-studio)
- version: String
- source_url: String (the upstream release asset)
- sha256: String (computed; checked against upstream's when published)
- status: Enum (installing, testing, installed, active, failed, removed)
- test_result: JSONB (nullable; time, grams, unresolved presets)
- error: Text (nullable)
- installed_by: UUID (FK User), installed_at, activated_at: DateTime (nullable)
```

Invariant: at most one `active` version per family.

### 6.19 Printer Schema

```text
- id: UUID
- catalog_id: UUID (FK Catalog, required)
- name: String
- kind: Enum (bambu, moonraker)
- model: String
- nozzle_mm: Numeric
- address: String
- serial: String (nullable)
- credentials: Bytes (encrypted, nullable)
- status: JSONB (state, job, progress, layer, remaining, temperatures, filaments, error)
- status_at: DateTime (nullable)
- bed_clear: Boolean (false after every finished, failed or cancelled print)
- active: Boolean
```

### 6.20 Print Job Schema

```text
- id: UUID
- printer_id: UUID (FK Printer, required)
- slice_job_id: UUID (FK SliceJob, required)
- plate: Integer
- slot_mapping: JSONB
- position: Integer (queue order)
- status: Enum (queued, waiting_bed, uploading, printing, paused, finished, failed, cancelled)
- requested_by: UUID (FK User, required)
- error: Text (nullable)
- started_at, finished_at: DateTime (nullable)
- reported_seconds: Integer (nullable)
```

Invariants:

- At most one job per printer is `uploading`, `printing` or `paused`.
- A job moves to `uploading` only when its printer is idle and
  `bed_clear` is true; starting it sets `bed_clear` to false.

## 7. Integration Requirements

### 7.1 Source Control

- **IR-001**: The platform must integrate with GitHub read-only, over
  HTTPS, for public and private repositories. Access to a private
  repository uses a fine-grained, read-only token scoped to that
  repository (FR-204, FR-205).

### 7.2 Assistants

- **IR-006**: The platform must expose its MCP server (§3.14) at an
  in-cluster service address and a `.dev.lan` hostname, so a bot running
  on the same cluster or network can reach it with a bearer token.
- **IR-009**: The command-line tool must need nothing but the backend's
  API over HTTP: no database, no share, no cluster access.

### 7.3 Printers

- **IR-007**: Bambu Lab printers must be reached over their LAN
  protocol — MQTT over TLS on port 8883 for status and commands, FTPS on
  port 990 for uploads — in LAN mode, with Developer mode where the
  firmware requires it for third-party control. The Bambu cloud is
  never used.
- **IR-008**: Klipper-based printers, the Snapmaker U1 among them, must
  be reached through the Moonraker HTTP and WebSocket API: file upload,
  print start, pause, resume, cancel, and status subscription.

## 8. Withdrawn Requirements

The platform was first specified as a multi-tenant marketplace with
buyers, paid access and social features. It is now an internal tool,
and the requirements below were withdrawn with that change. Their
numbers are not reused.

- **Functional**: FR-001, FR-007 – FR-008, FR-011 – FR-012, FR-017 –
  FR-018, FR-024 – FR-026, FR-029, FR-034, FR-036 – FR-038, FR-047,
  FR-049, FR-051, FR-056 – FR-059, FR-077, FR-088, FR-111, FR-145,
  FR-147 – FR-166, FR-172 – FR-174, FR-176 – FR-185, FR-187 – FR-197,
  FR-203, FR-206 – FR-207, FR-209 – FR-212, FR-214 – FR-219, FR-222,
  FR-224 – FR-225, FR-229 – FR-270
- **Non-functional**: NFR-021 – NFR-022
- **Integration**: IR-002 – IR-005

Withdrawn later, as not needed:

- **FR-281**: a generated file's cost card estimated from the project's
  slice summaries. An estimate borrowed from another variant would
  mislead; the real cost comes from slicing the generated file on the
  server (§3.15, FR-303).

- **FR-053**: a `.zip` uploaded to a hosted catalog walked into new
  projects. Projects are created one at a time (FR-055, FR-293), and a
  `.zip` uploaded into a project still expands into it (FR-052).
