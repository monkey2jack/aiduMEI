#!/usr/bin/env python3
"""Run real Pi against an isolated real aiduMEI HTTP service, with no cloud calls.

Usage: .venv/bin/python integrations/pi/test/run-real-service-cli.py --pi-bin PATH
The model is a scripted SSE fixture; memory routes, auth, SQLite, recall, ingest
and distill are the real application. Only embedding is deterministic hash_embed.
All service/config/token/state files are temporary and removed on exit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[3]

SERVER = r"""
import os, socket
from pathlib import Path
token_file = os.environ.get("AIDUMEI_PI_BOOTSTRAP_TOKEN_FILE") or os.environ["AIDUMEI_PI_REAL_TOKEN_FILE"]
socket_fd = int(os.environ["AIDUMEI_PI_SOCKET_FD"])
for name in tuple(os.environ):
    if name.startswith("AIDUMEI_PI_"):
        os.environ.pop(name)
os.environ["AIDUMEM_API_TOKEN"] = Path(token_file).read_text().strip()
from benchmarks.regression import hash_embed
import api_server
from ducky import utils
assert Path(utils.DATA_DIR).resolve() == Path(os.environ["AIDUMEM_DATA_DIR"]).resolve()
from ducky.schema_bootstrap import ensure_core_schema
ensure_core_schema()
from ducky.mem0_runtime import get_memory
get_memory().embedding_model.embed = hash_embed
import uvicorn
sock = socket.socket(fileno=socket_fd)
config = uvicorn.Config(api_server.app, host="127.0.0.1", proxy_headers=False,
                        log_level="warning", access_log=False)
