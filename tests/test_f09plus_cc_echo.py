"""CC reads share the origin session used by writes, including native rows."""
import http.server
import json
import os
from pathlib import Path
import subprocess
import threading

import pytest


@pytest.mark.parametrize("session,prefix,expected", [
    ("one", "cc-", "cc-one"), ("cc-one", "cc-", "cc-one"),
    ("one", "", "one"), ("", "cc-", ""),
])
def test_cc_hook_sends_session_to_search(tmp_path, session, prefix, expected):
    calls = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):  # noqa: N802
            self.reply({"blocks": {}})

        def do_POST(self):  # noqa: N802
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.reply({"results": []})

        def reply(self, obj):
            raw = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    hook = Path(__file__).resolve().parents[1] / "integrations/claude-code/aidumem-cc-inject.sh"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AIDUMEM_", "AIDUMEI_"))}
    env.update(HOME=str(tmp_path), TMPDIR=str(tmp_path), AIDUMEM_ENV_FILE=str(tmp_path / "absent.env"),
               AIDUMEI_TEST_URL=f"http://127.0.0.1:{server.server_port}", AIDUMEM_USER_ID="cc-user",
               AIDUMEI_CC_SESSION_PREFIX=prefix)
    try:
        completed = subprocess.run(["bash", str(hook)], env=env, cwd=tmp_path,
                                   input=json.dumps({"prompt": "my project plan", "session_id": session}),
                                   capture_output=True, text=True, timeout=10)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
    assert completed.returncode == 0
    assert len(calls) == 1
    assert calls[0]["session_id"] == expected


def test_native_session_filters_without_sidecar_and_respects_scope(monkeypatch):
    from ducky.scoring import _load_echo_refs, _drop_echo
    import ducky.utils as utils
    monkeypatch.setattr(utils, "get_facts_conn", lambda: (_ for _ in ()).throw(OSError("no sidecar")))
    own = {"id": "own", "session_id": "cc-one", "user_id": "u", "metadata": {"bank_id": "b"}}
    other = {"id": "other", "session_id": "cc-one", "user_id": "other", "metadata": {"bank_id": "b"}}
    bank = {"id": "bank", "session_id": "cc-one", "user_id": "u", "metadata": {"bank_id": "other"}}
    older = {"id": "older", "session_id": "cc-two", "user_id": "u", "metadata": {"bank_id": "b"}}
    rows = [own, other, bank, older]
    refs = _load_echo_refs(rows, "cc-one", "u", "b")
    assert refs == {"own"}
    assert [r["id"] for r in _drop_echo(rows, refs)] == ["other", "bank", "older"]
    assert _load_echo_refs(rows, "", "u", "b") == set()


def test_echo_logs_never_contain_memory_text(caplog):
    from ducky.scoring import _drop_echo
    with caplog.at_level("INFO", logger="aiduMEM.scoring"):
        assert _drop_echo([{"id": "one", "memory": "private-original-prompt"}], {"one"}) == []
    assert "private-original-prompt" not in caplog.text
