"""
tests/test_v19_4_1_auth_gate.py — v19.4.1 P0-1 鉴权贯通端到端回归

⚠️ 反假绿灯：鉴权必须按「部署形态」矩阵并测，不能只测一种配置。
    v19.4.0 的两个致命组合恰恰都不在任何测试覆盖内：
      · 只设 UI 口令  → API 全裸奔（未登录 GET /api/facts = 200）
      · 只设 API token → 控制台登录后全 401（前端不发 Authorization 头）

同时锁死「存量升级零破坏」：v19.4.0 及之前留下的 .ui_password_hash
（无 source 标记、由服务自动生成）不得凭空启用门禁 ——
否则既有的 hermes 插件 / MCP / cron（全走回环、从不带凭据）会集体 401。

⚠️ 测试隔离纪律（本版踩坑沉淀）
    本文件**不做 sys.modules 清洗式重载**。多个测试文件在 import 期通过
    `utils.FACTS_DB = ...` 重定向数据库，重载会把这些重定向连带抹掉，
    导致同目录下 governance / tombstone / opinion 等文件在全量跑时莫名失败
    （单独跑却是绿的）—— 典型的测试间污染。
    改为：app 只装载一次，部署形态用 monkeypatch 切环境变量与口令文件路径。
    这也要求被测代码在**请求时**读取凭据状态而非模块加载时定格。
"""

import hashlib
import os
import sys
import tempfile

import pytest

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

_tmp_dir = tempfile.mkdtemp(prefix="aidumem_v1941_auth_")
_TEST_FACTS_DB = os.path.join(_tmp_dir, "facts.db")
_TEST_TEXT_DB = os.path.join(_tmp_dir, "text_fts.db")

import ducky.utils as utils  # noqa: E402

utils.FACTS_DB = _TEST_FACTS_DB
utils.TEXT_FTS_DB = _TEST_TEXT_DB

import api_server  # noqa: E402
from ducky.schema_bootstrap import ensure_core_schema  # noqa: E402
from ducky.security import auth as auth_mod  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    """按需切换部署形态：清空凭据环境变量，口令文件指向独立临时路径。"""
    utils.FACTS_DB = _TEST_FACTS_DB
    utils.TEXT_FTS_DB = _TEST_TEXT_DB
    ensure_core_schema()

    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    monkeypatch.delenv("AIDUMEM_UI_PASSWORD", raising=False)
    # v22.0（雷霆审计 B7）：配置写面须 admin——测试环境登记 admin 名单
    monkeypatch.setenv("AIDUMEI_FEDERATION_ADMINS", "admin")

    hash_file = tmp_path / ".ui_password_hash"
    monkeypatch.setattr(auth_mod, "password_hash_path", lambda: str(hash_file))
    auth_mod.revoke_all_sessions()

    class _Env:
        path = str(hash_file)

        @staticmethod
        def client():
            return TestClient(api_server.app)

        @staticmethod
        def set_token(token):
            monkeypatch.setenv("AIDUMEM_API_TOKEN", token)

        @staticmethod
        def set_ui_password(password):
            monkeypatch.setenv("AIDUMEM_UI_PASSWORD", password)

        @staticmethod
        def write_legacy_hash(password):
            """模拟 v19.4.0 留下的旧格式文件（salt:sha256hex，无 source 行）。"""
            salt = "ab" * 16
            digest = hashlib.sha256((salt + password).encode()).hexdigest()
            hash_file.write_text(f"{salt}:{digest}", encoding="utf-8")

    yield _Env
    auth_mod.revoke_all_sessions()


# ═══════════════════════════════════════════════════════════════════
# 形态 A：只设 UI 口令（最自然的部署方式）
# ═══════════════════════════════════════════════════════════════════
# Full /health diagnostics now require a valid credential.
def _health_token(monkeypatch):
    token = "test-health-token"
    monkeypatch.setenv("AIDUMEM_API_TOKEN", token)
    return token


def test_ui_password_only_actually_locks_rest_api(env):
    """v19.4.0 这里是 200 —— 部署方以为设了密码，实际全部记忆裸奔"""
    env.set_ui_password("verystrongpassword")
    client = env.client()
    assert client.get("/api/facts").status_code == 401
    assert client.get("/facts").status_code == 401
    assert client.post(
        "/api/facts/add", params={"fact_key": "x", "fact_value": "y"}
    ).status_code == 401


def test_login_issues_httponly_cookie_and_unlocks_console(env):
    """登录后前端不带任何 header 也能用 —— 靠服务端签发的会话 cookie"""
    env.set_ui_password("verystrongpassword")
    client = env.client()
    resp = client.post("/api/login", json={"password": "verystrongpassword"})
    assert resp.status_code == 200
    assert resp.json()["success"] is True
    assert resp.json()["expires_in"] > 0

    set_cookie = resp.headers.get("set-cookie", "")
    assert auth_mod.SESSION_COOKIE_NAME in set_cookie
    assert "HttpOnly" in set_cookie, "会话 cookie 必须 HttpOnly（防 XSS 窃取）"
    assert "samesite=lax" in set_cookie.lower()

    # 关键断言：不带 Authorization 头也放行（这正是前端的调用方式）
    assert client.get("/api/facts").status_code == 200


def test_wrong_password_is_rejected(env):
    env.set_ui_password("verystrongpassword")
    client = env.client()
    assert client.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/login", json={}).status_code == 401
    assert client.get("/api/facts").status_code == 401


