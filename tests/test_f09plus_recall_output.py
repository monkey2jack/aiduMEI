"""Duplicate output slots are reusable without losing fact boundaries or sources."""
from copy import deepcopy

import pytest

from ducky.recall_output import fold_recall_candidates


def test_complete_duplicate_folds_before_budget_and_keeps_sources_without_mutation():
    rows = [
        {"id": "best", "memory": "Project uses a local database", "score": .95,
         "created_at": "2026-11-29", "metadata": {"source_ref": "turn:1"}},
        {"id": "copy", "memory": " Project uses a local database\n", "score": .9,
         "created_at": "2026-11-30", "metadata": {"source_ref": "turn:2"}},
        {"id": "distinct", "memory": "Backups are archived before maintenance", "score": .8},
    ]
    original = deepcopy(rows)
    result = fold_recall_candidates(rows, user_id="u", bank_id="b")[:2]
    assert [row["id"] for row in result] == ["best", "distinct"]
    assert result[0]["score"] == .95 and result[0]["memory"] == rows[0]["memory"]
    folded = result[0]["_duplicate_fold"]
    assert folded["method"] == "full_text" and folded["candidate_count"] == 2
    assert [source["id"] for source in folded["sources"]] == ["best", "copy"]
    assert [source["metadata"]["source_ref"] for source in folded["sources"]] == ["turn:1", "turn:2"]
    assert [source["created_at"] for source in folded["sources"]] == ["2026-11-29", "2026-11-30"]
    assert rows == original
    assert fold_recall_candidates(result, user_id="u", bank_id="b") == result


@pytest.mark.parametrize("second", [
    "Shared inspection record " * 10 + "deployment is forbidden",
    "Shared inspection record " * 10 + "deployment is permitted on 2026-12-01",
    "Shared inspection record " * 10 + "deployment is permitted for f0.9++",
    "Shared inspection record " * 10 + "deployment is permitted for 2 nodes",
])
def test_shared_prefix_never_proves_equivalence(second):
    first = "Shared inspection record " * 10 + "deployment is permitted"
    rows = [{"id": "a", "memory": first}, {"id": "b", "memory": second}]
    assert fold_recall_candidates(rows) == rows


@pytest.mark.parametrize("field,first,second", [
    ("date", "2026-11-29", "2026-11-30"),
    ("as_of", "2026-11-29", "2026-11-30"),
    ("version", "f0.9+", "f0.9++"),
    ("scope", "scope-alpha", "scope-beta"),
    ("provenance", "direct", "test"),
    ("epistemic_mode", "direct", "inferred"),
    ("memory_type", "FACTS", "VERBATIM"),
    ("timestamp", "2026-11-29T10:00:00", "2026-11-30T10:00:00"),
    ("unknown_fact_boundary", "scope-alpha", "scope-beta"),
])
def test_explicit_fact_metadata_boundaries_are_preserved(field, first, second):
    rows = [{"id": "a", "memory": "The service is healthy", "metadata": {field: first}},
            {"id": "b", "memory": "The service is healthy", "metadata": {field: second}}]
    assert fold_recall_candidates(rows) == rows


@pytest.mark.parametrize("field", ["user_id", "bank_id"])
@pytest.mark.parametrize("in_metadata", [False, True])
def test_explicit_scope_boundaries_are_preserved(field, in_metadata):
    rows = [{"id": "a", "memory": "The service is healthy"},
            {"id": "b", "memory": "The service is healthy"}]
    for row, value in zip(rows, ("one", "two")):
        (row.setdefault("metadata", {}) if in_metadata else row)[field] = value
    assert fold_recall_candidates(rows, user_id="request-user", bank_id="request-bank") == rows


def test_request_scope_can_supply_missing_scope_but_conflicts_stay_separate():
    rows = [{"id": "a", "memory": "The service is healthy"},
            {"id": "b", "memory": "The service is healthy", "user_id": "u", "bank_id": "b"},
            {"id": "c", "memory": "The service is healthy", "user_id": "u", "bank_id": "b",
             "metadata": {"user_id": "other"}}]
    result = fold_recall_candidates(rows, user_id="u", bank_id="b")
    assert [row["id"] for row in result] == ["a", "c"]
    assert result[0]["_duplicate_fold"]["candidate_count"] == 2


