"""Real isolated gateway regressions for f0.9+ LLM attempts and configuration."""
from __future__ import annotations

from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from ducky import engine_mode, llm_client as lc, utils
from ducky.hot import health as health_mod


NOW = 1_795_949_000.0
ROOT = Path(__file__).resolve().parents[1]
PRIVATE = "synthetic-private-body-and-key-must-not-be-recorded"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(utils, "DATA_DIR", str(tmp_path))
    monkeypatch.delenv("AIDUMEI_LLM_API_KEY", raising=False)
    monkeypatch.setattr(lc, "_KEY_FALLBACKS", {"llm": [], "embedding": []})
    monkeypatch.setattr(engine_mode, "cloud_egress_allowed", lambda *_a, **_k: True)
    monkeypatch.setattr(lc, "_LLM_SLOTS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(lc, "LLM_SLOT_TIMEOUT_SEC", 0.02)
    monkeypatch.setattr(lc, "_config_cache", None)
    monkeypatch.setitem(health_mod._PUBLIC_CACHE, "full", None)
    monkeypatch.setitem(health_mod._PUBLIC_CACHE, "ts", 0.0)


@pytest.fixture
def gateway(monkeypatch):
    class Gateway:
        def __init__(self):
            self.lock = threading.Lock()
            self.actions = {"primary": deque(), "backup": deque()}
            self.seen = []

    state = Gateway()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with state.lock:
                state.seen.append(payload)
                queue = state.actions[payload["model"]]
                action = queue.popleft() if queue else "ok"
            if action == "timeout":
                time.sleep(0.15)
            status = action if isinstance(action, int) else 200
            message = {"content": "" if action in ("empty", "truncated") else "answer"}
            choice = {"message": message, "finish_reason": "stop"}
            if action == "truncated":
                message["reasoning_content"] = "synthetic thinking"
                choice["finish_reason"] = "length"
            body = (json.dumps({"choices": [choice]}) if status == 200 else PRIVATE).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{server.server_port}/v1"
    state.config = {"model": "primary", "base_url": state.url, "api_key": PRIVATE,
                    "fallbacks": ["backup"]}
    monkeypatch.setattr(lc, "_config_cache", state.config)
    from ducky.security import egress

    def allow_fixture_only(url, purpose="egress"):
        assert url == state.url + "/chat/completions" and purpose == "llm"
        return url

    monkeypatch.setattr(egress, "guard_url", allow_fixture_only)
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


@pytest.mark.parametrize("action,reason", [
    (401, "http_401"), (502, "http_502"), ("timeout", "timeout"), ("empty", "empty_content"),
])
def test_fallback_does_not_hide_primary_failure(gateway, action, reason, caplog, tmp_path):
    gateway.actions["primary"].append(action)
    assert lc.call_llm("synthetic prompt", timeout=0.04) == "answer"
    final = lc.llm_outcome_window(1)
    assert (final["ok"], final["failed"], final["total"]) == (1, 0, 1)
    stages = lc.llm_attempt_window(1)["by_stage"]
    assert stages["primary"]["failed"] == stages["primary"][reason] == 1
    assert stages["primary"]["success_rate"] == 0
    assert stages["fallback"]["ok"] == stages["fallback"]["sample_size"] == 1
    assert [row["model"] for row in gateway.seen] == ["primary", "backup"]
    assert stages["primary"]["duration_ms_sum"] >= 0
    if reason == "timeout":
        assert stages["primary"]["duration_ms_sum"] >= 20
    ledger = (tmp_path / lc.LLM_OUTCOMES_FILE).read_text()
    assert PRIVATE not in ledger and "synthetic prompt" not in ledger
    assert PRIVATE not in caplog.text


def test_primary_recovery_changes_the_measured_rate(gateway):
    gateway.actions["primary"].extend([502, "ok", "ok"])
    assert lc.call_llm("first") == "answer"
    warnings = []
    assert health_mod._llm_channel_probe(warnings)["by_stage"]["primary"]["success_rate"] == 0
    assert any("llm_primary_success_rate_low:" in item for item in warnings)
    assert lc.call_llm("second") == "answer"
    warnings = []
    assert health_mod._llm_channel_probe(warnings)["by_stage"]["primary"]["success_rate"] == 0.5
    assert not warnings
    assert lc.call_llm("third") == "answer"
    assert lc.llm_attempt_window(1)["by_stage"]["primary"]["success_rate"] == pytest.approx(2 / 3)


def test_gate_timeout_does_not_try_a_different_model(gateway):
    assert lc._LLM_SLOTS.acquire(blocking=False)
    try:
        assert lc.call_llm("held slot") is None
    finally:
        lc._LLM_SLOTS.release()
    assert gateway.seen == []
    stages = lc.llm_attempt_window(1)["by_stage"]
    assert stages["primary"]["gate_timeout"] == stages["primary"]["sample_size"] == 1
    assert stages["fallback"]["sample_size"] == 0
    assert lc.llm_outcome_window(1)["gate_timeout"] == 1
    assert lc.call_llm("released slot") == "answer"


def test_truncation_retry_is_measured_without_changing_final_outcome(gateway):
    gateway.actions["primary"].extend(["truncated", "ok"])
    assert lc.call_llm("budget", max_tokens=128) == "answer"
    assert [row["max_tokens"] for row in gateway.seen] == [128, 512]
    primary = lc.llm_attempt_window(1)["by_stage"]["primary"]
    assert (primary["ok"], primary["failed"], primary["empty_content"]) == (1, 1, 1)
    assert lc.llm_outcome_window(1)["total"] == 1


def test_failure_context_resets_and_two_tuple_mocks_remain_compatible(gateway, monkeypatch, caplog):
    gateway.config["fallbacks"] = []
    gateway.actions["primary"].append(401)
    assert lc.call_llm("first") is None
    assert lc._attempt_failure.get() is None
    monkeypatch.setattr(lc, "_post_completion", lambda *_a, **_k: (None, False))
    assert lc.call_llm("second") is None

    def raises(*_a, **_k):
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(lc, "_post_completion", raises)
    assert lc.call_llm("third") is None
    primary = lc.llm_attempt_window(1)["by_stage"]["primary"]
    assert primary["failed"] == primary["sample_size"] == 3
    assert primary["http_401"] == primary["empty_content"] == primary["exception"] == 1
    assert lc._attempt_failure.get() is None and PRIVATE not in caplog.text


def test_configured_reasoning_is_only_a_default_and_none_explicitly_disables_it(gateway, monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    raw = {"llm": {"config": {"model": "primary", "openai_base_url": gateway.url,
                               "api_key": PRIVATE, "reasoning_effort": " low "}}}
    config_path.write_text(json.dumps(raw))
    monkeypatch.setattr(lc, "MEM0_CONFIG", str(config_path))
    monkeypatch.setattr(lc, "_config_cache", None)
    assert lc.get_llm_config()["reasoning_effort"] == "low"
    assert lc.call_llm("default") == "answer"
    assert lc.call_llm("override", reasoning_effort="high") == "answer"
    assert lc.call_llm("disabled", reasoning_effort=None) == "answer"
    del raw["llm"]["config"]["reasoning_effort"]
    config_path.write_text(json.dumps(raw))
    lc.invalidate_llm_config_cache()
    assert lc.call_llm("absent") == "answer"
    assert [row.get("reasoning_effort") for row in gateway.seen] == ["low", "high", None, None]


@pytest.mark.parametrize("value", [None, " ", 7])
def test_empty_or_nonstring_config_does_not_inject_reasoning(value, monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"llm": {"config": {"reasoning_effort": value}}}))
    monkeypatch.setattr(lc, "MEM0_CONFIG", str(path))
    assert "reasoning_effort" not in lc.get_llm_config()


