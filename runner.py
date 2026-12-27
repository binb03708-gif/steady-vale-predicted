#!/usr/bin/env python3
"""Steady Vale paper-trading runner (draft v2, fail-closed).

Safety properties:
- API key is read ONLY from env CT_API_KEY (official predicted.gg name;
  PREDICTED_API_KEY accepted as legacy alias); never printed, logged or saved.
  Only a key_ready boolean is ever reported.
- Default mode is dry-run: no network calls. Dry-run receipts go to
  receipts/dry-run.jsonl, live receipts to receipts/orders.jsonl, bind
  receipts to receipts/bind.jsonl (bind never counts in race stats).
- Live mode is refused at entry unless key_ready AND spec_verified
  config are both true; payload field names are still unverified
  against the official starter, so live placement is not implemented.
- Receipts are field-whitelisted scalars only (no nested dicts, no
  free-form values that could carry a secret), appended with fsync.
- Labels mf1.<commit8>.<n> are idempotent: existing receipts are read
  at startup, duplicate client_order_id is rejected, next_n auto-resumes.
"""
import argparse
import fcntl
import base64
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

LABEL_RE = re.compile(r"^mf1\.([0-9a-f]{8})\.(\d+)$")
COMMIT_RE = re.compile(r"^[0-9a-f]{8}$")
SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")
HERE = Path(__file__).resolve().parent

BIND_SLUG = "predicted-stocks-week-01"

# Only these scalar fields may ever be persisted in a receipt.
RECEIPT_FIELDS = {
    "client_order_id", "symbol", "side", "qty", "notional_usd",
    "order_type", "time_in_force", "status", "mode", "created_at",
    "order_id", "fill_price", "filled_qty", "counts_in_race",
}


def make_label(commit8: str, n: int) -> str:
    if not COMMIT_RE.match(commit8):
        raise ValueError("commit8 must be 8 lowercase hex chars")
    if n < 1:
        raise ValueError("n must be >= 1")
    label = f"mf1.{commit8}.{n}"
    if not LABEL_RE.match(label):
        raise ValueError(f"bad label {label!r}")
    return label


def key_ready() -> bool:
    """Report presence only; never return or print the value."""
    return bool(os.environ.get("CT_API_KEY") or os.environ.get("PREDICTED_API_KEY"))


def ensure_receipt_dir(receipt_dir: Path) -> Path:
    """Absolute, symlink-free receipt dir so receipts cannot be
    redirected by a symlinked path component."""
    if receipt_dir.is_symlink():
        raise ValueError("receipt dir must not be a symlink")
    resolved = receipt_dir.expanduser().resolve()
    if not resolved.is_absolute():
        raise ValueError("receipt dir must resolve to an absolute path")
    resolved.mkdir(parents=True, exist_ok=True)
    if resolved.is_symlink():
        raise ValueError("receipt dir must not be a symlink")
    return resolved


def receipt_path(receipt_dir: Path, kind: str) -> Path:
    name = {"dry-run": "dry-run.jsonl", "live": "orders.jsonl",
            "bind": "bind.jsonl"}[kind]
    return receipt_dir / name


def load_existing_ids(receipt_dir: Path,
                      kinds: tuple[str, ...] = ("live", "bind")) -> set[str]:
    """Ids already sent to the venue (live+bind). Dry-run ids are local
    only and must not consume live label numbers."""
    ids: set[str] = set()
    for kind in kinds:
        path = receipt_path(receipt_dir, kind)
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            cid = json.loads(line).get("client_order_id")
            if cid:
                ids.add(str(cid))
    return ids


def next_n(receipt_dir: Path, commit8: str, floor: int = 1,
           kinds: tuple[str, ...] = ("live", "bind")) -> int:
    """Auto-resume: one past the highest n already used for this commit8."""
    used = [int(m.group(2)) for cid in load_existing_ids(receipt_dir, kinds)
            if (m := LABEL_RE.match(cid)) and m.group(1) == commit8]
    return max([floor] + [n + 1 for n in used])