def test_empty_bodies_case_punctuation_and_internal_whitespace_stay_independent():
    texts = ["", "", " ", "Value is AbC", "Value is abc", "Value is abc.",
             'value = "a b"', 'value = "a  b"', "if ready:\n run()", "if ready: run()"]
    rows = [{"id": str(index), "memory": text} for index, text in enumerate(texts)]
    assert fold_recall_candidates(rows) == rows


def test_folded_provenance_uses_only_authorized_rows_and_scalar_source_fields():
    rows = [
        {"id": "u-a", "memory": "The service is healthy", "user_id": "u",
         "metadata": {"source_ref": "turn:1", "private_note": "same private context",
                      "source": {"raw_metadata": "must not expand"}}},
        {"id": "u-b", "memory": "The service is healthy", "user_id": "u",
         "metadata": {"source_ref": "turn:2", "private_note": "same private context",
                      "source": {"raw_metadata": "must not expand"}}},
        {"id": "other", "memory": "The service is healthy", "user_id": "other",
         "metadata": {"source_ref": "another-scope", "private_note": "same private context",
                      "source": {"raw_metadata": "must not expand"}}},
    ]
    result = fold_recall_candidates(rows, user_id="u", bank_id="b")
    assert [row["id"] for row in result] == ["u-a", "other"]
    sources = result[0]["_duplicate_fold"]["sources"]
    assert [source["id"] for source in sources] == ["u-a", "u-b"]
    assert all(source["user_id"] == "u" for source in sources)
    assert [source["metadata"] for source in sources] == [{"source_ref": "turn:1"}, {"source_ref": "turn:2"}]


