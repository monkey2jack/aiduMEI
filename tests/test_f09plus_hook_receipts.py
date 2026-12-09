"""Private, timestamped hook receipts against isolated loopback stubs only."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import shutil
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = "private-prompt-and-response-do-not-log"
SESSION = "private-raw-session-do-not-log"
TOKEN = "private-test-token-do-not-log"


@contextmanager
def service(route):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):  # noqa: N802
            self.reply(200, {"blocks": {}})

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body))
            code, response = route(self.path, body)
            self.reply(code, response)

        def reply(self, code, value):
            raw = json.dumps(value).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def environment(tmp_path, url):
    # No inherited production URL, identity, credential, HOME, or user config.
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path),
            "TMPDIR": str(tmp_path), "AIDUMEM_DATA_DIR": str(tmp_path / "data"), "AIDUMEM_LOG_DIR": str(tmp_path / "logs"),
            "AIDUMEM_ENV_FILE": str(tmp_path / "absent.env"),
            "AIDUMEI_TEST_URL": url, "AIDUMEI_TEST_TOKEN": TOKEN,
            "AIDUMEM_URL": url, "AIDUMEM_API_TOKEN": TOKEN,
            "AIDUMEM_USER_ID": "receipt-test", "AIDUMEI_BANK_ID": "isolated",
            "AIDUMEI_INSTALL_DIR": str(ROOT), "AIDUMEI_DISTILL_TIMEOUT": "2"}


def run_hook(name, payload, env, *args):
    return subprocess.run(["bash", str(ROOT / "integrations" / name), *args],
                          input=json.dumps(payload), text=True, capture_output=True,
                          env=env, cwd=env["HOME"], timeout=8)


def json_receipts(text):
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def wait_for_receipts(path, result):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        text = path.read_text() if path.exists() else ""
        rows = json_receipts(text)
        if any(row.get("result") == result for row in rows):
            return text, rows
        time.sleep(.05)
    raise AssertionError(f"receipt {result} not found")


def assert_private(rows, text, session=SESSION):
    assert rows
    for row in rows:
        assert datetime.fromisoformat(row["ts"]).tzinfo == timezone.utc
        assert row["hook"] in ("ingest", "distill", "inject")
        assert row["phase"]
        assert row.get("session_hash") == hashlib.sha256(session.encode()).hexdigest()
    for secret in (PRIVATE, SESSION, TOKEN, "evil-server-field"):
        assert secret not in text


@pytest.mark.parametrize("code,response,expected", [
    (200, {"status": "ok", "action": "direct"}, "confirmed"),
    (200, {"status": "ok"}, "unconfirmed"),
    (200, {"status": "ok", "action": "gated", "results": []}, "gated"),
    (200, {"status": "ok", "action": "deferred_distillation"}, "local_stored"),
    (200, {"status": "accepted", "durable": False, "action": "coalesce_buffered"}, "pending"),
    (200, {"status": "ok", "durable": False}, "pending"),
    (202, {"status": "ok"}, "pending"),
    (200, {"status": "accepted", "job_id": "evil-server-field"}, "pending"),
    (200, {"status": "coalesce_buffered"}, "pending"),
    (200, {"status": "evil-server-field", "detail": PRIVATE}, "unconfirmed"),
    (400, {"status": "error", "detail": PRIVATE}, "add_failed"),
])
def test_ingest_async_receipts_are_private_and_truthful(tmp_path, code, response, expected):
    transcript = tmp_path / "turn.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {
        "role": "user", "content": PRIVATE}}) + "\n")
    with service(lambda _p, _b: (code, response)) as (url, calls):
        run = run_hook("claude-code/aidumem-cc-ingest.sh", {
            "session_id": SESSION, "transcript_path": str(transcript)}, environment(tmp_path, url))
        text, rows = wait_for_receipts(tmp_path / "logs/aidumem-cc-ingest.log", expected)
    assert run.returncode == 0 and not run.stdout and not run.stderr
    assert len(calls) == 1 and calls[0][1]["messages"][0]["content"] == PRIVATE
    assert [x["result"] for x in rows] == ["started", expected]
    assert len({x["request_hash"] for x in rows}) == 1
    assert_private(rows, text, "cc-" + SESSION)


def test_ingest_explicit_directory_skip_has_receipt(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    with service(lambda _p, _b: (200, {"status": "ok"})) as (url, calls):
        env = environment(tmp_path, url)
        env.pop("AIDUMEI_TEST_URL")  # Production-style allowlist, but URL remains the local stub.
        env["AIDUMEI_CC_ALLOW_DIRS"] = str(allowed)
        run = run_hook("claude-code/aidumem-cc-ingest.sh", {
            "session_id": SESSION, "cwd": str(tmp_path)}, env)
        text, rows = wait_for_receipts(tmp_path / "logs/aidumem-cc-ingest.log", "skip_dir_not_allowed")
    assert run.returncode == 0 and not calls
    assert_private(rows, text, "cc-" + SESSION)


@pytest.mark.parametrize("verdict,expected", [("found", "found"), ("not_found", "not_found"),
                                             ("degraded", "degraded"), (None, "unknown"),
                                             ("evil-server-field", "unknown")])
def test_recall_receipt_never_invents_verdict_or_leaks_content(tmp_path, verdict, expected):
    response = {"results": [{"memory": PRIVATE}]}
    if verdict is not None:
        response["recall_verdict"] = verdict
    with service(lambda _p, _b: (200, response)) as (url, calls):
        run = run_hook("claude-code/aidumem-cc-inject.sh", {
            "session_id": SESSION, "prompt": PRIVATE}, environment(tmp_path, url))
        text, rows = wait_for_receipts(tmp_path / "logs/aidumem-cc-inject.log", expected)
    assert run.returncode == 0 and not run.stderr and PRIVATE in run.stdout
    assert len(calls) == 1
    assert_private(rows, text, "cc-" + SESSION)


@pytest.mark.parametrize("reason,expected", [("too_short", "too_short"), ("throttled", "throttled"), ("unchanged", "unchanged"),
                                            ("evil-server-field" + PRIVATE, "other")])
def test_distill_skips_and_trigger_have_private_correlation(tmp_path, reason, expected):
    with service(lambda _p, _b: (200, {"status": "skipped", "reason": reason})) as (url, calls):
        env = environment(tmp_path, url)
        env["AIDUMEI_DISTILL_FOREGROUND"] = "1"
        run = run_hook("aidumem-distill.sh", {"session_id": SESSION}, env)
    text = (tmp_path / "logs/aidumem-distill.log").read_text() + run.stderr
    rows = json_receipts(text)
    assert run.returncode == 0 and run.stdout.strip() == "{}" and len(calls) == 1
    assert any(r["phase"] == "trigger" and r["result"] == "received" for r in rows)
    assert rows[-1]["result"] == "skipped" and rows[-1]["reason"] == expected
    assert_private(rows, text)


@pytest.mark.parametrize("code,response,expected", [
    (200, {"status": "ok", "action": "direct"}, "confirmed"),
    (200, {"status": "ok"}, "unconfirmed"),
    (200, {"status": "ok", "action": "gated", "results": []}, "gated"),
    (200, {"status": "ok", "action": "deferred_distillation"}, "local_stored"),
    (200, {"status": "accepted", "durable": False, "action": "coalesce_buffered"}, "pending"), (202, {"status": "ok"}, "pending"),
    (200, {"status": "accepted", "job_id": "evil-server-field"}, "pending"),
    (200, {"status": "ok", "durable": False}, "pending"),
    (200, {"status": "coalesce_buffered"}, "pending"),
    (200, {"status": "evil-server-field"}, "unconfirmed"),
    (409, {"detail": PRIVATE}, "pending_or_conflict"),
])
def test_distill_add_status_cannot_claim_pending_is_stored(tmp_path, code, response, expected):
    def route(path, _body):
        if path.startswith("/session/distill"):
            return 200, {"status": "ok", "summary": PRIVATE, "mode": "evil-server-field",
                         "source_count": 3, "source_fingerprint": "test-generation"}
        return code, response
    with service(route) as (url, calls):
        env = environment(tmp_path, url)
        env["AIDUMEI_DISTILL_FOREGROUND"] = "1"
        run = run_hook("aidumem-distill.sh", {"session_id": SESSION}, env)
    text = (tmp_path / "logs/aidumem-distill.log").read_text() + run.stderr
    rows = json_receipts(text)
    assert run.returncode == 0 and len(calls) == 2 and run.stdout.strip() == "{}"
    assert rows[-1]["result"] == expected
    assert_private(rows, text)


def test_distill_busy_is_logged_with_session_hash(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    checksum = subprocess.check_output(["cksum"], input=SESSION.encode()).decode().split()[0]
    lock_path = logs / f"aidumem-distill-{checksum}.lock"
    with service(lambda _p, _b: (200, {"status": "skipped", "reason": "unchanged"})) as (url, calls):
        env = environment(tmp_path, url)
        if shutil.which("flock"):
            ready = tmp_path / "lock-ready"
            holder = subprocess.Popen(
                ["flock", "-x", str(lock_path), "sh", "-c", 'touch "$1"; read -r release', "sh", str(ready)],
                stdin=subprocess.PIPE, env=env,
            )
            try:
                deadline = time.monotonic() + 3
                while not ready.is_file() and holder.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert ready.is_file()
                run = run_hook("aidumem-distill.sh", {}, env, "--background-run", SESSION, "")
            finally:
                holder.communicate(input=b"release\n", timeout=3)
            expected = "busy"
            assert not calls
        else:
            run = run_hook("aidumem-distill.sh", {}, env, "--background-run", SESSION, "")
            expected = "skipped"
            assert len(calls) == 1
    text, rows = wait_for_receipts(logs / "aidumem-distill.log", expected)
    assert run.returncode == 0
    assert_private(rows, text)

def test_distill_selftest_redacts_invalid_response(tmp_path):
    with service(lambda *_: (200, {"status": PRIVATE, "detail": PRIVATE})) as (url, _):
        run = run_hook("aidumem-distill.sh", {}, environment(tmp_path, url), "--selftest")
    assert run.returncode == 6
    assert "unexpected_response" in run.stderr
    assert PRIVATE not in run.stdout + run.stderr


def test_recall_malformed_results_has_one_terminal(tmp_path):
    with service(lambda *_: (200, {"recall_verdict": "found", "results": 42})) as (url, _):
        run_hook("claude-code/aidumem-cc-inject.sh", {"session_id": SESSION, "prompt": PRIVATE},
                 environment(tmp_path, url))
        text, rows = wait_for_receipts(tmp_path / "logs/aidumem-cc-inject.log", "request_failed")
    assert len(rows) == 1
    assert_private(rows, text, "cc-" + SESSION)


def test_correlate_cc_wrappers_and_private_modes(tmp_path):
    sid = "s" * 256
    def route(path, _body):
        if path.startswith("/search"):
            return 200, {"results": [], "recall_verdict": "degraded", "degraded": [PRIVATE]}
        if path.startswith("/session/distill"):
            return 200, {"status": "skipped", "reason": "unchanged"}
        return 200, {"status": "accepted", "durable": False, "action": "coalesce_buffered"}
    with service(route) as (url, _):
        env = environment(tmp_path, url)
        transcript = tmp_path / "turn.jsonl"
        transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": PRIVATE}}))
        payload = {"session_id": sid, "prompt": PRIVATE, "transcript_path": str(transcript)}
        old = os.umask(0o022)
        try:
            for name, result, leaf in (("ingest", "pending", "cc-ingest"), ("inject", "degraded", "cc-inject"),
                                       ("distill", "skipped", "distill")):
                run = run_hook(f"claude-code/aidumem-cc-{name}.sh", payload, env)
                if name == "inject":
                    assert PRIVATE not in run.stdout and "检索降级" in run.stdout
                path = tmp_path / "logs" / f"aidumem-{leaf}.log"
                text, rows = wait_for_receipts(path, result)
                assert_private(rows, text, "cc-" + sid)
                assert path.stat().st_mode & 0o777 == 0o600
        finally:
            os.umask(old)


def test_existing_log_rotation_and_unsafe_targets(tmp_path, monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("hook_receipts", ROOT / "integrations/hook_receipts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("AIDUMEM_LOG_DIR", str(tmp_path))
    log = tmp_path / "aidumem-cc-inject.log"
    log.write_bytes(b" " * (2 * 1024 * 1024))
    log.chmod(0o644)
    mod.receipt("inject", "search", "unknown", SESSION)
    assert log.stat().st_mode & 0o777 == 0o600
    assert log.with_suffix(".log.1").stat().st_mode & 0o777 == 0o600
    log.unlink()
    target = tmp_path / "unrelated"
    target.write_text("untouched")
    log.symlink_to(target)
    mod.receipt("inject", "search", "unknown", SESSION)
    assert target.read_text() == "untouched"
    assert capsys.readouterr().err.strip() == "[aidumem] receipt_unavailable"

    # A blocked log rotator must not hold up the synchronous recall hook.
    attempts = []
    def contended(*_args):
        attempts.append(True)
        raise BlockingIOError
    import fcntl
    monkeypatch.setattr(fcntl, "flock", contended)
    started = time.monotonic()
    mod.receipt("inject", "search", "unknown", SESSION)
    assert attempts and time.monotonic() - started < 1
    assert capsys.readouterr().err.strip() == "[aidumem] receipt_unavailable"
