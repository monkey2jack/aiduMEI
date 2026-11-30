"""Synthetic bridge grammar, API storage boundary, replay and seal contracts."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from ducky import pi_envelope

CASES = json.loads(Path(__file__).with_name("fixtures").joinpath("pi_bridge_envelopes.json").read_text())
WRAPPED = next(item for item in CASES if item["name"] == "complete envelope")
PURE = next(item for item in CASES if item["name"] == "pure empty envelope")
NESTED = next(item for item in CASES if item["name"] == "literal nested envelope")


@pytest.mark.parametrize("case", CASES, ids=[item["name"] for item in CASES])
def test_shared_bridge_grammar(case):
    assert pi_envelope.unwrap_bridge_envelope(case["input"]) == (case["expected"], case["recognized"])


def test_source_boundary_and_assistant_examples_are_preserved():
    messages = [{"role": "user", "content": WRAPPED["input"]}]
    for source in ("pi-tool", "shell-ingest", "manual", ""):
        assert pi_envelope.clean_pi_messages(messages, {"source": source}) == (messages, False)
    assistant = [{"role": "assistant", "content": WRAPPED["input"]}]
    assert pi_envelope.clean_pi_messages(assistant, {"source": "pi-ingest"}) == (assistant, False)
    # The once-unwrapped nested body is intentional user data, not a second shell.
    literal = [{"role": "user", "content": NESTED["expected"]}]
    assert pi_envelope.clean_pi_messages(literal, {"source": "pi-ingest", "pi_envelope_policy": "aiduCAT-v1"}) == (literal, False)


@pytest.fixture()
def api_rig(tmp_path, monkeypatch):
    monkeypatch.setenv("AIDUMEM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AIDUMEM_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("AIDUMEI_RATE_ADD_PER_MIN", "0")
    monkeypatch.setenv("AIDUMEI_RATE_ADD_GLOBAL_PER_MIN", "0")
    import ducky.hot.add as route
    import ducky.add_speed as speed
    monkeypatch.setattr(route, "get_memory", lambda: object())
    monkeypatch.setattr(speed, "patch_llm_for_speed", lambda _mem: None)
    monkeypatch.setattr(route, "_write_mode", lambda: "local")
    monkeypatch.setattr(route, "_native_kernel", lambda: False)
    calls = []
    monkeypatch.setattr(route, "_store_ingress", lambda *args: calls.append(deepcopy(args)))
    app = FastAPI()
    route.register_add_routes(app)
    return TestClient(app), calls


def request(text, source="pi-ingest", **extra):
    return {"messages": [{"role": "user", "content": text}], "user_id": "envelope-u",
            "bank_id": "default", "infer": False, "metadata": {"source": source}, **extra}


def test_api_unwraps_before_any_storage_and_retains_old_wire_replay(api_rig, monkeypatch):
    client, calls = api_rig
    body = request(WRAPPED["input"], idempotency_key="envelope-lost-ack")
    original = deepcopy(body)
    first = client.post("/add", json=body)
    assert first.status_code == 200, first.text
    assert calls[0][2][0]["content"] == WRAPPED["expected"]
    assert calls[0][3]["pi_envelope_policy"] == "aiduCAT-v1"
    assert body == original
    # Once committed, replay must precede a new parser/storage decision.
    monkeypatch.setattr(pi_envelope, "clean_pi_messages", lambda *_a: (_ for _ in ()).throw(AssertionError("reparsed committed wire")))
    second = client.post("/add", json=body)
    assert second.status_code == 200, second.text
    assert second.json()["idempotency_replayed"] is True
    assert len(calls) == 1
    changed = {**body, "messages": [{"role": "user", "content": WRAPPED["expected"]}]}
    assert client.post("/add", json=changed).status_code == 409


def test_api_pure_shell_is_rejected_without_storage_or_pending_retry(api_rig):
    client, calls = api_rig
    body = request(PURE["input"], idempotency_key="empty-envelope")
    for _ in range(2):
        response = client.post("/add", json=body)
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["reason"] == "pi_bridge_envelope_only"
    assert calls == []


def test_committed_premaintenance_pure_shell_replays_its_existing_receipt(api_rig, monkeypatch):
    client, calls = api_rig
    body = request(PURE["input"], idempotency_key="old-empty-committed")
    original = pi_envelope.clean_pi_messages
    monkeypatch.setattr(pi_envelope, "clean_pi_messages", lambda messages, _md: (messages, False))
    first = client.post("/add", json=body)
    assert first.status_code == 200, first.text
    monkeypatch.setattr(pi_envelope, "clean_pi_messages", original)
    second = client.post("/add", json=body)
    assert second.status_code == 200, second.text
    assert second.json()["idempotency_replayed"] is True
    assert len(calls) == 1


@pytest.mark.parametrize("tampered", [False, True])
def test_summary_seal_is_verified_on_original_bytes_before_unwrap(api_rig, tampered):
    from ducky import distill_seal
    client, calls = api_rig
    text = WRAPPED["input"]
    md = {"source": "pi-distill", "kind": "session_distill", "lane": "distill",
          "_origin_agent": "session-distill", "distill_mode": "fallback",
          "distill_source_fingerprint": "synthetic-fingerprint"}
    md["distill_seal"] = distill_seal.seal(text, "envelope-u", "default", md)
    if tampered:
        text = text.replace("Keep Chinese", "Altered Chinese")
    response = client.post("/add", json={**request(text), "metadata": md})
    assert response.status_code == 200, response.text
    stored = calls[0]
    assert stored[2][0]["content"] == pi_envelope.unwrap_bridge_envelope(text)[0]
    assert "distill_seal" not in stored[3]
    if tampered:
        assert "kind" not in stored[3]
        assert stored[3]["basis"] == "caller_declared:unsigned_summary"
    else:
        assert stored[3]["kind"] == "session_distill"
        assert stored[3]["lane"] == "distill"
