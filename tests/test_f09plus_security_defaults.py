"""Fresh-process regressions for the f0.9+ maintenance security defaults."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


_ROOT = Path(__file__).resolve().parents[1]


def _run_fresh(tmp_path, code, extra=None):
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("AIDUMEM_", "AIDUMEI_"))
    }
    env.update({
        "HOME": str(tmp_path),
        "AIDUMEM_DATA_DIR": str(tmp_path / "data"),
        "AIDUMEM_LOG_DIR": str(tmp_path / "logs"),
        "HERMES_SRC": "off",
    })
    env.update(extra or {})
    return subprocess.run(
        [sys.executable, "-c", code], cwd=_ROOT, env=env,
        capture_output=True, text=True, timeout=20,
    )


def test_testclient_is_not_a_loopback_identity_in_a_fresh_process(tmp_path):
    result = _run_fresh(tmp_path, """
import json
import api_server as api
from fastapi.testclient import TestClient
from starlette.requests import Request
request = Request({"type": "http", "client": ("testclient", 1), "headers": []})
response = TestClient(api.app).get("/facts?user_id=probe&bank_id=default")
print(json.dumps({"trusted": api._is_test_client("testclient"),
                  "loopback": api._client_is_loopback(request),
                  "status": response.status_code}))
""")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "trusted": False, "loopback": False, "status": 503,
    }


def test_fixture_opt_in_is_explicit_and_does_not_change_real_ip_detection(tmp_path):
    result = _run_fresh(tmp_path, """
import json
import api_server as api
from starlette.requests import Request
def loopback(host):
    return api._client_is_loopback(Request({"type": "http", "client": (host, 1), "headers": []}))
print(json.dumps([loopback("testclient"), loopback("127.0.0.1"), loopback("203.0.113.8")]))
""", {"AIDUMEI_TEST_CLIENT_TRUST": "1"})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == [True, True, False]


@pytest.mark.parametrize("extra", [
    {},
    {"AIDUMEM_ALLOW_INSECURE_PUBLIC": "1"},
    {"AIDUMEM_ALLOW_INSECURE_PUBLIC": "1", "AIDUMEI_I_CONFIRM_PUBLIC_NO_AUTH": "0.0.0.0"},
    {"AIDUMEI_I_CONFIRM_PUBLIC_NO_AUTH": "127.0.0.1"},
])
def test_uncredentialed_loopback_proxy_cannot_bypass_startup_gate(tmp_path, extra):
    result = _run_fresh(tmp_path, """
import api_server as api
api._enforce_public_binding_policy()
print("POLICY_ACCEPTED")
""", {"AIDUMEM_HOST": "127.0.0.1", "AIDUMEI_TRUST_PROXY": "1", **extra})
    assert result.returncode != 0, result.stdout
    assert "Fatal Security Policy" in result.stderr
    assert "POLICY_ACCEPTED" not in result.stdout


@pytest.mark.parametrize("extra", [
    {},
    {"AIDUMEI_TRUST_PROXY": "1", "AIDUMEM_API_TOKEN": "fixture-token-not-a-secret"},
    {"AIDUMEI_TRUST_PROXY": "1", "AIDUMEM_ALLOW_INSECURE_PUBLIC": "1",
     "AIDUMEI_I_CONFIRM_PUBLIC_NO_AUTH": "127.0.0.1"},
])
def test_direct_loopback_credentialed_proxy_and_confirmed_proxy_remain_usable(tmp_path, extra):
    result = _run_fresh(tmp_path, """
import api_server as api
api._enforce_public_binding_policy()
print("POLICY_ACCEPTED")
""", {"AIDUMEM_HOST": "127.0.0.1", **extra})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("POLICY_ACCEPTED")