def test_forged_session_cookie_is_rejected(env):
    """伪造 cookie 不得放行（服务端只存会话 token 的哈希）"""
    env.set_ui_password("verystrongpassword")
    client = env.client()
    client.cookies.set(auth_mod.SESSION_COOKIE_NAME, "forged-token-value")
    assert client.get("/api/facts").status_code == 401


# ═══════════════════════════════════════════════════════════════════
# 形态 B：只设 API token
# ═══════════════════════════════════════════════════════════════════

def test_bearer_token_grants_access(env):
    env.set_token("tok-secret")
    client = env.client()
    assert client.get("/api/facts").status_code == 401
    assert client.get(
        "/api/facts", params={"caller_user_id": "default"},
        headers={"Authorization": "Bearer tok-secret"}
    ).status_code == 200
    assert client.get(
        "/api/facts", headers={"Authorization": "Bearer wrong"}
    ).status_code == 401


def test_x_api_token_header_also_accepted(env):
    env.set_token("tok-secret")
    client = env.client()
    assert client.get(
        "/api/facts", params={"caller_user_id": "default"},
        headers={"X-API-Token": "tok-secret"}
    ).status_code == 200
    assert client.get("/api/facts", headers={"X-API-Token": "nope"}).status_code == 401


# ═══════════════════════════════════════════════════════════════════
# 形态 C：两者都设 —— 一道门禁两把钥匙
# ═══════════════════════════════════════════════════════════════════

def test_cookie_and_bearer_are_interchangeable(env):
    env.set_token("tok-secret")
    env.set_ui_password("verystrongpassword")
    client = env.client()
    assert client.get("/api/facts").status_code == 401
    assert client.get(
        "/api/facts", params={"caller_user_id": "default"},
        headers={"Authorization": "Bearer tok-secret"}
    ).status_code == 200
    client.post("/api/login", json={"password": "verystrongpassword"})
    assert client.get("/api/facts").status_code == 200


# ═══════════════════════════════════════════════════════════════════
# 形态 D：存量升级零破坏
# ═══════════════════════════════════════════════════════════════════

def test_autogenerated_password_does_not_enable_gate(env):
    """自动生成的口令只守 UI 登录，不改变既有部署的 API 语义

    v19.2.0 起「未配口令就自动生成」是默认路径，因此几乎所有存量部署都有
    哈希文件。若据此启用门禁，回环调用方会在升级瞬间集体 401。
    """
    auth_mod.write_password_hash(auth_mod.hash_password("autogenerated"), source="auto")
    assert auth_mod.password_source() == "auto"
    assert auth_mod.ui_password_configured() is False
    assert env.client().get("/api/facts").status_code == 200, "存量回环调用被打断（破坏性变更）"


def test_legacy_hash_file_without_source_marker_is_treated_as_auto(env):
    """v19.4.0 留下的旧哈希文件（无 source 行）同样不得凭空启用门禁"""
    env.write_legacy_hash("oldpwd")
    client = env.client()
    assert client.get("/api/facts").status_code == 200, "旧哈希文件不该启用门禁"

    # 旧口令仍可登录，且登录后哈希自动升级为 PBKDF2
    assert client.post("/api/login", json={"password": "oldpwd"}).status_code == 200
    assert auth_mod.read_password_hash().startswith("pbkdf2_sha256$")
    assert auth_mod.password_source() == "auto", "自动升级不得把来源改成 user"


def test_changing_password_enables_gate_and_revokes_sessions(env):
    """改一次密 = 部署方显式意图 → 门禁启用 + 既有会话全部失效"""
    auth_mod.write_password_hash(auth_mod.hash_password("initialpassword"), source="auto")
    client = env.client()
    client.post("/api/login", json={"password": "initialpassword"})

    resp = client.post(
        "/api/config/password",
        json={
            "current_password": "initialpassword",
            "new_password": "brandnewpassword",
            "confirm_password": "brandnewpassword",
        },
        # v22.0（雷霆审计 B7）：口令修改须 admin——测试设 AIDUMEI_FEDERATION_ADMINS
        # 为 "admin"，caller 传 "admin" 走通；空 caller 被拒（另测）。
        params={"caller": "admin"},
    )
    body = resp.json()
    assert body["status"] == "ok"
    assert body["sessions_revoked"] >= 1, "改密必须撤销既有会话"
    assert auth_mod.password_source() == "user"

    # /config/password 会把新口令写进环境变量，这里清掉以验证「哈希文件即门禁」
    os.environ.pop("AIDUMEM_UI_PASSWORD", None)
    assert auth_mod.ui_password_configured() is True

    fresh = env.client()
    assert fresh.get("/api/facts").status_code == 401, "改密后门禁应启用"
    assert fresh.post("/api/login", json={"password": "brandnewpassword"}).status_code == 200
    assert fresh.get("/api/facts").status_code == 200


def test_short_password_rejected(env):
    """口令下限 8 位：4 位口令在本地爆破面前形同虚设"""
    auth_mod.write_password_hash(auth_mod.hash_password("initialpassword"), source="auto")
    resp = env.client().post(
        "/api/config/password",
        json={
            "current_password": "initialpassword",
            "new_password": "1234",
            "confirm_password": "1234",
        },
    )
    assert resp.json()["status"] == "error"


