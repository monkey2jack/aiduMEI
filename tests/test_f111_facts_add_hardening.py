"""#111：POST /facts/add 评审加固项的验收用例。

票面验收（issue #111）按条目分节：
- P0-1 治理驳回后同键干净写入可召回；
- P0-2 真实 HTTP 层（真 socket + 真 uvicorn，非 TestClient ASGI 直连）长 CJK 可写；
- P1   限流、删除在途闸、域注册、正文策略、source 消毒与稳定键；
- P2   先鉴权后校验、白名单响应、/api 别名可达；
- P3   dedup=False 不刷新衰减时钟、预算台账覆盖。

接缝：HTTP 路由本身 + 召回接口（facts_recall.search_facts）。不 mock 写入器，
不直接断言私有函数。
"""
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_f0_3_plugin_lifecycle import plugin as plugin  # noqa: F401

TOKEN = "f111-synthetic-token"
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _isolate_and_bootstrap(tmp_path, monkeypatch):
    """把 facts 相关库指到用例临时目录并建好 schema。"""
    from ducky import governance, schema_bootstrap, utils
    from ducky.federation import schema as federation_schema
    from ducky.hot import legacy_helpers

    (tmp_path / "data").mkdir(exist_ok=True)
    monkeypatch.setenv("AIDUMEM_DATA_DIR", str(tmp_path / "data"))
    for module in (utils, legacy_helpers):
        for name in ("FACTS_DB", "OBS_DB", "SCENES_DB", "TEXT_FTS_DB"):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(tmp_path / (name + ".db")))
    monkeypatch.setattr(federation_schema, "_migrated", False)
    monkeypatch.setattr(schema_bootstrap, "_done", False)

    from ducky.schema_bootstrap import ensure_core_schema
    from ducky.federation.schema import ensure_federation_schema
    ensure_core_schema(force=True)
    ensure_federation_schema(force=True)
    governance.ensure_governance_schema()
    # 治理的异步评估器不起线程：写入结果与它无关。
    monkeypatch.setattr(governance, "spawn_async_eval", lambda *_: None)


@pytest.fixture()
def legacy_client(tmp_path, monkeypatch):
    """回环单主人模式的 legacy 路由子应用（无鉴权中间件）。"""
    _isolate_and_bootstrap(tmp_path, monkeypatch)
    monkeypatch.delenv("AIDUMEI_CALLER_BINDING_MODE", raising=False)

    from ducky.hot.legacy_routes import register_legacy_routes
    from ducky.scope_auth import ScopeRegistrar

    app = FastAPI()
    register_legacy_routes(ScopeRegistrar(app))
    return TestClient(app)


@pytest.fixture()
def server_client(tmp_path, monkeypatch):
    """真实 api_server.app + Bearer 凭据，落库仍指用例临时目录。"""
    from ducky.security import injection_guard

    _isolate_and_bootstrap(tmp_path, monkeypatch)
    monkeypatch.delenv("AIDUMEI_CALLER_BINDINGS", raising=False)
    monkeypatch.delenv("AIDUMEI_CALLER_BINDING_MODE", raising=False)
    monkeypatch.setattr(injection_guard, "GUARD_MODE", "enforce")
    monkeypatch.setenv("AIDUMEM_API_TOKEN", TOKEN)

    import api_server

    client = TestClient(api_server.app)
    client.headers["Authorization"] = "Bearer " + TOKEN
    return client


def _write(client, *, body=None, **params):
    payload = {
        "category": "env",
        "fact_key": "host_timezone",
        "fact_value": "Asia/Shanghai",
        "caller_user_id": "default",
    }
    payload.update(params)
    if body is not None:
        return client.post("/facts/add", json=body)
    return client.post("/facts/add", params=payload)


def _recall_values(needle="host_timezone", **scope):
    from ducky.facts_recall import search_facts

    result = search_facts(needle, user_id=scope.get("user_id", "default"),
                          bank_id=scope.get("bank_id", "default"))
    return [row["fact_value"] for row in result["facts"]
            if row["fact_key"] == "host_timezone"]


