# Deployment

Piezario is intended to run on a self-hosted k3s cluster on a local
network, and is deployed the way `colony` is: images pushed to Harbor,
a Helm chart in `helm/piezario`, Traefik ingress on `.dev.lan`
hostnames. Nothing is exposed to the internet (NFR-023).

## Environments

One chart, two releases, each in its own namespace with its own
database:

| Environment | Namespace | Values file | Hosts | Status |
|---|---|---|---|---|
| Development | `piezario-dev` | `values-dev.yaml` | `piezario-dev.dev.lan`, `api.…`, `mcp.…` | Live since Phase 0 |
| Production | `piezario` | `values-prod.yaml` | `piezario.dev.lan`, `api.…`, `mcp.…` | Live since December 2026 |

Development is redeployed from any branch to try a change in the real
cluster; its data is disposable. Production is deployed only from
`main`: `scripts/deploy.sh prod` refuses anything but an up-to-date
one. A printer should be added to one of the two only, as each has its
own bridge and its own queue. The diagram and tables below describe one release; the
development one has the same shape.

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
| `piezario-frontend` | Deployment | `piezario/piezario-frontend` | Talks to the backend Service in-cluster |
| `piezario-backend` | Deployment | `piezario/piezario-backend` | `uvicorn app.main:app`; an init container runs `alembic upgrade head` first |
| `piezario-worker` | Deployment | `piezario/piezario-backend` | `python -m app.jobs.worker`; the only pod with a service account that may create sandbox Jobs |
| `piezario-mcp` | Deployment | `piezario/piezario-mcp` | Stateless |
| `piezario-postgres` | Deployment + PVC | `postgres:17-alpine` | `local-path`, like colony; the PVC survives `helm uninstall` |
| `piezario-files` | PV + PVC | — | The file store, mounted by backend, worker and sandbox Jobs. With `files.persistence.local` set, a `Retain` local volume pinned to a folder on one node, which pulls the backend and worker onto that node. The folder must exist, owned by uid 10001 |
| `piezario-backup` | CronJob | `postgres:17-alpine` + `rclone` | Nightly dump and file sync off the node (NFR-024) |
| customizer runs | Job, per run | `piezario/piezario-runtime-<runtime>` | Created by the worker, in the same namespace |
| `piezario-printer-bridge` | Deployment, 1 replica | `piezario/piezario-backend` | Phase 5. `python -m app.printers.bridge`; `hostNetwork: true`, pinned to a node on the printers' network, the only pod that may reach them (NFR-025) |
| slice jobs | Job, per slice | `piezario/piezario-slicer-base` | Phase 5. Same sandbox as customizer runs; mounts the active slicer version read-only from `piezario-slicers` |
| `piezario-slicers` | PVC | — | Phase 5. One folder per installed slicer version, written only by install Jobs |
| slicer installs | Job, per install | `piezario/piezario-slicer-base` | Phase 5. Started by an admin from the web; HTTPS egress to download a release, nothing else |

### Hostnames

| Host | Service | Who uses it |
|---|---|---|
| `piezario.dev.lan` | frontend | Members' browsers |
| `api.piezario.dev.lan` | backend | Signed download links; the frontend itself uses the in-cluster Service |
| `mcp.piezario.dev.lan` | MCP server | An MCP client on a laptop; the bot uses the in-cluster Service |

Names resolve through the network's local DNS, one record per host.
Download links are built from the `api.` host: the chart passes
`http://<ingress.hosts.backend>/api/v1` to the backend as
`PUBLIC_API_URL`. With TLS on, or the API behind another address, set
`backend.publicUrl` instead. With no backend host at all, links stay
relative and the frontend relays the bytes.
TLS is optional on the LAN; while it is off, `frontend.cookieSecure`
stays `false` so the session cookie is set without `Secure`, or no
browser would send it back. `frontend.displayTimeZone` sets the zone
every date is shown in.

### Storage

PostgreSQL's volume is provisioned with `Delete`. For real data, change
it once it exists, so that removing the claim does not remove the data:

```bash
kubectl patch pv "$(kubectl -n piezario get pvc piezario-postgres-data \
  -o jsonpath='{.spec.volumeName}')" \
  -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
```

Two volumes: PostgreSQL's, and the file store. By default both are
`local-path`, which pins each to one node, which is the same trade colony makes, and is why
backups are part of Phase 2 rather than polish: the uploaded `.3mf`
files exist nowhere else.

The file store can also be pinned to a folder you choose
(`files.persistence.local.node` and `.path`), as a local volume with
`Retain`, so the files sit somewhere deliberate and outlive the claim.
Kubernetes does not enforce the size of a local volume. To cap it, make
the folder a loop-mounted image file of that size on the node:

```bash
sudo fallocate -l 25G /srv/piezario.img
sudo mkfs.ext4 -m 0 /srv/piezario.img
echo '/srv/piezario.img /srv/piezario ext4 loop,defaults,nofail 0 2' | sudo tee -a /etc/fstab
sudo mkdir -p /srv/piezario && sudo mount /srv/piezario
sudo install -d -o 10001 -g 10001 -m 2775 /srv/piezario/files
```

It grows in place later: `fallocate` a larger size, then `losetup -c`
and `resize2fs` on its loop device. Keep the node and path in a
gitignored `values-<env>.local.yaml`, which `scripts/deploy.sh` layers
over the tracked values.

The sandbox Jobs need the file store too, so they are scheduled to the
same node with a `nodeAffinity` matching the volume's. If that becomes a
constraint, the S3 backend (MinIO in the cluster) removes it without a
code change (§5).

## The customizer sandbox on k3s

The worker launches each run as a Kubernetes Job in the release's
namespace — the run directory comes from the file store's claim, and a
claim cannot be mounted from another namespace — so isolation is
declared in one place and enforced by the cluster (NFR-011):

```yaml
apiVersion: batch/v1
kind: Job
metadata:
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
        runAsUser: 10001      # the file store's owner, so the worker can clean up
        seccompProfile: { type: RuntimeDefault }
      containers:
        - name: run
          image: <harbor>/piezario/piezario-runtime-cad-py312@sha256:…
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

plus a `NetworkPolicy` selecting `app: piezario-customizer` that denies
all ingress and egress (k3s enforces it with its built-in controller). The script sees only its own run directory, cannot reach the
network, and dies at five minutes.

The worker's service account has a `Role` that allows creating,
reading and deleting Jobs, listing pods and reading their logs, and
nothing else. The API pods have no token at all, so only the worker can
start a run, and the runs themselves get no token and no network.

### Runtime images

Each runtime is an image built in this repository from
`runtimes/<name>/Dockerfile`, built from the repository root (FR-275).
`scripts/deploy.sh` tags each with a hash of its Dockerfile, its pinned
requirements and the introspection script, builds and pushes it only
when that tag is missing, and passes the tags to the chart's
`customizer.runtimes`. Changing a library is a new tag, which re-reads
every form on that runtime and changes every run's cache key, so old
outputs are not mistaken for new ones; a deploy that leaves the runtimes
alone does neither. The libraries are listed in
[`customizer.md`](customizer.md#runtimes-not-installs).

## Secrets

One Secret per namespace, `piezario-secrets`, created out of band and
never in a values file (NFR-013). The chart reads it by name
(`existingSecret`) and assembles `DATABASE_URL` inside each pod, so the
database password lives only in the Secret.

| Key | Used by | Since |
|---|---|---|
| `postgres-password` | Postgres, backend, migrations | Phase 0 |
| `secret-key` | Backend: JWT signing; download links sign under a key derived from it | Phase 0 |
| `admin-password` | Backend: first-start admin | Phase 0 |
| `source-token-key` | Backend, worker: GitHub token encryption | Phase 2 |
| `svgapi-key` | Backend: the online icon search (optional; a shared demo key otherwise) | Phase 2 |
| `backup-remote` | Backup CronJob: an `rclone.conf` naming the destination | Phase 2 |

```bash
kubectl create namespace piezario-dev
kubectl -n piezario-dev create secret generic piezario-secrets \
  --from-literal=postgres-password=$(openssl rand -hex 24) \
  --from-literal=secret-key=$(openssl rand -hex 32) \
  --from-literal=admin-password=$(openssl rand -base64 18 | tr -d '/+=') \
  --from-literal=source-token-key=$(openssl rand -hex 32)