def test_console_owner_session_changes_password_without_caller(env, monkeypatch):
    """控制台改密（panels.js）不带 caller，默认部署也没有 admin 名单：主人会话必须改得动。

    此前改密单独用 `_is_admin_caller(caller)`，其余配置写面早已是 session 直通
    （_require_config_admin）—— 于是首启提示「请通过控制台改密」在默认部署下永远走不通。
    """
    monkeypatch.delenv("AIDUMEI_FEDERATION_ADMINS", raising=False)
    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    auth_mod.write_password_hash(auth_mod.hash_password("initialpassword"))   # 门禁启用
    client = env.client()
    assert client.post("/api/login", json={"password": "initialpassword"}).status_code == 200

    resp = client.post(
        "/api/config/password",
        json={
            "current_password": "initialpassword",
            "new_password": "brandnewpassword",
            "confirm_password": "brandnewpassword",
        },
    )
    assert resp.json()["status"] == "ok", resp.json()
    assert env.client().post("/api/login", json={"password": "brandnewpassword"}).status_code == 200
    # f0.7.1：没配 token 时，改密开启了 API 门禁 → 响应里必须明确警告
    assert "AIDUMEM_API_TOKEN" in resp.json().get("warning", ""), resp.json()


def test_bearer_caller_outside_admin_list_cannot_change_password(env):
    """对照：Bearer 调用方仍须 admin，失败与其它配置写面一致返回 HTTP 403。"""
    env.set_token("pw-change-token")
    auth_mod.write_password_hash(auth_mod.hash_password("initialpassword"))
    resp = env.client().post(
        "/api/config/password",
        params={"caller": "not-admin"},
        headers={"Authorization": "Bearer pw-change-token"},
        json={
            "current_password": "initialpassword",
            "new_password": "brandnewpassword",
            "confirm_password": "brandnewpassword",
        },
    )
    assert resp.status_code == 403
    assert auth_mod.check_ui_password("initialpassword")


# ═══════════════════════════════════════════════════════════════════
# 公共路径与可观测性
# ═══════════════════════════════════════════════════════════════════

@pytest.mark.parametrize(
    "path",
    ["/health", "/api/health", "/livez", "/api/login/hint"],
)
def test_always_public_paths_never_require_credentials(env, path):
    """健康检查与登录页必须**永久**免凭据

    登录是拿到凭据的唯一入口，健康检查是监控探针的依赖 ——
    锁死前者等于把自己关在门外，锁死后者会让服务「看起来挂了」。
    """
    env.set_token("tok-secret")
    env.set_ui_password("verystrongpassword")
    assert env.client().get(path).status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/openapi.json", "/redoc"])
def test_doc_paths_are_protected_by_default(env, path, monkeypatch):
    """🟡-B（用户审计）：门禁启用时 API 文档默认一并保护

    这些路径会吐出全部端点清单（含参数与请求体结构），门禁开着却公开它们，
    等于给未授权访问者一份现成的攻击面地图。
    """
    monkeypatch.delenv("AIDUMEM_PUBLIC_DOCS", raising=False)
    env.set_token("tok-secret")
    client = env.client()
    assert client.get(path).status_code == 401, f"{path} 门禁开启时仍公开"
    # 带凭据仍可正常访问（不影响正常排障）
    assert client.get(path, headers={"Authorization": "Bearer tok-secret"}).status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/openapi.json"])
def test_doc_paths_can_be_opened_explicitly(env, path, monkeypatch):
    """需要公开文档的场景（本机开发 / 反代层另有保护）可显式放开"""
    env.set_token("tok-secret")
    monkeypatch.setenv("AIDUMEM_PUBLIC_DOCS", "1")
    assert env.client().get(path).status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/openapi.json"])
def test_doc_paths_open_when_gate_disabled(env, path, monkeypatch):
    """门禁未启用时（本机零配置）文档行为完全不变"""
    monkeypatch.delenv("AIDUMEM_PUBLIC_DOCS", raising=False)
    assert env.client().get(path).status_code == 200


def test_login_hint_never_leaks_password(env):
    env.set_ui_password("verystrongpassword")
    assert env.client().get("/api/login/hint").json() == {"hint": None}


def test_health_exposes_auth_gate_state(env, monkeypatch):
    """/health 必须让部署方一眼看清有没有门禁，且绝不吐凭据内容"""
    env.set_ui_password("verystrongpassword")
    client = env.client()
    probes = client.get("/health", headers={"Authorization": "Bearer " + _set_health_token(monkeypatch)}).json()["probes"]
    assert probes["auth_gate_enabled"] is True
    assert probes["auth_ui_password"] in {"user", "auto", "unset"}
    assert "verystrongpassword" not in client.get("/health").text, "/health 泄漏了口令明文"


def test_health_warns_when_gate_disabled(env, monkeypatch):
    """门禁未启用 → /health 对所有人给全量探针，并如实报 auth_gate_enabled=False。

    v20.3.2 正式版（P0-2 · Codex F-12）改口径：此前无凭据实例也脱敏 —— 但门禁没开
    就不存在「需要防的侦察者」，把字段藏给唯一有权看的人，安全收益为零、可用性代价全付。
    """
    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    data = env.client().get("/health").json()
    assert {"status", "version", "health_status", "degraded", "warming_up", "probes"} <= set(data)
    assert "_redacted" not in data["probes"], "门禁未启用仍脱敏"
    assert data["probes"]["auth_gate_enabled"] is False


