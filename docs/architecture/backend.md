# Backend Architecture

The backend is a FastAPI application over PostgreSQL, organized into
domain modules — `auth`, `users`, `tokens`, `catalogs`, `sources`,
`imports`, `projects`, `uploads`, `downloads`, `inventory`, `costing`,
`customizer`, `audit_log`, `jobs` — each with the same internal shape.
The schema modelled in [`database-schema.md`](database-schema.md) is
implemented one domain at a time, behind the REST surface defined in
[`api-specification.md`](api-specification.md).

The same image runs as two processes: the **API** (`uvicorn`) and the
**worker** (`python -m app.jobs.worker`), which drains the job queue.
The MCP server is a separate, much smaller service that calls the API;
see [`mcp-server.md`](mcp-server.md).

## Architecture Overview

- **Domain-Driven Layout** — each business domain is a folder holding
  the same canonical files (router · schemas · models · service ·
  exceptions · constants, plus `dependencies.py` where a domain needs
  its own injectables). Adding a domain is mechanical.
- **Thin routers, fat services** — a route function resolves
  dependencies, calls one service function, and serializes the result.
  Business rules live in `service.py` and are unit-testable without HTTP.
- **Domain exceptions, never `HTTPException` in services** — services
  raise subclasses of `AppExceptionError`; a global handler renders them
  into the standard `{success, error}` envelope.
- **Soft deletes only** — the shared `BaseModel` supplies `id`,
  `created_at`, `updated_at` and `active`. Nothing user-created is ever
  passed to `db.delete()`; NFR-018 lists the two exceptions.
- **Whatever alters a project makes a change, and never the release**
  (FR-326, FR-340) — `copies.begin()` gives a copy of the latest change to
  alter, and `copies.finish()` writes it down as the next one. A writer
  that goes around them would publish at once, so the test suite goes
  through all of them.
- **Listings leave working copies out** — a change that somebody opened is
  a row of `projects` too (FR-341). A query that looks for projects starts
  from `Project.listed()`, never from `active` alone; one that shows them
  to members adds `Project.published()`. What is shared by all the changes
  of a project hangs from its `origin_id`.
- **The database is the catalog** — the file store holds bytes and is
  never scanned to answer a question. Every field a page renders comes
  from a row (NFR-019, NFR-004).
- **One authorization rule** — `require_member(db, catalog_id, user)`.
  Every request that touches a catalog goes through it, and nothing
  re-derives it inline (NFR-006).

## Project Structure

```text
backend/
├── pyproject.toml              # deps + ruff + pytest + coverage + pyright
├── Dockerfile                  # one image: API and worker
├── alembic.ini
├── alembic/
│   ├── env.py                  # imports every models module for autogenerate
│   └── versions/               # 0001_… linear chain, human-readable revision ids
├── app/
│   ├── main.py                 # app factory, lifespan, router mounting
│   ├── config.py               # Settings(BaseSettings) + module-level `settings`
│   ├── database.py             # engine, SessionLocal, get_db
│   ├── models.py               # Base + BaseModel (uuid pk, timestamps, active)
│   ├── exceptions.py           # AppExceptionError + global handlers
│   ├── dependencies.py         # CurrentUser / AdminUser / Caller (web or token)
│   ├── permissions.py          # require_member, require_owner
│   ├── storage.py              # content-addressed blobs under MEDIA_ROOT (S3 later)
│   ├── bootstrap.py            # default admin, dev seed — run in lifespan
│   ├── auth/                   # JWT issuance, login, password change
│   ├── users/                  # admin: create, reset, deactivate, roles
│   ├── tokens/                 # personal API tokens for pz and MCP
│   ├── catalogs/               # catalog CRUD, members
│   ├── sources/                # GitHub link, token, sync orchestration
│   │   ├── git.py              # ls-remote + capped clone; the token stays out of argv
│   │   ├── crypto.py           # source-token encryption (SOURCE_TOKEN_KEY)
│   │   ├── sync.py             # stage → diff → apply in one transaction
│   │   └── scheduler.py        # enqueue due syncs, fail stale runs
│   ├── imports/                # the walker, frontmatter parser, derivation rules
│   │   ├── walker.py           # THE core invariant — one implementation
│   │   ├── frontmatter.py      # every field + legacy aliases + unknown-key capture
│   │   ├── derive.py           # title / description / cover / kinds / capabilities
│   │   ├── catalog_config.py   # import controls from catalog.yaml
│   │   ├── patterns.py         # exclude / output_dirs matching
│   │   ├── kinds.py            # extension → file kind → capability
│   │   └── threemf.py          # slice-summary extraction
│   ├── projects/               # Project, ProjectFile, components, path history
│   ├── uploads/                # multipart + zip ingest
│   ├── changes/                # history, working copies, releases, push, purge
│   ├── downloads/              # signed URLs, archives
│   ├── inventory/              # filaments, supplies, purchases (per catalog)
│   ├── costing/                # the pricing engine — pure functions, no I/O
│   ├── customizer/             # introspection, argv validation, runs
│   │   ├── spec.py             # the README's customize: block
│   │   ├── argv.py             # toArgv port — the trust boundary
│   │   ├── rundir.py           # assembles the run directory
│   │   └── runner.py           # launches the sandbox (Docker or k8s Job)
│   ├── audit_log/              # append-only; no router
│   └── jobs/                   # queue table, worker loop, scheduled jobs
└── tests/                      # mirrors app/, one package per domain
```

