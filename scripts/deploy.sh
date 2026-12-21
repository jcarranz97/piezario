#!/usr/bin/env bash
# Build the hosted images at HEAD, push them to Harbor, and roll the
# release out. Run from a clean checkout of the hosted folders so the
# image tag (the commit sha) describes exactly what is deployed.
#
#   scripts/deploy.sh dev
#
# Only `dev` exists so far; production gets values-prod.yaml later.
set -euo pipefail

env="${1:-}"
case "$env" in
  dev) namespace=piezario-dev ;;
  *) echo "usage: $0 dev" >&2; exit 2 ;;
esac

root="$(git rev-parse --show-toplevel)"
cd "$root"

if [[ -n "$(git status --porcelain -- backend frontend mcp-server helm)" ]]; then
  echo "Uncommitted changes under backend/, frontend/, mcp-server/ or helm/." >&2
  echo "Commit them first; the image tag is the commit sha." >&2
  exit 1
fi

registry="${PIEZARIO_REGISTRY:-192.168.1.206:30002}/piezario"
sha="$(git rev-parse --short HEAD)"

docker build --build-arg GIT_SHA="$sha" -t "$registry/piezario-backend:$sha" backend
docker build -t "$registry/piezario-frontend:$sha" frontend
docker build -t "$registry/piezario-mcp:$sha" mcp-server
for image in backend frontend mcp; do
  docker push "$registry/piezario-$image:$sha"
done

# Cluster-specific settings (gitignored) layer over the tracked values.
values=(-f "helm/piezario/values-$env.yaml")
local_values="helm/piezario/values-$env.local.yaml"
[[ -f "$local_values" ]] && values+=(-f "$local_values")

helm upgrade --install piezario helm/piezario \
  --namespace "$namespace" \
  "${values[@]}" \
  --set-string image.tag="$sha" \
  --wait --timeout 5m

echo "Deployed $sha to $namespace."
