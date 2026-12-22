# Piezario Documentation

**Piezario** is the internal tool of a small 3D-printing business: the
place its members find a project's printable files, see what a print
costs, and generate the customized variant an order needs. It began as a
desktop app that read a folder off disk; this documentation describes
the **hosted web version**, which is self-hosted on a local network so that
several people can share one catalog.

Customers never see it. They order and pay on a separate storefront;
Piezario is where that order is fulfilled. Outside that network, the catalog is
reached through a chat bot that talks to Piezario's MCP server on the
local network.

A **project** is one buildable thing. Usually that is a single printable
part — a keychain, a stamp, a lithophane — but it may equally be a whole
build: printed parts, purchased hardware, electronics, firmware and
assembly notes. Nothing declares which kind it is; the platform derives
that from what the project contains.

!!! info "Where it stands"
    The hosted platform is in use; what is built and what is next is in
    the [roadmap](roadmap.md). The Electron desktop app in `desktop/` and
    the Next.js reader in `web/` continue to work against a local catalog
    folder and are unaffected.

## How it fits together

```mermaid
graph LR
    Members["Members<br/>on the local network"]
    Bot["Chat bot<br/>remote access"]
    PZ["pz<br/>a member's terminal"]

    subgraph Cluster["Self-hosted k3s cluster — LAN only"]
        Web["Next.js<br/>frontend"]
        API["FastAPI<br/>backend + worker"]
        MCP["MCP server"]
        DB[("PostgreSQL")]
        FS[("File store<br/>printable files")]
        SB["Customizer<br/>sandbox jobs"]
    end

    GH[("GitHub<br/>catalog repository")]

    Members --> Web --> API
    Bot --> MCP --> API
    PZ -- "clone, push" --> API
    API --> DB
    API -- "signed URLs only" --> FS
    API -- "read-only clone" --> GH
    API -- "runs generators" --> SB

    classDef core fill:#c2410c,stroke:#9a3412,color:#fff
    class Web,API,MCP core
```

## What it does

- **One catalog, several members** — each person has their own account;
  everyone in a catalog sees and edits the same projects, inventory and
  prices.
- **GitHub for the recipe, uploads for the geometry** — READMEs,
  generator scripts and `catalog.yaml` sync from the catalog repository;
  `.3mf` and `.stl` files are uploaded to each project and stored by the
  platform.
- **The desktop app's cost model** — filaments, supplies, machine rates,
  labor, markup and tax, shared by the catalog's members.
- **Customizer** — run a project's generator script on the server, in a
  sandbox, and download the result.
- **Lab and printers** — slice any file on the server with the
  catalog's own presets, watch the G-code layer by layer in the browser,
  and queue it on a printer in the house.
- **Versions and `pz`** (Phase 9) — clone a catalog into a folder, push
  changes from a terminal as numbered versions, and go back to any of
  them.
- **MCP server** — search, prices, inventory updates, customizer runs
  and printer status for an assistant on the local network.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | FastAPI (Python 3.13), one image for API and worker |
| Database | PostgreSQL 16 |
| Frontend | Next.js 16 (App Router) + React 19 |
| Styling | Tailwind v4 + HeroUI v3 |
| Auth | JWT (HS256) + Argon2ID; personal API tokens for `pz` and MCP |
| File storage | Local disk on a persistent volume, S3-compatible optional |
| MCP server | Python, streamable HTTP |
| Command line | Rust, one static program |
| Deployment | Helm on a self-hosted k3s cluster; Docker Compose locally |
| Documentation | MkDocs Material |