```

A key added in a later phase goes into the existing Secret without
touching the others:

```bash
kubectl -n piezario-dev patch secret piezario-secrets --type merge \
  -p "{\"stringData\":{\"source-token-key\":\"$(openssl rand -hex 32)\"}}"
```

`source-token-key` encrypts the GitHub tokens owners save. Losing it is
not fatal, but every saved token becomes unreadable and has to be
pasted again; keep it with the backups.

The postgres password must be URL-safe, hence hex. Read the admin
password back with:

```bash
kubectl -n piezario-dev get secret piezario-secrets \
  -o jsonpath='{.data.admin-password}' | base64 -d
```

## Backups

Every night a CronJob dumps PostgreSQL and copies the dump and the file
store to an rclone remote off the cluster (NFR-024). The dump goes first
and the files second: blobs are written before the rows that point at
them, so every file a dump references is already on disk when the copy
runs. The store is content-addressed and a blob never changes, so the
copy only ever adds — a damaged store cannot overwrite a good copy, and
after the first run a night costs seconds.

On the remote:

```text
<remote>/
├── db/piezario-20261221T033000Z.dump   # one per night, kept keepDays
├── files/catalogs/…/blobs/…            # the store, added to, never pruned
└── last-success                        # the stamp of the last good run
```

**Versions make the store grow** (Phase 9): a project's old files stay
until an owner purges them ([`versions-and-cli.md`](versions-and-cli.md#freeing-space)).
Watch the volume; a regenerated model adds tens of megabytes. Since the
copy only ever adds, a purge frees the cluster's disk and not the
remote's: what was purged can still be fetched from there by its hash,
until someone prunes the remote by hand. For the same reason, purging
without a backup is final.

### Choosing a remote

Anything rclone speaks works — Google Drive, Backblaze B2, S3, a NAS
over SFTP. Off the house beats off the node: the point is surviving the
loss of the machines, not one disk. Whatever the provider, **wrap it in
rclone's `crypt`** so the provider stores ciphertext; the dump holds
password hashes and the encrypted repository tokens.

Build the config on any machine with rclone:

```bash
rclone config            # 1. the provider, e.g. "gdrive"
rclone config            # 2. a crypt remote "piezario-crypt" over gdrive:piezario-backups
rclone config file       # where the result was written
```

Store the crypt password and salt in a password manager. **Without them
the backups cannot be read**, and they are not in the cluster anywhere
except this Secret.

Then hand the config to the cluster and turn backups on:

```bash
kubectl -n piezario-dev patch secret piezario-secrets --type merge -p \
  "{\"data\":{\"backup-remote\":\"$(base64 -w0 < ~/.config/rclone/rclone.conf)\"}}"
```

```yaml
# values-<env>.local.yaml
backup:
  enabled: true
  remote: "piezario-crypt:dev"   # one folder per environment
