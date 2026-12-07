#!/usr/bin/env python3
"""Rebuild Katon covenants and compare their template hashes with live testnet-10.

Read-only: this script compiles local sources and fetches published transactions
from a public REST node. It never builds or broadcasts a transaction.

Usage:
  SILVERC=/path/to/silverc python3 scripts/verify.py
  # or, after scripts/build-silverc.sh:
  python3 scripts/verify.py
"""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from blake3 import blake3
except ImportError:
    sys.stderr.write("FAIL: the blake3 package is required. Install it with: pip install blake3\n")
    sys.exit(1)

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PATH = ROOT / "expected.json"
SRC_DIR = ROOT / "contracts" / "katon"
DEFAULT_SILVERC = ROOT / ".cache" / "silverscript" / "target" / "release" / "silverc"

TREASURY_RX = re.compile(r"require\(treasury == byte\[32\]\(0x([0-9a-f]{64})\)\);")
PEG_RX = re.compile(r"require\(OpInputCovenantId\(PEG_INPUT\) == byte\[32\]\(0x([0-9a-f]{64})\)\);")


def die(msg: str, code: int = 1) -> None:
    sys.stderr.write(f"FAIL: {msg}\n")
    sys.exit(code)


def load_expected() -> dict:
    return json.loads(EXPECTED_PATH.read_text())


def find_silverc() -> Path:
    env = os.environ.get("SILVERC")
    if env:
        path = Path(env)
        if not os.access(path, os.X_OK):
            die(f"SILVERC is not an executable file: {path}")
        return path
    if os.access(DEFAULT_SILVERC, os.X_OK):
        return DEFAULT_SILVERC
    die("silverc not found. Run scripts/build-silverc.sh, or set SILVERC to the binary.")