@pytest.mark.parametrize("enabled", [True, False])
def test_unsupported_thinking_option_is_reported_without_claiming_effect(gateway, monkeypatch, tmp_path, enabled):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"llm": {"config": {
        "model": "primary", "openai_base_url": gateway.url, "api_key": PRIVATE,
        "enable_thinking": enabled,
    }}}))
    monkeypatch.setattr(lc, "MEM0_CONFIG", str(path))
    lc.invalidate_llm_config_cache()
    assert lc.get_llm_config()["ignored_config_keys"] == ["enable_thinking"]
    assert lc.call_llm("synthetic prompt") == "answer"
    assert "enable_thinking" not in gateway.seen[0]
    warnings = []
    probe = health_mod._llm_channel_probe(warnings)
    assert probe["ignored_config_keys"] == ["enable_thinking"]
    assert any(note.startswith("llm_config_ignored:") for note in warnings)
    assert PRIVATE not in json.dumps(probe) and PRIVATE not in json.dumps(warnings)


def test_no_samples_are_null_and_current_utc_bucket_is_not_a_rolling_hour(tmp_path):
    lc.record_llm_attempt("failed", stage="primary", reason="http_502", duration_ms=7, now=NOW - 3600)
    result = lc.llm_attempt_window(1, now=NOW)
    assert result["sample_size"] == 0 and result["strict_rolling"] is False
    assert result["window_kind"] == "utc_hour_buckets" and result["current_hour_utc"].endswith("Z")
    assert result["by_stage"]["primary"]["success_rate"] is None
    assert result["by_stage"]["primary"]["duration_ms_mean"] is None
    assert lc.llm_attempt_window(2, now=NOW)["sample_size"] == 1
    warnings = []
    health_mod._llm_channel_probe(warnings)
    assert not warnings


