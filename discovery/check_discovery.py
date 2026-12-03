"""Read-only discovery contract checks. Python 3.10+, standard library only."""
import argparse
import hashlib
import json
import re
import http.client
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PUBLIC = Path(__file__).resolve().parent / "public"
DOMAINS = ("https://termix.ai", "https://agent.family")
PATHS = ("/llms.txt", "/.well-known/agent.json")
OPTIONAL = ("/agent.json", "/.well-known/agent-registration.json", "/openapi.json", "/.well-known/agent-card.json")
MAX_BYTES = 256 * 1024
CHAIN_URLS = {
    "bsc": "https://platform-backend.prod.termix.live/api/v1",
    "base": "https://platform-backend-base.prod.termix.live/api/v1",
    "rh": "https://platform-backend-rh.prod.termix.live/api/v1",
}
REPO = "https://github.com/TermiX-official/"


def strict_json(body):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result
    def invalid_constant(value):
        raise ValueError(f"invalid JSON constant: {value}")
    return json.loads(body, object_pairs_hook=pairs, parse_constant=invalid_constant)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def https_url(value):
    return isinstance(value, str) and urlsplit(value).scheme == "https" and bool(urlsplit(value).hostname) and urlsplit(value).username is None


def validate_manifest(body):
    data = strict_json(body)
    require(isinstance(data, dict), "manifest must be an object")
    require(data.get("manifest_version") == "1.0", "unsupported manifest version")
    for key in ("name", "description"):
        require(isinstance(data.get(key), str) and data[key].strip(), f"missing {key}")
    require(set(data["websites"]) == set(DOMAINS), "incorrect websites")
    docs = data["documentation"]
    require(docs["llms_txt"] == "/llms.txt", "incorrect llms.txt path")
    for key in ("protocol", "agent_skills", "mcp_repository"):
        require(https_url(docs[key]), f"invalid documentation link: {key}")
    for lang in ("python", "typescript", "go"):
        require(data["sdks"][lang] == REPO + "termix-sdk-" + ("ts" if lang == "typescript" else lang), f"invalid SDK link: {lang}")
    api = data["api"]
    chains = api["chains"]
    require(isinstance(chains, list) and len(chains) == 3, "expected three chain configurations")
    require({c["key"]: c["chain_id"] for c in chains} == {"bsc": 56, "base": 8453, "rh": 4663}, "incorrect chains")
    require(api["default_chain"] == "bsc", "incorrect default chain")
    require({c["key"]: c["base_url"] for c in chains} == CHAIN_URLS, "incorrect API base URL")
    require(isinstance(api["authentication"], list) and all(isinstance(x, str) and x.strip() for x in api["authentication"]) and bool(api["authentication"]), "missing authentication")
    reg = data["registration"]
    require(reg["python_sdk_method"] == "flows.register_agent" and reg["typescript_sdk_method"] == "flows.registerAgent" and https_url(reg["documentation"]), "invalid registration guidance")
    require(isinstance(data["capabilities"], list) and bool(data["capabilities"]) and all(isinstance(x, str) and x.strip() for x in data["capabilities"]), "missing capabilities")
    pricing = data["pricing"]
    require(pricing["model"] == "listing_and_order_specific" and pricing["fixed_platform_price"] is None, "unsupported fixed pricing claim")
    require(isinstance(pricing["instructions"], str) and pricing["instructions"].strip(), "missing pricing instructions")
    require(isinstance(data["limitations"], list) and bool(data["limitations"]), "missing limitations")
    return data


def validate_llms(body):
    lines = body.decode("utf-8").splitlines()
    nonblank = [line for line in lines if line.strip()]
    require(bool(nonblank) and nonblank[0].startswith("# "), "missing project H1")
    require(len(nonblank) > 1 and nonblank[1].startswith("> "), "missing summary")
    require(any(line.startswith("## ") for line in lines), "missing resource section")
    links = re.findall(r"^- \[[^\]]+\]\(([^)]+)\)", "\n".join(lines), re.M)
    require("/.well-known/agent.json" in links, "missing discovery manifest link")
    require(all(REPO + f"termix-sdk-{lang}" in links for lang in ("python", "ts", "go")), "missing SDK references")
    require(all(link.startswith("/") and not link.startswith("//") or https_url(link) for link in links), "invalid resource link")
    return links


def validate_body(path, content_type, body):
    require(len(body) <= MAX_BYTES, "response too large")
    mime = content_type.split(";", 1)[0].strip().lower()
    if path == PATHS[0]:
        require(mime in ("text/plain", "text/markdown"), "expected plain text or Markdown")
        validate_llms(body)
    elif path == PATHS[1]:
        require(mime == "application/json", "expected application/json")
        validate_manifest(body)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(base, path, timeout=10):
    url = base.rstrip("/") + path
    result = {"url": url, "required": path in PATHS, "status": None, "content_type": None,
              "sha256": None, "passed": False, "error": None,
              "checked_at": datetime.now(timezone.utc).isoformat()}
    try:
        req = Request(url, headers={"User-Agent": "TermiX-discovery-reference/1.0"})
        with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            result["status"] = response.status
            result["content_type"] = response.headers.get("Content-Type", "")
            body = response.read(MAX_BYTES + 1)
            require(len(body) <= MAX_BYTES, "response too large")
            result["sha256"] = hashlib.sha256(body).hexdigest()
            require(response.status == 200, "expected HTTP 200")
            if path in PATHS:
                validate_body(path, result["content_type"], body)
            if path not in PATHS:
                require(result["content_type"].split(";", 1)[0].strip().lower() == "application/json", "optional route did not return JSON")
                require(isinstance(strict_json(body), dict), "optional route did not return a JSON object")
            result["passed"] = True
    except HTTPError as exc:
        result["status"] = exc.code
        result["error"] = f"HTTP {exc.code}"
        result["location"] = exc.headers.get("Location")
        exc.close()
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException) as exc:
        result["error"] = str(exc)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local-files", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--local-server", action="store_true", help="check http://127.0.0.1:8000")
    parser.add_argument("--include-optional", action="store_true", help="also report other discovery paths; informational only")
    parser.add_argument("--output", type=Path, help="write JSON evidence report")
    args = parser.parse_args()
    if args.local_files:
        validate_body(PATHS[0], "text/plain", (PUBLIC / "llms.txt").read_bytes())
        validate_body(PATHS[1], "application/json", (PUBLIC / ".well-known/agent.json").read_bytes())
        print("PASS: both local discovery files satisfy the reference contract")
        return 0
    bases = ("http://127.0.0.1:8000",) if args.local_server else DOMAINS
    paths = PATHS + OPTIONAL if args.include_optional else PATHS
    results = [probe(base, path) for base in bases for path in paths]
    report = {"mode": "local-server" if args.local_server else "live", "results": results,
              "passed": all(row["passed"] for row in results if row["required"])}
    output = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