def test_frontend_sends_credentials():
    """源码级守卫：前端必须带 credentials，否则门禁一开控制台就报废"""
    import pathlib

    api_js = pathlib.Path(_REPO_ROOT, "frontend", "js", "api.js").read_text(encoding="utf-8")
    assert api_js.count("credentials: 'same-origin'") >= 2, "前端 get/post 都必须带 credentials"
    assert "handleAuthFailure" in api_js, "401 必须跳回登录页"

    # v20.4.0-alpha：判据从「login.html 文本里有这个串」改成「登录页真正加载的
    # 脚本集合里有」。原写法把守卫钉在一个文件名上，P2-11 把 inline <script>
    # 收进 frontend/js/login.js（CSP script-src 'self' 不执行 inline 块）之后
    # 它立刻变成假红灯 —— 断言的东西一点没变坏，只是搬了家。
    # 现在按「HTML + 它引用的每个本地脚本」取并集，脚本再搬家也不影响射程。
    import re
    login_dir = pathlib.Path(_REPO_ROOT, "frontend")
    login_html = (login_dir / "login.html").read_text(encoding="utf-8")
    bundle = [login_html]
    for src in re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']",
                          login_html, re.IGNORECASE):
        if src.startswith(("http://", "https://", "//")):
            continue
        asset = login_dir / src.split("?", 1)[0]
        if asset.is_file():
            bundle.append(asset.read_text(encoding="utf-8"))
    assert len(bundle) > 1, "login.html 一个本地脚本都没引用，判据失去射程"
    assert any("credentials: 'same-origin'" in part for part in bundle), (
        "登录请求不带 credentials 则 cookie 不会被保存（已查 login.html 及其"
        f"引用的 {len(bundle) - 1} 个本地脚本）")


def test_frontend_has_no_external_cdn():
    """P2-3：控制台不得再从第三方 CDN 拉脚本（离线可用 + 供应链完整性）"""
    import pathlib

    index = pathlib.Path(_REPO_ROOT, "frontend", "index.html").read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net/npm/echarts" not in index.replace("此前从 cdn.jsdelivr.net", "")
    assert 'src="js/vendor/echarts.min.js"' in index
    assert pathlib.Path(_REPO_ROOT, "frontend", "js", "vendor", "echarts.min.js").exists()


def test_hermes_plugin_carries_api_token():
    """源码级守卫：hermes 插件必须携带 Bearer，否则门禁一开记忆层静默全挂"""
    import pathlib

    plugin = pathlib.Path(
        _REPO_ROOT, "integrations", "hermes-plugin", "aidumem", "__init__.py"
    ).read_text(encoding="utf-8")
    assert "AIDUMEM_API_TOKEN" in plugin
    assert 'headers["Authorization"] = f"Bearer {self.api_token}"' in plugin


# ═══════════════════════════════════════════════════════════════════
# 门禁开启后，所有内部调用方都必须带凭据（否则静默全挂）
# ═══════════════════════════════════════════════════════════════════

def test_all_http_callers_carry_credentials():
    """源码级守卫：凡走 HTTP 调本服务的脚本，都必须携带 Bearer token

    这类脚本由 cron / systemd / Hermes hook 驱动、失败只写日志（甚至不写）。
    门禁开启后若不带凭据，症状是「合并/健康检查/同步/召回悄悄不干活了」——
    没有报警、没人察觉，直到有人去翻日志。因此把「带凭据」变成源码级不变量。

    v19.4.2 扩面：原实现只扫 `scripts/`，而真正的 HTTP 调用方还分布在
    仓库根（mem0_sync.py、seed_*.py）和 integrations/（Hermes hook）。
    守卫射程小于缺陷分布 = 假绿灯：v19.4.1 就是带着全绿测试发布了
    「hook 每次 401、同步停摆 8 天」的版本。射程必须覆盖全部入口点。
    """
    import re

    offenders = []

    # 覆盖集合 = scripts/ + 仓库根（排除服务端自身），见 _iter_credential_consumers
    for path in _iter_credential_consumers():
        text = path.read_text(encoding="utf-8")
        if _requires_explicit_test_scope(path):
            _assert_explicit_test_scope_contract(path)
            continue
        if _is_standalone_integration(path):
            if not _has_env_fallback_chain(text):
                offenders.append(f"{path.name}: 独立集成件的凭据兜底链不完整")
            continue
        if "_auth_headers" not in text:
            offenders.append(f"{path.name}: 未定义 _auth_headers")
            continue
        # 每个对本服务的 requests/urlopen 调用都应带上 headers
        for m in re.finditer(r"requests\.(get|post)\((?P<args>[^;]*?)\)\s*$", text, re.M):
            if "_auth_headers" not in m.group("args") and "Authorization" not in m.group("args"):
                offenders.append(f"{path.name}:{text[:m.start()].count(chr(10)) + 1} 调用未带凭据")

    for path in _iter_credential_consumer_shells():
        text = path.read_text(encoding="utf-8")
        if not re.search(_TARGETS_THIS_SERVICE, text):
            continue
        if "curl" in text and "AUTH_ARGS" not in text:
            offenders.append(f"{path.name}: curl 未带 AUTH_ARGS")
        # 走 python3 -c 发请求的 shell hook：必须构造 Authorization 头
        if "urllib.request" in text and "Authorization" not in text:
            offenders.append(f"{path.name}: urllib 调用未带 Authorization")

    assert not offenders, "门禁开启后这些调用方会静默 401: " + "; ".join(offenders)


