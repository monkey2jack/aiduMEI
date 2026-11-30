# Pi integration verification

Run the adapter and manager tests with Node:

```sh
node --test integrations/pi/test/*.test.mjs
```

The manager tests exercise isolated install/check/uninstall with both Pi 1.6.0
and 1.7.0 version fixtures. The real CLI tests are opt-in and report the actual
binary version; a skipped test is not a passing CLI gate.

For the real Pi binary with an HTTP memory fixture:

```sh
AIDUMEI_PI_CLI=/absolute/path/to/pi node --test integrations/pi/test/*.test.mjs
```

For real Pi plus a temporary real aiduMEI API, run from the repository root:

```sh
.venv/bin/python integrations/pi/test/run-real-service-cli.py \
  --pi-bin /absolute/path/to/pi
```

The runner creates independent HOME, data, configuration, logs, workspace,
manager state and Pi directories, then starts the real API on loopback with a
dedicated random token in a mode-0600 file. It requires real manager install and
check to pass, then runs both CLI modes. It stops the service and removes the
temporary directories before reporting cleanup. It does not access production.

The model is a scripted local OpenAI SSE fixture in both modes. In the
`real-service` mode, authentication, SQLite, memory routes, recall, ingest and
distill are the real application. The native kernel uses the existing offline
`benchmarks.regression.hash_embed` function and local engine mode, so this is
not a cloud-model quality or production-embedding benchmark.

The CLI gate checks tool registration, explicit remember/search, a negative
search, cross-session automatic recall, same-session explicit search, user/bank
scope, ingest/distill, token non-disclosure and an empty durable outbox. Real API
runs also replay the actual accepted Pi write unchanged (HTTP 200 with
`idempotency_replayed: true`) and change its content under the same key (409).
The
negative probe uses characters disjoint from a deterministic ASCII stored fact.
Fresh scope and session IDs isolate every run. Randomizing the stored UUID
would also randomize hash_embed collisions, which is inappropriate for an
offline repeatable no-match gate; this does not calibrate production embeddings.

The real-service test can also target an already running **isolated loopback**
test API with `AIDUMEI_PI_REAL_API`, `AIDUMEI_PI_REAL_ISOLATED=1`, dedicated
`cli-e2e-` user/bank names in `AIDUMEI_PI_REAL_USER` and
`AIDUMEI_PI_REAL_BANK`, and an absolute `AIDUMEI_PI_REAL_TOKEN_FILE`. The test
rejects non-loopback URLs, credentials in URLs and scopes without that prefix.

## Deployed API acceptance

Only after the maintenance deployment is ready, an operator can run the real
Pi CLI against the already running local API:

```sh
.venv/bin/python integrations/pi/test/run-deployed-service-cli.py \
  --api http://127.0.0.1:YOUR_PORT \
  --pi-bin /absolute/path/to/pi \
  --token-file /absolute/path/to/dedicated-test-key \
  --user cli-e2e-UNIQUE_USER --bank cli-e2e-UNIQUE_BANK \
  --confirm-scope cli-e2e-UNIQUE_USER/cli-e2e-UNIQUE_BANK \
  --receipt /absolute/path/to/new-receipt.json
```

Prerequisites: the operator has issued a temporary **extra agent key** bound
only to this fresh test user, enabled the existing agent-key scope enforcement,
and stored the key in a regular, non-symlink mode-0600 file. Do not use the main
token or a real user's identity. The exact fresh test scope must be acknowledged
with `--confirm-scope`; the receipt path must not exist. Actual Pi 1.7.x is
required. The runner starts no API and changes no deployed service, provider,
or production Pi configuration. Its Pi HOME, model fixture, installation,
workspace, sessions and durable state are all temporary and independent.

Before writing, the runner requires healthy API status, an empty scoped
`/api/recent` and `/api/stats`, and HTTP 403 for two synthetic cross-scope
searches. If freshness or scope refusal fails, it does not write or clean the
scope. After claiming the fresh scope, it records manager install/check and
the real CLI results, including scope, write/read, actual-wire idempotency,
both negative searches, same-origin suppression, ingest/distill and queue.

Success and failure both attempt bounded cleanup of the claimed test scope
through normal scoped `/delete` calls, with each deletion result in the mode-0600
JSON receipt. Final recent and stats must be zero and all five synthetic recall
probes must return no rows. Normal tombstone, checkpoint, registry and audit
retention is reported in `not_cleared`; this proves live/recall cleanup, not
physical erasure. The operator must separately revoke the temporary extra key
and record that action. No broad deletion or direct database editing is used.

The deployed runner itself can be exercised safely on a development host against a fresh
temporary real API with an enforced extra key and offline hash embeddings:

```sh
.venv/bin/python integrations/pi/test/run-real-service-cli.py \
  --pi-bin /absolute/path/to/pi --exercise-deployed-runner
```

## Bridge envelope boundary

`envelope.test.mjs` and `tests/test_pi_envelope.py` share synthetic grammar
fixtures for the observed aiduCAT v1 bridge. Only a complete known outer shell
is unwrapped. User body, reference/card/comment data and attachments survive;
unknown, mixed and code-example text stays unchanged. New user turns are
cleaned once before durable enqueue. Assistant examples are preserved.

Old durable jobs keep their exact wire payload, idempotency key and metadata.
All summaries keep their signed bytes and seal. The API performs committed
request replay and seal verification before cleanup. An uncommitted empty
shell returns HTTP 422 and the outbox holds it without retrying. Only new,
already-cleaned empty turns receive a local `stored: false` skip receipt.

Run the focused contract checks with:

```sh
node --test integrations/pi/test/envelope.test.mjs
.venv/bin/python -m pytest -q tests/test_pi_envelope.py
```

## G3 capability mapping for the maintenance candidate

The historical runner behind the plan's `E2E 12/12` and `real_api 3/3` was not
found in the current source or the read-only production checkout. This is an
explicit substitute capability mapping, not a claim that those original
runners were reproduced. Rows are capabilities; they are not Node test counts.

`CLI` below means `real Pi CLI memory lifecycle (fixture)` and
`real Pi CLI memory lifecycle (real-service)` in `real-cli.test.mjs`.

| Capability | Current executable evidence |
| --- | --- |
| E1: Pi 1.7 extension installation and check | Runner executes real `manage.mjs install` and `check`; both must exit zero and report the actual binary version. `manage.test.mjs` separately covers install/check/uninstall for 1.6.0 and 1.7.0 fixtures. |
| E2: Native memory tool registration | CLI asserts `memory_search` and `memory_remember` are declared and `bash` is absent. |
| E3: Explicit remember completes exactly once | CLI completes `CLI_STORE_DONE`, checks one accepted memory and exactly one `pi-tool` add. |
| E4: Explicit current-session search works | CLI requires a fact query without `session_id` and a tool result containing the stored fact. |
| E5: New-session automatic recall works | A separate real Pi process/session receives the stored fact in its first model request; two distinct automatic session IDs are required. |
| E6: Same-origin automatic recall suppresses echo | A real search after remember uses that add's actual origin session and must return zero rows; E4 still permits explicit search. |
| E7: No-match behavior stays honest | Both sessions query a disjoint negative probe and each must return zero rows, plus a `No matching memories.` tool result. Real-service responses must each say `not_found`. |
| E8: Caller and bank scope are propagated | Every memory HTTP request is inspected for the configured user/bank; configured-scope tools also have adapter tests. |
| E9: Automatic turn ingestion occurs | CLI observes at least one successful `pi-ingest` add. Active-branch adapter test excludes injected/tool/aborted messages. |
| E10: Distill lifecycle is invoked | CLI observes `/session/distill`; adapter tests cover durable summary write and bounded throttle/retry. The short CLI session may legitimately return `too_short`. |
| E11: Durable outbox drains cleanly | CLI requires no pending or held turn/distill/summary files. Adapter/envelope tests separately exercise restart, lost ACK, 409 and 422 holding. |
| E12: Recalled data and credentials keep their boundaries | CLI verifies historical-data framing and absence of both test/proxy tokens from stdout/stderr. Adapter tests assert nonce matching, marker neutralization, row/character limits and token-file-only settings. |

| Real API capability | Current executable evidence |
| --- | --- |
| R1: Real scoped write and explicit read | Real-service CLI forwards unchanged requests to real `/add` and `/search`; normal responses must be 2xx, remember is acknowledged, and the stored fact appears in a tool result. Actual accepted-wire replay must be 200/replayed; altered content with that same key must be 409. |
| R2: Real recall boundaries | Real-service CLI proves cross-session automatic recall, actual same-origin exclusion and a negative search using native SQLite/recall routes and offline hash embeddings. |
| R3: Real ingest/distill and isolated cleanup | Real-service CLI exercises actual ingest/distill endpoints and empties outbox; runner checks health/manager then confirms process exit and removal of all temporary scope/data directories. |

These are real Pi and application-route tests with a scripted local model and
deterministic local embeddings. They do not measure cloud semantic quality or
claim that a short-session distill produced a summary. Production CLI testing
must be recorded separately after deployment with the deployed runner above.
That acceptance uses the deployed application's configured embeddings, while
the model remains an isolated scripted SSE fixture; it does not modify the
production Pi model.
