#!/usr/bin/env bash
# Build the hosted images at HEAD, push them to Harbor, and roll the
# release out. Run from a clean checkout of the hosted folders so the
# image tag (the commit sha) describes exactly what is deployed.
#
#   scripts/deploy.sh dev     any commit
#   scripts/deploy.sh prod    only what origin/main has
set -euo pipefail

env="${1:-}"
case "$env" in
  dev) namespace=piezario-dev ;;
  prod) namespace=piezario ;;
  *) echo "usage: $0 dev|prod" >&2; exit 2 ;;
esac

root="$(git rev-parse --show-toplevel)"
cd "$root"

if [[ -n "$(git status --porcelain -- backend frontend mcp-server helm runtimes)" ]]; then
  echo "Uncommitted changes under backend/, frontend/, mcp-server/, helm/ or runtimes/." >&2
  echo "Commit them first; the image tag is the commit sha." >&2
  exit 1
fi

if [[ "$env" == prod ]]; then
  git fetch --quiet origin main
  if [[ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]]; then
    echo "Production is deployed only from an up-to-date main." >&2
    exit 1
  fi
fi

registry="${PIEZARIO_REGISTRY:-192.168.1.206:30002}/piezario"
sha="$(git rev-parse --short HEAD)"

docker build --build-arg GIT_SHA="$sha" -t "$registry/piezario-backend:$sha" backend
docker build -t "$registry/piezario-frontend:$sha" frontend
docker build -t "$registry/piezario-mcp:$sha" mcp-server
for image in backend frontend mcp; do
  docker push "$registry/piezario-$image:$sha"
done

# Runtime images are tagged by what goes into them, so a deploy that
# leaves them alone neither rebuilds them nor re-reads every form.
runtime_tags=()
for dir in runtimes/*/; do
  runtime="$(basename "$dir")"
  tag="$(cat "$dir"* backend/app/customizer/describe.py | sha256sum | cut -c1-16)"
  image="$registry/piezario-runtime-$runtime:$tag"
  if ! docker manifest inspect --insecure "$image" >/dev/null 2>&1; then
    docker build -f "$dir/Dockerfile" -t "$image" .
    docker push "$image"
  fi
  runtime_tags+=(--set-string "customizer.runtimes.$runtime.tag=$tag")
done

# Cluster-specific settings (gitignored) layer over the tracked values.
values=(-f "helm/piezario/values-$env.yaml")
local_values="helm/piezario/values-$env.local.yaml"
[[ -f "$local_values" ]] && values+=(-f "$local_values")

helm upgrade --install piezario helm/piezario \
  --namespace "$namespace" \
  "${values[@]}" \
  --set-string image.tag="$sha" \
  "${runtime_tags[@]}" \
  --wait --timeout 5m

echo "Deployed $sha to $namespace."