def test_consolidator_logs_auth_failure_loudly():
    """401/403 必须显式记 error —— 静默 return {} 会让配置错误长期潜伏"""
    import pathlib

    text = pathlib.Path(_REPO_ROOT, "scripts", "consolidator.py").read_text(encoding="utf-8")
    assert "AIDUMEM_API_TOKEN" in text
    assert text.count("_auth_headers()") >= 2, "GET 与 POST 都要带凭据"
    assert "401" in text and "logger.error" in text, "鉴权失败必须响亮报错"


# ═══════════════════════════════════════════════════════════════════
# cron 场景：.env 兜底加载（门禁开启后的定时任务不能静默 401）
# ═══════════════════════════════════════════════════════════════════

def test_load_env_file_injects_without_override(tmp_path, monkeypatch):
    """.env 兜底加载：补空缺、不覆盖已显式设置的变量"""
    from ducky.utils import load_env_file

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# 注释行\n"
        "\n"
        'AIDUMEM_API_TOKEN="token-from-file"\n'
        "AIDUMEM_SOME_OTHER=plain-value\n"
        "MALFORMED_LINE_NO_EQUALS\n",
        encoding="utf-8",
    )

    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    monkeypatch.setenv("AIDUMEM_SOME_OTHER", "already-set")

    injected = load_env_file(str(env_file))
    assert injected == 1, "只应注入缺失的那一个"
    assert os.environ["AIDUMEM_API_TOKEN"] == "token-from-file", "引号应被去掉"
    assert os.environ["AIDUMEM_SOME_OTHER"] == "already-set", "已存在的变量不得被覆盖"

    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    monkeypatch.delenv("AIDUMEM_SOME_OTHER", raising=False)


def test_load_env_file_is_silent_when_missing(tmp_path):
    """文件不存在时静默返回 0，绝不影响调用方"""
    from ducky.utils import load_env_file

    assert load_env_file(str(tmp_path / "nope.env")) == 0


def test_api_auth_headers_falls_back_to_env_file(tmp_path, monkeypatch):
    """cron 场景核心断言：环境变量为空时，凭据必须能从 .env 兜底读到

    这是 v19.4.1 部署体检发现的定时炸弹：服务进程靠 systemd EnvironmentFile
    拿到 token，但 **cron 不加载 .env**，其环境几乎是空的。门禁一开启，
    consolidator（每日 2:30）等定时任务会在下一次触发时集体 401 ——
    而它们失败只写日志，没有人被通知。
    """
    from ducky.utils import api_auth_headers

    env_file = tmp_path / ".env"
    env_file.write_text("AIDUMEM_API_TOKEN=cron-token\n", encoding="utf-8")

    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    monkeypatch.setenv("AIDUMEM_ENV_FILE", str(env_file))

    headers = api_auth_headers()
    assert headers == {"Authorization": "Bearer cron-token"}


def test_api_auth_headers_empty_when_no_token(tmp_path, monkeypatch):
    """未配置 token 时返回空 dict —— 行为与门禁未启用时完全一致"""
    from ducky.utils import api_auth_headers

    monkeypatch.delenv("AIDUMEM_API_TOKEN", raising=False)
    monkeypatch.setenv("AIDUMEM_ENV_FILE", str(tmp_path / "absent.env"))
    assert api_auth_headers() == {}


# 「指向本服务」的信号集合 —— 守卫用它判断一个文件是不是调用方。
#
# ⚠️ 这个正则**就是守卫的射程**，漏一个变量名 = 漏掉一整类调用方。
#    v19.4.2 首版只登记了 8767 / AIDUMEM_API_BASE / AIDUMEM_URL 三个信号，
#    于是 scripts/dev_server.py 用第四个名字 AIDUMEM_UPSTREAM + 第二个端口 8777，
#    从守卫眼皮底下整个溜了过去 —— 它是双重逃逸：既待在被跳过的目录里，
#    用的又是没被登记的变量名。今后新增指向本服务的环境变量必须同时登记到这里。
_TARGETS_THIS_SERVICE = r"8767|8777|AIDUMEM_API_BASE|AIDUMEM_URL|AIDUMEM_UPSTREAM"

# 「地址靠注入」的本服务调用方登记表（v20.0 甲3）
#
# ⚠️ 上面那条正则的判据是「文件里怎么称呼本服务」。它能抓住**把地址写死**的调用方，
#    抓不住**把地址注入进来**的调用方 —— 而后者恰恰是工程上更规范的写法，于是
#    **越规范的代码越容易逃过这道守卫**。
#
#    v19.4.2 给 scripts/dev_server.py 补的是 AIDUMEM_UPSTREAM 这**一个词**，
#    没补「地址不出现在源码里」这**一个模式**。于是 benchmarks/adapter.py 用构造
#    参数 base_url 拿到地址，在原地又逃了一次：跑分适配器一个 Authorization 头都
#    不发，而生产机门禁是开着的 —— 拿它去打生产，第一个请求就 401，跑分根本跑不起来。
#
#    这类调用方在源码里根本没有本服务的名字，正则天生看不见，只能**显式登记**。
#    新增一个「打本服务、但地址靠参数/配置/环境注入」的文件，就往这里加一行；
#    test_v19_4_2_auth_coverage.py 有一条完备性断言会强制你登记，删不掉也绕不开。
# Acceptance launchers call this service with deliberately fresh credentials.
# Production .env fallback is forbidden, and the behavioral contract below is
# mandatory for both guard passes; this set is not an auth exemption.
_EXPLICIT_TEST_SCOPE_CALLERS = {
    "integrations/pi/test/run-real-service-cli.py",
    "integrations/pi/test/run-deployed-service-cli.py",
}

