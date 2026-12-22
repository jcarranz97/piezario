#!/usr/bin/env bash
# Operate a deployment's backups (NFR-024).
#
#   scripts/backup.sh dev now              run a backup now and follow it
#   scripts/backup.sh dev status           the schedule and recent runs
#   scripts/backup.sh dev list             the dumps on the remote
#   scripts/backup.sh dev restore [DUMP]   restore DUMP (default: latest)
#
# A restore stops the API, the worker and the MCP server, replaces the
# whole database with the dump, copies the file store back (adding
# missing files; nothing is deleted), and starts them again. It asks
# first.
set -euo pipefail

env="${1:-}"
cmd="${2:-}"
case "$env" in
  dev) namespace=piezario-dev ;;
  prod) namespace=piezario ;;
  *) echo "usage: $0 dev|prod now|status|list|restore [DUMP]" >&2; exit 2 ;;
esac
release=piezario
name="$release"
root="$(git rev-parse --show-toplevel)"
k() { kubectl -n "$namespace" "$@"; }

follow() { # job name
  k wait --for=condition=Ready "pod" -l "job-name=$1" --timeout=300s >/dev/null 2>&1 || true
  for c in $(k get pod -l "job-name=$1" -o jsonpath='{.items[0].spec.initContainers[*].name} {.items[0].spec.containers[*].name}'); do
    k logs -f "job/$1" -c "$c" || true
  done
  if k wait --for=condition=complete "job/$1" --timeout=21600s >/dev/null 2>&1; then
    echo "$1: complete"
  else
    echo "$1: FAILED" >&2
    k describe "job/$1" | tail -n 15 >&2
    return 1
  fi
}

case "$cmd" in
now)
  job="$name-backup-manual-$(date -u +%Y%m%d%H%M%S)"
  k create job --from="cronjob/$name-backup" "$job"
  follow "$job"
  ;;
status)
  k get cronjob "$name-backup"
  k get jobs -l "app.kubernetes.io/component=backup" --sort-by=.metadata.creationTimestamp 2>/dev/null | tail -n 5
  ;;
list)
  read -r remote secret < <(helm get values "$release" -n "$namespace" -a -o json |
    python3 -c 'import json,sys;v=json.load(sys.stdin);print(v["backup"]["remote"], v["existingSecret"])')
  pod="$name-backup-list-$$"
  k run "$pod" --rm -i --restart=Never --quiet --image=rclone/rclone:1.76 \
    --overrides="$(cat <<JSON
{"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001},
 "containers":[{"name":"list","image":"rclone/rclone:1.76",
  "command":["sh","-c","cp /rclone/rclone.conf /tmp/r.conf && rclone --config /tmp/r.conf lsl '$remote/db' && echo && echo last success: \$(rclone --config /tmp/r.conf cat '$remote/last-success')"],
  "env":[{"name":"HOME","value":"/tmp"}],
  "volumeMounts":[{"name":"rclone","mountPath":"/rclone"},{"name":"tmp","mountPath":"/tmp"}]}],
 "volumes":[{"name":"rclone","secret":{"secretName":"$secret","items":[{"key":"backup-remote","path":"rclone.conf"}]}},
  {"name":"tmp","emptyDir":{}}]}}
JSON
)"
  ;;
restore)
  dump="${3:-latest}"
  echo "Restore $namespace from dump '$dump'? This replaces the whole database." >&2
  read -r -p "Type the namespace to confirm: " answer
  [[ "$answer" == "$namespace" ]] || { echo "Not confirmed." >&2; exit 1; }

  values=$(mktemp)
  trap 'rm -f "$values"' EXIT
  helm get values "$release" -n "$namespace" -a -o yaml >"$values"
  manifest=$(helm template "$release" "$root/helm/piezario" -n "$namespace" -f "$values" \
    --set backup.restore.render=true --set-string backup.restore.dump="$dump" \
    --show-only templates/backup-script.yaml --show-only templates/backup-restore.yaml)

  declare -A replicas
  for d in backend worker mcp; do
    replicas[$d]=$(k get deploy "$name-$d" -o jsonpath='{.spec.replicas}')
    k scale deploy "$name-$d" --replicas=0
  done
  k wait --for=delete pod -l "app.kubernetes.io/component in (backend,worker,mcp)" --timeout=180s || true

  k delete job "$name-restore" --ignore-not-found
  echo "$manifest" | k apply -f -
  status=0
  follow "$name-restore" || status=1

  for d in backend worker mcp; do
    k scale deploy "$name-$d" --replicas="${replicas[$d]}"
  done
  exit "$status"
  ;;
*)
  echo "usage: $0 dev now|status|list|restore [DUMP]" >&2
  exit 2
  ;;
esac
