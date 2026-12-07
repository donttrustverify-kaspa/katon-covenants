#!/usr/bin/env bash
# Fail unless the cargo and rustc a build in DIR (default: the repo root) will
# use are the release the root rust-toolchain.toml pins. rustup's proxies read
# that file from any directory below the root; a toolchain's own bin directory
# on PATH, or a cargo rustup does not manage, ignores it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="${1:-$ROOT}"
want="$(sed -nE 's/^channel = "([0-9]+\.[0-9]+\.[0-9]+)"$/\1/p' "$ROOT/rust-toolchain.toml")"
if [[ -z "$want" ]]; then
  echo "FAIL: $ROOT/rust-toolchain.toml names no x.y.z channel" >&2
  exit 1
fi
for tool in cargo rustc; do
  got="$(cd "$DIR" && "$tool" --version)"
  if [[ "$got" != "$tool $want "* ]]; then
    echo "FAIL: $tool in $DIR is '$got', but rust-toolchain.toml pins $want. Run: rustup toolchain install $want, and put rustup's proxies (not a toolchain bin directory) first on PATH." >&2
    exit 1
  fi
done
echo "OK: cargo and rustc $want in $DIR"