## Domain Module Layout

Every domain has the same files. Copy a folder, swap the names, write
the requirements. The examples below follow one write path: recording a
supply purchase (FR-117), which both the web UI and the MCP server use.

### `router.py`

Declares an `APIRouter(prefix=..., tags=[...])`. Each route resolves
dependencies, calls one service function, and converts the ORM object
to a schema. The `/api/v1` prefix is added centrally in `main.py`.

```python
# app/inventory/router.py
router = APIRouter(prefix="/catalogs/{catalog_id}/supplies", tags=["inventory"])


@router.post(
    "/{supply_key}/purchases",
    response_model=schemas.PurchaseResponse,
    status_code=201,
)
async def record_purchase(
    catalog_id: UUID,
    supply_key: str,
    payload: schemas.PurchaseCreate,
    db: Annotated[Session, Depends(get_db)],
    caller: Caller,
) -> schemas.PurchaseResponse:
    """FR-117. Record a package bought; the unit price re-derives."""
    purchase = service.record_purchase(db, catalog_id, supply_key, payload, caller)
    return schemas.PurchaseResponse.model_validate(purchase)
```

### `schemas.py`

Pydantic v2. `XResponse` carries
`model_config = ConfigDict(from_attributes=True)`; `XCreate` / `XUpdate`
do not. Update schemas make every field optional and the service applies
`model_dump(exclude_unset=True)`, so "not sent" never means "set to
null".

```python
# app/inventory/schemas.py
class PurchaseCreate(BaseModel):
    package_price: Decimal = Field(ge=0)
    package_quantity: Decimal = Field(gt=0)
    purchased_on: date | None = None
    url: HttpUrl | None = None          # http/https only (FR-120)
    notes: str | None = Field(default=None, max_length=500)
    counts_toward_price: bool = True


class PurchaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    supply_id: UUID
    package_price: Decimal
    package_quantity: Decimal
    purchased_on: date | None
    counts_toward_price: bool
    # The supply's unit price after this purchase, so a caller (or the
    # bot) can say what changed without a second request.
    supply_unit_price: Decimal | None
```

### `models.py`

SQLAlchemy 2.0 declarative, `Mapped[...]` / `mapped_column(...)`,
inheriting `app.models.BaseModel`. Table names are plural snake_case.
`__table_args__` carries `CheckConstraint` and `Index`, each with a
comment naming the requirement it enforces.

```python
# app/inventory/models.py
class Supply(BaseModel):
    """A thing bought in packages and used per unit — rings, bags, glue.

    Belongs to the catalog: both members price with the same purchases.
    There is no price column; the unit price is derived (FR-118).
    """

    __tablename__ = "supplies"
    __table_args__ = (
        Index(
            "supply_catalog_key_active",
            "catalog_id",
            "key",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(120), nullable=False)  # FR-127
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(60), nullable=False, default="piece")
```

### `service.py`

All business logic. Takes `db: Session` first, returns ORM objects,
never touches HTTP. The universal lookup helper is
`get_or_raise(db, id)`.

