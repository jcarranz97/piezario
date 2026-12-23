# Repository Layout

Where the new code goes, why it lives beside the old code instead of
replacing it, and the one duplication this decision creates that has to
be managed deliberately.

## The short answer

Five **new** top-level folders: `backend/`, `frontend/`, `mcp-server/`,
`cli/` and `helm/`. Nothing in `web/` or `desktop/` moves, is renamed, or is
edited to accommodate them. The hosted platform is a new product in
the same repository, not a rewrite of the existing one.

```mermaid
flowchart TB
    subgraph Repo["piezario/ — one repository"]
        direction TB
        subgraph Existing["Ships today — frozen"]
            W["web/<br/>Next.js reader<br/>walks a folder on disk"]
            D["desktop/<br/>Electron shell<br/>packages web/ as an AppImage"]
        end
        subgraph New["The hosted platform — new"]
            B["backend/<br/>FastAPI + PostgreSQL"]
            F["frontend/<br/>Next.js web app"]
            M["mcp-server/<br/>MCP over HTTP"]
            C["cli/<br/>pz, in Rust"]
            H["helm/piezario<br/>k3s deployment"]
        end
        DOC["docs/ · mkdocs.yml<br/>design docs for the hosted platform"]
        CI["docker-compose.yml · .github/workflows<br/>shared tooling, path-filtered"]
    end

    D -- "spawns" --> W
    F -- "HTTP" --> B
    M -- "HTTP" --> B
    C -- "HTTP" --> B

    classDef old fill:#57534e,stroke:#44403c,color:#fff
    classDef new fill:#c2410c,stroke:#9a3412,color:#fff
    class W,D old
    class B,F,M,C,H new
```

| Folder | What it is | Status |
|---|---|---|
| `web/` | Next.js app that reads a catalog **folder** and renders it | Ships today. Frozen for this project. |
| `desktop/` | Electron shell that packages `web/` into an AppImage | Ships today. Frozen for this project. |
| `backend/` | FastAPI + PostgreSQL API and job worker | New, Phase 0 scaffold |
| `frontend/` | Next.js app that talks to `backend/` over HTTP | New, Phase 0 scaffold |
| `runtimes/` | Sandbox images: generator runtimes, and slicer runtimes from Phase 5 | New, Phase 4 |
| `mcp-server/` | MCP server, a thin client of `backend/` | New, Phase 6 |
| `cli/` | `pz`, the command line: a client of `backend/` like the MCP server ([`changes-releases-and-cli.md`](changes-releases-and-cli.md)) | New, Phase 9 |
| `helm/piezario/` | Helm chart for a self-hosted k3s cluster | New, Phase 1 |
| `docs/` | These documents | Exists |

Yes, that means **two Next.js applications in one repository**. That is
a real cost and it is deliberate — see "What happens to `web/`" below.

## Why one repository

The alternative was a separate `piezario-web` repository, which is
tempting because the two products share no code today.

| Alternative | Why we rejected it |
|---|---|
| A separate repository | The importer's core invariant then lives in two repositories, and the shared fixture corpus that keeps `web/` and `backend/` agreeing (below) becomes a cross-repo dependency. One product, one issue tracker |
| Rename `web/` → `desktop-web/` and take the good name | A rename touches every path in `desktop/main.js`, `stage.js`, CI and `AGENTS.md` — churn in the one component that currently works, for cosmetics |
| Build the hosted app *inside* `web/` | The two have opposite invariants: `web/` must never have a database, `backend/` is nothing but one. Sharing a folder would mean sharing dependencies and lint config between apps that disagree at the root |

The deciding argument is the invariant: the desktop reader and the
hosted importer must agree on what a project is, and one repository lets
one CI job prove it.

## Why the command line is in Rust

It is the one part that runs on a member's computer, beside whatever
Python or Node they have, so it ships as **one file with nothing to
install under it**. It also hashes gigabytes and walks large folders,
where a compiled program is felt. The cost is a third language in the
repository, kept small by giving it no rules of its own: what a project
is, what may be uploaded and who may do it stay in the backend.

Its libraries follow the same licence rule as everything else (NFR-029).
CI runs `cargo fmt --check`, `cargo clippy` and `cargo test` on changes
under `cli/`, in the workflow the rest of the hosted platform uses.

## What happens to `web/`

**It stays. Indefinitely.**

This is worth stating plainly because the instinct is to assume the
hosted app eventually absorbs it. It does not: the desktop app keeps
working against a local folder with no account and no network, and it
does not talk to the hosted platform at all. Something has to render a
folder offline, and that something is `web/`.

