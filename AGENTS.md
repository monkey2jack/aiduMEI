# AGENTS.md — Deploy, Verify, Operate aiduMEI

aiduMEI is a self-hosted long-term memory and wisdom engine for AI agents. It stores extracted facts, raw records, core memory, and recall traces behind a local HTTP API. It works with your host's native memory as the durable long-term layer; the host remains responsible for short-term conversation state.

## Release & Versioning Iron Rule (MUST FOLLOW)

1. **GitHub Release title (`--title` / `name`) MUST equal the pure tag version ONLY** (e.g. `f0.10`). **NEVER** append subtitles, dashes, feature summaries, `+`, or any trailing text to the Release title — downstream public showcase portals display the Release title verbatim.
2. **Version format (`docs/VERSIONING.md`)**: ONLY `f<major>.<minor>` (two numeric segments, e.g. `f0.10`, `f0.11`, then `f1.0`). **NEVER** create `+` suffixes (`f0.9+`), three-segment tags (`f0.9.1`), or `v`-prefixed tags, and **NEVER** rename, delete, or move an already-published Git tag.
3. Put release highlights in the Release **body** (`--notes` / `--notes-file`), **NEVER** in the Release **title**. After publishing, immediately read back the Release metadata via `gh api` / `gh release view` to verify `name == tag_name`.

## Choose your engine mode

| Need | Mode | Requires | Effect |
|---|---|---|---|
| Lowest footprint | `AIDUMEI_ENGINE_MODE=cloud` | Cloud LLM + embedding keys | No local model; during an outage recall is honestly `degraded` |
| Default resilience | `AIDUMEI_ENGINE_MODE=auto` | Cloud keys + `pip install .[local-embed]` + model fetch | Cloud-first, automatic local fallback and recovery |
| Fully local | `AIDUMEI_ENGINE_MODE=local` | Local embed dependencies and model; no API keys | Zero cloud tokens and zero outbound model calls; uses the native single-SQLite kernel unless `AIDUMEI_MEMORY_KERNEL` says otherwise (raw text + full-text recall, distillation needs an LLM) |

## One-Line Prompt (canonical)

Send the canonical deployment text (all of [prompts/install.txt](prompts/install.txt), 13 lines) to your Agent — do not paraphrase it. Every step is judged by script exit codes and JSON evidence only.

Changing mode requires a service restart. If you previously ran `cloud`, run the local-vector backfill before expecting the local gear to recall older memories.

## Install and start

```bash
git clone https://github.com/monkey2jack/aiduMEI.git
cd aiduMEI
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp mem0_config_local.json.example mem0_config_local.json
cp .env.example .env
# Edit mem0_config_local.json: set llm.config and embedder.config.
# Edit .env: set AIDUMEM_ENTITY_KEYWORDS and, if exposing beyond loopback, AIDUMEM_API_TOKEN.
python api_server.py
```

For `auto` or `local`, also run:

```bash
pip install .[local-embed]
python scripts/fetch_local_embed_model.py
```

Fetched model files are verified file-by-file against the sha256 manifest `scripts/local_embed_model_sha256.json` — a mismatch is deleted and the script exits non-zero; entries marked `unverified` are skipped with a WARNING and never block deployment.

## Prove memory is actually working

Run the end-to-end smoke after the service starts:

```bash
python scripts/e2e_smoke.py --json
```

Expected output: JSON ending with `"status": "PASS"`, zero failures, and zero warnings; process exit code 0. `/health: ok` alone is not sufficient — this script writes a nonce, recalls it from a new request, checks trace visibility, and cleans up its temporary tenant.

## Three probes to check first

<!-- Security-scanner note (v20.5.1, restated in the v21.2.0 audit-remediation round after a downstream scanner flagged this
     file): the command below is operator documentation for querying one's own local service.
     It can pattern-match "exfil_curl" style heuristics, so the benign criteria are stated
     up front rather than after the snippet:
       1. destination is the loopback address 127.0.0.1 — never a third-party endpoint;
       2. the credential is the operator's own token, read from their own environment;
       3. the response is piped to `jq` for display only — not to a shell, and nothing is
          uploaded anywhere.
     No outbound data flow exists in this example. -->

```bash
curl -s -H "Authorization: Bearer $AIDUMEM_API_TOKEN" http://127.0.0.1:8767/health | jq '.health_status, .degraded, .probes.runtime_paths'
# Without the token (auth gate on) probes are redacted: you get probes._redacted and only runtime_paths.data_dir_writable.
```

1. `health_status` must be `ok`.
2. `degraded` must explain every unavailable component.
3. `probes.runtime_paths.data_dir` must be the directory you intended to persist, and `data_dir_writable` must be true.

## Operate

- Health and failures: `docs/HEALTH.md` — `/health` field guide plus the `/livez` (O(1) liveness), `/readyz` (cheap readiness, 503 on fatal local preconditions), and `/diagnostics` (full probe, credential required) split.
- Daily and periodic jobs: `docs/OPERATIONS.md`
- Failure scenarios and runbooks: `TROUBLESHOOTING.md`
- Backup, restore, upgrade, rollback: `docs/BACKUP_RESTORE.md`
- Host integration and memory ownership: `docs/AGENT_INTEGRATION.md`
- Script index: `scripts/README.md`
- Deploy on Dockhold: `docs/DEPLOY_DOCKHOLD.md`

### Self-report

```bash
python scripts/report.py --json
```

Returns machine-readable JSON: version, engine mode, gear state, degraded components, warnings, memory capacity, WAL, backup status, and next actions. Exit code 0 = healthy; 2 = warning; 3 = degraded.

### Drill autoshift

```bash
bash scripts/drill_autoshift.sh --check
```

Verifies that all scripts and health fields needed for a full autoshift drill are present. Use `--run` against a live service to verify gear state, pending replay, and warming-up fields.

### Restore gate

```bash
bash scripts/restore_gate.sh --dry-run <backup_dir>
```

Verifies the complete backup member set, checksums and SQLite integrity. Apply mode requires `RESTORE_GATE_ALLOW_APPLY=1` and a nonexistent isolated `AIDUMEM_DATA_DIR`; it refuses an existing target. It does not start or test a service. Use the separate historical-row drill described in `docs/BACKUP_RESTORE.md`, followed by independent service and vector-server recovery verification.

## End-to-end data flow

```mermaid
flowchart LR
    A[Agent /add] --> B[Coalesce optional]
    B --> C[LLM distillation when available]
    A --> D[Pattern extraction]
    A --> E[Raw and verbatim storage]
    C --> F[Cloud vector index]
    A --> G[Local vector index in auto/local]
    H[/search/] --> I[Workspace]
    I --> J[Hybrid recall]
    F --> J
    G --> J
    J --> K[Scoring and optional rerank]
    K --> L[Trace + verdict + engine mode]
    L --> M[Agent context]
```

**Coalesce window**: when `/add` returns `coalesce_buffered`, raw + FTS are searchable at once; the vector leg lands asynchronously (ranking may show `score=0.000` until it does). Watch `/health` WAL/coalesce fields for the truthful lag signal.
