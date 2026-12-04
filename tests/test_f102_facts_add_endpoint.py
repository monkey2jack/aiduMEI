"""#102：键级写入端点 POST /facts/add 的验收用例。

票面验收（issue #102）：
1. 带 category/fact_key/fact_value 返回 2xx，GET /api/facts?key= 能读回；
2. 不带 caller_user_id 的 API token 调用返回 403；
3. 同一 (category, fact_key) 二次写入是覆盖，不是新增行。

接缝取 HTTP 路由本身：写入走 POST /facts/add，验证走 GET /facts（同一
legacy 路由模块公开的两个端点），不直接查库、不 mock 写入器。
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

TOKEN = "f102-synthetic-token"


def _isolate_and_bootstrap(tmp_path, monkeypatch):
    """把 facts 相关库指到用例临时目录并建好 schema。"""
    from ducky import governance, schema_bootstrap, utils
    from ducky.federation import schema as federation_schema
    from ducky.hot import legacy_helpers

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
    monkeypatch.setattr(injection_guard, "GUARD_MODE", "enforce")
    monkeypatch.setenv("AIDUMEM_API_TOKEN", TOKEN)

    import api_server

    client = TestClient(api_server.app)
    client.headers["Authorization"] = "Bearer " + TOKEN
    return client


def _write(client, **overrides):
    params = {
        "category": "env",
        "fact_key": "host_timezone",
        "fact_value": "Asia/Shanghai",
    }
    params.update(overrides)
    return client.post("/facts/add", params=params)


def _read_rows(client, key, path="/facts", **scope):
    resp = client.get(path, params={"key": key, **scope})
    assert resp.status_code == 200, resp.text
    return [row for row in resp.json()["facts"] if row["category"] == "env"]


def _read_values(client, key, path="/facts", **scope):
    return [row["fact_value"] for row in _read_rows(client, key, path, **scope)]


def test_written_fact_is_read_back(legacy_client):
    resp = _write(legacy_client)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ok"
    assert _read_values(legacy_client, "host_timezone") == ["Asia/Shanghai"]


def test_second_write_overwrites_instead_of_adding_a_row(legacy_client):
    assert _write(legacy_client).status_code == 200
    assert _write(legacy_client, fact_value="UTC").status_code == 200
    assert _read_values(legacy_client, "host_timezone") == ["UTC"]


def test_source_derives_agent_and_same_source_overwrites(legacy_client):
    """未传 agent_id 时按旧端点规则从 source 推导，镜像写回原来那条行。"""
    assert _write(legacy_client, source="hermes_memory_tool",
                  fact_value="第一版").status_code == 200
    rows = _read_rows(legacy_client, "host_timezone")
    assert [row["agent_id"] for row in rows] == ["hermes_memory_tool"]

    assert _write(legacy_client, source="hermes_memory_tool",
                  fact_value="第二版").status_code == 200
    rows = _read_rows(legacy_client, "host_timezone")
    assert [row["fact_value"] for row in rows] == ["第二版"]
    assert [row["agent_id"] for row in rows] == ["hermes_memory_tool"]


def test_write_without_fact_key_is_rejected(legacy_client):
    resp = _write(legacy_client, fact_key="")
    assert resp.status_code == 400, resp.text


def test_fact_value_over_query_budget_is_rejected(legacy_client):
    """query 口径上限（10,000）在进入写入器前就拦住，不是靠 URL 长度兜底。"""
    resp = _write(legacy_client, fact_value="x" * 10_001)
    assert resp.status_code == 422, resp.text


def test_write_stays_inside_its_bank_scope(legacy_client):
    """具名库写入不得出现在默认库视图里，且默认库视图不串行。"""
    assert _write(legacy_client, user_id="alice", bank_id="work",
                  caller_user_id="alice").status_code == 200

    assert _read_values(legacy_client, "host_timezone") == []
    assert _read_values(legacy_client, "host_timezone",
                        user_id="alice", bank_id="work") == ["Asia/Shanghai"]


def test_facts_add_requires_caller_for_api_token(server_client):
    """API token（bearer）省略 caller_user_id 必须 403；显式声明才放行。"""
    denied = _write(server_client)
    assert denied.status_code == 403, denied.text

    allowed = _write(server_client, caller_user_id="default")
    assert allowed.status_code == 200, allowed.text
    assert _read_values(server_client, "host_timezone", path="/api/facts",
                        caller_user_id="default") == ["Asia/Shanghai"]