So the long-term shape is:

- `web/` — the offline renderer. Reads a folder, no database, no auth.
- `frontend/` — the hosted renderer. Reads an API, has auth,
  memberships, uploads and the server-side customizer.
- `desktop/` — packages `web/`. Unchanged.

They will drift in appearance, and that is acceptable. What must **not**
drift is the meaning of a catalog — which brings us to the real problem
this layout creates.

## The invariant problem

The core invariant — *a folder with no non-output subfolders is a project*
— is the one rule everything else derives from. It exists in the
repository today in **two** implementations that must agree:

1. `web/lib/catalog.ts` → `walk()` (TypeScript)
2. `web/scripts/thumbnail.py` → `is_model_dir()` (Python)

Adding `backend/app/imports/walker.py` makes it **three**. That is a
material risk, and [`catalog-sources.md`](catalog-sources.md) claims the
rule "lives once, server-side" — true within the backend, but not true
of the repository.

Three mitigations, in order of how much they buy:

- **A shared fixture corpus.** One directory of pathological trees —
  empty folders, output dirs, dot-prefixed folders, a generator's `out/`,
  a nested category that is also a project's parent, `venv/` at depth — plus
  a JSON file naming the expected projects and categories. Every
  implementation runs against it in CI. This is cheap and catches the
  drift that actually happens.
- **The backend is the reference.** When implementations disagree,
  `backend/app/imports/walker.py` is right and the others are the bug.
  Say so in `AGENTS.md`.
- **Extract it properly, later.** If the rule changes more than once
  after Phase 2, collapse `web/`'s copy by having the desktop call a
  local importer rather than re-deriving. Not worth doing pre-emptively.

The fixture corpus belongs in Phase 2, alongside the importer itself,
and is on the roadmap there.

## Shared tooling

Four things live at the root and serve every folder:

- **`docker-compose.yml`** — today it runs only the `docs` service.
  Phase 0 adds `backend`, `worker`, `postgres`, `frontend` and
  `mcp-server`. It never runs
  `web/` or `desktop/`; those keep their own npm scripts.
- **`.github/workflows/`** — `deploy-docs.yml` exists. Phase 0 adds a
  `ci.yml` using path filters (`dorny/paths-filter`) so a change under
  `frontend/` does not run Ruff, and a change under `web/` does not run
  pytest, and builds and pushes the `backend`, `frontend`, `mcp-server`
  and customizer runtime images to the cluster's Harbor registry. The
  existing `test.yml` and `release.yml` for the desktop app are left
  alone.
- **`.markdownlint.json`** — repository-wide.
- **`AGENTS.md` files** — one per component, each authoritative for its
  own folder. The root `AGENTS.md` stays authoritative for the desktop
  product; `docs/` is authoritative for the hosted platform.

Port allocation, so nothing collides while all of it runs at once:

| Service | Port | Notes |
|---|---|---|
| `web/` dev server | 3000 | existing, unchanged |
| `frontend/` | 3001 | container 3000 |
| `backend/` | 8100 | container 8000 |
| `mcp-server/` | 8102 | container 8002 |
| `postgres` | 5433 | container 5432 |
| `docs` | 2013 | |

## Naming

`backend/` and `frontend/` are deliberately generic, matching
`printforhelp` so the two projects read the same way. The cost is that
`frontend/` and `web/` are near-synonyms describing different things,
which is genuinely confusing on first read — the folder table above and
this section are the mitigation. `web/` was not renamed for the reason
in the rejected-alternatives table.

## Sequencing

Nothing about `web/` or `desktop/` changes in any phase. If a change
appears to require editing `web/`, that is a signal the change is in the
wrong place — with one exception: the shared fixture corpus runs against
`web/lib/catalog.ts` and `web/scripts/thumbnail.py` in CI, so a
divergence it finds may be fixed on either side.

`frontend/` and `web/` do not share a component library. They will look
similar and diverge in what they can assume — `frontend/` has a user,
memberships and an API, `web/` has none of them — and a shared library
extracted before that settles is usually shaped like whichever app came
first. The customizer form is ported by copy, not by import.

## Related requirements

The importer and its invariant: §3.4, and
[`catalog-sources.md`](catalog-sources.md#the-core-invariant). Component
architecture: [`backend.md`](backend.md), [`frontend.md`](frontend.md),
[`mcp-server.md`](mcp-server.md) and [`deployment.md`](deployment.md).