_INJECTED_ADDRESS_CALLERS = {
    *_EXPLICIT_TEST_SCOPE_CALLERS,
    "scripts/f08p_data_cleanup.py",  # --api 注入本服务 /delete，使用运行时 API token。
    "benchmarks/adapter.py",
    # f0.6+++ WP1 回归集 v3：--url 注入远端测试实例，带 AIDUMEI/AIDUMEM_API_TOKEN。
    "benchmarks/regression.py",
    # f0.7 资源对比基准：自己拉起被测实例（端口 8791），带每次随机生成的 AIDUMEM_API_TOKEN。
    "scripts/slim_bench.py",
}


def _iter_credential_consumers():
    """全仓「以客户端身份调用本服务 REST 接口」的 Python 文件。

    v19.4.2 扩面：`scripts/` + 仓库根 + `integrations/` + `frontend/`（含子目录）
    + `tests/` 下的运维件（integration_* / perf_* / smoke_*，非单元测试）。
    v20.0 扩面：`benchmarks/` —— 跑分适配器打的是**真实服务**，门禁一开同样 401。
    排除 api_server.py —— 它是服务端本身（门禁的实施者，不是通过门禁的人），
    只是因为源码里写了默认端口 8767 才被正则捞到。

    判据是「正则命中本服务的名字 **或** 登记在 _INJECTED_ADDRESS_CALLERS 里」。
    后半句是 v20.0 加的：地址靠注入的调用方，源码里没有本服务的名字可供正则命中。

    ⚠️ 改这个函数 = 改守卫的射程。tests/test_v19_4_2_auth_coverage.py 里有一条
    元测试会拿全仓实际的 HTTP 调用方来核对本函数的返回集合，缩小射程会立刻变红。
    """
    import pathlib
    import re

    files = (
        sorted(pathlib.Path(_REPO_ROOT, "scripts").glob("*.py"))
        + sorted(pathlib.Path(_REPO_ROOT).glob("*.py"))
        + sorted(pathlib.Path(_REPO_ROOT, "integrations").rglob("*.py"))
        + sorted(pathlib.Path(_REPO_ROOT, "frontend").rglob("*.py"))
        # tests/ 下的运维件（integration_* / perf_*）打的是真实服务，不是 TestClient，
        # 门禁一开同样 401。单元测试不在此列 —— 它们压根不经过门禁。
        + sorted(pathlib.Path(_REPO_ROOT, "tests").glob("integration_*.py"))
        + sorted(pathlib.Path(_REPO_ROOT, "tests").glob("perf_*.py"))
        + sorted(pathlib.Path(_REPO_ROOT, "tests").glob("smoke_*.py"))
        # v20.0：跑分适配器同样以客户端身份打真实服务，必须进射程。
        + sorted(pathlib.Path(_REPO_ROOT, "benchmarks").glob("*.py"))
    )
    out = []
    for path in files:
        if path.name == "api_server.py":      # 服务端，不是调用方
            continue
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(_REPO_ROOT).as_posix()
        if re.search(_TARGETS_THIS_SERVICE, text) or rel in _INJECTED_ADDRESS_CALLERS:
            out.append(path)
    return out


def _is_standalone_integration(path) -> bool:
    """判断是否为「会被拷出仓库独立运行」的集成件（integrations/ 下）。

    这类文件跑在宿主 Agent / 编辑器进程里，仓库代码不在它的 sys.path 上，
    所以不能要求它 import ducky —— 但凭据行为必须与仓库一致。
    """
    import pathlib

    # Read-only inspection is also copied to stdin on a service host. Importing
    # ducky.utils creates data/log directories, so this one standard-library
    # probe must retain the independent fallback chain (behavior-tested).
    return "integrations" in path.parts or path.resolve() == pathlib.Path(
        _REPO_ROOT, "scripts", "inspect_runtime.py").resolve()


def _module_level_actions(path) -> list[str]:
    """列出一个文件「模块级会真正执行的动作」。只认动作，不认声明。

    inert（不算动作）：docstring、import、赋值、def、class、pass。
    这些只是在准备名字，不改变任何外部状态。

    为什么要量这个：判断一个文件「是启动件还是库模块」，最硬的证据不是
    它住在哪个目录、叫什么名字，而是**把它当脚本启动会不会发生任何事**。
    实测（v20.0 甲3）：`scripts/` 下四个真·cron 脚本（health_check、
    restore_backup、restore_bg、restore_from_facts）都没有 __main__ 块，
    但模块级各有 6~18 个动作（shutil.copytree / os.chdir / conn.close ...）
    —— 它们是「直线脚本」，靠模块体本身干活。若拿「住在包里 + 无 __main__」
    当判据，会把这四个真脚本一起豁免掉，等于在守卫最该看住的地方开个洞。
    """
    import ast

    inert = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef,
             ast.ClassDef, ast.Assign, ast.AnnAssign, ast.Pass)
    actions = []
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue                                   # 文档字符串
        if isinstance(node, inert):
            continue
        actions.append(f"L{node.lineno} {type(node).__name__}")
    return actions