```python
# app/inventory/service.py
def record_purchase(
    db: Session,
    catalog_id: UUID,
    supply_key: str,
    payload: schemas.PurchaseCreate,
    caller: Caller,
) -> models.SupplyPurchase:
    """FR-117. Any member may record a purchase."""
    require_member(db, catalog_id, caller.user)
    supply = get_by_key_or_raise(db, catalog_id, supply_key)

    purchase = models.SupplyPurchase(supply_id=supply.id, **payload.model_dump())
    db.add(purchase)
    audit_log.record(
        db, caller, "PURCHASE_RECORDED", "supply", supply.id, catalog_id=catalog_id
    )
    db.commit()
    db.refresh(purchase)
    return purchase
```

`Caller` carries the user **and the channel** — `web` for a cookie,
`mcp` for an API token — so the audit row says where a change came from
(FR-186) without any service knowing how the request authenticated.

### `exceptions.py`

One class per error. `__init__` takes only the dynamic parts and
hard-codes the code, message, status and details.

```python
# app/inventory/exceptions.py
class SupplyNotFoundExceptionError(AppExceptionError):
    """Raised when a supply key does not exist in the catalog."""

    def __init__(self, catalog_id: UUID, key: str) -> None:
        super().__init__(
            error_code=ErrorCode.SUPPLY_NOT_FOUND,
            message=f"There is no supply '{key}' in this catalog.",
            status_code=404,
            details={"catalog_id": str(catalog_id), "key": key},
        )
```

### `constants.py`

`StrEnum`s for domain states, a per-domain `ErrorCode(StrEnum)`, and
tunables as module constants.

```python
# app/inventory/constants.py
class ErrorCode(StrEnum):
    SUPPLY_NOT_FOUND = "SUPPLY_NOT_FOUND"
    FILAMENT_NOT_FOUND = "FILAMENT_NOT_FOUND"
    INVENTORY_KEY_TAKEN = "INVENTORY_KEY_TAKEN"
    PURCHASE_URL_SCHEME = "PURCHASE_URL_SCHEME"
```

## Global Components

### `app/models.py`

```python
class BaseModel(Base):
    """Abstract base supplying id, timestamps, and the soft-delete flag."""

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
```

`AuditLog` deliberately does not inherit it: audit rows are immutable
and have no `active` or `updated_at`.

### `app/dependencies.py`

```python
CurrentUser = Annotated[User, Depends(get_current_active_user)]  # cookie JWT
AdminUser = Annotated[User, Depends(require_admin)]
Caller = Annotated[Caller, Depends(get_caller)]  # cookie JWT or API token
```

`get_caller` accepts either the session cookie (channel `web`) or an
`Authorization: Bearer pz_…` API token (channel `cli` or `mcp`, as the
token says), looks the token up by its hash, refuses revoked tokens and
deactivated users, and touches `last_used_at`. Every route that `pz` or
the MCP server may call takes a `Caller`. Admin routes, token routes and
those that move a printer take a session only (FR-339).

### `app/permissions.py` — the membership gate

Authorization in this product is one question: is the caller a member
of this catalog?

```python
def require_member(db: Session, catalog_id: UUID, user: User) -> MemberRole:
    """FR-016, FR-170. 404 for a non-member, as if the catalog did not exist."""
    role = db.scalar(
        select(CatalogMember.role).where(
            CatalogMember.catalog_id == catalog_id,
            CatalogMember.user_id == user.id,
            CatalogMember.active,
        )
    )
    if role is None:
        raise CatalogNotFoundExceptionError(catalog_id)
    return role


def require_owner(db: Session, catalog_id: UUID, user: User) -> None:
    """FR-027. Member management and catalog deletion."""
    if require_member(db, catalog_id, user) is not MemberRole.OWNER:
        raise NotCatalogOwnerExceptionError(catalog_id)
```

An admin's role is deliberately absent from both: administering
accounts grants no access to a catalog's content.

## Data Flow

```mermaid
graph TD
    A[HTTP Request] --> B[Router Layer]
    B --> C[Pydantic Validation]
    C --> D[Dependency Injection]
    D -- "cookie JWT or API token" --> E[Caller]
    E --> F[Service Layer]
    F --> G[require_member]
    G --> H[SQLAlchemy Models]
    H --> I[(PostgreSQL)]
    F -- "signed URL only" --> J[(File store)]
    F -- "enqueue" --> Q[(jobs table)]
    F --> K[Domain Exception]
    K --> L[Global Handler]
    L --> M["{success, error} envelope"]
```