def save_receipt(receipt_dir: Path, kind: str, record: dict) -> None:
    safe = {}
    for field in RECEIPT_FIELDS:
        if field not in record:
            continue
        value = record[field]
        if not isinstance(value, (str, int, float, bool)) or value is None:
            raise ValueError(f"receipt field {field} must be a scalar")
        safe[field] = value
    if "client_order_id" not in safe:
        raise ValueError("receipt needs client_order_id")
    receipt_dir = ensure_receipt_dir(receipt_dir)
    path = receipt_path(receipt_dir, kind)
    lock_path = receipt_dir / ".receipts.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            # Duplicate check inside the lock: no concurrent-append race.
            scope = ("dry-run",) if kind == "dry-run" else ("live", "bind")
            if safe["client_order_id"] in load_existing_ids(receipt_dir, scope):
                raise ValueError(f"duplicate client_order_id {safe['client_order_id']}")
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(safe, ensure_ascii=False, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def plan_orders(commit8: str, symbols: list[str], *, side: str = "buy",
                notional_usd: float, order_type: str = "market",
                time_in_force: str = "day", start_n: int = 1,
                existing_ids: set[str] | None = None) -> list[dict]:
    """Build labelled order intents. Sizing/strategy output comes from
    the package main.py; field names freeze after official starter check.
    Symbols are validated and de-duplicated (order preserved)."""
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if notional_usd <= 0:
        raise ValueError("notional_usd must be > 0")
    seen: list[str] = []
    for sym in symbols:
        sym = sym.strip().upper()
        if not SYMBOL_RE.match(sym):
            raise ValueError(f"bad symbol {sym!r}")
        if sym not in seen:
            seen.append(sym)
    if not seen:
        raise ValueError("no symbols")
    orders = []
    for i, sym in enumerate(seen):
        cid = make_label(commit8, start_n + i)
        if existing_ids and cid in existing_ids:
            raise ValueError(f"duplicate client_order_id {cid}")
        orders.append({
            "client_order_id": cid,
            "symbol": sym,
            "side": side,
            "notional_usd": notional_usd,
            "order_type": order_type,
            "time_in_force": time_in_force,
            "status": "planned",
            "counts_in_race": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    return orders


def build_wire_payload(order: dict) -> dict:
    """Official POST /v1/orders payload (verified vs predicted.gg
    skill.md + docs/orders, 2026-12-27): amounts/prices are decimal
    STRINGS, exactly one of qty/notional, field is `type` (not
    order_type), asset_class required in practice. Unknown fields are
    refused by the venue, so this whitelist is the whole payload."""
    payload = {
        "client_order_id": order["client_order_id"],
        "symbol": order["symbol"],
        "asset_class": order.get("asset_class", "stock"),
        "side": order["side"],
        "type": order.get("order_type", order.get("type", "market")),
        "time_in_force": order.get("time_in_force", "day"),
    }
    if payload["type"] not in ("market", "limit", "stop", "stop_limit"):
        raise ValueError(f"bad order type {payload['type']!r}")
    if payload["time_in_force"] not in ("day", "gtc"):
        raise ValueError("time_in_force must be day or gtc")
    has_qty, has_notional = "qty" in order, "notional_usd" in order or "notional" in order
    if has_qty == has_notional:
        raise ValueError("exactly one of qty / notional is required")
    if has_qty:
        payload["qty"] = str(order["qty"])
    else:
        payload["notional"] = f"{float(order.get('notional', order['notional_usd'])):.2f}"
    if payload["type"] in ("limit", "stop_limit"):
        if "limit_price" not in order:
            raise ValueError("limit orders need limit_price")
        payload["limit_price"] = str(order["limit_price"])
    if payload["type"] in ("stop", "stop_limit"):
        if "stop_price" not in order:
            raise ValueError("stop orders need stop_price")
        payload["stop_price"] = str(order["stop_price"])
    return payload


def bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    """Deterministic bind client_order_id. Equivalence checked:
    base32(digest[:25]) == base32(digest)[:40] (5 bytes -> 8 chars),
    so both readings of the requirements give the same 40 chars.
    Re-check against the official helper before any bind order."""
    if not slug or not makefun_account_id or not agent_id:
        raise ValueError("slug, makefun_account_id and agent_id are required")
    msg = f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}"
    digest = hashlib.sha256(msg.encode("utf-8")).digest()
    body = base64.b32encode(digest[:25]).decode("ascii").rstrip("=").lower()
    nonce = f"mf1:{body}"
    if not NONCE_RE.match(nonce):
        raise ValueError(f"bad nonce {nonce!r}")
    return nonce


def build_predicted(handle: str, order: dict, receipt: dict) -> dict:
    """PREDICTED.json: bind order + platform-signed receipt.
    Ed25519 is the platform receipt signature to verify, not ours to sign."""
    doc = {"handle": handle, "order": order, "receipt": receipt}
    validate_predicted(doc)
    return doc


def validate_predicted(doc: dict) -> None:
    if set(doc) != {"handle", "order", "receipt"}:
        raise ValueError("PREDICTED.json keys must be handle/order/receipt")
    if doc["handle"] != "steady-vale":
        raise ValueError("handle must be steady-vale")
    if not isinstance(doc["order"], dict) or not isinstance(doc["receipt"], dict):
        raise ValueError("order and receipt must be objects")
    if not NONCE_RE.match(str(doc["order"].get("client_order_id", ""))):
        raise ValueError("bind order client_order_id must be mf1:<40-char nonce>")
    if doc["receipt"].get("client_order_id") != doc["order"].get("client_order_id"):
        raise ValueError("receipt.client_order_id must match order.client_order_id")


def get_account_readonly() -> dict:
    """Placeholder for MCP get_account; refuses to guess field names."""
    # Status only: no config values, no environment serialization.
    return {"status": "not_verified", "key_ready": key_ready()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--spec-verified", action="store_true",
                    help="set only after official starter field check")
    ap.add_argument("--commit8", required=True)
    ap.add_argument("--symbols", nargs="+", required=True)
    ap.add_argument("--side", choices=("buy", "sell"), default="buy")
    ap.add_argument("--notional-usd", type=float, required=True)
    ap.add_argument("--order-type", default="market")
    ap.add_argument("--time-in-force", default="day")
    ap.add_argument("--receipt-dir", type=Path, default=HERE / "receipts")
    args = ap.parse_args()

    # Entry gate first: refuse live before generating any order intent.
    if args.live and not (key_ready() and args.spec_verified):
        print("REFUSING live mode at entry: need key_ready and "
              "spec_verified config.", file=sys.stderr)
        return 2
    if args.live:
        print("REFUSING live mode: placement not implemented until "
              "official starter payload is verified.", file=sys.stderr)
        return 2

    start = next_n(args.receipt_dir, args.commit8, kinds=("dry-run",))
    orders = plan_orders(
        args.commit8, args.symbols, side=args.side,
        notional_usd=args.notional_usd, order_type=args.order_type,
        time_in_force=args.time_in_force, start_n=start,
        existing_ids=load_existing_ids(args.receipt_dir, ("dry-run",)),
    )
    print(f"key_ready={key_ready()} mode=dry-run start_n={start}")
    for order in orders:
        print(json.dumps(order, ensure_ascii=False, sort_keys=True))
        print("wire:", json.dumps(build_wire_payload(order), sort_keys=True))
        save_receipt(args.receipt_dir, "dry-run", {**order, "mode": "dry-run"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