```

A remote that uses OAuth (Google Drive, Dropbox) refreshes its token
while running; the job works on a copy of the config for that reason,
so the token in the Secret ages. If a run fails with an auth error,
re-run `rclone config reconnect` and patch the Secret again.

### Operating

```bash
scripts/backup.sh dev now        # run one now and follow its logs
scripts/backup.sh dev status     # the schedule and the last runs
scripts/backup.sh dev list       # the dumps, and the last success
scripts/backup.sh dev restore    # restore the latest; or name a dump
```

A **restore** asks for the namespace as confirmation, stops the API, the
worker and the MCP server, renders a restore Job from the release's own
values, replaces the database with the dump in one transaction, copies
back any file the store is missing, and starts everything again. Files
are never deleted by a restore.

### Restoring somewhere new

The backup holds the data, not the Secret. To rebuild on another
cluster: create the Secret with the **same** `source-token-key` (or
re-paste every repository token) and the same `backup-remote`, deploy
with `backup.enabled` off, then run `scripts/backup.sh <env> restore`.
A different `secret-key` only signs everyone out.

Tested: a full round trip into an empty database and an empty volume
gave identical rows and every file at its hash, and a restore of the
development cluster from its own backup came back identical.

## Local development

`docker compose up` runs the same pieces: `postgres`, a one-shot
`migrate`, `backend`, `frontend` and `mcp-server`, with `docs` behind a
profile (`docker compose up docs`). From Phase 2 it adds `worker`, with
the file store on a
named volume and `SANDBOX_BACKEND=docker` so the worker starts customizer
runs with `docker run --network none` through the host's Docker socket.
That socket is a development convenience and is never mounted in the
cluster.

## Standing up a new environment

Everything a fresh cluster needs, in order. The release script assumes
all of it is already in place.

1. **Cluster.** k3s with its bundled Traefik ingress and the
   `local-path` provisioner, plus `kubectl` and `helm` on the machine
   that deploys.
2. **Registry.** A Harbor project named `piezario`, public (or list a
   pull secret in `imagePullSecrets`). The deploying machine's Docker
   must trust the registry; over plain HTTP that means an
   `insecure-registries` entry in `/etc/docker/daemon.json`.
3. **Names.** Three hostnames — frontend, `api.` and `mcp.` — resolving
   to the ingress, and set under `ingress.hosts` in the environment's
   values file.
4. **Secret.** The namespace and `piezario-secrets`, as under
   [Secrets](#secrets).
5. **File store** (recommended). A folder on one node, owned by uid
   10001 and ideally capped as a loop-mounted image, as under
   [Storage](#storage).
6. **Local values.** `helm/piezario/values-<env>.local.yaml`,
   gitignored, for whatever names this particular cluster:

    ```yaml
    image:
      registry: "registry.example.lan:30002"   # if not the chart default
    files:
      persistence:
        size: 25Gi
        local:
          node: <node name from `kubectl get nodes`>
          path: /srv/piezario/files
    ```

    Pass the same registry to the script with `PIEZARIO_REGISTRY`.
7. **Deploy.** `scripts/deploy.sh <env>`, then read the admin password
   back (under [Secrets](#secrets)) and sign in. A first sync of a
   GitHub catalog checks the rest: the worker, the file store, and
   egress to GitHub.
8. **Backups.** An encrypted rclone remote in the Secret's
   `backup-remote`, `backup.enabled` and `backup.remote` in the local
   values, then `scripts/backup.sh <env> now` once to see it work
   (under [Backups](#backups)).

## Releasing

GitHub's runners cannot reach Harbor on the LAN, so CI only checks;
images are built and pushed from a machine on the network.
`scripts/deploy.sh dev`, or `prod`, does all of it from a clean checkout:

1. Builds `piezario-backend`, `piezario-frontend` and `piezario-mcp`,
   tagged with the commit SHA, and pushes them to the `piezario`
   project in Harbor.
2. Runs `helm upgrade --install piezario helm/piezario -n piezario-dev
   -f helm/piezario/values-dev.yaml [-f values-dev.local.yaml]
   --set-string image.tag=<sha> --wait`. Each
   new backend pod runs `alembic upgrade head` in an init container
   before it serves; a pre-install hook could not, because the database
   does not exist yet on the first install.
3. Open a project page and a cost card, then generate one customizer run.
   A green deploy with a broken detail page is the failure this catches.

### The command line

`pz` (Phase 9) is not deployed: each member installs it on their own
computer with `scripts/install-cli.sh`, which builds `cli/` and puts the
program in `~/.local/bin`. It talks to `api.<host>`, so the computer must
be on the local network. A change to the API that an older `pz` cannot
follow must be refused with a message that says to update it.

## Related requirements

Technical constraints: §5. Sandbox: NFR-011. Reachability: NFR-023,
IR-006. Backups: NFR-024. Secrets: NFR-013. The MCP server:
[`mcp-server.md`](mcp-server.md). The worker and runner:
[`backend.md`](backend.md#the-customizer-sandbox).
