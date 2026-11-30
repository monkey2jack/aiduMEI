import test from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const run = promisify(execFile);
const extension = fileURLToPath(new URL("../index.ts", import.meta.url));
const piBin = process.env.AIDUMEI_PI_CLI;
const realApi = process.env.AIDUMEI_PI_REAL_API;
const deployed = process.env.AIDUMEI_PI_BACKEND_KIND === "deployed";

// Both modes drive the real Pi binary with a scripted local model. The real
// service mode forwards every memory request unchanged to a separately started
// isolated loopback aiduMEI service; it never fabricates memory responses.
for (const memoryMode of ["fixture", "real-service"]) test(`real Pi CLI memory lifecycle (${memoryMode === "real-service" && deployed ? "deployed-service" : memoryMode})`, {
  skip: memoryMode === "real-service" ? !realApi && "set AIDUMEI_PI_REAL_API for an isolated local service"
    : !piBin && "set AIDUMEI_PI_CLI to the real Pi executable",
  timeout: 90000,
}, async t => {
  const root = await mkdtemp(path.join(os.tmpdir(), "aidumei-real-pi-"));
  const agentDir = path.join(root, "agent");
  const workspace = path.join(root, "workspace");
  const stateDir = path.join(root, "state");
  const tokenFile = path.join(root, "test-token");
  const token = `fixture-${randomUUID()}`;
  const realService = memoryMode === "real-service";
  const proof = { mode: realService && deployed ? "deployed-service" : memoryMode, completed: false };
  const userId = realService ? process.env.AIDUMEI_PI_REAL_USER : "cli-fixture";
  const bankId = realService ? process.env.AIDUMEI_PI_REAL_BANK : "cli-fixture";
  let serviceToken = "";
  // Keep embedding probes deterministic; fresh user/bank/session identifiers
  // independently prove that a previous run cannot satisfy the recall check.
  const fact = "CLI memory verification c0ffee42-1234-4abc-9876-abcdef012345";
  // A different UUID shares enough ASCII grams with the stored UUID to look
  // similar under the deliberately simple offline hash_embed. Use disjoint
  // characters for the negative probe; the memory scope is independently new.
  const missing = "\u6df1\u6d77\u73bb\u7483\u8783\u87f9\u96f6\u4ea4\u96c6\u8bcd\u6761";
  const requests = [];
  const modelRequests = [];
  const memories = [];
  const serverErrors = [];
  let server;
  try {
    assert.ok(piBin, "AIDUMEI_PI_CLI must name the real Pi executable");
    if (realService) {
      const endpoint = new URL(realApi);
      if (deployed) assert.equal(process.env.AIDUMEI_PI_DEPLOYED_ACK, `${userId}/${bankId}`,
        "explicitly acknowledge the dedicated deployed test scope");
      else assert.equal(process.env.AIDUMEI_PI_REAL_ISOLATED, "1", "explicitly identify an isolated service");
      assert.equal(endpoint.protocol, "http:");
      assert.ok(["127.0.0.1", "[::1]"].includes(endpoint.hostname), "real-service target must be loopback");
      assert.ok(!endpoint.username && !endpoint.password && !endpoint.search && !endpoint.hash);
      assert.equal(endpoint.pathname, "/");
      assert.match(userId || "", /^cli-e2e-[A-Za-z0-9._:-]{1,96}$/);
      assert.match(bankId || "", /^cli-e2e-[A-Za-z0-9._:-]{1,96}$/);
      assert.ok(path.isAbsolute(process.env.AIDUMEI_PI_REAL_TOKEN_FILE || ""), "use a dedicated token file");
      serviceToken = (await readFile(process.env.AIDUMEI_PI_REAL_TOKEN_FILE, "utf8")).trim();
      assert.ok(serviceToken, "isolated service token file must not be empty");
      t.diagnostic(`memory backend: real ${deployed ? "deployed" : "isolated"} service; scope ${userId}/${bankId}`);
    } else t.diagnostic("memory backend: HTTP fixture (not a real aiduMEI service)");
    const versionCheck = run(piBin, ["--version"], { timeout: 8000 });
    versionCheck.child.stdin.end();
    const version = (await versionCheck).stdout.trim();
    assert.match(version, /^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/);
    proof.piVersion = version;
    t.diagnostic(`real Pi CLI version: ${version}`);
    await Promise.all([agentDir, workspace, stateDir].map(dir => mkdir(dir, { recursive: true })));
    await writeFile(tokenFile, token, { mode: 0o600 });
    server = createServer(async (req, res) => {
      try {
        const chunks = [];
        for await (const chunk of req) chunks.push(chunk);
        const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : {};
        const url = new URL(req.url, "http://127.0.0.1");
        if (url.pathname === "/v1/chat/completions") {
          modelRequests.push(body);
          // Recalled history can contain the previous session's control marker.
          // Select only the explicit input marker, never text inside memory data.
          const input = body.messages.filter(message => message.role === "user").map(message =>
            typeof message.content === "string" ? message.content :
              (message.content || []).map(part => part.text || "").join("\n"))
            .find(content => /^E2E_(STORE|RECALL):/.test(content));
          assert.ok(input, "expected an explicit CLI fixture input marker");
          const store = input.startsWith("E2E_STORE:");
          const results = body.messages.filter(message => message.role === "tool");
          const tools = store
            ? [["memory_remember", { content: fact }], ["memory_search", { query: fact }], ["memory_search", { query: missing }]]
            : [["memory_search", { query: fact }], ["memory_search", { query: missing }]];
          const next = tools[results.length];
          res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
          const send = (delta, finish_reason = null) => res.write(`data: ${JSON.stringify({
            id: "fixture-completion", object: "chat.completion.chunk", created: 1, model: "fixture-model",
            choices: [{ index: 0, delta, finish_reason }],
          })}\n\n`);
          if (next) {
            send({ role: "assistant", tool_calls: [{ index: 0, id: `call-${results.length}`, type: "function",
              function: { name: next[0], arguments: JSON.stringify(next[1]) } }] });
            send({}, "tool_calls");
          } else {
            send({ role: "assistant", content: store ? "CLI_STORE_DONE" : "CLI_RECALL_DONE" });
            send({}, "stop");
          }
          res.end("data: [DONE]\n\n");
          return;
        }
        assert.equal(req.headers.authorization, `Bearer ${token}`);
        const record = { path: url.pathname, query: Object.fromEntries(url.searchParams), body };
        requests.push(record);
        if (realService) {
          const headers = { Authorization: `Bearer ${serviceToken}`, "Content-Type": "application/json" };
          if (req.headers["idempotency-key"]) headers["Idempotency-Key"] = req.headers["idempotency-key"];
          const response = await fetch(`${realApi.replace(/\/$/, "")}${req.url}`, {
            method: req.method, headers, redirect: "error", signal: AbortSignal.timeout(30000),
            ...(req.method !== "GET" ? { body: JSON.stringify(body) } : {}),
          });
          const responseText = await response.text();
          record.responseStatus = response.status;
          if (url.pathname === "/search" && body.query === missing) record.negativeResponse = JSON.parse(responseText);
          if (response.ok && url.pathname === "/add" && body.metadata?.source === "pi-tool") {
            assert.equal(JSON.parse(responseText).status, "ok");
            memories.push({ text: body.messages[0].content });
          }
          res.writeHead(response.status, { "Content-Type": "application/json" });
          res.end(responseText);
          return;
        }
        let result;
        if (url.pathname === "/api/core-memory") result = { blocks: {} };
        else if (url.pathname === "/search") {
          result = { results: body.query === missing ? [] : memories.filter(memory =>
            !body.session_id || memory.origin !== body.session_id).map(memory => ({ id: memory.id, memory: memory.text })) };
        } else if (url.pathname === "/add") {
          if (body.metadata?.source === "pi-tool") memories.push({ id: "fixture-memory", text: body.messages[0].content,
            origin: body.metadata._origin_session_id });
          result = { status: "ok" };
        } else if (url.pathname === "/session/distill") result = { status: "skipped", reason: "too_short" };
        else throw new Error(`unexpected fixture endpoint ${url.pathname}`);
        if (url.pathname === "/search" && body.query === missing) record.negativeResponse = result;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(result));
      } catch (error) {
        serverErrors.push(String(error));
        if (!res.headersSent) res.writeHead(500, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "fixture_failed" }));
      }
    });
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    const baseUrl = `http://127.0.0.1:${server.address().port}`;
    await writeFile(path.join(agentDir, "models.json"), JSON.stringify({ providers: { "fixture-local": {
      baseUrl: `${baseUrl}/v1`, api: "openai-completions", apiKey: "fixture-key",
      models: [{ id: "fixture-model", contextWindow: 32768, maxTokens: 1024 }],
    } } }));
    const env = {
      PATH: process.env.PATH, HOME: root, TMPDIR: os.tmpdir(),
      PI_CODING_AGENT_DIR: agentDir, AIDUMEI_TEST_URL: baseUrl, AIDUMEI_TEST_TOKEN_FILE: tokenFile,
      AIDUMEI_PI_STATE_DIR: stateDir, AIDUMEI_PI_ALLOWED_ROOTS: workspace,
      AIDUMEM_USER_ID: userId, AIDUMEI_BANK_ID: bankId,
    };
    const args = ["--mode", "json", "--print", "--session-dir", path.join(root, "sessions"),
      "--no-extensions", "--extension", extension, "--no-mcp", "--no-skills", "--no-prompt-templates",
      "--no-context-files", "--no-builtin-tools", "--offline", "--provider", "fixture-local",
      "--model", "fixture-model", "--thinking", "off"];
    const invoke = async prompt => {
      const command = run(piBin, [...args, "--session-id", randomUUID(), prompt], {
        cwd: workspace, env, timeout: 30000, maxBuffer: 4 * 1024 * 1024,
      });
      // Pi checks piped stdin before running a print prompt; close the pipe so
      // this harness behaves like a completed shell invocation.
      command.child.stdin.end();
      const result = await command;
      assert.ok(!(result.stdout + result.stderr).includes(token));
      if (serviceToken) assert.ok(!(result.stdout + result.stderr).includes(serviceToken));
      return result.stdout;
    };
    const first = await invoke("E2E_STORE: exercise the memory tools.");
    assert.ok(first.includes("CLI_STORE_DONE"), "store session must finish its scripted tool calls");
    assert.equal(memories.length, 1);
    const remembered = requests.find(request => request.path === "/add" && request.body.metadata?.source === "pi-tool");
    const origin = remembered?.body.metadata._origin_session_id;
    assert.ok(origin, "explicit remember must record its origin session");
    // A live search with that origin must suppress its own newly stored fact;
    // explicit memory_search above intentionally omits this session filter.
    const echoResponse = await fetch(`${baseUrl}/search`, {
      method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ query: fact, user_id: userId, caller_user_id: userId,
        bank_id: bankId, limit: 10, session_id: origin }),
      signal: AbortSignal.timeout(30000),
    });
    assert.equal(echoResponse.status, 200);
    const echo = await echoResponse.json();
    assert.ok(Array.isArray(echo.results));
    assert.equal(echo.results.length, 0, "same-origin automatic recall must suppress the remembered fact");
    const boundary = modelRequests.length;
    const second = await invoke(`E2E_RECALL: What do you remember about ${fact}?`);
    assert.ok(second.includes("CLI_RECALL_DONE"), "recall session must finish its scripted tool calls");
    assert.deepEqual(serverErrors, []);
    const declarations = modelRequests[0].tools.map(tool => tool.function?.name);
    assert.ok(declarations.includes("memory_search"));
    assert.ok(declarations.includes("memory_remember"));
    assert.ok(!declarations.includes("bash"));
    assert.match(JSON.stringify(modelRequests[boundary].messages), /Historical records only/);
    assert.ok(JSON.stringify(modelRequests[boundary].messages).includes(fact));
    const searches = requests.filter(request => request.path === "/search");
    const automatic = searches.filter(request => request.body.session_id);
    assert.equal(new Set(automatic.map(request => request.body.session_id)).size, 2);
    assert.ok(searches.some(request => request.body.query === fact && request.body.session_id === undefined));
    const negatives = searches.filter(request => request.body.query === missing);
    assert.equal(negatives.length, 2);
    for (const negative of negatives) {
      assert.deepEqual(negative.negativeResponse?.results, [], "both negative queries must return zero rows");
      if (realService) assert.equal(negative.negativeResponse?.recall_verdict, "not_found");
    }
    t.diagnostic("same-origin rows: 0; both negative queries: 0 rows" + (realService ? ", verdict not_found" : ""));
    const replayed = modelRequests.flatMap(request => request.messages.filter(message => message.role === "tool"));
    assert.ok(replayed.some(message => JSON.stringify(message.content).includes("No matching memories.")),
      "negative search must return no matching memories: " + JSON.stringify(requests.filter(request =>
        request.body.query === missing).map(request => request.negativeResponse)));
    assert.ok(replayed.some(message => JSON.stringify(message.content).includes(fact)));
    const adds = requests.filter(request => request.path === "/add");
    assert.equal(adds.filter(request => request.body.metadata?.source === "pi-tool").length, 1);
    assert.ok(adds.some(request => request.body.metadata?.source === "pi-ingest"));
    assert.ok(requests.some(request => request.path === "/session/distill"));
    if (realService) {
      // Replay the actual acknowledged Pi wire, then alter only its message.
      // The second request must conflict rather than write another memory.
      const headers = { Authorization: `Bearer ${serviceToken}`, "Content-Type": "application/json",
        "Idempotency-Key": remembered.body.idempotency_key };
      const replay = await fetch(`${realApi}/add`, { method: "POST", headers,
        body: JSON.stringify(remembered.body), redirect: "error", signal: AbortSignal.timeout(30000) });
      proof.idempotencyReplayStatus = replay.status;
      assert.equal(replay.status, 200);
      assert.equal((await replay.json()).idempotency_replayed, true);
      const conflict = await fetch(`${realApi}/add`, { method: "POST", headers,
        body: JSON.stringify({ ...remembered.body, messages: [{ role: "user", content: fact + " changed" }] }),
        redirect: "error", signal: AbortSignal.timeout(30000) });
      proof.idempotencyConflictStatus = conflict.status;
      assert.equal(conflict.status, 409);
      t.diagnostic("actual Pi write replay: HTTP 200/replayed; altered same key: HTTP 409");
    }
    for (const request of requests) {
      const scope = request.path === "/api/core-memory" || request.path === "/session/distill" ? request.query : request.body;
      assert.equal(scope.user_id, userId);
      assert.equal(scope.bank_id, bankId);
      if (realService) assert.ok(request.responseStatus >= 200 && request.responseStatus < 300,
        `real service rejected ${request.path} with HTTP ${request.responseStatus}`);
    }
    const scopes = await readdir(path.join(stateDir, "outbox"));
    proof.outbox = { scopes: scopes.length, pending: 0, held: 0 };
    for (const scope of scopes) {
      const files = await readdir(path.join(stateDir, "outbox", scope));
      proof.outbox.pending += files.filter(file => /^(turn|distill|summary)-.*\.json$/.test(file)).length;
      proof.outbox.held += files.filter(file => /^(turn|distill|summary)-.*\.json\.held$/.test(file)).length;
      assert.equal(files.filter(file => /^(turn|distill|summary)-.*\.json(?:\.held)?$/.test(file)).length, 0);
    }
    Object.assign(proof, { completed: true, userId, bankId, sameOriginRows: echo.results.length,
      negativeRows: negatives.map(request => request.negativeResponse.results.length),
      negativeVerdicts: negatives.map(request => request.negativeResponse.recall_verdict || "fixture"),
      explicitWrites: adds.filter(request => request.body.metadata?.source === "pi-tool").length,
      ingestObserved: true, distillObserved: true, tokenOutputLeak: false });
  } finally {
    try {
      if (server) await new Promise(resolve => server.close(resolve));
      if (realService && process.env.AIDUMEI_PI_EVIDENCE_FILE) {
        await writeFile(process.env.AIDUMEI_PI_EVIDENCE_FILE, JSON.stringify(proof) + "\n", { mode: 0o600, flag: "wx" });
      }
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  }
});