def test_legacy_ledger_is_compatible_and_both_writers_preserve_other_sections(tmp_path):
    path = tmp_path / lc.LLM_OUTCOMES_FILE
    key = lc._hour_key(NOW)
    path.write_text(json.dumps({"schema": 1, "hours": {key: {"mem0": {"ok": 2}}}, "extension": "kept"}))
    assert lc.llm_attempt_window(1, now=NOW)["sample_size"] == 0
    lc.record_llm_attempt("failed", stage="primary", reason="http_401", duration_ms=17, now=NOW)
    lc.record_llm_outcome("ok", origin="call_llm", now=NOW)
    lc.record_llm_attempt("ok", stage="fallback", duration_ms=23, now=NOW)
    data = json.loads(path.read_text())
    assert data["schema"] == 2 and data["extension"] == "kept"
    assert lc.llm_outcome_window(1, now=NOW)["ok"] == 3
    attempt = lc.llm_attempt_window(1, now=NOW)
    assert attempt["by_stage"]["primary"]["http_401"] == 1
    assert attempt["by_stage"]["fallback"]["duration_ms_mean"] == 23


@pytest.mark.parametrize("last_writer", ["final", "attempt"])
def test_both_writers_prune_both_sections_after_eight_days(last_writer, tmp_path):
    old = NOW - 10 * 86400
    lc.record_llm_outcome("failed", origin="mem0", now=old)
    lc.record_llm_attempt("failed", stage="primary", duration_ms=2, now=old)
    if last_writer == "final":
        lc.record_llm_outcome("ok", origin="mem0", now=NOW)
    else:
        lc.record_llm_attempt("ok", stage="primary", duration_ms=3, now=NOW)
    data = json.loads((tmp_path / lc.LLM_OUTCOMES_FILE).read_text())
    assert lc._hour_key(old) not in data["hours"]
    assert lc._hour_key(old) not in data["attempt_hours"]


def test_cross_process_writers_do_not_erase_each_other(tmp_path):
    code = """
import sys
from ducky import utils, llm_client as lc
utils.DATA_DIR = sys.argv[1]
for _ in range(20):
    if sys.argv[2] == 'final':
        lc.record_llm_outcome('ok', origin='mem0', now=float(sys.argv[3]))
    else:
        lc.record_llm_attempt('failed', stage='primary', reason='http_502', duration_ms=3, now=float(sys.argv[3]))
"""
    children = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), kind, str(NOW)],
                                 cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for kind in ("final", "attempt", "final", "attempt")]
    for child in children:
        stdout, stderr = child.communicate(timeout=20)
        assert child.returncode == 0, stdout + stderr
    assert lc.llm_outcome_window(1, now=NOW)["ok"] == 40
    stage = lc.llm_attempt_window(1, now=NOW)["by_stage"]["primary"]
    assert stage["failed"] == stage["http_502"] == stage["sample_size"] == 40
    assert stage["duration_ms_sum"] == 120 and stage["duration_ms_max"] == 3


def test_unknown_attempt_outcome_is_conservatively_a_failure():
    lc.record_llm_attempt("unexpected", stage="primary", duration_ms=5, reason="unexpected", now=NOW)
    primary = lc.llm_attempt_window(1, now=NOW)["by_stage"]["primary"]
    assert primary["failed"] == primary["exception"] == primary["sample_size"] == 1
    assert primary["ok"] == 0


def test_authorized_health_exposes_attempts_without_widening_public_view(monkeypatch):
    token = "synthetic-health-admin-token"
    monkeypatch.setenv("AIDUMEM_API_TOKEN", token)
    app = FastAPI()
    health_mod.register_health_routes(app)
    client = TestClient(app)
    before = client.get("/health").json()
    lc.record_llm_attempt("failed", stage="primary", reason="http_401", duration_ms=11)
    lc.record_llm_attempt("ok", stage="fallback", duration_ms=13)
    full = client.get("/health", headers={"Authorization": f"Bearer {token}"}).json()
    probe = full["probes"]["llm_channel"]
    assert probe["by_stage"]["primary"]["http_401"] == 1
    assert probe["sample_size"] == 2 and probe["strict_rolling"] is False
    assert any("llm_primary_success_rate_low:" in note for note in full["warnings"])
    assert "llm_channel" not in full["degraded"]
    health_mod._PUBLIC_CACHE.update({"full": None, "ts": 0.0})
    public = client.get("/health").json()
    assert public == before
    assert "llm_channel" not in json.dumps(public) and "http_401" not in json.dumps(public)
