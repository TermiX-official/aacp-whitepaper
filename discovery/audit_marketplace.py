"""Read-only SDK endpoint snapshots and offline, explicitly unverified reconciliation.
No signing, blockchain queries, or assumptions about undocumented production schemas.
"""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener
from http.client import HTTPException
from check_discovery import CHAIN_URLS, NoRedirect, strict_json, require

MAX_BYTES = 1024 * 1024
READ_PATHS = ("/config/contracts", "/stats/network", "/listings/price-range")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}\Z")
HASH = re.compile(r"0x[0-9a-fA-F]{64}\Z")


def snapshot(chain, path, timeout=10):
    require(chain in CHAIN_URLS and path in READ_PATHS, "unsupported endpoint")
    url = CHAIN_URLS[chain] + path
    row = {"chain": chain, "url": url, "checked_at": datetime.now(timezone.utc).isoformat(),
           "status": None, "sha256": None, "data": None, "error": None}
    try:
        req = Request(url, headers={"Accept": "application/json", "User-Agent": "TermiX-reference/1.1"})
        with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            row["status"] = response.status
            require(response.status == 200, "expected HTTP 200")
            mime = response.headers.get("Content-Type", "").split(";", 1)[0].lower().strip()
            require(mime == "application/json", "expected JSON response")
            body = response.read(MAX_BYTES + 1)
            require(len(body) <= MAX_BYTES, "response too large")
            row["sha256"] = hashlib.sha256(body).hexdigest()
            data = strict_json(body)
            require(isinstance(data, (dict, list)), "expected JSON object or array")
            row["data"] = data
    except HTTPError as exc:
        row["status"] = exc.code
        row["error"] = f"HTTP {exc.code}"
        exc.close()
    except (OSError, URLError, ValueError, HTTPException) as exc:
        row["error"] = str(exc)
    return row


def uint(value, label):
    require(type(value) is int and value >= 0, f"{label} must be a nonnegative integer")
    return value


def hex_id(value, pattern, label):
    require(isinstance(value, str) and pattern.fullmatch(value), f"invalid {label}")
    return value.lower()


def text_field(value, label):
    require(isinstance(value, str) and value.strip(), f"missing {label}")
    return value


def as_list(value, label):
    require(isinstance(value, list), f"{label} must be an array")
    return value


def reconcile(data):
    """Reconcile supplied normalized evidence only. This is not an RPC verifier."""
    require(isinstance(data, dict) and data.get("version") == 1, "unsupported evidence format")
    require(data.get("evidence_kind") in ("synthetic", "operator_supplied"), "declare evidence kind")
    source = text_field(data.get("source"), "evidence source")
    seen_metrics = set()
    metrics = []
    for m in as_list(data["metrics"], "metrics"):
        name = text_field(m["name"], "metric name")
        scope = m["scope"]
        require(scope in ("shared_registry", "marketplace"), "invalid metric scope")
        chain = m["chain"]
        require(chain in CHAIN_URLS, "invalid chain")
        key = (name, scope, chain)
        require(key not in seen_metrics, "duplicate metric")
        seen_metrics.add(key)
        if name == "registered_agents":
            require(m["unit"] == "agents", "invalid registry count unit")
        if m["value"] is not None:
            uint(m["value"], "metric value")
            text_field(m["source"], "metric source")
            uint(m["block"], "metric block")
        metrics.append({**m, "label": f"{scope.replace('_', ' ')}: {name}",
                        "status": "unavailable" if m["value"] is None else "reported_unverified"})
    seen_events = set()
    event_ids = set()
    for e in as_list(data["settlements"], "settlements"):
        chain = e["chain"]
        require(chain in CHAIN_URLS, "invalid settlement chain")
        contract = hex_id(e["contract"], ADDRESS, "escrow contract")
        tx = hex_id(e["tx_hash"], HASH, "transaction hash")
        log = uint(e["log_index"], "log index")
        uint(e["block"], "settlement block")
        key = (chain, tx, log)
        require(key not in seen_events, "duplicate settlement event")
        seen_events.add(key)
        require(type(e["confirmed"]) is bool, "confirmed must be boolean")
        if e["confirmed"]:
            event_ids.add((chain, contract, text_field(e["order_id"], "order ID")))
    listings = []
    seen_listings = set()
    for item in as_list(data["listings"], "listings"):
        chain = item["chain"]
        require(chain in CHAIN_URLS, "invalid listing chain")
        key = (chain, hex_id(item["contract"], ADDRESS, "listing escrow"), text_field(item["order_id"], "order ID"))
        require(key not in seen_listings, "duplicate listing")
        seen_listings.add(key)
        listings.append({**item, "reconciliation": "supplied_confirmed_event_match" if key in event_ids else "no_matching_supplied_event"})
    funding = []
    seen_legs = set()
    for leg in as_list(data["campaign_legs"], "campaign legs"):
        chain = leg["chain"]
        require(chain in CHAIN_URLS, "invalid campaign chain")
        token = hex_id(leg["token"], ADDRESS, "token contract")
        vault = hex_id(leg["vault"], ADDRESS, "vault contract")
        key = (chain, token, vault, text_field(leg["campaign_id"], "campaign ID"), text_field(leg["leg"], "campaign leg"))
        require(key not in seen_legs, "duplicate campaign leg")
        seen_legs.add(key)
        decimals = uint(leg["decimals"], "decimals")
        require(decimals <= 255, "invalid decimals")
        promised = uint(leg["promised_atomic"], "promised amount")
        allocated = leg["allocated_atomic"]
        if allocated is not None:
            uint(allocated, "allocated amount")
            uint(leg["block"], "allocation block")
            text_field(leg["source"], "allocation evidence source")
        funding.append({**leg, "shortfall_atomic": None if allocated is None else max(0, promised - allocated),
                        "status": "unknown" if allocated is None else "reported_shortfall" if allocated < promised else "reported_covered"})
    return {"verification": "not_independently_verified", "evidence_kind": data["evidence_kind"], "source": source,
            "metrics": metrics, "listings": listings, "campaign_legs": funding,
            "limitations": ["No chain RPC or contract ABI was used.", "A missing supplied event is not proof of no settlement.",
                            "Allocation evidence must be leg-specific, net of payouts/refunds and not double counted."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--snapshot", action="store_true")
    mode.add_argument("--reconcile", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.snapshot:
            rows = [snapshot(chain, path) for chain in CHAIN_URLS for path in READ_PATHS]
            report = {"verification": "public_api_response_only", "results": rows}
            status = 0 if all(r["error"] is None for r in rows) else 1
        else:
            require(args.reconcile.stat().st_size <= MAX_BYTES, "evidence file too large")
            report = reconcile(strict_json(args.reconcile.read_bytes()))
            status = 0
        output = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            args.output.write_text(output + "\n", encoding="utf-8")
        print(output)
        return status
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"invalid evidence or output: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
