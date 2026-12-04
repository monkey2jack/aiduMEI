"""Probe provenance stays out of default recall, facts and distillation."""
import json

import pytest


def test_recall_filters_probes_without_discarding_short_facts():
    from ducky.write_policy import filter_recall_candidates
    rows = [
        {"id": "test", "memory": "The birthday is April 12", "metadata": {"provenance": "test"}},
        {"id": "noise", "memory": "x"},
        {"id": "ack", "memory": "\u597d\u7684"},
        {"id": "truth", "memory": "\u5317\u4eac"},
        {"id": "engineering", "memory": "\u9879\u76ee\u7684\u6d4b\u8bd5\u7b56\u7565\u4f7f\u7528\u9694\u79bb\u73af\u5883"},
        {"id": "prefix", "memory": "\u597d\u7ed3\u679c"},
    ]
    assert [r["id"] for r in filter_recall_candidates(rows)] == ["truth", "engineering", "prefix"]
    assert [r["id"] for r in filter_recall_candidates(rows, include_test=True)] == [
        "test", "truth", "engineering", "prefix"]


def test_explicit_markers_stamp_test_provenance(monkeypatch):
    from ducky.write_policy import enrich_metadata, recall_exclusion_reason
    monkeypatch.setenv("AIDUMEI_WRITE_POLICY", "shadow")
    marker = "\u6211\u5728\u6d4b\u8bd5(core-memory \u81ea\u52a8\u6c89\u6dc0\u9a8c\u8bc1)"
    md = enrich_metadata(marker, "user", {})
    assert md["provenance"] == "test" and md["recall_excluded"] == "test"
    assert recall_exclusion_reason("Project testing uses isolated instances") == ""
    assert recall_exclusion_reason("\u7981\u6b62") == ""


def test_native_keeps_probe_raw_but_does_not_derive_facts(tmp_path, monkeypatch):
    from ducky.memory_kernel.impl_native import NativeMemory
    monkeypatch.setenv("AIDUMEI_WRITE_POLICY", "shadow")
    mem = NativeMemory(path=str(tmp_path / "native.db"), derive_facts=True)
    try:
        text = "\u6211\u7684\u6d4b\u8bd5\u57ce\u5e02\u662f\u4e0a\u6d77"
        mid = mem.add(text, user_id="u", metadata={"provenance": "test"})["results"][0]["id"]
        assert mem.get(mid)["memory"] == text
        assert mem.get(mid)["metadata"]["provenance"] == "test"
        assert mem.conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 0
        mem.add("\u6211\u7684\u6d4b\u8bd5\u57ce\u5e02\u662f\u5317\u4eac", user_id="u")
        assert mem.conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 1
    finally:
        mem.conn.close()


def test_raw_probe_metadata_survives_and_is_not_distilled(tmp_path, monkeypatch):
    import ducky.utils as utils
    from ducky.verbatim_vault import store_verbatim, verbatim_search
    from ducky.session_distill import collect_session_memories
    monkeypatch.setattr(utils, "FACTS_DB", str(tmp_path / "facts.db"))
    monkeypatch.setattr(utils, "TEXT_FTS_DB", str(tmp_path / "text.db"))
    md = {"session_id": "session-one", "provenance": "test"}
    assert store_verbatim("u", "probe birthday April 12", md)["stored"] == 1
    for index in range(3):
        assert store_verbatim("u", f"real project decision {index}", {"session_id": "session-one"})["stored"] == 1
    rows = verbatim_search("probe birthday", "u")
    assert rows and rows[0]["metadata"]["provenance"] == "test"
    collected = collect_session_memories("session-one", user_id="u", bank_id="default")
    assert len(collected) == 3 and all("probe" not in row["text"] for row in collected)
    conn = utils.get_facts_conn()
    try:
        assert conn.execute("SELECT COUNT(*) FROM verbatim_turns").fetchone()[0] == 4
        policy = conn.execute("SELECT recall_policy FROM verbatim_turns WHERE content=?",
                              ("probe birthday April 12",)).fetchone()[0]
        assert json.loads(policy)["provenance"] == "test"
    finally:
        conn.close()


def test_test_only_session_cannot_reenter_via_sidecar(tmp_path, monkeypatch):
    import ducky.utils as utils
    import ducky.session_distill as distill
    from ducky.verbatim_vault import store_verbatim
    monkeypatch.setattr(utils, "FACTS_DB", str(tmp_path / "facts.db"))
    monkeypatch.setattr(utils, "TEXT_FTS_DB", str(tmp_path / "text.db"))
    store_verbatim("u", "ordinary-looking probe", {"session_id": "probe", "provenance": "test"})
    monkeypatch.setattr(distill, "_collect_sidecar_refs", lambda *a: pytest.fail("excluded source reused"))
    assert distill.collect_session_memories("probe", user_id="u", bank_id="default") == []


def test_core_autosink_rejects_test_summary_before_touching_blocks(monkeypatch):
    import ducky.core_memory as core
    monkeypatch.setattr(core, "get_block", lambda *a, **k: pytest.fail("test summary reached core memory"))
    assert core.autosink_from_distill("[test-memory] The birthday is April 12")["reason"] == "excluded_source"


def test_debug_test_option_cannot_seed_normal_search_cache():
    from ducky.search_cache import make_key
    args = dict(user_id="u", bank_id="b", caller="u", query="birthday", limit=3,
                before="", after="", session_id="")
    assert make_key(**args, include_test=True) != make_key(**args, include_test=False)
