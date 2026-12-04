"""Exercise native SQLite, /search and the shipped CC hook with synthetic data only."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading
import time

import pytest

from ducky import engine, gear
from ducky.memory_kernel.impl_native import NativeMemory


class Embedder:
    healthy = False

    def embed(self, text, action):
        if not self.healthy:
            raise ConnectionRefusedError("synthetic upstream")
        return [1.0, 0.0, 0.0, 0.0]


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setenv("AIDUMEI_ENGINE_MODE", "cloud")
    monkeypatch.setenv("AIDUMEI_MEMORY_KERNEL", "native")
    monkeypatch.setenv("AIDUMEM_DATA_DIR", str(tmp_path))
    gear._EMBED.reset()
    engine.reset_recall_telemetry()
    mem = NativeMemory(str(tmp_path / "synthetic.db"), embedder=Embedder())
    yield mem
    engine._reset_probe_executor_for_tests()
    mem.conn.close()
    gear._EMBED.reset()


def test_budget_preserves_lexical_results(memory, monkeypatch):
    memory.insert("m1", "vermillion bicycle", user_id="synthetic", vector=[])
    monkeypatch.setenv("AIDUMEI_CLOUD_PROBE_BUDGET_SEC", "0.1")
    release = threading.Event()
    def slow_disconnect(text, action):
        assert release.wait(8)
        raise ConnectionRefusedError("synthetic")
    monkeypatch.setattr(memory.embedding_model, "embed", slow_disconnect)
    start = time.monotonic()
    try:
        result = engine._fetch_vector_candidates(memory, "vermillion", "synthetic", "default", 4)
        assert time.monotonic() - start < 4
        assert [x["id"] for x in result] == ["m1"]
        assert engine.last_recall_telemetry()["degradation_reason"] == "embedding_probe_budget"
    finally:
        release.set()
        engine._reset_probe_executor_for_tests()
    assert not gear._EMBED.ever_succeeded()



@pytest.mark.parametrize(("upstream", "reason"), [
    ({"data": None}, "embedding_unavailable"),
    ({"data": [{"embedding": {"unexpected": "shape"}}]}, "embedding_invalid_response"),
    ({"data": []}, "embedding_invalid_response"),
])
def test_malformed_cloud_response_reaches_http(memory, monkeypatch, upstream, reason):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ducky.hot import search
    from ducky.memory_kernel.impl_native import HttpEmbedder
    from ducky.security import egress

    embedder = HttpEmbedder({"config": {"openai_base_url": "https://synthetic.invalid/v1"}})
    monkeypatch.setattr(egress, "guard_url", lambda *args: None)
    monkeypatch.setattr(memory, "embedding_model", embedder)
    monkeypatch.setattr(search, "get_memory", lambda: memory)
    monkeypatch.setattr(search, "_try_workspace_route", lambda *args: None)
    app = FastAPI()
    search.register_search_routes(app)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=upstream))
    with httpx.Client(transport=transport) as embedder._client, TestClient(app) as client:
        reply = client.post("/search", json={"query": "crimson wheels", "user_id": "synthetic"})
    assert reply.status_code == 200
    body = reply.json()
    assert body["status"] == "ok"
    assert body["recall_verdict"] == "degraded"
    assert body["degraded"] == [reason]
    assert body["results"] == []
    assert not gear._EMBED.ever_succeeded()

def test_timer_repairs_outage_rows_in_batches(memory, monkeypatch):
    from ducky import mem0_runtime
    monkeypatch.setattr(mem0_runtime, "get_memory", lambda: memory)
    monkeypatch.setattr(gear, "_schedule_probe_timer", lambda: None)
    for i in range(6):
        memory.add(f"synthetic outage record {i}", user_id="synthetic")
    memory.insert("intentional", "intentional lexical record", user_id="synthetic", vector=[])
    sql = "SELECT COUNT(*) FROM memory_vectors"
    assert memory.conn.execute(sql).fetchone()[0] == 0
    memory.embedding_model.healthy = True
    for expected in (4, 6, 6, 6):
        gear._run_half_open_probe()
        assert memory.conn.execute(sql).fetchone()[0] == expected
    semantic = memory.search("another expression", filters={"user_id": "synthetic"})
    assert not semantic.get("native_embedding_error")
    assert any(r["score_details"]["vector_rank"] for r in semantic["results"])
    assert not memory.conn.execute(
        "SELECT 1 FROM memories WHERE json_extract(metadata,'$._embed_pending')=1").fetchone()


def test_concurrent_edit_not_overwritten(memory):
    memory.insert("m1", "old synthetic content", user_id="synthetic")

    class EditDuringEmbedding:
        def embed(self, text, action):
            with memory.conn:
                memory.conn.execute("UPDATE memories SET content=? WHERE id=?", ("new synthetic content", "m1"))
            return [1., 0., 0., 0.]

    assert memory.embed_missing(EditDuringEmbedding()) == 0
    assert memory.conn.execute("SELECT COUNT(*) FROM memory_vectors").fetchone()[0] == 0
    assert memory.get("m1")["metadata"]["_embed_pending"]


@pytest.mark.parametrize("query,literal", [("vermillion", True), ("crimson", False)])
def test_http_and_cc(memory, tmp_path, monkeypatch, query, literal):
    from ducky.hot import search
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    memory.insert("m1", "vermillion bicycle", user_id="synthetic", vector=[])
    monkeypatch.setattr(search, "get_memory", lambda: memory)
    monkeypatch.setattr(search, "_try_workspace_route", lambda *a: None)
    monkeypatch.setattr(search, "boost_salience_for_results", lambda *a: None)
    app = FastAPI()
    search.register_search_routes(app)
    client = TestClient(app)
    payload = {"query": query, "user_id": "synthetic", "caller_user_id": "synthetic"}
    body = client.post("/search", json=payload).json()
    assert body["status"] == "ok", body
    assert body["degraded"] == ["embedding_disconnect"]
    assert body["recall_verdict"] == ("found" if literal else "degraded")
    assert ("m1" in [x["id"] for x in body["results"]]) == literal
    assert not gear._EMBED.ever_succeeded()

    class HookEndpoint(BaseHTTPRequestHandler):
        def reply(self, value):
            data = json.dumps(value).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply({})

        def do_POST(self):
            assert self.path == "/search"
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.reply(client.post("/search", json=req).json())

        def log_message(self, *args):
            pass

    hook = Path(__file__).resolve().parents[1] / "integrations/claude-code/aidumem-cc-inject.sh"
    with ThreadingHTTPServer(("127.0.0.1", 0), HookEndpoint) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = dict(os.environ, AIDUMEI_TEST_URL=f"http://127.0.0.1:{server.server_port}",
                       AIDUMEM_USER_ID="synthetic", TMPDIR=str(tmp_path), HOME=str(tmp_path))
            result = subprocess.run(["bash", str(hook)], cwd=tmp_path, env=env,
                                    input=json.dumps({"prompt": query, "session_id": "synthetic"}),
                                    text=True, capture_output=True, check=True, timeout=10)
            assert "embedding_disconnect" in result.stdout, result.stdout
            assert ("vermillion bicycle" in result.stdout) == literal
        finally:
            server.shutdown()
            thread.join()