uvicorn.Server(config).run(sockets=[sock])
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi-bin", required=True)
    parser.add_argument("--exercise-deployed-runner", action="store_true",
                        help="self-test the deployed runner against this temporary API with an extra bound key")
    args = parser.parse_args()
    pi_bin = str(Path(args.pi_bin).resolve())
    service = None
    result = 1
    with tempfile.TemporaryDirectory(prefix="aidumei-pi-real-service-") as temporary:
        base = Path(temporary)
        for name in ("home", "data", "config", "logs", "workspace", "manager-state", "pi-home"):
            (base / name).mkdir(mode=0o700)
        token = secrets.token_urlsafe(32)
        token_file = base / "config" / "test-token"
        token_file.touch(mode=0o600)
        token_file.write_text(token, encoding="utf-8")
        env_file = base / "config" / "empty.env"
        env_file.touch(mode=0o600)
        config_file = base / "config" / "memory.json"
        offline = {"model": "offline", "api_key": "fixture-only", "openai_base_url": "http://127.0.0.1:9/v1"}
        config_file.write_text(json.dumps({
            "llm": {"provider": "openai", "config": offline},
            "embedder": {"provider": "openai", "config": {**offline, "embedding_dims": 256}},
        }), encoding="utf-8")
        user = "cli-e2e-" + secrets.token_hex(8)
        bank = "cli-e2e-" + secrets.token_hex(8)
        env = {
            "PATH": os.environ.get("PATH", ""), "HOME": str(base / "home"), "PYTHONPATH": str(ROOT),
            "AIDUMEM_HOME": str(base / "home"), "AIDUMEM_DATA_DIR": str(base / "data"),
            "AIDUMEM_LOG_DIR": str(base / "logs"), "AIDUMEM_CONFIG_FILE": str(config_file),
            "AIDUMEM_ENV_FILE": str(env_file), "AIDUMEM_HOST": "127.0.0.1",
            "AIDUMEM_ENTITY_KEYWORDS": "CLI,memory,verification",
            "AIDUMEI_MEMORY_KERNEL": "native", "AIDUMEI_ENGINE_MODE": "local",
            "AIDUMEM_REFLECT_ENABLED": "false", "AIDUMEM_SELF_EDIT_ENABLED": "false",
            "AIDUMEI_RATE_ADD_PER_MIN": "0", "AIDUMEI_RATE_ADD_GLOBAL_PER_MIN": "0",
            "HF_HUB_OFFLINE": "1", "HERMES_SRC": "off",
            "AIDUMEI_PI_REAL_ISOLATED": "1", "AIDUMEI_PI_REAL_USER": user, "AIDUMEI_PI_REAL_BANK": bank,
            "AIDUMEI_PI_REAL_TOKEN_FILE": str(token_file), "AIDUMEI_PI_CLI": pi_bin,
        }
        if args.exercise_deployed_runner:
            bootstrap = base / "config" / "bootstrap-token"
            bootstrap.touch(mode=0o600)
            bootstrap.write_text(secrets.token_urlsafe(32), encoding="utf-8")
            keys = base / "config" / "agent_keys.json"
            keys.touch(mode=0o600)
            keys.write_text(json.dumps({"version": 1,
                "main": {"agent": "isolated-bootstrap", "callers": ["isolated-admin"]},
                "keys": [{"agent": "cli-smoke", "callers": [user],
                          "sha256": hashlib.sha256(token.encode()).hexdigest()}]}), encoding="utf-8")
            env.update({"AIDUMEI_PI_BOOTSTRAP_TOKEN_FILE": str(bootstrap),
                        "AIDUMEI_AGENT_KEYS_FILE": str(keys), "AIDUMEI_AGENT_KEY_ENFORCE": "1"})
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved, (base / "logs" / "service.log").open("w+") as log:
            reserved.bind(("127.0.0.1", 0))
            reserved.listen()
            port = reserved.getsockname()[1]
            env["AIDUMEI_PI_SOCKET_FD"] = str(reserved.fileno())
            env["AIDUMEM_API_PORT"] = str(port)
            env["AIDUMEI_PI_REAL_API"] = f"http://127.0.0.1:{port}"
            try:
                service = subprocess.Popen([sys.executable, "-c", SERVER], cwd=ROOT, env=env,
                                           pass_fds=(reserved.fileno(),), stdout=log, stderr=subprocess.STDOUT)
                deadline = time.monotonic() + 20
                while True:
                    if service.poll() is not None:
                        raise RuntimeError("isolated API exited before readiness")
                    request = urllib.request.Request(env["AIDUMEI_PI_REAL_API"] + "/health",
                                                     headers={"Authorization": "Bearer " + token})
                    try:
                        with urllib.request.urlopen(request, timeout=1) as response:
                            health = json.load(response)
                            if response.status == 200:
                                break
                    except (urllib.error.URLError, TimeoutError, OSError):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("isolated API did not become ready within 20 seconds")
                        time.sleep(0.1)
                print(json.dumps({"stage": "real_service_ready", "engine": "native", "embedding": "hash_embed",
                                  "mode": "local", "health_status": health.get("health_status"),
                                  "degraded": health.get("degraded", [])}), flush=True)
                manager_env = {**env, "AIDUMEI_TEST_URL": env["AIDUMEI_PI_REAL_API"],
                               "AIDUMEI_TEST_TOKEN_FILE": str(token_file)}
                common = ["--pi-home", str(base / "pi-home"), "--pi-bin", pi_bin,
                          "--state-dir", str(base / "manager-state")]
                for action, extra in [("install", ["--user", user, "--bank", bank, "--workdir", str(base / "workspace")]),
                                      ("check", [])]:
                    checked = subprocess.run(["node", "integrations/pi/manage.mjs", action, *common, *extra],
                                             cwd=ROOT, env=manager_env, capture_output=True, text=True, timeout=20)
                    print(checked.stdout.replace(token, "<redacted>"), end="", flush=True)
                    if checked.returncode:
                        raise RuntimeError("manager " + action + " failed: " + checked.stderr.replace(token, "<redacted>"))
                if args.exercise_deployed_runner:
                    receipt = base / "deployed-receipt.json"
                    command = [sys.executable, "integrations/pi/test/run-deployed-service-cli.py",
                               "--api", env["AIDUMEI_PI_REAL_API"], "--pi-bin", pi_bin,
                               "--token-file", str(token_file), "--user", user, "--bank", bank,
                               "--confirm-scope", user + "/" + bank, "--receipt", str(receipt)]
                else:
                    command = ["node", "--test", "integrations/pi/test/real-cli.test.mjs"]
                tested = subprocess.run(command, cwd=ROOT, env=env, timeout=110)
                result = tested.returncode
                if args.exercise_deployed_runner:
                    evidence = json.loads(receipt.read_text())
                    cleanup = evidence.get("cleanup", {})
                    deleted = cleanup.get("deleted", [])
                    print(json.dumps({"stage": "deployed_runner_selftest", "ok": evidence.get("ok"),
                        "scope": evidence.get("scope"), "scope_denials": evidence.get("scope_denials"),
                        "cli": evidence.get("cli"), "cleanup": {**{key: value for key, value in cleanup.items()
                            if key != "deleted"}, "deleted_count": len(deleted),
                            "delete_statuses": sorted({item.get("status", "") for item in deleted}),
                            "not_cleared_fields": sorted({key for item in deleted for key in item.get("not_cleared", {})})}}),
                        flush=True)
                    if not evidence.get("ok") or not evidence.get("cleanup", {}).get("completed"):
                        raise RuntimeError("deployed runner self-test did not complete cleanup")
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                print(str(error).replace(token, "<redacted>"), file=sys.stderr)
                result = 1
            finally:
                if service is not None:
                    service.terminate()
                    try:
                        service.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        service.kill()
                        service.wait(timeout=5)
                if result:
                    log.seek(0)
                    print("\nIsolated service log tail:", file=sys.stderr)
                    print("\n".join(log.read().replace(token, "<redacted>").splitlines()[-80:]), file=sys.stderr)
    print(json.dumps({"stage": "cleanup", "service_stopped": service is None or service.poll() is not None,
                      "temporary_scope_removed_with_data_directory": not Path(temporary).exists()}), flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