def test_large_duplicate_pool_indexes_each_source_once(monkeypatch):
    from ducky import recall_output
    original = recall_output._json_key
    calls = []

    def counted(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(recall_output, "_json_key", counted)
    rows = [{"id": str(index), "memory": "The same complete maintenance fact"} for index in range(300)]
    result = fold_recall_candidates(rows, user_id="u", bank_id="b")
    assert len(result) == 1 and result[0]["_duplicate_fold"]["candidate_count"] == 300
    assert len(result[0]["_duplicate_fold"]["sources"]) == 300
    assert len(calls) <= 4 * len(rows)


@pytest.mark.parametrize("counter", [True, -7, 10**50, "999999", [], {"count": 2}, None])
def test_preseeded_fold_is_sanitized_and_count_is_derived_even_for_one_row(counter):
    row = {"id": "allowed-a", "memory": "The same complete fact", "user_id": "u",
           "bank_id": "b", "_duplicate_fold": {
               "method": "full_text", "candidate_count": counter,
               "private_note": "must not survive", "sources": [
                   {"id": "allowed-b", "user_id": "u", "bank_id": "b",
                    "memory": "private body", "content": "private content",
                    "private_note": "private top metadata",
                    "metadata": {"source_ref": "turn:2", "user_id": "u", "bank_id": "b",
                                 "private_note": "private nested metadata",
                                 "memory": "nested private body", "source": {"raw": "private"}}},
                   {"id": "foreign-user", "user_id": "other", "metadata": {"private_note": "private"}},
                   {"id": "foreign-bank", "bank_id": "other"},
                   {"id": "nested-foreign-user", "metadata": {"user_id": "other"}},
                   {"id": "nested-foreign-bank", "metadata": {"bank_id": "other"}},
                   {"id": "conflicting-user", "user_id": "u", "metadata": {"user_id": "other"}},
                   {"id": "conflicting-bank", "bank_id": "b", "metadata": {"bank_id": "other"}},
                   {"private_note": "no permitted reference"}, "invalid", None,
               ]}}
    original = deepcopy(row)
    result = fold_recall_candidates([row], user_id="u", bank_id="b")
    assert result[0]["_duplicate_fold"] == {
        "method": "full_text", "candidate_count": 2, "sources": [
            {"id": "allowed-a", "user_id": "u", "bank_id": "b"},
            {"id": "allowed-b", "user_id": "u", "bank_id": "b",
             "metadata": {"source_ref": "turn:2", "user_id": "u", "bank_id": "b"}},
        ]}
    assert row == original
    assert fold_recall_candidates(result, user_id="u", bank_id="b") == result


@pytest.mark.parametrize("fold", [None, [], "invalid", {},
                                     {"method": "other", "sources": [{"id": "untrusted"}]},
                                     {"method": "full_text", "sources": {"id": "untrusted"}}])
def test_malformed_preseeded_fold_cannot_forward_arbitrary_fields(fold):
    row = {"id": "a", "memory": "The same complete fact", "_duplicate_fold": fold}
    result = fold_recall_candidates([row], user_id="u", bank_id="b")
    assert result[0]["_duplicate_fold"] == {
        "method": "full_text", "candidate_count": 1, "sources": [{"id": "a"}]}


def test_outer_candidate_scope_cannot_authorize_foreign_preseeded_sources():
    row = {"id": "foreign-a", "memory": "The same complete fact", "user_id": "other",
           "bank_id": "other-bank", "_duplicate_fold": {
               "method": "full_text", "candidate_count": 999999,
               "sources": [{"id": "foreign-b", "user_id": "other", "bank_id": "other-bank"}]}}
    result = fold_recall_candidates([row], user_id="u", bank_id="b")
    assert result[0]["_duplicate_fold"] == {
        "method": "full_text", "candidate_count": 1, "sources": [{"unavailable": True}]}


def test_same_scope_folded_sources_refold_without_duplicate_counts_or_mutation():
    initial = [
        {"id": "a", "memory": "The same complete fact", "user_id": "u", "bank_id": "b"},
        {"id": "b", "memory": "The same complete fact", "metadata": {"source_ref": "turn:2"}},
    ]
    first = fold_recall_candidates(initial, user_id="u", bank_id="b")
    repeated = deepcopy(first[0])
    repeated["source_type"] = "advisory-annotation"
    repeated["_duplicate_fold"]["sources"][0].pop("user_id")
    repeated["_duplicate_fold"]["sources"][0].pop("bank_id")
    original = deepcopy(repeated)
    annotated_copy = dict(initial[1], source_type="advisory-annotation")
    result = fold_recall_candidates([repeated, annotated_copy], user_id="u", bank_id="b")
    assert len(result) == 1
    assert result[0]["_duplicate_fold"]["candidate_count"] == 2
    assert [source["id"] for source in result[0]["_duplicate_fold"]["sources"]] == ["a", "b"]
    assert result[0]["_duplicate_fold"]["sources"][0] == {
        "id": "a", "user_id": "u", "bank_id": "b", "source_type": "advisory-annotation"}
    assert repeated == original
    assert fold_recall_candidates(result, user_id="u", bank_id="b") == result


def test_funnel_preserves_ignition_priority_and_folded_provenance():
    from ducky.recall_funnel import _dedup_candidates
    ignited = [{"id": "ignited", "memory": "The service is healthy"}]
    remaining = [{"id": "copy", "memory": "The service is healthy"},
                 {"id": "other", "memory": "Backups exist"}]
    chosen, spare, stage = _dedup_candidates(ignited, remaining, user_id="u", bank_id="b")
    assert [row["id"] for row in chosen] == ["ignited"]
    assert [row["id"] for row in spare] == ["other"]
    assert stage["dropped"] == 1
    assert [source["id"] for source in chosen[0]["_duplicate_fold"]["sources"]] == ["ignited", "copy"]


def test_scoring_fills_budget_from_existing_pool_before_mmr(monkeypatch):
    from ducky import decision, scoring
    rows = [{"id": "a", "memory": "The service is healthy", "score": .9},
            {"id": "b", "memory": "The service is healthy", "score": .85},
            {"id": "c", "memory": "Backups exist for the service", "score": .8}]

    def score(_query, item, **_kwargs):
        return dict(item, _hybrid_score=item["score"]), False

    monkeypatch.setenv("AIDUMEI_MMR_ENABLED", "0")
    monkeypatch.setattr(scoring, "RECALL_MIN_HYBRID", 0)
    monkeypatch.setattr(scoring, "get_batch_salience_records", lambda *a: {})
    for name in ("_load_type_map", "_load_epi_map", "_load_credit_map"):
        monkeypatch.setattr(scoring, name, lambda *a: {})
    monkeypatch.setattr(scoring, "_score_one_candidate", score)
    monkeypatch.setattr("ducky.mem0_runtime.rerank", lambda *a, **k: [])
    monkeypatch.setattr(scoring, "_apply_rerank", lambda *a: False)
    monkeypatch.setattr(scoring, "_apply_raw_turn_weight", lambda *a: 0)
    monkeypatch.setattr(decision, "filter_evidence", lambda _q, items, *_a: items)
    scoring.reset_gate_telemetry()
    result = scoring.score_and_rank_candidates("service", rows, limit=2, user_id="u", bank_id="b")
    assert [row["id"] for row in result] == ["a", "c"]
    assert scoring.last_gate_telemetry()["output_duplicates_folded"] == 1
    assert result[0]["_duplicate_fold"]["candidate_count"] == 2


@pytest.fixture()
def recall_app(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ducky import decision, memory_workspace, search_cache
    from ducky.hot import search

    state = {"path": "hybrid", "calls": 0, "top_k": None, "rows": [
        {"id": "a", "memory": "The service is healthy", "score": .9},
        {"id": "b", "memory": "The service is healthy", "score": .85},
        {"id": "c", "memory": "Backups exist for the service", "score": .8},
    ]}

    class Memory:
        def search(self, *_args, **kwargs):
            state["top_k"] = kwargs["top_k"]
            return {"results": deepcopy(state["rows"])}

    def hybrid(*_args, **_kwargs):
        state["calls"] += 1
        if state["path"] == "mem0_degraded":
            raise RuntimeError("synthetic unavailable hybrid")
        return deepcopy(state["rows"])

    monkeypatch.setenv("AIDUMEM_RECALL_SCORE_FLOOR", "0.1")
    monkeypatch.setenv("AIDUMEI_SEARCH_CACHE_TTL_S", "30")
    monkeypatch.setattr(decision, "settings", lambda: {"status": "disabled"})
    monkeypatch.setattr(memory_workspace, "ws_lookup", lambda *a, **k:
                        deepcopy(state["rows"]) if state["path"] == "workspace" else [])
    monkeypatch.setattr(memory_workspace, "ws_feed_from_results", lambda *a, **k: None)
    monkeypatch.setattr(search, "get_memory", lambda: Memory())
    monkeypatch.setattr(search, "lazy_import_hybrid", lambda: hybrid)
    monkeypatch.setattr(search, "ensure_bank_registered", lambda *a: None)
    monkeypatch.setattr(search, "boost_salience_for_results", lambda *a, **k: None)
    monkeypatch.setattr(search, "_annotate_memory_types", lambda *a, **k: None)
    monkeypatch.setattr(search, "_log_search_result", lambda *a: None)
    monkeypatch.setattr(search, "_observe_final_evidence", lambda *a, **k: {"status": "skipped"})
    monkeypatch.setattr(search, "_verbatim_hits", lambda *a: [])
    search_cache.clear()
    app = FastAPI()
    search.register_search_routes(app)
    yield TestClient(app), state
    search_cache.clear()


@pytest.mark.parametrize("path", ["workspace", "hybrid", "mem0_degraded"])
def test_http_paths_refill_and_cache_the_same_folded_response(recall_app, path):
    client, state = recall_app
    state["path"] = path
    request = {"query": "service", "user_id": "fold-owner", "limit": 2}
    response = client.post("/search", json=request)
    assert response.status_code == 200
    first = response.json()
    assert first["status"] == "ok", first
    assert first["_recall_path"] == path
    assert [row["id"] for row in first["results"]] == ["a", "c"]
    assert [source["id"] for source in first["results"][0]["_duplicate_fold"]["sources"]] == ["a", "b"]
    assert len(state["rows"]) == 3 and "_duplicate_fold" not in state["rows"][0]
    if path == "mem0_degraded":
        assert state["top_k"] == 20
    second = client.post("/search", json=request).json()
    assert second["_cache"]["hit"] is True
    assert second["results"] == first["results"]
    assert state["calls"] == (0 if path == "workspace" else 1)