The file store sits downstream of the membership gate. No request path
reaches it before authorization.

## Error Handling

```python
class AppExceptionError(Exception):
    """Base class for all domain exceptions."""

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, object] | None = None,
    ) -> None:
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)
```

Errors are enveloped; successes are not.

```python
def _envelope(code, message, details=None) -> dict[str, object]:
    return {
        "success": False,
        "error": {"code": code, "message": message, "details": details or {}},
    }
```

Five handlers are registered in `create_app()`: `AppExceptionError`,
`StarletteHTTPException` (`HTTP_ERROR`), `RequestValidationError`
(`VALIDATION_ERROR`, 422), `RateLimitExceeded` (`RATE_LIMITED`, 429,
login only) and a catch-all `Exception` (`INTERNAL_SERVER_ERROR`, 500,
logged with `logger.exception`).

Status mapping is consistent: 400 bad input, 401 auth, 403 permission
inside a catalog the caller belongs to, 404 missing **or not a member**,
409 state conflict, 413 too large, 422 semantic validation.

## Storage

Bytes never live in PostgreSQL. `app/storage.py` defines one Protocol
with two implementations. `LocalDisk` on a persistent volume is the
default; `S3` exists so moving to MinIO is a configuration change.

```python
class Storage(Protocol):
    """Pluggable blob store."""

    def save(self, data: BinaryIO, *, key: str, content_type: str) -> str: ...
    def open(self, key: str) -> BinaryIO: ...
    def signed_url(self, key: str, *, expires_in: int, filename: str) -> str: ...
    def delete(self, key: str) -> None: ...
```

Keys are content-addressed so identical files are stored once and
referenced many times (FR-084):

```text
catalogs/{catalog_id}/blobs/{sha256[:2]}/{sha256}
catalogs/{catalog_id}/derived/{project_id}/thumb.png
catalogs/{catalog_id}/generated/{run_id}/{filename}
```

For `LocalDisk`, `signed_url` returns an API path carrying an HMAC of
the key, the filename and the expiry; the `/files/signed/…` route
verifies it and streams the file. For `S3` it is a presigned URL. A
download is always: membership check → mint a short-lived signed URL for
that one key → redirect (FR-167 – FR-169).

### What keeps a stored file

