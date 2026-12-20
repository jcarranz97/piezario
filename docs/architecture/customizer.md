# Customizer

How a buyer turns a parametric project into their own printable file —
a name on a tag, a size on a box — without the maker in the loop and
without either of them installing anything.

The desktop app already does this (`web/lib/customize*.ts`,
`web/scripts/describe_generator.py`). This page is that design carried
to a server that runs strangers' scripts on behalf of other strangers,
which is the part that changes.

---

## Who runs it

**The buyer, self-service.** Anyone who can download a project can
generate from it (FR-271). The maker publishes the generator once and
never sees an individual order unless they look.

The form itself is visible to anyone who can *view* the project, so a
prospective buyer sees what they would be able to change. Pressing
Generate is a download in disguise, so it goes through the same gate a
download does (FR-271, [access control](access-control.md)).

```mermaid
sequenceDiagram
    autonumber
    actor Buyer
    participant UI as Browser
    participant API as FastAPI
    participant Q as Run queue
    participant SB as Sandbox runner
    participant S3 as Object storage

    Buyer->>UI: fills the form, presses Generate
    UI->>API: POST /projects/{id}/customize {params}
    API->>API: download gate (same as a file download)
    API->>API: validate params against the stored schema → argv
    API->>API: cache key = project rev + input hashes + argv
    alt cached
        API-->>UI: 200 + finished run
    else new
        API->>Q: enqueue run
        API-->>UI: 202 + run_id
        Q->>SB: assemble run dir, execute, collect out/
        SB->>S3: store outputs (content-addressed)
        UI->>API: GET /customize-runs/{run_id} (poll)
        API-->>UI: done + signed download links
    end
```

## The form comes from the script

As on the desktop, the form is **not declared** in the platform. The
generator is a `click` command; introspecting it yields the parameter
list, and the `customize:` block in the README only orders and labels
the fields a buyer sees first (FR-272). `DEPENDENT_DEFAULTS` and
`MULTI_FIELDS` keep their desktop meaning.

Introspection imports the script, which executes it. So it runs in the
**same sandbox** as a generation, once per sync or upload of the
project, and its result is stored as `customize_schema` on the project.
A script that fails to introspect leaves the project downloadable and
the customizer hidden, with the error on the owner's sync review
(FR-280).

## Validation is the trust boundary

`toArgv` in the desktop app was written to survive this move, and it is
ported unchanged in spirit (FR-273):

- only parameters the stored schema declares are accepted;
- numbers must parse as numbers, choices must be one of the choices;
- **no filesystem path ever comes from the browser.** A parameter bound
  with `from_catalog:` receives an id (a font, a filament) and the
  server resolves it to a path inside the run directory;
- `from_catalog: filaments` stays presets, not a limit: any `#rrggbb`
  is accepted. `from_catalog: fonts` stays a closed list.

## The run directory

A generator rarely reads only its own folder. A name-on-a-part script
typically starts from a mesh the designer downloaded into a *sibling*
project, and on the platform that mesh is a hosted attachment, not a
file in git. The sandbox can see nothing outside its run directory
(NFR-011), so the directory is **assembled** before every run (FR-274):

```text
run/                         # the only thing the sandbox can see
├── catalog.yaml             # read-only, filaments resolved from it
├── fonts/                   # only the fonts the form can select
└── models/
    └── tags/
        ├── plain/
        │   └── Tag.3mf      # hosted attachment of another project
        └── custom-name/     # the project being generated
            ├── name_tag.py
            ├── helpers.py
            └── out/         # writable; collected afterwards
```

What goes in is declared, not guessed:

```yaml
customize:
  script: name_tag.py
  inputs:                    # extra paths relative to the project
    - ../plain/Tag.3mf
```

Paths are relative to the project, resolved inside the catalog root, and
refused if they escape it. Each input must resolve to a file the
platform holds — a git file at the synced commit or a hosted attachment.
A declared input that is missing is reported at sync, not at the
buyer's first Generate.

Inputs are copied by content hash, so the run directory is cheap to
build and two runs never share a writable file.

## Runtimes, not installs

The sandbox has no network, so a generator cannot `pip install` its
dependencies at run time. Instead the platform ships a small set of
**runtime images** with pinned libraries, and a generator names one
(FR-275):

```yaml
customize:
  runtime: cad-py312         # build123d, trimesh, manifold3d, numpy, click, rich
```

Adding a library is a platform release, not a catalog change. That is
deliberate: a per-catalog dependency build is a supply-chain surface and
a cold-start cost the first release does not need. A script that
imports something its runtime lacks fails introspection, and the owner
is told which module.

## Running

| Limit | Default | Why |
|---|---|---|
| Concurrent runs per user | 1 | One click, one CPU |
| Runs per user per hour | 20 | Generation is CPU-bound and minutes long |
| Wall clock | 5 min | Refuse rather than hang (NFR-011) |
| Memory | 2 GB | OCC is greedy on booleans |
| Output size | 200 MB | A runaway loop should not fill storage |

Runs are **started and polled, never awaited** (FR-276). The cache key
is the project's source revision, the hashes of every input, the
runtime image digest and the exact argv. The same parameters twice cost
nothing.

## Output

Generated files are an **artifact of a request, never catalog content**
(FR-278):

- they are served only to the user who requested them and to the
  catalog owner and editors;
- they inherit the project's access level — a variant of a paid
  project is as paid as the project;
- they are kept 30 days after their last download, then deleted and
  regenerable from the cache key; they do not count against the owner's
  quota (FR-279).

A generated `.3mf` is not sliced, so it has no grams or seconds of its
own. Its cost card uses the project's slice summaries, labelled as an
estimate (FR-281).

## For the owner

Per project, the owner can switch the customizer off without editing
the README, see recent runs with their parameters and outcome, and read
the last introspection or run error in plain language (FR-280).
