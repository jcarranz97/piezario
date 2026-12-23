# Customizer

How a member turns a parametric project into the file an order needs —
a name on a tag, a size on a box — from the browser or the bot, without
installing anything.

The desktop app already does this (`web/lib/customize*.ts`,
`web/scripts/describe_generator.py`). This page is that design carried
to a shared server, where the parts that change are where the script's
inputs come from, where its libraries come from, and where its output
goes.

---

## Who runs it

**Any member of the catalog** (FR-271), from the project page or through
the MCP server (FR-288). An order arrives on the storefront, a member
types the customer's name into the form, and downloads the file to
slice.

```mermaid
sequenceDiagram
    autonumber
    actor Member
    participant UI as Browser
    participant API as FastAPI
    participant Q as Run queue
    participant SB as Sandbox runner
    participant S3 as Object storage

    Member->>UI: fills the form, presses Generate
    UI->>API: POST /projects/{id}/customize {params}
    API->>API: membership check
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
the fields shown first (FR-272). `DEPENDENT_DEFAULTS` and
`MULTI_FIELDS` keep their desktop meaning.

Introspection imports the script, which executes it. So it runs in the
**same sandbox** as a generation, once per sync or upload of the
project, and its result is stored as `customize_schema` on the project.
A script that fails to introspect leaves the project downloadable and
the customizer hidden, with the error on the owner's sync review
(FR-280).

## Validation is the trust boundary

`toArgv` in the desktop app was written to survive this move, and it is
ported unchanged in spirit (FR-273). The users are trusted, but
the form still reaches a shell command, and a stray value should fail
validation rather than become an argument:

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
project, and on the platform that mesh is an uploaded file, not a
file in git. The sandbox can see nothing outside its run directory
(NFR-011), so the directory is **assembled** before every run (FR-274):

```text
run/                         # the only thing the sandbox can see
├── catalog.yaml             # read-only, filaments resolved from it
├── fonts/                   # only the fonts the form can select
└── models/
    └── tags/
        ├── plain/
        │   └── Tag.3mf      # uploaded file of another project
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
platform holds — a git file at the synced commit or an uploaded file.
A declared input that is missing is reported at sync, not at the
first Generate.

Inputs are copied by content hash, so the run directory is cheap to
build and two runs never share a writable file.

## Runtimes, not installs

The sandbox has no network, so a generator cannot `pip install` its
dependencies at run time. Instead the platform ships a small set of
**runtime images** with pinned libraries, and a generator names one
(FR-275):

```yaml
customize:
  runtime: freecad           # usually left out; see below
```

Left out, the runtime follows the scripts: a project whose Python files
import `FreeCAD`, and none `build123d`, gets `freecad`; anything else
`cad-py312`. (build123d scripts may call `freecadcmd` for an optional
export, which does not make them FreeCAD generators.)

Besides the project's own files and its declared `inputs`, a run gets
the `.py` files of the projects beside it in the same folder. Generators
reach next door for shared modules (`../mx-keycap/mx_keycap.py`), as they
could when run in place on the desktop. A project whose scripts name
the `fonts` or `icons` folder by path (a default font of
`../../fonts/Overpass/…`) also gets that whole tree, laid out as in the
catalog. A sibling project whose folder name the scripts write as a
string (`HERE.parent / "multi-color" / "Pencil.3mf"`) comes whole, not
just its scripts. Files in a category folder
itself are not imported, so a module kept there has to move into a
project and be named in `inputs`.

What it gets of those neighbours is their latest **release**. When the
project itself is a change being tried (FR-341), it gets their latest
**change**, so that two projects edited together can be tried together; its
release points out the neighbours still to be released.

| Runtime | Carries |
|---|---|
| `cad-py312` (default) | Python 3.12, build123d, bd_warehouse, trimesh, manifold3d, numpy, scipy, shapely, lib3mf, ezdxf, fonttools, svgpathtools, svgelements, click, rich |
| `freecad` | Debian's FreeCAD with `freecadcmd` on `PATH`, plus click and rich, for generators whose CLI drives FreeCAD |

Adding a library is a platform release, not a catalog change. That is
deliberate: a per-catalog dependency build is a supply-chain surface and
a cold-start cost the first release does not need. A script that
imports something its runtime lacks fails introspection, and the owner
is told which module.

## Running

The sandbox protects against a script that misbehaves, not against
its author: the scripts are the catalog's own. A run is a separate
container with no network, a read-only root filesystem and these
limits (FR-277, NFR-011):

| Limit | Default | Why |
|---|---|---|
| Concurrent runs per worker | 1 | OCC is single-threaded and CPU-bound |
| Wall clock | 5 min | Refuse rather than hang |
| Memory | 2 GB | OCC is greedy on booleans |
| Output size | 200 MB | A runaway loop should not fill the disk |

On k3s the run is a Kubernetes Job the worker creates and watches, so
its limits are the pod's resource limits and its isolation is the pod's
security context; see [deployment](deployment.md).

Runs are **started and polled, never awaited** (FR-276). The cache key
is the project's source revision, the hashes of every input, the
runtime image digest and the exact argv. The same parameters twice cost
nothing.

## Output

Generated files are an **artifact of a request, never catalog content**
(FR-278):

- they are listed under the run that produced them, visible to every
  member of the catalog, with who asked for them and with which
  parameters;
- they are kept 30 days after their last download, then deleted; the
  run's parameters stay, so it can be regenerated (FR-279). A file saved
  into the project, or needed by one of its changes (FR-326), outlives
  the run.

A generated `.3mf` is not sliced, so it has no grams or seconds of its
own, and no cost card is shown for it. Its real cost comes from slicing
it on the server in the Lab
([`slicing-and-printing.md`](slicing-and-printing.md), Phase 5).

## Controls

Per project, a member can switch the customizer off without editing
the README, see recent runs with their parameters and outcome, and read
the last introspection or run error in plain language (FR-280).