Because many rows share one object, nothing deletes bytes without asking
`referenced(key)`, the one function that knows every table pointing at
the store. The changes of a project count too, so an expiry
or a deleted slice cannot take a file that an old change needs. The
whole rule is in
[`changes-releases-and-cli.md`](changes-releases-and-cli.md#what-keeps-a-stored-file-alive).

## Background Jobs

Every expensive operation is a job, never a request (NFR-003). The
queue is a PostgreSQL table drained by the worker with
`SELECT … FOR UPDATE SKIP LOCKED`, so no broker is needed and a second
worker replica is safe. The same process ticks the scheduler every
minute, enqueueing due syncs; on start it fails any run left `running`
by a worker that died, so a catalog never sticks at "Syncing…".

| Job | Trigger | What it does |
|---|---|---|
| `sync_catalog_source` | manual + schedule | Clone at ref, walk, diff, upsert (FR-040 – FR-045) |
| `ingest_upload` | after an upload commits | Expand a zip into the project, attach, re-derive (FR-052) |
| `extract_slice_summary` | new `.3mf` | Parse the archive's slice config into rows (FR-087) |
| `generate_thumbnail` | project with no image | Offscreen mesh render (FR-090) |
| `introspect_customizer` | sync or upload touching a generator | Read the click parameters in the sandbox (FR-272) |
| `run_customizer` | a member presses Generate | Assemble the run directory, launch the sandbox, collect `out/` (FR-274 – FR-277) |
| `expire_generated` | daily | Delete generated files past 30 days (FR-279) |
| `drop_unclaimed` | daily | Delete bytes sent for a push that never came, after seven days |
| `reconcile_counters` | nightly | Recompute `catalogs.*_count` and `total_bytes` (FR-035) |

Jobs are idempotent and record their outcome. A failed job leaves the
prior state intact (NFR-017): the sync writes into a staging set and
swaps only on success.

```mermaid
stateDiagram-v2
    [*] --> queued : enqueued by a request
    queued --> running : worker picks it up
    running --> staging : results written to a staging set
    staging --> swapped : whole job succeeded
    running --> failed : any step raised
    staging --> failed : validation of the staged set failed
    swapped --> [*]
    failed --> queued : retry (manual or backoff)

    note right of failed
        The outcome and the error are
        recorded on the job row, in
        plain language — not only in
        the server log (NFR-015).
    end note
```

### The customizer sandbox

On the cluster the worker never runs a catalog's script in its own
process. `app/customizer/runner.py` has two implementations behind one
interface, chosen by `CUSTOMIZER_RUNNER`:

- **`kubernetes`** (the cluster): a `Job` in the release's namespace,
  created by the worker's service account, with the runtime image,
  `runAsNonRoot`, `readOnlyRootFilesystem`, dropped capabilities,
  resource limits, `activeDeadlineSeconds`, no service account token,
  and a deny-all `NetworkPolicy` selecting the runs by label. The run
  directory is mounted by `subPath` from the file store's claim, which is
  why the Jobs share the namespace: a claim cannot be mounted across
  namespaces. See [`deployment.md`](deployment.md).
- **`process`** (tests and docker compose): the same command as a
  subprocess of the worker, under the worker's Python. It isolates
  nothing, and the backend image carries none of the CAD libraries, so
  in compose most forms fail to read; it exists to exercise the
  plumbing.

`off` hides the customizer. Introspection (FR-272) runs through the same
runner: `app/customizer/describe.py` is copied into every runtime image
and prints the click command's options as one line marked
`PIEZARIO-SCHEMA`, so whatever the script prints while it is imported
cannot corrupt it. The worker re-reads a form whenever a hash of the
project's files, its `customize:` block, its resolved inputs and its
runtime image differs from the one stored with the schema.

Either way the worker waits for completion, collects `out/`, stores each
file as a `generated` project file, and records the log tail on the run.

## Testing

Tests mirror `app/` one package per domain, with a single
`tests/conftest.py`. The test database is derived from `DATABASE_URL` by
appending `_test`, auto-created if missing, and the suite refuses to run
if the two URLs are equal — the fixtures drop every table.

Fixtures: `db`, `client` (TestClient with `get_db` overridden),
`make_user`, `admin_user`, `member`, `outsider`, `auth_headers`,
`api_token_headers`, plus `make_catalog` and `make_project` factories.

The membership gate gets its own suite. Every endpoint that takes a
`catalog_id` is tested as a member, as an outsider (expects `404`), as an
admin who is not a member (expects `404`), and through an API token, so
a route that forgets `require_member` fails in CI rather than in use.

## Configuration

`app/config.py` is a `Settings(BaseSettings)` with a module-level
`settings`. Key values: `DATABASE_URL`, `SECRET_KEY`, `ALGORITHM`,
`ACCESS_TOKEN_EXPIRE_MINUTES`, `STORAGE_BACKEND` (`local` | `s3`),
`MEDIA_ROOT`, `S3_*`, `SIGNED_URL_SECRET`, `MAX_UPLOAD_FILE_BYTES`,
`MAX_ARCHIVE_BYTES`, `DOWNLOAD_URL_TTL_SECONDS`, `GIT_CLONE_MAX_BYTES`,
`GIT_CLONE_TIMEOUT_SECONDS`, `SOURCE_TOKEN_KEY`,
`CUSTOMIZER_RUNNER` (`process` | `kubernetes` | `off`),
`CUSTOMIZER_RUNTIMES` (runtime name → image),
`CUSTOMIZER_DEFAULT_RUNTIME`, `CUSTOMIZER_TIMEOUT_SECONDS`,
`CUSTOMIZER_MEMORY`, `CUSTOMIZER_CPU`, `CUSTOMIZER_FILES_CLAIM`,
`DEFAULT_ADMIN_USERNAME`, `DEFAULT_ADMIN_PASSWORD`.

Insecure placeholder defaults are defined explicitly and `bootstrap.py`
refuses to start with them outside debug mode (NFR-013).

---

This architecture covers every functional requirement in
[`requirements.md`](../requirements.md) and every invariant in
[`database-schema.md`](database-schema.md), while keeping each domain
small enough that a feature usually fits in one folder. The places that
resist that get their own documents:
[`catalog-sources.md`](catalog-sources.md),
[`cost-model.md`](cost-model.md) and [`customizer.md`](customizer.md).
