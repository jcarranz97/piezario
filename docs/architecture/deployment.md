# Deployment

Piezario is intended to run on a self-hosted k3s cluster on a local
network, and is deployed the way `colony` is: images built in
CI and pushed to Harbor, a Helm chart in `helm/piezario`, Traefik ingress
on `.dev.lan` hostnames. Nothing is exposed to the internet (NFR-023).

---

## What runs

```mermaid
flowchart TB
    subgraph LAN["Local network"]
        Browser["Browser<br/>piezario.dev.lan"]
    end

    subgraph NS["namespace: piezario"]
        ING["Traefik ingress"]
        FE["piezario-frontend<br/>Next.js"]
        BE["piezario-backend<br/>FastAPI"]
        WK["piezario-worker<br/>same image, job loop"]
        MCP["piezario-mcp<br/>FastMCP"]
        PG[("piezario-postgres<br/>PVC")]
        FS[("piezario-files<br/>PVC")]
        BK["piezario-backup<br/>CronJob"]
    end

    subgraph SBX["namespace: piezario-sandbox"]
        JOB["customizer Job<br/>runtime image, no network"]
    end

    BOT["Chat bot<br/>(other namespace)"]
    GH[("GitHub")]

    Browser --> ING
    ING --> FE
    ING --> BE
    ING --> MCP
    FE --> BE
    BOT --> MCP
    MCP --> BE
    BE --> PG
    BE --> FS
    WK --> PG
    WK --> FS
    WK -- "clone" --> GH
    WK -- "creates" --> JOB
    JOB --> FS
    BK --> PG
    BK --> FS
```

| Workload | Kind | Image | Notes |
|---|---|---|---|
| `piezario-frontend` | Deployment | `library/piezario-frontend` | Talks to the backend Service in-cluster |
| `piezario-backend` | Deployment | `library/piezario-backend` | `uvicorn app.main:app` |
| `piezario-worker` | Deployment | `library/piezario-backend` | `python -m app.jobs.worker`; the only pod with a service account that may create sandbox Jobs |
| `piezario-mcp` | Deployment | `library/piezario-mcp` | Stateless |
| `piezario-postgres` | Deployment + PVC | `postgres:16-alpine` | `local-path`, like colony |
| `piezario-files` | PVC | — | The file store (`STORAGE_BACKEND=local`), mounted by backend, worker and sandbox Jobs |
| `piezario-migrate` | Job (Helm pre-upgrade hook) | `library/piezario-backend` | `alembic upgrade head` |
| `piezario-backup` | CronJob | `postgres:16-alpine` + `rclone` | Nightly dump and file sync off the node (NFR-024) |
| customizer runs | Job, per run | `library/piezario-runtime-cad-py312` | Created by the worker in `piezario-sandbox` |

### Hostnames

| Host | Service | Who uses it |
|---|---|---|
| `piezario.dev.lan` | frontend | Members' browsers |
| `api.piezario.dev.lan` | backend | Signed download links; the frontend itself uses the in-cluster Service |
| `mcp.piezario.dev.lan` | MCP server | An MCP client on a laptop; the bot uses the in-cluster Service |

Names resolve through the network's local DNS. TLS is optional on the
LAN; when it is off, the session cookie is set without `Secure`, the
same switch colony's chart exposes as `cookieSecure`.

### Storage

Two `local-path` volumes: PostgreSQL's, and the file store. `local-path`
pins both to one node, which is the same trade colony makes, and is why
backups are part of Phase 2 rather than polish: the uploaded `.3mf`
files exist nowhere else.

The sandbox Jobs need the file store too, so they are scheduled to the
same node with a `nodeAffinity` matching the volume's. If that becomes a
constraint, the S3 backend (MinIO in the cluster) removes it without a
code change (§5).

## The customizer sandbox on k3s