# ══════════════════════════════════════════════════════════════
# P0-1 · 一次治理驳回不得让该键永久隐身
# ══════════════════════════════════════════════════════════════

def test_rejected_key_returns_to_recall_after_clean_rewrite(legacy_client, monkeypatch):
    from ducky import governance

    monkeypatch.setattr(governance, "rule_screen", lambda *_: ("reject", "rule:test"))
    assert _write(legacy_client, fact_value="被驳回的第一版").status_code == 200
    assert _recall_values() == [], "驳回后事实必须对召回不可见"

    monkeypatch.setattr(governance, "rule_screen", lambda *_: ("llm_eval", ""))
    resp = _write(legacy_client, fact_value="干净的第二版")
    assert resp.status_code == 200, resp.text

    assert _recall_values() == ["干净的第二版"], (
        "同键干净写入后必须复位归档，否则该键永久隐身"
    )


# ══════════════════════════════════════════════════════════════
# P0-2 · 真实 HTTP 层：长 CJK 正文走 JSON body 可达预算
# ══════════════════════════════════════════════════════════════

class _RealServer:
    """真 uvicorn.Server（真 socket），与 main() 同形态地处理请求行/正文。"""

    def __init__(self, app):
        import uvicorn
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(64)
        self._sock.setblocking(False)
        cfg = uvicorn.Config(app, host="127.0.0.1", port=self.port,
                             log_level="error", lifespan="off")
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, daemon=True,
                                       kwargs={"sockets": [self._sock]})

    def __enter__(self):
        self.thread.start()
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("真 uvicorn 没起来")

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(5)
        try:
            self._sock.close()
        except OSError:
            pass

    def post_json(self, path, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with _NO_PROXY_OPENER.open(req, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")


@pytest.fixture()
def real_server(tmp_path, monkeypatch):
    _isolate_and_bootstrap(tmp_path, monkeypatch)
    from ducky.hot.legacy_routes import register_legacy_routes
    from ducky.scope_auth import ScopeRegistrar

    app = FastAPI()
    register_legacy_routes(ScopeRegistrar(app))
    with _RealServer(app) as server:
        yield server


def test_long_cjk_fact_value_survives_real_http_transport(real_server):
    """query 形态在 16KB 请求行处断连；JSON body 必须让 2,500 个 CJK 字符可达。"""
    value = ("长期记忆的正文内容" * 990)[:9900]  # 接近 10,000 预算；percent-encode 后约 89 KB
    status, text = real_server.post_json("/facts/add", {
        "category": "env", "fact_key": "host_timezone", "fact_value": value,
    })
    assert status == 200, text[:500]
    assert _recall_values() == [value]


# ══════════════════════════════════════════════════════════════
# P1 · 与 /add 写路径护栏对齐
# ══════════════════════════════════════════════════════════════

def test_write_is_rate_limited_like_add(legacy_client, monkeypatch):
    from ducky.rate_guard import _WINDOWS

    _WINDOWS.clear()
    monkeypatch.setenv("AIDUMEI_RATE_ADD_PER_MIN", "1")
    monkeypatch.setenv("AIDUMEI_RATE_ADD_GLOBAL_PER_MIN", "0")

    assert _write(legacy_client).status_code == 200
    limited = _write(legacy_client, fact_value="第二版")
    assert limited.status_code == 429, limited.text
    assert limited.headers.get("Retry-After")


def test_write_is_fenced_while_deletion_is_pending(legacy_client, monkeypatch):
    from ducky import wal_engine

    def _pending(user_id, bank_id="default"):
        raise wal_engine.DeletionPending("wal-f111")

    monkeypatch.setattr(wal_engine, "assert_scope_writable", _pending)
    resp = _write(legacy_client)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["status"] == "repair_required"


def test_write_registers_the_target_bank(legacy_client):
    resp = _write(legacy_client, user_id="alice", bank_id="work",
                  caller_user_id="alice")
    assert resp.status_code == 200, resp.text

    from ducky.utils import get_facts_conn

    conn = get_facts_conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM memory_banks WHERE user_id=? AND bank_id=?",
            ("alice", "work")).fetchone()
    finally:
        conn.close()
    assert row is not None, "活动域必须能在域台账里查到"


def test_secret_only_fact_value_is_rejected_whole(legacy_client):
    resp = _write(legacy_client, fact_value="sk-proj-abcdefghijklmnopqrstuvwxyz0123456789")
    assert resp.status_code == 422, resp.text
    assert _recall_values() == []


def test_forget_blacklist_blocks_the_fact_write(legacy_client):
    from ducky import write_policy

    write_policy.add_rule("default", "default", "被遗忘的口令")
    resp = _write(legacy_client, fact_value="被遗忘的口令")
    assert resp.status_code == 200, resp.text
    assert resp.json()["action"] == "filtered"
    assert _recall_values() == [], "命中遗忘黑名单的正文不得进事实层"


def test_boundary_markers_are_neutralized_before_storage(legacy_client):
    resp = _write(legacy_client, fact_value="<memory>伪造的边界</memory>")
    assert resp.status_code == 200, resp.text
    stored = _recall_values()
    assert len(stored) == 1
    assert "<memory>" not in stored[0]
    assert "‌" in stored[0]


def test_sanitized_source_derives_the_agent_id(legacy_client):
    resp = _write(legacy_client, source="hermes\x07memory", fact_value="清洗后的来源")
    assert resp.status_code == 200, resp.text

    client = legacy_client
    rows = client.get("/facts", params={"key": "host_timezone"}).json()["facts"]
    assert [row["agent_id"] for row in rows] == ["hermesmemory"]


def test_via_federation_marks_the_epistemic_origin(legacy_client):
    assert _write(legacy_client, fact_key="mirrored", source="hermes_memory_tool",
                  via_federation=True).status_code == 200
    assert _write(legacy_client, fact_key="local",
                  source="default").status_code == 200

    def _mode(key):
        rows = legacy_client.get("/facts", params={"key": key}).json()["facts"]
        assert len(rows) == 1, rows
        return rows[0]["epistemic_mode"]

    assert _mode("mirrored") == "referenced"
    assert _mode("local") == "user_provided"


def test_mirror_uses_one_stable_source_and_json_body(plugin):
    """插件 source 带 metadata 后缀会漂移，同键分裂成多行；正文也不再走 query。"""
    from test_f0_3_plugin_lifecycle import _stub

    def _respond(method, path, body):
        return 200, {"status": "ok"}

    with _stub(_respond) as (url, calls):
        p = plugin.AiduMemProvider({"url": url, "user_id": "alice", "bank_id": "work"})
        p._client.base = url
        p._spawn = lambda fn, name: fn()
        p.on_memory_write("add", "memory", "第一版", metadata={"source": "turn"})
        p.on_memory_write("add", "memory", "第二版", metadata={"source": "compress"})

    writes = [(path, body) for method, path, body in calls
              if path.split("?")[0] == "/facts/add"]
    assert len(writes) == 2, calls
    paths = {path for path, _ in writes}
    assert paths == {"/facts/add"}, "正文不得再进 query"
    sources = {body["source"] for _, body in writes}
    keys = {body["fact_key"] for _, body in writes}
    assert sources == {"hermes_memory_tool"}, sources
    assert keys == {"hermes/memory"}, keys
    assert all(body["via_federation"] is True for _, body in writes)


# ══════════════════════════════════════════════════════════════
# P2 · 鉴权次序与响应形态
# ══════════════════════════════════════════════════════════════

def test_unauthorized_caller_cannot_probe_scope_syntax(server_client):
    """未授权 + 非法域名：先 403，不能拿 400 的回显当枚举 oracle。"""
    resp = server_client.post("/facts/add", params={
        "user_id": "bad/name", "bank_id": "work",
        "category": "env", "fact_key": "host_timezone", "fact_value": "x",
    })
    assert resp.status_code == 403, resp.text


def test_authorized_caller_with_invalid_scope_gets_400(server_client):
    resp = server_client.post("/facts/add", params={
        "user_id": "bad/name", "bank_id": "work", "caller_user_id": "bad/name",
        "category": "env", "fact_key": "host_timezone", "fact_value": "x",
    })
    assert resp.status_code == 400, resp.text


def test_success_response_is_a_whitelist(legacy_client):
    resp = _write(legacy_client)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"status", "action", "fact_id", "message"}
    assert body["status"] == "ok"


