#!/usr/bin/env bash
# Build silverc from the pinned SilverScript v1.0.0 commit.
#
# Workaround for kaspanet/silverscript#256: do not retarget rusty-kaspa to
# v2.1.0. The v1.0.0 lockfile already pins rusty-kaspa
# a41a333b08848f41bf737b72592e463a6011b8ac. `cargo build --locked` keeps that
# pin. No source patch is applied.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIN="3ed973335b59269293564805cc2c58a14595ec03"
SRC="${SILVERC_SRC:-$ROOT/.cache/silverscript}"

if [[ ! -d "$SRC/.git" ]]; then
  mkdir -p "$(dirname "$SRC")"
  git clone --depth 1 --branch v1.0.0 https://github.com/kaspanet/silverscript.git "$SRC"
fi

head="$(git -C "$SRC" rev-parse HEAD)"
if [[ "$head" != "$PIN" ]]; then
  git -C "$SRC" fetch --depth 1 origin tag v1.0.0
  git -C "$SRC" checkout --detach "$PIN"
fi

resolved="$(git -C "$SRC" rev-parse HEAD)"
if [[ "$resolved" != "$PIN" ]]; then
  echo "FAIL: silverscript HEAD is $resolved, pin is $PIN" >&2
  exit 1
fi

bash "$ROOT/scripts/require-rust.sh" "$SRC"

(
  cd "$SRC"
  cargo build --release --locked -p silverscript-lang --bin silverc
)

echo "OK: $SRC/target/release/silverc"
echo "OK: built from $PIN with the lockfile's rusty-kaspa pin (issue 256 workaround: no v2.1.0 retarget)"
