# TermiX marketplace discovery — reference implementation

Addresses the discovery portion of [issue #4](https://github.com/TermiX-official/aacp-whitepaper/issues/4). This directory is a proposed integration, not a deployed service. It also supplies read-only API collection and offline reconciliation tools for the accounting, escrow and funding findings; these do not establish production truth or close the issue.

## Contents

- `public/llms.txt`: curated Markdown discovery document following the [llms.txt proposal](https://llmstxt.org/).
- `public/.well-known/agent.json`: versioned, project-specific marketplace metadata. This is not an A2A Agent Card, an OpenAPI schema, or an established universal agent-discovery standard.
- `check_discovery.py`: dependency-free reference contract validator and bounded read-only HTTP checker; no credentials or paid services.
- `tests/`: positive, negative, and local HTTP tests.
- `audit_marketplace.py`: read-only API snapshots and offline reconciliation of supplied evidence.
- `fixtures/synthetic-evidence.json`: explicitly fictional demonstration, never production data.

## Source evidence

Source inspected on December 2, 2026. The links point to upstream documentation; recheck the configuration before release.

| Field | Source |
| --- | --- |
| Marketplace identity, SDK capabilities, registration, authentication | [Python SDK README](https://github.com/TermiX-official/termix-sdk-python/blob/main/README.md), [TypeScript SDK README](https://github.com/TermiX-official/termix-sdk-ts/blob/main/README.md) |
| Chain IDs, base URLs and default chain | [Python SDK config.py](https://github.com/TermiX-official/termix-sdk-python/blob/main/src/termix_platform_sdk/config.py) |
| Listing discovery and price-range method | [Python SDK resources.py](https://github.com/TermiX-official/termix-sdk-python/blob/main/src/termix_platform_sdk/resources.py) |
| Protocol specification | [AACP whitepaper](https://github.com/TermiX-official/aacp-whitepaper/blob/main/whitepaper.md) |
| Additional integrations | [Go SDK](https://github.com/TermiX-official/termix-sdk-go), [agent skills](https://github.com/TermiX-official/termix-agent-skills), [MCP source](https://github.com/TermiX-official/termix-mcp) |

The MCP link identifies the repository only; no public MCP server URL or supported transport is asserted. The SDK configuration documents API hosts, not proof that every host is currently reachable. No universal fixed price, registration endpoint, OpenAPI endpoint, registry count, or escrow total is invented. `fixed_platform_price: null` means a fixed price has not been established by the referenced documentation, not that the platform is free. Pricing guidance is not an executable quote.

## Verify locally

From the repository root with Python 3.10 or later:

```sh
python -m unittest discover -s discovery/tests -v
python discovery/check_discovery.py --local-files
```

To test actual HTTP delivery, in a separate terminal:

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory discovery/public
```

Then run:

```sh
python discovery/check_discovery.py --local-server
```

No third-party packages are required. On Windows use `py -3` in place of `python` if needed. Stop the local server with Ctrl+C.

## Deployment (maintainers only)

Copy the two public files into the static asset directory for **each** production website. Do not deploy the rest of this folder. Preserve `.well-known` (including the leading dot) and configure hosting/CDN rules to serve these exact URLs before any SPA fallback or authentication middleware:

| Path on both origins | Status | Content-Type |
| --- | --- | --- |
| `/llms.txt` | 200 | `text/plain; charset=utf-8` or `text/markdown` |
| `/.well-known/agent.json` | 200 | `application/json` |

The relative manifest link in `llms.txt` resolves on whichever origin serves it. The `llms_txt` field in the manifest likewise refers to that origin. Use HTTPS, no redirects, no authentication, and a short cache lifetime during rollout. Check that deployment tooling includes dot-directories; purge stale CDN responses after release. Do not overwrite unrelated well-known files. The actual production framework and repository have not been established, so the exact integration path is intentionally left to the maintainers.

Before and after deployment:

```sh
python discovery/check_discovery.py --live --include-optional --output discovery-evidence.json
```

The checker sends one GET per selected path per domain, with a 10-second socket timeout and 256 KiB body limit. It does not follow redirects. It records UTC time, HTTP status, content type, body hash on successfully read responses, and validation errors. It exits nonzero if a required route fails. Other routes are informational checks of HTTP availability and JSON-object syntax only, not validation of A2A/OpenAPI compliance. An HTTP 200 HTML fallback does not pass the two required discovery checks. A different legitimate discovery format may require adapting this project-specific validator.

Do not commit credentials or private data. Review live evidence before sharing. Local success does not establish production availability. The web retrieval available during development did not return the four production discovery files, but did not expose exact HTTP status codes; capture those independently with the checker.

## Remaining issue #4 work

- **Statistics:** identify the chain, registry contract, query scope, block height, and timestamp for each metric. Report network-wide ERC-8004 registration counts separately from marketplace-specific agents; do not infer one from the other. Represent unavailable values as unavailable, not zero. Publish source and units alongside escrow/volume metrics.
- **Settlement:** define each supported escrow's ABI, deployment/upgrade history, event types, confirmation policy and reconciliation rules. Label listings and database-only statuses separately from confirmed on-chain settlements. A zero-event query over a finite range is not proof that a contract has never been used.
- **Campaign funding:** reconcile participation and leaderboard allocations separately with token contract, decimals, recipient vault, transaction receipts, and confirmed balances. Funding or marketing changes require the maintainers' authorization. Do not assume the reported amounts are independently established.

These are separate work items that need authoritative production data and maintainer access. This proposal intentionally does not alter protocol economics, create transactions, claim A2A compliance, or fabricate financial claims. Use `Refs #4`, not `Fixes #4`, until the full scope is actually resolved.

Contribution follows the upstream repository's [license](https://github.com/TermiX-official/aacp-whitepaper/blob/main/LICENSE) (CC BY-SA 4.0). Review the upstream [contributing guide](https://github.com/TermiX-official/aacp-whitepaper/blob/main/CONTRIBUTING.md) before opening a PR.


## Collect public API evidence and reconcile accounting

`audit_marketplace.py` uses the chain URLs in the official SDK configuration and the three public GET paths documented in [resources.py](https://github.com/TermiX-official/termix-sdk-python/blob/main/src/termix_platform_sdk/resources.py): `/config/contracts`, `/stats/network`, `/listings/price-range`. No account, signer, wallet, API key, or write request is used. It records response status, timestamp, body SHA-256 and parsed public JSON. Review collected evidence before publishing it. A successful response is not a proof of on-chain state. A snapshot with failed endpoints exits 1. Network access is required.

```sh
python discovery/audit_marketplace.py --snapshot --output marketplace-snapshot.json
python discovery/audit_marketplace.py --reconcile discovery/fixtures/synthetic-evidence.json --output reconciliation-example.json
```

The second command is offline and demonstrates the normalized evidence interface. To use real data, an operator must supply evidence extracted from authoritative sources, including an authenticated mapping from marketplace order IDs to on-chain identifiers and ABI-decoded settlement events. No arbitrary API fields are assumed to match this interface. The fixture is fictional, including the addresses, hashes, block numbers and amounts. Never display it as actual marketplace activity.

| Input | Required provenance and behavior |
|---|---|
| `metrics` | Separate `shared_registry` from `marketplace`; integer values in declared units or null. Non-null values require source and block. No registry value is silently copied to marketplace scope. |
| `settlements` | Supply chain, escrow address, transaction hash, log index, block, order ID, confirmation flag. Events deduplicated by chain/hash/log index; matches require same chain, escrow and order ID. Confirmation is supplied by operator, not independently checked. |
| `listings` | Supply chain, escrow address, order ID, original database status. A missing event match is not proof of absence. |
| `campaign_legs` | Separate campaign legs with chain, token, vault, decimals, promised amount and leg-specific allocated amount in atomic units or null. Allocation needs source and block; avoid counting shared vault balances twice. Unknown is not zero. |

Report labels explicitly identify supplied or unverified evidence. A successfully generated report (exit 0) means the supplied evidence was processed, not that all allocations are covered or the system is compliant. For malformed evidence or output errors, exit 2. No chain RPC, transaction, ABI verification, block coverage verification, finality check, or independent funding proof is implemented. Never present an operator-supplied confirmation flag or amount as independently verified.

## Production acceptance checklist

1. Maintainers confirm website repository and asset delivery configuration. Deploy both discovery files to both origins, then run the required live discovery checks.
2. Confirm each metric's scope, unit, canonical source, block coverage, timestamp and marketplace membership definition. Integrate the labels into the actual UI; unavailable is not zero. Run the API snapshot and compare with authoritative chain queries.
3. Confirm contract addresses, proxy history, ABI and indexed event ranges. Map database orders to chain order IDs and independently check finality, then reconcile; label unmatched database states separately from confirmed settlements.
4. Obtain campaign terms, chain/token/vault and full transaction receipts. Reconcile leg-specific allocations net of payouts/refunds; update marketing claims to evidence-backed amounts or authorize the remaining funding. No funding transaction is part of this PR.

All 38 included tests run offline; the live production checks are intentionally separate. The repository is a whitepaper, not the production marketplace UI. This is an integration proposal, not a deployed production fix.