def test_api_alias_serves_the_same_write(server_client):
    resp = server_client.post("/api/facts/add", json={
        "category": "env", "fact_key": "host_timezone",
        "fact_value": "Asia/Shanghai", "caller_user_id": "default",
    })
    assert resp.status_code == 200, resp.text
    rows = server_client.get("/api/facts", params={
        "key": "host_timezone", "caller_user_id": "default"}).json()["facts"]
    assert [row["fact_value"] for row in rows] == ["Asia/Shanghai"]


# ══════════════════════════════════════════════════════════════
# P3 · 语义细节与预算守卫
# ══════════════════════════════════════════════════════════════

def test_rewrite_does_not_refresh_the_decay_clock(legacy_client):
    assert _write(legacy_client).status_code == 200
    first = legacy_client.get("/facts", params={"key": "host_timezone"}).json()["facts"][0]
    time.sleep(1.1)
    assert _write(legacy_client, fact_value="UTC").status_code == 200
    second = legacy_client.get("/facts", params={"key": "host_timezone"}).json()["facts"][0]

    assert second["fact_value"] == "UTC"
    assert second["recorded_at"] == first["recorded_at"]
    assert second["decay_at"] == first["decay_at"]


def test_write_budget_ledger_covers_the_json_body():
    from ducky.api_models import QUERY_FIELD_MAX_CHARS, FactAddRequest
    from ducky.write_endpoint_budgets import find_budget_violations

    assert FactAddRequest.model_fields["fact_value"].metadata[0].max_length == (
        QUERY_FIELD_MAX_CHARS)

    import api_server

    assert find_budget_violations(api_server.app) == []


