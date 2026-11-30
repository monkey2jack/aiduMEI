#!/usr/bin/env python3
"""Verify real Pi against a deployed loopback API in a fresh test-only scope.

This starts no API and changes no server configuration. The operator must first
issue a temporary extra agent key bound only to the cli-e2e- user. It performs
scoped live/recall cleanup through normal DELETE APIs; tombstone/audit retention
is reported, not bypassed. The operator separately revokes the temporary key.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
FACT = "CLI memory verification c0ffee42-1234-4abc-9876-abcdef012345"
PROBES = [FACT, "E2E_STORE: exercise the memory tools.", "CLI_STORE_DONE",
          f"E2E_RECALL: What do you remember about {FACT}?", "CLI_RECALL_DONE"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def rows(value):
    for _ in range(3):
        if isinstance(value, list):
            return value
        value = value.get("results") if isinstance(value, dict) else None
    raise RuntimeError("API returned an invalid result list")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--pi-bin", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--bank", required=True)
    parser.add_argument("--confirm-scope", required=True, help="exact USER/BANK being created and cleaned")
    parser.add_argument("--receipt", required=True, help="new absolute JSON receipt path")
    args = parser.parse_args()
    endpoint = urllib.parse.urlsplit(args.api)
    if (endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "::1")
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path not in ("", "/")):
        parser.error("--api must be an HTTP loopback root URL without credentials")
    if not all(re.fullmatch(r"cli-e2e-[A-Za-z0-9._:-]{1,96}", value)
               for value in (args.user, args.bank)):
        parser.error("both user and bank must be dedicated cli-e2e- identifiers")
    if args.confirm_scope != args.user + "/" + args.bank:
        parser.error("--confirm-scope must exactly acknowledge USER/BANK")
    token_file = Path(args.token_file)
    if not token_file.is_absolute() or token_file.is_symlink() or not token_file.is_file():
        parser.error("--token-file must be an absolute regular dedicated key file")
    if stat.S_IMODE(token_file.stat().st_mode) & 0o077:
        parser.error("--token-file must not be accessible by group or others")
    token = token_file.read_text().strip()
    if not token:
        parser.error("dedicated key file is empty")
    receipt = Path(args.receipt)
    if not receipt.is_absolute() or not receipt.parent.is_dir() or receipt.exists():
        parser.error("--receipt must be a new absolute path in an existing directory")
    pi_bin = str(Path(args.pi_bin).resolve())
    base_url = args.api.rstrip("/")
    scope = {"user_id": args.user, "caller_user_id": args.user, "bank_id": args.bank}
    report = {"kind": "deployed-pi-cli", "api": base_url, "scope": scope,
              "completed": False, "cleanup": {"attempted": False},
              "key_revocation": "operator must revoke the temporary extra key after this run",
              "model": "scripted local SSE; application API and configured embeddings are real"}
    descriptor = os.open(receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(report, handle)
    opener = urllib.request.build_opener(NoRedirect())

    def request(method, path, *, body=None, query=None):
        url = base_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        wire = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=wire, method=method,
                                     headers={"Authorization": "Bearer " + token,
                                              "Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=40) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def scoped(method, path, body=None):
        code, payload = request(method, path, body={**scope, **body} if body is not None else None,
                                query=scope if method == "GET" else None)
        if code != 200:
            raise RuntimeError(f"{method} {path} returned HTTP {code}")
        return payload

    def recent():
        code, payload = request("GET", "/api/recent", query={**scope, "limit": 128})
        if code != 200:
            raise RuntimeError(f"scope enumeration returned HTTP {code}")
        found = rows(payload)
        if len(found) >= 128:
            raise RuntimeError("test scope exceeds the bounded 128-row cleanup budget")
        return found

    owned = False
    result = 1
    try:
        health_code, health = request("GET", "/health")
        if health_code != 200 or health.get("health_status") != "ok":
            raise RuntimeError("deployed API health is not ok")
        report["health"] = {"http": health_code, "health_status": health.get("health_status"),
                            "version": health.get("version")}
        baseline = recent()
        stats = scoped("GET", "/api/stats")
        if baseline or stats.get("total_memories") != 0:
            raise RuntimeError("test scope is not fresh; refusing writes and cleanup")
        report["fresh_scope"] = True
        other = "cli-e2e-denied-" + uuid4().hex[:16]
        for label, target, caller in [("other_target", other, args.user),
                                       ("spoofed_caller", args.user, other)]:
            code, _ = request("POST", "/search", body={**scope, "user_id": target,
                              "caller_user_id": caller, "query": FACT, "limit": 1})
            report.setdefault("scope_denials", {})[label] = code
            if code != 403:
                raise RuntimeError(f"scope guard {label} must refuse with HTTP 403; got {code}")
        owned = True
        with tempfile.TemporaryDirectory(prefix="aidumei-deployed-cli-") as temporary:
            root = Path(temporary)
            for name in ("home", "pi-home", "manager-state", "workspace"):
                (root / name).mkdir(mode=0o700)
            env = {"PATH": os.environ.get("PATH", ""), "HOME": str(root / "home"),
                   "AIDUMEI_PI_CLI": pi_bin, "AIDUMEI_PI_REAL_API": base_url,
                   "AIDUMEI_PI_REAL_USER": args.user, "AIDUMEI_PI_REAL_BANK": args.bank,
                   "AIDUMEI_PI_REAL_TOKEN_FILE": str(token_file), "AIDUMEI_PI_BACKEND_KIND": "deployed",
                   "AIDUMEI_PI_DEPLOYED_ACK": args.confirm_scope,
                   "AIDUMEI_PI_EVIDENCE_FILE": str(root / "cli-evidence.json")}
            common = ["--pi-home", str(root / "pi-home"), "--pi-bin", pi_bin,
                      "--state-dir", str(root / "manager-state")]
            manager_env = {**env, "AIDUMEI_TEST_URL": base_url, "AIDUMEI_TEST_TOKEN_FILE": str(token_file)}
            for action, extra in [("install", ["--user", args.user, "--bank", args.bank,
                                               "--workdir", str(root / "workspace")]), ("check", [])]:
                checked = subprocess.run(["node", "integrations/pi/manage.mjs", action, *common, *extra],
                                         cwd=ROOT, env=manager_env, capture_output=True, text=True, timeout=30)
                if token in checked.stdout + checked.stderr:
                    raise RuntimeError("manager output exposed the dedicated token")
                report.setdefault("manager", {})[action] = json.loads(checked.stdout)
                if checked.returncode:
                    raise RuntimeError("deployed manager " + action + " failed")
            tested = subprocess.run(["node", "--test", "integrations/pi/test/real-cli.test.mjs"],
                                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=85)
            if token in tested.stdout + tested.stderr:
                raise RuntimeError("CLI output exposed the dedicated token")
            print(tested.stdout, end="", flush=True)
            evidence = root / "cli-evidence.json"
            if evidence.exists():
                report["cli"] = json.loads(evidence.read_text())
            if tested.returncode or not report.get("cli", {}).get("completed"):
                raise RuntimeError("deployed real Pi CLI gate failed; see recorded CLI evidence")
            if not report["cli"].get("piVersion", "").startswith("1.7."):
                raise RuntimeError("this maintenance gate requires actual Pi 1.7.x")
        report["completed"] = True
        result = 0
    except Exception as error:
        report["error"] = str(error).replace(token, "<redacted>")
        print(report["error"], file=sys.stderr, flush=True)
    finally:
        if owned:
            cleanup = report["cleanup"] = {"attempted": True, "completed": False, "deleted": [],
                "retention": "normal tombstone and audit retention is preserved; this verifies live/recall cleanup"}
            try:
                seen = set()
                for _ in range(4):
                    candidates = list(recent())
                    for probe in PROBES:
                        candidates.extend(scoped("POST", "/search", {"query": probe, "limit": 100}).get("results", []))
                    ids = {str(item.get("id") or item.get("memory_id") or "") for item in candidates}
                    if "" in ids or any(not re.fullmatch(r"[A-Za-z0-9:._-]{1,128}", mid) for mid in ids):
                        raise RuntimeError("cleanup refused an invalid memory handle")
                    remaining = ids - seen
                    if not remaining:
                        break
                    if len(seen | remaining) > 128:
                        raise RuntimeError("cleanup exceeded its bounded 128-handle budget")
                    for memory_id in sorted(remaining):
                        deleted = scoped("POST", "/delete", {"memory_id": memory_id})
                        cleanup["deleted"].append({"id": memory_id, "status": deleted.get("status"),
                            "failed_layers": deleted.get("failed_layers", []), "not_cleared": deleted.get("not_cleared", [])})
                        if deleted.get("status") not in ("committed", "not_found") or deleted.get("failed_layers"):
                            raise RuntimeError("scoped cleanup returned an incomplete deletion")
                    seen |= remaining
                cleanup["recent_rows"] = len(recent())
                cleanup["stats_total_memories"] = scoped("GET", "/api/stats").get("total_memories")
                cleanup["probe_rows"] = [len(scoped("POST", "/search", {"query": probe, "limit": 100}).get("results", []))
                                          for probe in PROBES]
                if cleanup["recent_rows"] or cleanup["stats_total_memories"] != 0 or any(cleanup["probe_rows"]):
                    raise RuntimeError("scope still has visible or recalled test data")
                cleanup["completed"] = True
            except Exception as error:
                cleanup["error"] = str(error).replace(token, "<redacted>")
                result = 1
        report["ok"] = result == 0 and bool(report["cleanup"].get("completed"))
        temporary_receipt = receipt.with_name(receipt.name + ".tmp-" + uuid4().hex)
        fd = os.open(temporary_receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        os.replace(temporary_receipt, receipt)
        print(json.dumps({"stage": "deployed_cli_receipt", "ok": report["ok"], "receipt": str(receipt),
                          "cleanup_completed": report["cleanup"].get("completed", False)}), flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
