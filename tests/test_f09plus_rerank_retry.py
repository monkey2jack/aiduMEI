"""Connection recovery shares the existing rerank budget and fallback path."""
from __future__ import annotations

import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import requests

from ducky import mem0_runtime as rt


@pytest.fixture()
def configured(monkeypatch):
    from ducky import engine_mode
    from ducky.security import egress

    monkeypatch.setattr(engine_mode, "cloud_egress_allowed", lambda *_a, **_k: True)
    monkeypatch.setattr(egress, "guard_url", lambda url, *_a, **_k: url)
    monkeypatch.setattr(rt, "_track_rerank_usage", lambda **_k: None)
    monkeypatch.setenv("AIDUMEI_RERANK_CACHE_TTL_S", "0")
    monkeypatch.setattr(rt, "_load_rerank_config", lambda: {
        "enabled": True, "provider": "retry_fixture", "model": "fixture",
        "base_url": "http://127.0.0.1", "api_key": "fixture-only",
    })
    rt.rerank_cache_clear()
    rt.clear_rerank_budget()
    yield
    rt.rerank_cache_clear()
    rt.clear_rerank_budget()


def test_dropped_connection_recovers_against_real_local_http(configured, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        calls = 0

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            type(self).calls += 1
            if self.calls == 1:
                self.close_connection = True
                return
            body = b'{"results":[{"index":0,"relevance_score":0.9}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    monkeypatch.setattr(rt, "_load_rerank_config", lambda: {
        "enabled": True, "provider": "openai_compatible", "model": "fixture",
        "base_url": f"http://127.0.0.1:{server.server_port}", "api_key": "fixture-only",
    })
    rt.start_rerank_budget(1500)
    try:
        assert rt.rerank("fixture", ["synthetic document"]) == [{"index": 0, "relevance_score": 0.9}]
        assert Handler.calls == 2
        assert rt.last_rerank_telemetry()["attempts"] == 2
        assert rt.last_rerank_telemetry()["retries"] == 1
        assert rt.last_rerank_telemetry()["status"] == "ok"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("error", [
    requests.ReadTimeout("fixture"), requests.ConnectTimeout("fixture"),
    requests.exceptions.SSLError("fixture"), RuntimeError("rerank HTTP 401"),
    RuntimeError("rerank HTTP 502"), ValueError("invalid response"),
])
def test_other_failures_are_not_retried(configured, monkeypatch, error):
    calls = []

    def handler(*_args):
        calls.append(1)
        raise error

    monkeypatch.setitem(rt.RERANK_PROVIDERS, "retry_fixture", handler)
    assert rt.rerank("fixture", ["document"]) == []
    assert len(calls) == 1
    telem = rt.last_rerank_telemetry()
    assert telem["attempts"] == 1 and telem["degraded"] is True
    assert "retries" not in telem


def test_persistent_disconnect_stops_after_two_attempts(configured, monkeypatch):
    calls = []

    def handler(*_args):
        calls.append(1)
        raise http.client.RemoteDisconnected("fixture")

    monkeypatch.setitem(rt.RERANK_PROVIDERS, "retry_fixture", handler)
    assert rt.rerank("fixture", ["document"]) == []
    assert len(calls) == 2
    assert rt.last_rerank_telemetry()["degraded"] is True
    assert rt.last_rerank_telemetry()["status"] == "error"


@pytest.mark.parametrize("request_budget", [None, 0.8])
def test_retry_cannot_extend_original_budget(configured, monkeypatch, request_budget):
    clock = [100.0]
    calls = []
    real_time = rt.time
    monkeypatch.setattr(rt, "time", SimpleNamespace(
        time=real_time.time, monotonic=lambda: clock[0],
        sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    ))
    monkeypatch.setenv("AIDUMEI_RERANK_TIMEOUT_MS", "1000")
    if request_budget:
        rt.start_rerank_budget(request_budget * 1000)

    def bounded(_handler, cfg, _query, _docs, _top, timeout_s):
        calls.append(timeout_s)
        assert cfg["_timeout"][1] <= timeout_s
        if len(calls) == 1:
            clock[0] += 0.1
            raise requests.ConnectionError("fixture")
        return [{"index": 0, "relevance_score": 0.9}]

    monkeypatch.setattr(rt, "_rr_call_bounded", bounded)
    assert rt.rerank("fixture", ["document"])
    assert len(calls) == 2
    assert calls[1] == pytest.approx(calls[0] - 0.15)
    assert clock[0] - 100 == pytest.approx(0.15)


def test_insufficient_remaining_budget_skips_retry(configured, monkeypatch):
    clock = [100.0]
    calls = []
    real_time = rt.time
    monkeypatch.setattr(rt, "time", SimpleNamespace(
        time=real_time.time, monotonic=lambda: clock[0],
        sleep=lambda _seconds: pytest.fail("no backoff without retry budget"),
    ))
    rt.start_rerank_budget(300)

    def bounded(*_args):
        calls.append(1)
        clock[0] += 0.2
        raise requests.ConnectionError("fixture")

    monkeypatch.setattr(rt, "_rr_call_bounded", bounded)
    assert rt.rerank("fixture", ["document"]) == []
    assert calls == [1]
    assert rt.last_rerank_telemetry()["retry_skipped"] == "budget_exhausted"
