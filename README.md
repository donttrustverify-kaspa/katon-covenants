# Katon covenants

This is a small verification package for the Katon launchpad covenants on Kaspa. It contains the covenant source, the exact compiler to use, and a script that rebuilds the programs and checks them against what is live on testnet-10.

It does not include the website, indexer, or any private keys. Nothing here signs or broadcasts a transaction.

## What each covenant does

- **Ignition** (`curve.sil`, and `curve.testnet.sil` for testnet-10 launch terms) starts a token launch. The creator allocation is zero. 63% of the supply is sold on the curve and 37% is held back for the pool. Activate reads the price peg and pays the launch fee to the Treasury inbox. A launch cannot be undone.
- **Gathering Kiln** (`order_slip.sil`, `opening_shard.sil`) is the opening window. Buyers post order slips that escrow KAS. After the window, slips are counted and settled at one uniform clearing price. Late or unused slips can be refunded under the published rules.
- **Stoking the Flame** (`curve_trade.sil`, together with the earlier curve stages) is the bonding curve. The price rises from the start price to four times that price as the curve's tokens sell. Buys and sells on the curve have no trading fee. The last buy on the curve is only allowed if graduation can then complete.
- **Flashpoint** (`curve_collect.sil`, `curve_fund.sil`, `curve_absorb.sil`, and the graduate path in `curve_trade.sil`) moves the raised KAS and the held-back supply into the pool and pays the graduation fee to the Treasury inbox. Anyone can submit graduation. No key can block it.
- **Forge** (`pool.sil`) is the ownerless constant-product pool. There are no LP tokens, and nobody can add or remove liquidity or upgrade the pool. Swaps pay the published fee, part of which stays in the pool and part of which goes to the Treasury inbox.
- **Pilot Light** is the per-holder covenant deposit on the standard KCC-20 token cell (1.5 KAS on this deployment). It is posted on a wallet's first buy of a token and returned when that holding is sold. It is not a separate Katon source file; the token program is the pinned KCC-20 actor described below.

`peg.sil` is the price-peg cell that Ignition reads at activate to fix the graduation target and the launch fee. It is included because verification of a live launch needs it.

## Build

The compiler is `silverc` from SilverScript **v1.0.0**, commit `3ed973335b59269293564805cc2c58a14595ec03`, built with Rust **1.94.1**.

```bash
# Install Rust 1.94.1 with rustup, then:
bash scripts/build-silverc.sh
```

That clones the tagged SilverScript source into `.cache/silverscript` (gitignored) and runs:

```bash
cargo build --release --locked -p silverscript-lang --bin silverc
```

The lockfile keeps rusty-kaspa at `a41a333b08848f41bf737b72592e463a6011b8ac`. Do not retarget it at rusty-kaspa v2.1.0; silverc v1.0.0 does not compile against that release (silverscript issue 256). No patch is applied.

To compile one contract by hand:

```bash
.cache/silverscript/target/release/silverc contracts/katon/pool.sil \
  --constructor-args ctor.json -o pool.json
```

`scripts/verify.py` writes the zero constructor arguments for you. Template hashes cover the prefix and suffix only, so those zero arguments do not change the hashes.

On testnet-10, `curve.testnet.sil` is the launch-term variant of `curve.sil`. The live Ignition template is that file with two values swapped in: the Treasury inbox script hash and the peg covenant id recorded in `expected.json`.

## Verify against live testnet-10

```bash
pip install blake3
SILVERC=.cache/silverscript/target/release/silverc python3 scripts/verify.py
```

The script is read-only. It rebuilds every covenant, checks the pinned template hashes in `expected.json`, then fetches published example transactions from the public testnet-10 REST node `https://api-tn10.kaspa.org` and compares the redeem scripts revealed in those spends. It never broadcasts.

A template hash is BLAKE3 of `i64le(prefix_len) || prefix || i64le(suffix_len) || suffix`.

## KCC-20

Katon tokens use the KCC-20 actor from [argent-lang/kcc20-reference](https://github.com/argent-lang/kcc20-reference) at commit `c8a087117735a1f87c5c6d115fcddeaf2562c784`, compiled with argent `9a9f4b107116d0b259fae629f200fa3b663e7e9d`. Upstream `Cargo.toml` declares the ISC license; there is no `LICENSE` file at that commit.

- BLAKE3 template hash: `9703112ee6e3555107cd168858992b77d3b74f655205b2b463b1f9ec2ec73cf7`
- BLAKE2b-256 template hash: `d20b0caa84481a0c1b5da598431d42eab1d6b9e9e12145b87606d668b6e4c9fc`

The verify script checks the BLAKE3 form against a live testnet-10 token spend. See `third-party/KCC20.md`.

## What is not in this package

The Harvest and Vault programs (the Treasury inbox and controller sources) are not published here. Launch and pool programs commit to the Treasury inbox script hash, which is recorded in `expected.json` and checked on-chain. Reconstructing that inbox script from source would need those files.