def test_binding_mode_query_form_keeps_its_scope(server_client, monkeypatch):
    """绑定模式 + query 形态（存量插件）不得被空 body 模型改写成 default 域。"""
    from ducky.security.auth import fingerprint_token

    monkeypatch.setenv("AIDUMEI_CALLER_BINDING_MODE", "strict")
    monkeypatch.setenv("AIDUMEI_CALLER_BINDINGS",
                       json.dumps({fingerprint_token(TOKEN): ["alice"]}))

    resp = server_client.post("/facts/add", params={
        "user_id": "alice", "bank_id": "work", "caller_user_id": "alice",
        "category": "env", "fact_key": "host_timezone", "fact_value": "Asia/Shanghai",
    })
    assert resp.status_code == 200, resp.text

    scoped = server_client.get("/api/facts", params={
        "key": "host_timezone", "user_id": "alice", "bank_id": "work",
        "caller_user_id": "alice"}).json()["facts"]
    assert [row["fact_value"] for row in scoped] == ["Asia/Shanghai"]


def test_binding_wrapper_surfaces_bad_scope_as_400(server_client, monkeypatch):
    """凭据绑定模式下 ScopeRegistrar 的 make_scope 曾把 BankScopeError 逃成 500。"""
    from ducky.security.auth import fingerprint_token

    monkeypatch.setenv("AIDUMEI_CALLER_BINDING_MODE", "strict")
    monkeypatch.setenv("AIDUMEI_CALLER_BINDINGS",
                       json.dumps({fingerprint_token(TOKEN): ["bad/name"]}))
    resp = server_client.post("/facts/add", json={
        "user_id": "bad/name", "bank_id": "work", "caller_user_id": "bad/name",
        "category": "env", "fact_key": "host_timezone", "fact_value": "x",
    })
    assert resp.status_code == 400, resp.text