def ctor_args(source: str, contract: str) -> list[dict]:
    marker = f"contract {contract}("
    start = source.find(marker)
    if start < 0:
        die(f"{contract} is not declared in the source")
    depth = 0
    end = start
    for i in range(start + len(marker) - 1, len(source)):
        if source[i] == "(":
            depth += 1
        elif source[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    body = source[start + len(marker) : end]
    args: list[dict] = []
    for part in [p.strip() for p in body.split(",") if p.strip()]:
        sized = re.search(r"byte\[(\d+)\]", part)
        if sized:
            args.append({"kind": "bytes", "value": [0] * int(sized.group(1))})
        elif part.startswith("int"):
            args.append({"kind": "int", "value": 0})
        else:
            die(f"unknown constructor parameter: {part}")
    return args


def compile_source(silverc: Path, source: str, contract: str, work: Path) -> dict:
    sil = work / "contract.sil"
    ctor = work / "ctor.json"
    out = work / "out.json"
    sil.write_text(source)
    ctor.write_text(json.dumps(ctor_args(source, contract)))
    completed = subprocess.run(
        [str(silverc), str(sil), "--constructor-args", str(ctor), "-o", str(out)],
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        die(f"silverc failed for {contract}: {completed.stderr.strip() or completed.stdout}")
    artifact = json.loads(out.read_text())
    try:
        return artifact["contracts"][contract]["compiled"]
    except KeyError:
        die(f"artifact is missing contracts.{contract}.compiled")


def template_hash_hex(script: bytes, offset: int, state_len: int) -> str:
    prefix = script[:offset]
    suffix = script[offset + state_len :]
    preimage = struct.pack("<Q", len(prefix)) + prefix + struct.pack("<Q", len(suffix)) + suffix
    return blake3(preimage).digest().hex()


def swap_deployment_terms(source: str, treasury_hex: str, peg_id_hex: str) -> str:
    if not TREASURY_RX.search(source) or not PEG_RX.search(source):
        die("curve source does not contain the Treasury inbox and peg id checks")
    out = TREASURY_RX.sub(lambda m: m.group(0).replace(m.group(1), treasury_hex), source, count=1)
    out = PEG_RX.sub(lambda m: m.group(0).replace(m.group(1), peg_id_hex), out, count=1)
    treasury = TREASURY_RX.search(out)
    peg = PEG_RX.search(out)
    if not treasury or treasury.group(1) != treasury_hex or not peg or peg.group(1) != peg_id_hex:
        die("failed to substitute the live Treasury inbox hash or peg covenant id")
    return out


def http_json(url: str, tries: int = 4) -> dict | list:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "katon-covenants-verify/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            last = error
            if error.code in {403, 429, 502, 503} and attempt + 1 < tries:
                time.sleep(0.6 * (attempt + 1))
                continue
            die(f"GET {url} failed: HTTP {error.code}")
        except Exception as error:  # noqa: BLE001 — report any fetch failure clearly
            last = error
            if attempt + 1 < tries:
                time.sleep(0.6 * (attempt + 1))
                continue
            die(f"GET {url} failed: {error}")
    die(f"GET {url} failed: {last}")


def redeem_from_sig(sig: bytes, bytecode: bytes, span: dict) -> bytes | None:
    if len(sig) < len(bytecode):
        return None
    redeem = sig[-len(bytecode) :]
    offset, state_len = span["offset"], span["len"]
    if redeem[:offset] == bytecode[:offset] and redeem[offset + state_len :] == bytecode[offset + state_len :]:
        return redeem
    return None


def check_live_tx(rest: str, txid: str, compiled: dict, want_hash: str, label: str) -> str:
    tx = http_json(f"{rest}/transactions/{txid}")
    bytecode = bytes(compiled["bytecode"])
    span = compiled["state_span"]
    for index, inp in enumerate(tx.get("inputs") or []):
        sig_hex = inp.get("signature_script") or ""
        redeem = redeem_from_sig(bytes.fromhex(sig_hex), bytecode, span)
        if redeem is None:
            continue
        live = template_hash_hex(redeem, span["offset"], span["len"])
        if live != want_hash:
            die(f"{label}: live hash {live} from {txid} input {index} does not match {want_hash}")
        cov = inp.get("covenant_id") or "none"
        print(f"OK: {label} on-chain in {txid} input {index} (covenant {cov})")
        return cov
    die(f"{label}: transaction {txid} does not reveal a redeem script for this template")


def main() -> None:
    expected = load_expected()
    silverc = find_silverc()
    print(f"Using silverc at {silverc}")

    templates = expected["templates"]
    tn = expected["testnet10"]
    compiled: dict[str, dict] = {}

    with tempfile.TemporaryDirectory(prefix="katon-covenants-") as raw:
        work = Path(raw)
        for name, meta in templates.items():
            if name == "LinearCurveTestnetLive":
                continue
            source = (ROOT / meta["file"]).read_text()
            artifact = compile_source(silverc, source, meta["contract"], work)
            got = bytes(artifact["template_hash"]).hex()
            if got != meta["templateHash"]:
                die(f"{name} compiled to {got}, expected {meta['templateHash']}")
            if len(artifact["bytecode"]) != meta["bytecodeLength"]:
                die(f"{name} bytecode length is {len(artifact['bytecode'])}, expected {meta['bytecodeLength']}")
            compiled[name] = artifact
            print(f"OK: {name} {got}")

        live_source = swap_deployment_terms(
            (ROOT / templates["LinearCurveTestnet"]["file"]).read_text(),
            tn["treasuryInboxScriptHash"],
            tn["pegCovenantId"],
        )
        live_meta = templates["LinearCurveTestnetLive"]
        live_artifact = compile_source(silverc, live_source, live_meta["contract"], work)
        live_hash = bytes(live_artifact["template_hash"]).hex()
        if live_hash != live_meta["templateHash"]:
            die(f"LinearCurveTestnetLive compiled to {live_hash}, expected {live_meta['templateHash']}")
        compiled["LinearCurveTestnetLive"] = live_artifact
        print(f"OK: LinearCurveTestnetLive {live_hash}")

    rest = tn["publicRestUrl"].rstrip("/")
    example = tn["example"]

    # Activation reveals Ignition (LinearCurve live), Pilot Light (KCC-20), and PegCell,
    # and pays the Treasury inbox.
    activation = http_json(f"{rest}/transactions/{example['activationTxId']}")
    check_live_tx(rest, example["activationTxId"], compiled["LinearCurveTestnetLive"], live_meta["templateHash"], "Ignition / LinearCurve (testnet live)")
    check_live_tx(rest, example["activationTxId"], compiled["PegCell"], templates["PegCell"]["templateHash"], "PegCell")

    kcc = expected["kcc20"]
    token_ok = False
    for inp in activation["inputs"]:
        sig = bytes.fromhex(inp.get("signature_script") or "")
        length = kcc["bytecodeLength"]
        if len(sig) < length:
            continue
        redeem = sig[-length:]
        span = kcc["stateSpan"]
        got = template_hash_hex(redeem, span["offset"], span["len"])
        if got == kcc["templateHashBlake3"]:
            token_ok = True
            print(f"OK: KCC-20 token template {got} in {example['activationTxId']}")
            break
    if not token_ok:
        die("activation transaction does not reveal the pinned KCC-20 token template")

    inbox_spk = tn["treasuryInboxScriptPubKey"]
    inbox_hits = [out for out in activation["outputs"] if out.get("script_public_key") == inbox_spk]
    if not inbox_hits:
        die("activation transaction does not pay the published Treasury inbox script")
    print(f"OK: Treasury inbox script {tn['treasuryInboxScriptHash']} paid in {example['activationTxId']}")

    peg_ids = [
        inp.get("covenant_id")
        for inp in activation["inputs"]
        if inp.get("covenant_id") == tn["pegCovenantId"]
    ]
    if not peg_ids:
        die("activation transaction does not spend the published peg covenant id")
    print(f"OK: peg covenant id {tn['pegCovenantId']} spent in {example['activationTxId']}")

    # Later spends of the same example token reveal the remaining templates.
    check_live_tx(rest, example["collectTxId"], compiled["CurveCollect"], templates["CurveCollect"]["templateHash"], "Flashpoint / CurveCollect")
    check_live_tx(rest, example["collectTxId"], compiled["OpeningShard"], templates["OpeningShard"]["templateHash"], "Kiln / OpeningShard")
    check_live_tx(rest, example["fundTxId"], compiled["CurveFund"], templates["CurveFund"]["templateHash"], "Flashpoint / CurveFund")
    check_live_tx(rest, example["absorbTxId"], compiled["CurveAbsorb"], templates["CurveAbsorb"]["templateHash"], "Flashpoint / CurveAbsorb")
    check_live_tx(rest, example["tradeTxId"], compiled["CurveTrade"], templates["CurveTrade"]["templateHash"], "Stoke / CurveTrade")
    check_live_tx(rest, example["shardCountTxId"], compiled["OrderSlip"], templates["OrderSlip"]["templateHash"], "Kiln / OrderSlip")
    check_live_tx(rest, example["poolTxId"], compiled["ForgePool"], templates["ForgePool"]["templateHash"], "Forge / pool")

    print("OK: rebuilt covenants match the pinned hashes and the live testnet-10 example.")


if __name__ == "__main__":
    main()