The worker launches each run as a Kubernetes Job in its own namespace,
so isolation is declared in one place and enforced by the cluster
(NFR-011):

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  namespace: piezario-sandbox
  labels: { app: piezario-customizer, run: "<run-id>" }
spec:
  backoffLimit: 0
  activeDeadlineSeconds: 300
  ttlSecondsAfterFinished: 600
  template:
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      enableServiceLinks: false
      securityContext:
        runAsNonRoot: true
        runAsUser: 65534
        seccompProfile: { type: RuntimeDefault }
      containers:
        - name: run
          image: <harbor>/library/piezario-runtime-cad-py312@sha256:…
          args: ["python", "pencil_name.py", "--name-text", "Sofia", "…"]
          workingDir: /run/models/pencil-container/custom-name
          resources:
            limits: { cpu: "1", memory: 2Gi, ephemeral-storage: 1Gi }
          securityContext:
            readOnlyRootFilesystem: true
            allowPrivilegeEscalation: false
            capabilities: { drop: ["ALL"] }
          volumeMounts:
            - { name: files, mountPath: /run, subPath: "runs/<run-id>" }
            - { name: tmp, mountPath: /tmp }
      volumes:
        - { name: files, persistentVolumeClaim: { claimName: piezario-files } }
        - { name: tmp, emptyDir: { sizeLimit: 512Mi } }
```

plus a namespace-wide `NetworkPolicy` that denies all ingress and
egress. The script sees only its own run directory, cannot reach the
network, and dies at five minutes.

The worker's service account has a `Role` in `piezario-sandbox` that
allows creating, watching and deleting Jobs and reading their logs —
nothing in the `piezario` namespace itself. That keeps the API pods
unable to start anything, and the sandbox unable to reach the API.

### Runtime images

Each runtime is an image built in this repository from
`runtimes/<name>/Dockerfile`, pinned by digest in the backend's
`SANDBOX_RUNTIMES` setting (FR-275). `cad-py312` carries Python 3.12,
build123d, trimesh, manifold3d, numpy, click and rich at fixed versions.
Changing a library is a new image and a new digest, which also changes
every run's cache key, so old outputs are not mistaken for new ones.

## Secrets

Created out of band, never in `values.yaml` (NFR-013):

| Secret key | Used by |
|---|---|
| `SECRET_KEY` | Backend: JWT signing |
| `SIGNED_URL_SECRET` | Backend: download link signatures |
| `SOURCE_TOKEN_KEY` | Backend, worker: GitHub token encryption |
| `DATABASE_URL` / `POSTGRES_PASSWORD` | Backend, worker, migrate, postgres |
| `DEFAULT_ADMIN_PASSWORD` | Backend: first-start admin |
| `BACKUP_REMOTE` | Backup CronJob: rclone destination |

## Local development

`docker compose up` runs the same pieces: `postgres`, `backend`,
`worker`, `frontend`, `mcp-server` and `docs`, with the file store on a
named volume and `SANDBOX_BACKEND=docker` so the worker starts customizer
runs with `docker run --network none` through the host's Docker socket.
That socket is a development convenience and is never mounted in the
cluster.

## Releasing

1. CI builds `piezario-backend`, `piezario-frontend`, `piezario-mcp` and
   any changed runtime image, tagged with the commit SHA, and pushes
   them to Harbor.
2. `helm upgrade --install piezario ./helm/piezario -n piezario
   -f values.local.yaml --set image.tag=<sha>` — the pre-upgrade hook
   runs migrations before the new pods start.
3. Open a project page and a cost card, then generate one customizer run.
   A green deploy with a broken detail page is the failure this catches.

## Related requirements

Technical constraints: §5. Sandbox: NFR-011. Reachability: NFR-023,
IR-006. Backups: NFR-024. Secrets: NFR-013. The MCP server:
[`mcp-server.md`](mcp-server.md). The worker and runner:
[`backend.md`](backend.md#the-customizer-sandbox).