def _is_pure_library_module(path) -> bool:
    """纯库模块：住在包里、无 __main__ 块、模块级零动作。

    三条同时成立才算 —— 即「启动它什么都不会发生，它只能被 import」。
    对这类文件不要求自补 sys.path，理由是实测出来的，不是嫌麻烦：

    编辑态安装（PEP 660）靠的是挂在 ``sys.meta_path`` 上的 finder，
    **仓库根从来不在 sys.path 上**。所以在「用户 clone 了但没 pip install -e」
    这一守卫本意针对的场景下，``import benchmarks.adapter`` 的失败发生在
    *包名解析* 阶段：报 ``No module named 'benchmarks'``，被导入文件的
    模块体**一行都没有执行**。也就是说，在仓里所有调用方实际走的那条
    import 路径上，「在库模块内部补 sys.path」是一行到不了的代码。

    修正必须落在**启动件**那一层（见 benchmarks/run.py 顶部），
    那里它才真的会执行。豁免不是白给的：见
    test_library_module_exemption_is_backed_by_a_launcher —— 它要求
    每个被豁免的库模块都存在一个「按包路径导入它、且自带 sys.path 修正」
    的非测试启动件，并禁止任何人把它当顶层模块 import。
    """
    if not (path.parent / "__init__.py").exists():
        return False
    if "__main__" in path.read_text(encoding="utf-8"):
        return False
    return not _module_level_actions(path)


def _has_env_fallback_chain(text: str) -> bool:
    """独立集成件的凭据实现，必须覆盖与 ducky.utils 相同的兜底链。

    只带 Authorization 头是不够的：v19.4.1 的 Hermes 插件正是「代码里写了
    Bearer，但 token 从空环境里读出来是空字符串」—— 看着修了，实际全线 401。
    因此这里同时要求「取值链」存在，而不只是「有那个头」。
    """
    if "Authorization" not in text:
        return False
    if "AIDUMEM_API_TOKEN" not in text:
        return False
    return "AIDUMEM_ENV_FILE" in text and ".aidumem/.env" in text


def _requires_explicit_test_scope(path) -> bool:
    return path.relative_to(_REPO_ROOT).as_posix() in _EXPLICIT_TEST_SCOPE_CALLERS


def _assert_explicit_test_scope_contract(path):
    from pi_cli_runner_contracts import assert_explicit_scope_runner

    assert_explicit_scope_runner(path)


def _iter_credential_consumer_shells():
    """同上，shell 侧：`scripts/` + `integrations/`（含子目录，如 cursor-hook/）。"""
    import pathlib
    import re

    files = (
        sorted(pathlib.Path(_REPO_ROOT, "scripts").glob("*.sh"))
        + sorted(pathlib.Path(_REPO_ROOT, "integrations").rglob("*.sh"))
    )
    return [p for p in files
            if re.search(_TARGETS_THIS_SERVICE, p.read_text(encoding="utf-8"))]


def test_scripts_share_single_credential_source():
    """源码守卫：脚本不得各自实现凭据读取，必须复用 utils.api_auth_headers

    各脚本自行 os.environ.get 会导致「有的带 .env 兜底、有的没有」，
    门禁开启后表现为部分任务莫名 401 —— 排查成本极高。
    """
    import re

    offenders = []
    for path in _iter_credential_consumers():
        text = path.read_text(encoding="utf-8")
        if _requires_explicit_test_scope(path):
            _assert_explicit_test_scope_contract(path)
            continue
        if _is_standalone_integration(path):
            # integrations/ 下的文件会被拷进宿主 Agent / 编辑器配置独立运行，
            # 那里 import 不到 ducky。强行要求复用会换来一个「装上就崩」的插件。
            # 因此对它们放宽为：必须实现同一条 .env 兜底链（见 _has_env_fallback_chain）。
            assert _has_env_fallback_chain(text), (
                f"{path.name} 是独立集成件，允许自带凭据实现，"
                f"但必须实现与 ducky.utils 相同的 .env 兜底链（环境变量 → AIDUMEM_ENV_FILE → ~/.aidumem/.env）"
            )
            continue
        assert "api_auth_headers" in text, f"{path.name} 未复用统一凭据入口"
        # 不应再有本地定义
        if re.search(r"^def _auth_headers\(", text, re.M):
            offenders.append(path.name)
    assert not offenders, "以下脚本仍自带 _auth_headers 实现: " + ", ".join(offenders)


def test_scripts_add_repo_root_to_syspath():
    """cron / systemd / MCP 的 cwd 都不是仓库根：调本服务的脚本必须显式补 sys.path，
    否则 `import ducky` 直接 ImportError —— 而 systemd 下的表现是「进程起来就退」，
    unit 若没有 StartLimit* 还会伪装成 activating，谁都看不见。
    """
    offenders = []
    for path in _iter_credential_consumers():
        if _is_standalone_integration(path):
            continue      # 独立集成件不 import ducky，见 _is_standalone_integration
        if _is_pure_library_module(path):
            # 纯库模块：启动它什么都不会发生，只能被 import；而 import 失败发生在
            # 包名解析阶段，它的模块体一行都没执行 —— 在它内部补 sys.path 是
            # 到不了的代码。修正落在启动件那层（见 _is_pure_library_module 的
            # 完整实测说明），并由下一条元测试钉死这个豁免不会烂掉。
            continue
        text = path.read_text(encoding="utf-8")
        if "api_auth_headers" not in text:
            continue
        if "sys.path.insert" not in text:
            offenders.append(str(path.relative_to(_REPO_ROOT)))
    assert not offenders, "以下脚本缺 sys.path 修正，cron 下会 ImportError: " + ", ".join(offenders)


