"""Behavioral credential contract for test-only Pi acceptance launchers.

These launchers must never discover a production identity or credential. This
probe runs their Python control flow with real loopback HTTP, but substitutes
the subprocess boundary. It is not an actual Pi or replay acceptance result.
The latter remains in integrations/pi/test/real-cli.test.mjs.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

_PRODUCTION_TOKEN = "contract-must-not-use-production-token"
_PRODUCTION_USER = "contract-must-not-use-production-user"
_STOP = "contract-stops-before-actual-Pi"


def _load(path):
    spec = importlib.util.spec_from_file_location("_pi_runner_contract", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _poisoned_env(base):
    home = base / "production-home"
    (home / ".aidumem").mkdir(parents=True)
    env_file = home / ".aidumem" / ".env"
    env_file.write_text(
        f"AIDUMEM_API_TOKEN={_PRODUCTION_TOKEN}\n"
        f"AIDUMEM_USER_ID={_PRODUCTION_USER}\n"
        f"AIDUMEM_DEFAULT_USER_ID={_PRODUCTION_USER}\n"
    )
    return {"PATH": os.environ.get("PATH", ""), "HOME": str(home),
            "AIDUMEM_DATA_DIR": str(base / "data"),
            "AIDUMEM_LOG_DIR": str(base / "logs"),
            "AIDUMEM_ENV_FILE": str(env_file),
            "AIDUMEM_API_TOKEN": _PRODUCTION_TOKEN,
            "AIDUMEM_USER_ID": _PRODUCTION_USER,
            "AIDUMEM_DEFAULT_USER_ID": _PRODUCTION_USER,
            "AIDUMEI_AGENT_KEYS_FILE": str(base / "production-agent-keys.json")}


def _assert_child_isolated(env, token, user, bank, token_file, api):
    assert token and token != _PRODUCTION_TOKEN
    assert user.startswith("cli-e2e-") and user != _PRODUCTION_USER
    assert bank.startswith("cli-e2e-") and bank != _PRODUCTION_USER
    assert env["AIDUMEI_PI_REAL_API"] == api
    assert env["AIDUMEI_PI_REAL_USER"] == user
    assert env["AIDUMEI_PI_REAL_BANK"] == bank
    assert env["AIDUMEI_PI_REAL_TOKEN_FILE"] == str(token_file)
    assert Path(token_file).read_text().strip() == token
    assert stat.S_IMODE(Path(token_file).stat().st_mode) == 0o600
    assert _PRODUCTION_TOKEN not in env.values()
    assert _PRODUCTION_USER not in env.values()
    assert "AIDUMEM_API_TOKEN" not in env
    assert "AIDUMEM_USER_ID" not in env
    assert "AIDUMEM_DEFAULT_USER_ID" not in env
    assert "AIDUMEI_AGENT_KEYS_FILE" not in env
    assert env["HOME"] != os.environ["HOME"]


class _Service:
    def __init__(self, server):
        self.server = server
        self.returncode = None
        self.thread = threading.Thread(target=server.serve_forever, daemon=True)
        self.thread.start()

    def poll(self):
        return self.returncode

    def terminate(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        assert not self.thread.is_alive()
        self.returncode = 0

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        assert self.returncode is not None
        return self.returncode


def _probe_real(module):
    requests, children, services = [], [], []
    captured = {}

    def spawn(command, *, env, pass_fds, **kwargs):
        token_file = Path(env["AIDUMEI_PI_REAL_TOKEN_FILE"])
        token = token_file.read_text().strip()
        user, bank = env["AIDUMEI_PI_REAL_USER"], env["AIDUMEI_PI_REAL_BANK"]
        api = env["AIDUMEI_PI_REAL_API"]
        _assert_child_isolated(env, token, user, bank, token_file, api)
        assert len(token) >= 32
        assert Path(env["AIDUMEM_ENV_FILE"]).read_text() == ""
        assert env["AIDUMEM_ENV_FILE"] != os.environ["AIDUMEM_ENV_FILE"]
        assert command[:2] == [sys.executable, "-c"]
        assert len(pass_fds) == 1
        assert int(env["AIDUMEI_PI_SOCKET_FD"]) == pass_fds[0]
        captured.update(token=token, user=user, bank=bank, token_file=token_file, api=api)

        class Health(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                payload = b'{"health_status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Health, bind_and_activate=False)
        server.socket.close()
        server.socket = socket.socket(fileno=os.dup(pass_fds[0]))
        server.server_address = server.socket.getsockname()
        service = _Service(server)
        services.append(service)
        return service

    def run(command, *, env, **kwargs):
        _assert_child_isolated(env, **captured)
        children.append((command, dict(env)))
        if command[:2] == ["node", "--test"]:
            assert command[2:] == ["integrations/pi/test/real-cli.test.mjs"]
            return SimpleNamespace(returncode=83)
        assert command[:2] == ["node", "integrations/pi/manage.mjs"]
        assert command[2] in ("install", "check")
        assert env["AIDUMEI_TEST_URL"] == captured["api"]
        assert env["AIDUMEI_TEST_TOKEN_FILE"] == str(captured["token_file"])
        if command[2] == "install":
            assert command[command.index("--user") + 1] == captured["user"]
            assert command[command.index("--bank") + 1] == captured["bank"]
        return SimpleNamespace(returncode=0, stdout="{}\n", stderr="")

    proxy = SimpleNamespace(Popen=spawn, run=run, STDOUT=subprocess.STDOUT,
                            TimeoutExpired=subprocess.TimeoutExpired)
    output = io.StringIO()
    try:
        with patch.object(module, "subprocess", proxy), patch.object(
                sys, "argv", [str(module.__file__), "--pi-bin", sys.executable]), \
                redirect_stdout(output), redirect_stderr(output):
            result = module.main()
    finally:
        for service in services:
            if service.poll() is None:
                service.terminate()
    assert result == 83, "the stubbed CLI boundary must propagate its failure"
    assert requests == [("/health", "Bearer " + captured["token"])]
    assert [c[0][2] for c in children[:2]] == ["install", "check"]
    assert len(children) == 3
    assert not captured["token_file"].exists()
    assert all(service.poll() is not None for service in services)
    assert captured["token"] not in output.getvalue()
    return {"runner": "real-service", "real_loopback_requests": len(requests),
            "child_boundaries": len(children), "production_fallback_rejected": True,
            "actual_pi_executed": False}


def _probe_deployed(module, base):
    token, user, bank = "dedicated-contract-token", "cli-e2e-contract-user", "cli-e2e-contract-bank"
    token_file = base / "dedicated-token"
    token_file.touch(mode=0o600)
    token_file.write_text(token)
    requests, children = [], []

    class API(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply()

        def do_POST(self):
            self.reply()

        def reply(self):
            target = urlsplit(self.path)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            scope = ({k: v[0] for k, v in parse_qs(target.query).items()}
                     if self.command == "GET" else body)
            auth = self.headers.get("Authorization")
            requests.append({"method": self.command, "path": target.path, "scope": scope, "auth": auth})
            code, payload = 200, {"results": []}
            if auth != "Bearer " + token:
                code, payload = 401, {"error": "wrong dedicated credential"}
            elif target.path == "/health":
                payload = {"health_status": "ok", "version": "contract-stub"}
            elif (scope.get("user_id") != user or scope.get("caller_user_id") != user
                  or scope.get("bank_id") != bank):
                code, payload = 403, {"error": "scope denied"}
            elif target.path == "/api/stats":
                payload = {"total_memories": 0}
            elif target.path not in ("/api/recent", "/search"):
                code, payload = 400, {"error": "contract probe permits no writes"}
            wire = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(wire)))
            self.end_headers()
            self.wfile.write(wire)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), API)
    service = _Service(server)
    api = f"http://127.0.0.1:{server.server_port}"
    receipt = base / "receipt.json"
    common = [str(module.__file__), "--api", api, "--pi-bin", sys.executable,
              "--token-file", str(token_file), "--user", user, "--bank", bank,
              "--confirm-scope", user + "/" + bank, "--receipt", str(receipt)]

    def run(command, *, env, **kwargs):
        _assert_child_isolated(env, token, user, bank, token_file, api)
        assert env["AIDUMEI_PI_DEPLOYED_ACK"] == user + "/" + bank
        assert env["AIDUMEI_PI_BACKEND_KIND"] == "deployed"
        assert "AIDUMEM_ENV_FILE" not in env
        children.append(command)
        if command[:2] == ["node", "--test"]:
            assert command[2:] == ["integrations/pi/test/real-cli.test.mjs"]
            raise RuntimeError(_STOP)
        assert command[:2] == ["node", "integrations/pi/manage.mjs"]
        assert command[2] in ("install", "check")
        if command[2] == "install":
            assert command[command.index("--user") + 1] == user
            assert command[command.index("--bank") + 1] == bank
        assert env["AIDUMEI_TEST_URL"] == api
        assert env["AIDUMEI_TEST_TOKEN_FILE"] == str(token_file)
        return SimpleNamespace(returncode=0, stdout="{}\n", stderr="")

    output = io.StringIO()
    try:
        with patch.object(module, "subprocess", SimpleNamespace(run=run)), \
                patch.object(sys, "argv", common), redirect_stdout(output), redirect_stderr(output):
            result = module.main()
        report = json.loads(receipt.read_text())
        assert result == 1 and report["error"] == _STOP
        assert report["scope"] == {"user_id": user, "caller_user_id": user, "bank_id": bank}
        assert report["scope_denials"] == {"other_target": 403, "spoofed_caller": 403}
        assert report["fresh_scope"] and report["cleanup"]["completed"]
        assert not report["completed"] and not report["ok"]
        assert stat.S_IMODE(receipt.stat().st_mode) == 0o600
        assert token not in output.getvalue() + receipt.read_text()
        assert len(children) == 3
        assert all(r["auth"] == "Bearer " + token for r in requests)
        assert not any(r["path"] in ("/add", "/delete") for r in requests)
        denials = [r for r in requests if r["path"] == "/search" and
                   (r["scope"]["user_id"] != user or r["scope"]["caller_user_id"] != user)]
        assert len(denials) == 2
        assert all(r["scope"]["bank_id"] == bank for r in requests if r["path"] != "/health")

        invalid = []
        for flag, value in (("--api", "https://example.invalid"), ("--user", "production"),
                            ("--bank", "production"), ("--confirm-scope", "wrong/wrong"),
                            ("--token-file", str(base / "missing-token"))):
            args = common.copy()
            args[args.index(flag) + 1] = value
            invalid.append(args)
        missing_option = common.copy()
        offset = missing_option.index("--token-file")
        del missing_option[offset:offset + 2]
        invalid.append(missing_option)
        empty = base / "empty-token"
        empty.touch(mode=0o600)
        public = base / "public-token"
        public.write_text(token)
        public.chmod(0o644)
        symlink = base / "symlink-token"
        symlink.symlink_to(token_file)
        for bad in (empty, public, symlink):
            args = common.copy()
            args[args.index("--token-file") + 1] = str(bad)
            invalid.append(args)
        request_count = len(requests)
        for index, args in enumerate(invalid):
            args[args.index("--receipt") + 1] = str(base / f"invalid-{index}.json")
            with patch.object(module, "subprocess", SimpleNamespace(run=run)), \
                    patch.object(sys, "argv", args), redirect_stdout(output), redirect_stderr(output):
                try:
                    module.main()
                except SystemExit as error:
                    assert error.code == 2
                else:
                    raise AssertionError("invalid explicit credentials/scope unexpectedly accepted")
            assert not Path(args[args.index("--receipt") + 1]).exists()
        assert len(requests) == request_count and len(children) == 3
    finally:
        service.terminate()
    return {"runner": "deployed-service", "real_loopback_requests": len(requests),
            "negative_pre_network_cases": len(invalid), "child_boundaries": len(children),
            "production_fallback_rejected": True, "actual_pi_executed": False}


def assert_explicit_scope_runner(path):
    """Assert actual Python auth/identity flow; unknown paths are never exempted."""
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix="pi-runner-contract-") as temporary:
        base = Path(temporary)
        with patch.dict(os.environ, _poisoned_env(base), clear=True):
            module = _load(path)
            if path.name == "run-real-service-cli.py":
                return _probe_real(module)
            if path.name == "run-deployed-service-cli.py":
                return _probe_deployed(module, base)
            raise AssertionError(f"unrecognized explicit-scope runner: {path}")
