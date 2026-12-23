# MCP Server

How the catalog is reached from outside the local network: a chat bot,
running
on the same cluster, calls Piezario's MCP server, which calls the
backend's API as the user who owns the token.

The design copies colony's `mcp-server/`, which already works on the
same cluster: a thin, stateless FastMCP wrapper over the REST API that
holds no credentials of its own.

---

## Shape

```mermaid
sequenceDiagram
    autonumber
    actor Owner as Member, off the network
    participant Bot as Chat bot (in cluster)
    participant MCP as piezario-mcp
    participant API as piezario-backend
    participant DB as PostgreSQL

    Owner->>Bot: "how much is the pencil with a name?"
    Bot->>MCP: tools/call get_cost {project: "pencil custom name"}
    Note right of Bot: Authorization: Bearer pz_…
    MCP->>API: GET /catalogs/{id}/projects?search=… (same token)
    API->>DB: token hash → user → memberships
    API-->>MCP: matching project
    MCP->>API: GET /projects/{id}/cost
    API-->>MCP: cost card
    MCP-->>Bot: a short text table
    Bot-->>Owner: "Estimate: 7.85 (landed 4.10, 70% markup, tax 8%)."
```

- **No credentials of its own.** The bot sends a personal API token
  (FR-285) on every request; the MCP server forwards it unchanged to the
  backend. The backend authorizes it exactly like a web request, by the
  token owner's memberships, and records channel `mcp` in the audit log.
- **No business logic.** Every tool is one or two API calls and a
  formatter. Pricing, validation and the customizer live in the backend
  and are not reimplemented here (FR-284).
- **Stateless.** Nothing is cached between calls; two replicas are safe.

## Tools

Tools take human-friendly arguments — a catalog slug, a search string, a
supply key — and resolve them to IDs with a lookup call, because a chat
message never contains a UUID. A tool that matches more than one project
returns the candidates instead of guessing.

### Read (FR-287)

| Tool | Arguments | Returns |
|---|---|---|
| `list_catalogs` | — | The caller's catalogs, with role and project count |
| `search_projects` | `query`, `catalog?`, `tag?`, `capability?` | Up to 10 matches: title, path, badges, whether it has printable files and a customizer |
| `get_project` | `project` (path or search) | Facts, components, supply lines, files grouped by kind |
| `get_cost` | `project`, `filament?` | The cost card as a compact table, unresolved supplies named |
| `list_filaments` | `catalog?` | Name, material, colors, price per kg |
| `list_supplies` | `catalog?`, `query?` | Name, unit, derived unit price, last purchase |
| `get_customizer` | `project` | The form: each field, its type, default and choices |
| `get_run` | `run_id` | A customizer run's status, error, and file links once done |

### Write (FR-288)

| Tool | Arguments | Effect |
|---|---|---|
| `record_purchase` | `supply`, `package_price`, `package_quantity`, `date?`, `url?` | Adds a purchase; returns the new unit price |
| `set_filament_price` | `filament`, `price_per_kg` | Updates the spool price |
| `set_target_price` | `project`, `price`, `confirm?` | Back-solves markup or kit discount (FR-142); a kit above its parts returns the proposal and needs `confirm: true` |
| `start_customizer` | `project`, `params` | Starts a run (or returns the cached one) |

There is deliberately no tool that deletes, changes members, touches a
GitHub source or uploads files (FR-289). Those are rare, consequential,
and better done in front of the web UI.

## Results are for a chat

Tool results are plain text sized for a phone (FR-290):

```text
Pencil container (custom name) — Estimate
  Filament      2.31   (186 g PLA, 4 colors)
  Machine       0.93   (5 h 45 m)
  Labor         0.67
  Landed        3.91
  Profit (70%)  2.74
  Tax (8%)      0.53
  Price         7.18
Unresolved: none
```

Files are never returned as bytes. A finished customizer run returns a
signed download link (FR-168), which is only reachable from the home
network or over the VPN; the bot reports that the file is ready and the
member downloads it when back at a machine that can slice it.

## Package layout

```text
mcp-server/
├── pyproject.toml          # fastmcp, httpx, pydantic-settings
├── Dockerfile
└── piezario_mcp/
    ├── server.py           # FastMCP app, transport, auth header passthrough
    ├── config.py           # PIEZARIO_API_URL, MCP_HOST, MCP_PORT, MCP_PATH
    ├── client.py           # httpx client; forwards the caller's bearer token
    ├── resolve.py          # catalog / project / supply name → id
    ├── format.py           # cost card, file list, run status → text
    └── tools/
        ├── catalog.py      # list_catalogs, search_projects, get_project
        ├── cost.py         # get_cost, set_target_price
        ├── inventory.py    # list_filaments, list_supplies, record_purchase,
        │                   # set_filament_price
        └── customizer.py   # get_customizer, start_customizer, get_run
```

| Variable | Default | Purpose |
|---|---|---|
| `PIEZARIO_API_URL` | `http://piezario-backend:8000/api/v1` | Backend base URL (in-cluster Service) |
| `MCP_HOST` | `0.0.0.0` | Bind address |
| `MCP_PORT` | `8002` | Bind port |
| `MCP_PATH` | `/mcp` | HTTP path |
| `PIEZARIO_REQUEST_TIMEOUT` | `30` | Per-request timeout (seconds) |

## Wiring the bot

1. In the web UI, **Account → Access tokens**, make one for the bot, named
   after it, and copy the `pz_…` token.
2. Put it in the bot's Kubernetes Secret.
3. Point the bot at the in-cluster Service:

   ```yaml
   mcp_servers:
     piezario:
       url: "http://piezario-mcp.piezario.svc.cluster.local:8002/mcp"
       headers:
         Authorization: "Bearer ${PIEZARIO_TOKEN}"
   ```

4. Allow it in the bot's egress `NetworkPolicy`: the `piezario-mcp` pods
   on port 8002, and nothing else in the `piezario` namespace. Use a pod
   selector, not the ingress IP: the ingress address is DNATed to the
   Traefik pod, so an `ipBlock` on it never matches.

Tokens are shared with the `pz` command line and are made
in the same place. One made for the bot is audited as `mcp`, one for a terminal as
`cli`. Neither can manage accounts or tokens, or move a printer (FR-339),
so the limits of FR-289 and FR-317 hold even if a tool here were wrong.

The tools read the latest **release** of each project (FR-340). A change
being tried has an id of its own, and is reached only by asking for it.
Releasing is not a tool: it is a member's decision, on the web or with `pz`.

The token acts as the user who created it. A bot shared by several members
can hold one token per person, or one shared token from an account made for
the bot and added to the catalog as an editor; the second keeps the
audit log saying "bot" rather than naming whichever member set it up.

## Related requirements

MCP server: §3.14 (FR-284 – FR-290). API tokens: FR-285, FR-286 and
[`database-schema.md`](database-schema.md#api-tokens). Reachability:
NFR-023, IR-006. Deployment: [`deployment.md`](deployment.md).