def test_library_module_exemption_is_backed_by_a_launcher():
    """元测试：上一条的「库模块豁免」必须有启动件兜着，否则豁免就是个洞。

    豁免一个文件永远比修它容易，所以豁免必须自带代价。对每个被豁免的
    纯库模块，这里查两件事：

    1. **禁止把它当顶层模块 import**（``import adapter`` / ``from adapter import``）。
       这是唯一一条「库模块内部的 sys.path 修正真会执行」的路径 —— 一旦
       仓里出现这种写法，豁免的前提就不成立了，必须立刻红。
    2. **必须存在一个非测试的仓内启动件**，按包路径 import 它（``from pkg.mod
       import`` / ``import pkg.mod``）且自身带 sys.path 修正。这才是「cron 下
       也 import 得到」的真实保证所在；测试文件不算，pytest 的 rootdir 机制
       会替它把路径铺好，靠它兜底等于什么都没兜。
    """
    import pathlib
    import re

    exempted = [p for p in _iter_credential_consumers()
                if not _is_standalone_integration(p) and _is_pure_library_module(p)]
    assert exempted, ("没有任何文件被库模块豁免命中 —— 判据要么写错了，要么射程变了；"
                      "无论哪种，这条元测试都必须失效在这里而不是默默通过")

    # ⚠️ 必须挡掉虚拟环境。开发机的叫 `.venv`、生产机的叫 `venv` —— v20 实机踩到：
    # 过滤器只认前者，于是在生产机上走进第三方包，撞上一个非 UTF-8 的 .py
    # 文件，抛 UnicodeDecodeError。判据按**结构**认（同级有没有 pyvenv.cfg），
    # 不按名字认 —— 换个名字建的 venv 照样挡得住。
    def _in_venv(q):
        for anc in q.parents:
            if (anc / "pyvenv.cfg").is_file():
                return True
            if anc == pathlib.Path(_REPO_ROOT):
                break
        return False

    all_py = [q for q in pathlib.Path(_REPO_ROOT).rglob("*.py")
              if ("__pycache__" not in q.parts and ".venv" not in q.parts) and not _in_venv(q)]
    for path in exempted:
        rel = path.relative_to(_REPO_ROOT).as_posix()
        stem = path.stem
        pkg_path = rel[:-3].replace("/", ".")

        bare = re.compile(rf"^\s*(?:import\s+{stem}\b|from\s+{stem}\s+import)", re.M)
        culprits = [q.relative_to(_REPO_ROOT).as_posix() for q in all_py
                    if q != path and bare.search(q.read_text(encoding="utf-8", errors="replace"))]
        assert not culprits, (
            f"{rel} 被当作顶层模块 import 了（{', '.join(culprits)}）——"
            f"这条路径上「库模块内部补 sys.path」是会执行的，豁免前提不再成立")

        by_pkg = re.compile(rf"(?:from\s+{re.escape(pkg_path)}\s+import|"
                            rf"import\s+{re.escape(pkg_path)}\b)")
        launchers = []
        for q in all_py:
            qrel = q.relative_to(_REPO_ROOT).as_posix()
            if q == path or qrel.startswith("tests/"):
                continue                     # 测试不算：pytest 会替它铺好 sys.path
            qtext = q.read_text(encoding="utf-8")
            if by_pkg.search(qtext) and "sys.path.insert" in qtext:
                launchers.append(qrel)
        assert launchers, (
            f"{rel} 被豁免了 sys.path 修正，但仓里找不到任何「按包路径导入它、"
            f"且自带 sys.path 修正」的非测试启动件 —— 那 cron 下究竟靠谁 import 得到？")

# ══════════════════════════════════════════════════════════════════
# v20.3 WP-A-03：恢复脚本不许绑定某天的历史备份
# ══════════════════════════════════════════════════════════════════

def test_restore_backup_is_parametrized_and_refuses_hardcoded_paths(monkeypatch):
    """VOC R6：`backup_path` 硬编码 2026-07-27 那份备份。

    那不是恢复脚本，是一份只能复原某天某文件的仪式。恢复工具必须显式
    接收 snapshot 路径；无参数时的正确行为是给出用法，不是猜一个旧路径。
    """
    import ast
    import pathlib
    src = pathlib.Path("scripts/restore_backup.py").read_text(encoding="utf-8")
    assert "20260727" not in src
    assert "backup_path = " not in src
    tree = ast.parse(src)
    parse_fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name == "_parse_args"), None)
    assert parse_fn is not None, "restore_backup.py 缺 _parse_args"
    returns = [n for n in parse_fn.body if isinstance(n, ast.Return)]
    assert returns, "restore_backup.py 的 _parse_args 必须返回结果"
    assert any(isinstance(r.value, ast.Call) for r in returns), (
        "restore_backup.py 的 _parse_args 应由 argparse 构造参数"
    )
    assert '"snapshot"' in src, "snapshot 必须是显式参数，而不是猜出来的路径"


def _set_health_token(monkeypatch):
    token = "test-health-token"
    monkeypatch.setenv("AIDUMEM_API_TOKEN", token)
    return token
