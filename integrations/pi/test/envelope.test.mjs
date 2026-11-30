import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, readdir, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { HttpError, Outbox, stableKey, unwrapBridgeEnvelope } from "../index.ts";

const cases = JSON.parse(await readFile(new URL("../../../tests/fixtures/pi_bridge_envelopes.json", import.meta.url), "utf8"));
const wrapped = cases.find(item => item.name === "complete envelope");
const pure = cases.find(item => item.name === "pure empty envelope");
const nested = cases.find(item => item.name === "literal nested envelope");
for (const item of cases) test("bridge grammar: " + item.name, () => {
  assert.deepEqual(unwrapBridgeEnvelope(item.input), { text: item.expected, recognized: item.recognized });
});

async function rig(client, run) {
  const root = await mkdtemp(path.join(os.tmpdir(), "aidumei-pi-envelope-"));
  const cwd = path.join(root, "workspace");
  await mkdir(cwd);
  const outbox = new Outbox({ spoolDir: path.join(root, "outbox"), scopeKey: "envelope",
    hooksOff: false, allowedRoots: [cwd], allowUnscoped: false, idleDistillMs: 0, infer: false }, client);
  try { await outbox.init(); await run(outbox, cwd); }
  finally { await outbox.close(); await rm(root, { recursive: true, force: true }); }
}
function payload(cwd, content) {
  return { sessionId: "pi-envelope", rawSessionId: "envelope", turn: 0, endSeq: "a",
    userEntryId: "u", assistantEntryId: "a", cwd,
    messages: [{ role: "user", content }] };
}
const skippedDistill = async () => ({ status: "skipped", reason: "too_short" });

test("new Pi turn unwraps exactly once before becoming durable", async () => {
  const calls = [];
  await rig({ add: async (...args) => { calls.push(args); return { status: "ok" }; }, distill: skippedDistill },
    async (outbox, cwd) => {
      await outbox.enqueueTurn(payload(cwd, nested.input));
      await outbox.flush();
      assert.equal(calls.length, 1);
      assert.equal(calls[0][0][0].content, nested.expected);
      assert.equal(calls[0][1].pi_envelope_policy, "aiduCAT-v1");
      assert.ok(!JSON.stringify(calls[0][1]).includes("bridge_context"));
    });
});

test("old durable job retains original wire digest through a lost ACK retry", async () => {
  const calls = [];
  await rig({ add: async (...args) => {
    calls.push(args);
    if (calls.length === 1) throw new HttpError(500);
    return { status: "ok", idempotency_replayed: true };
  }, distill: skippedDistill }, async (outbox, cwd) => {
    const job = { ...payload(cwd, wrapped.input), key: "old-wire" };
    await outbox.saveJob("turn", job);
    await outbox.flush();
    assert.equal((await outbox.list("turn")).length, 1);
    outbox.retryAt = 0;
    outbox.kick();
    await outbox.flush();
    assert.equal(calls.length, 2);
    assert.equal(calls[0][0][0].content, wrapped.input);
    assert.equal(calls[0][1].pi_envelope_policy, undefined);
    assert.equal(stableKey(...calls[0]), stableKey(...calls[1]));
    assert.equal((await outbox.list("turn")).length, 0);
  });
});

test("signed summary preserves original bytes and seal for server verification", async () => {
  const calls = [];
  await rig({ add: async (...args) => { calls.push(args); return { status: "ok" }; }, distill: skippedDistill },
    async (outbox, cwd) => {
      await outbox.saveJob("summary", { ...payload(cwd, ""), key: "sealed",
        result: { summary: wrapped.input, metadata: { distill_seal: "synthetic-signature" } } });
      await outbox.flush();
      assert.equal(calls.length, 1);
      assert.equal(calls[0][0], wrapped.input);
      assert.equal(calls[0][1].distill_seal, "synthetic-signature");
    });
});

test("new empty turn has an explicit non-storage receipt", async () => {
  let calls = 0;
  await rig({ add: async () => { calls++; return { status: "ok" }; }, distill: skippedDistill },
    async (outbox, cwd) => {
      const job = payload(cwd, pure.input);
      const key = stableKey("turn", "envelope", job.rawSessionId, job.userEntryId, job.assistantEntryId);
      await outbox.enqueueTurn(job);
      await outbox.flush();
      assert.equal(calls, 0);
      assert.equal((await outbox.list("turn")).length, 0);
      const receipt = JSON.parse(await readFile(outbox.receiptFile(key), "utf8"));
      assert.equal(receipt.stored, false);
      assert.equal(receipt.skippedReason, "pi_bridge_envelope_only");
      assert.equal((await readdir(outbox.options.spoolDir)).filter(name => name.endsWith(".held")).length, 0);
    });
});

for (const kind of ["turn", "summary"]) {
  function oldJob(cwd) {
    return { ...payload(cwd, pure.input), key: "old-empty-" + kind,
      ...(kind === "summary" ? { result: { summary: pure.input, metadata: { distill_seal: "old-seal" } } } : {}) };
  }
  test("old pure " + kind + " reaches server replay unchanged", async () => {
    const calls = [];
    await rig({ add: async (...args) => { calls.push(args); return { status: "ok", idempotency_replayed: true }; }, distill: skippedDistill },
      async (outbox, cwd) => {
        const job = oldJob(cwd);
        await outbox.saveJob(kind, job);
        await outbox.flush();
        assert.equal(calls.length, 1);
        assert.equal(kind === "turn" ? calls[0][0][0].content : calls[0][0], pure.input);
        if (kind === "summary") assert.equal(calls[0][1].distill_seal, "old-seal");
        assert.equal((await outbox.list(kind)).length, 0);
        const receipt = JSON.parse(await readFile(outbox.receiptFile(job.key), "utf8"));
        assert.equal(receipt.skippedReason, undefined);
        assert.equal(receipt.stored, undefined);
      });
  });
  test("uncommitted pure " + kind + " uses terminal 422 held semantics", async () => {
    let calls = 0;
    await rig({ add: async () => { calls++; throw new HttpError(422); }, distill: skippedDistill },
      async (outbox, cwd) => {
        const job = oldJob(cwd);
        await outbox.saveJob(kind, job);
        await outbox.flush();
        outbox.kick();
        await outbox.flush();
        assert.equal(calls, 1);
        assert.equal((await outbox.list(kind)).length, 0);
        assert.equal((await readdir(outbox.options.spoolDir)).filter(name => name.endsWith(".held")).length, 1);
        assert.ok(!(await readdir(outbox.receiptDir)).includes(job.key + ".json"));
      });
  });
}
