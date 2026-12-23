#!/usr/bin/env bash
# Build pz from this checkout and install it for this user.
#
#   scripts/install-cli.sh            into ~/.local/bin
#   PREFIX=/usr/local scripts/install-cli.sh
#
# Needs Rust: https://rustup.rs. Run it again to update pz.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bin="${PREFIX:-$HOME/.local}/bin"
export PATH="$HOME/.cargo/bin:$PATH"

if ! command -v cargo >/dev/null; then
  echo "Rust is not installed. See https://rustup.rs" >&2
  exit 1
fi

cargo build --release --locked --manifest-path "$root/cli/Cargo.toml"
install -Dm755 "$root/cli/target/release/pz" "$bin/pz"
echo "$("$bin/pz" --version) installed in $bin"
case ":$PATH:" in
  *":$bin:"*) ;;
  *) echo "$bin is not in your PATH: add it to use pz by name." ;;
esac
