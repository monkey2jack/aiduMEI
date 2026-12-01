"""Unknown-answer and supplemental-original regressions with fresh evidence."""
import pytest

from ducky import scoring
from ducky.recall_evidence import filter_rerank_relevance, valid_rerank_scores
from ducky.search_candidates import search_candidates
from ducky.verbatim_relevance import rank_originals


@pytest.fixture(autouse=True)
def relevance_defaults(monkeypatch):
    monkeypatch.delenv("AIDUMEI_RERANK_MIN_RELEVANCE", raising=False)


def test_low_relevance_is_removed_before_truncation_and_ignition(monkeypatch):
    import ducky.mem0_runtime as runtime
    monkeypatch.setattr("ducky.mem0_runtime.rerank", lambda *a, **k: [
        {"index": 0, "relevance_score": 0.0057},
        {"index": 1, "relevance_score": 0.9}])
    rows = [{"id": "noise", "score": 0.8, "_hybrid_score": 0.9, "_ignited": True},
            {"id": "answer", "score": 0.5, "_hybrid_score": 0.5}]
    assert scoring._apply_rerank("known fact", rows, 1)
    assert [row["id"] for row in rows] == ["answer"]
    assert scoring.last_gate_telemetry()["rerank_relevance"]["dropped"] == 1

    # Actual ignition must not manufacture the joint dense leader from lexical
    # similarity. Pre-seeded snapshot values are overwritten for every row.
    from ducky.recall_funnel import _apply_ignition, _prepare_scoring_candidates
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    query = "alpha bravo charlie delta"
    def rerank(query, docs, top_n):
        return [{"index": index, "relevance_score": 0.0057 if doc == query else 0.9}
                for index, doc in enumerate(docs)]
    monkeypatch.setattr(runtime, "rerank", rerank)
    rows = [
        {"id": "lexical", "memory": query, "score": 0.65, "_hybrid_score": 0.9,
         "_recall_dense_score": 0.99},
        {"id": "dense", "memory": query + " echo foxtrot golf hotel india juliet kilo lima",
         "score": 0.84, "_hybrid_score": 0.8, "_recall_dense_score": 0.01},
    ]
    ignited, remaining, _ = _apply_ignition(query, rows, True)
    assert [row["id"] for row in ignited] == ["lexical"]
    _prepare_scoring_candidates(ignited + remaining)
    assert [row["score"] for row in rows] == [0.86, 0.84]
    assert [row["_recall_dense_score"] for row in rows] == [0.65, 0.84]
    assert scoring._apply_rerank(query, rows, 2)
    assert [row["id"] for row in rows] == ["dense"]
    assert scoring.last_gate_telemetry()["rerank_relevance"]["conflicts"] == 0
    assert all("_recall_dense_token" not in row and "_recall_dense_score" not in row
               for row in ignited + remaining)

    # Exercise the complete scoring path with its actual ranking/folding code.
    import json
    import ducky.decision as decision
    monkeypatch.setattr(scoring, "get_batch_salience_records", lambda *a: {})
    monkeypatch.setattr(scoring, "_load_type_map", lambda *a: {})
    monkeypatch.setattr(scoring, "_load_epi_map", lambda *a: {})
    monkeypatch.setattr(scoring, "_load_credit_map", lambda *a: {})
    monkeypatch.setattr(decision, "filter_evidence", lambda query, rows, *a: rows)
    for through_funnel in (False, True):
        rows = [
            {"id": "lexical", "memory": query, "score": 0.65,
             "_recall_dense_score": 0.99, "_recall_dense_token": "stored"},
            {"id": "dense", "memory": query + " echo foxtrot golf hotel india juliet kilo lima",
             "score": 0.84, "_recall_dense_score": 0.01, "_recall_dense_token": "stored"},
        ]
        if through_funnel:
            ignited, remaining, _ = _apply_ignition(query, rows, True)
            _prepare_scoring_candidates(ignited + remaining)
        final = scoring.score_and_rank_candidates(query, rows, limit=2)
        assert [row["id"] for row in final] == ["dense"]
        assert all("_recall_dense_token" not in row and "_recall_dense_score" not in row
                   for row in final)
        json.dumps(final)

    # A higher configured floor also applies to the original dense score.
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.7")
    rows = [{"id": "below-floor", "memory": query, "score": 0.65,
             "_hybrid_score": 0.9, "_recall_dense_score": 0.99}]
    ignited, remaining, _ = _apply_ignition(query, rows, True)
    assert len(ignited) == 1
    _prepare_scoring_candidates(ignited + remaining)
    assert rows[0]["score"] == 0.86
    assert rows[0]["_recall_dense_score"] == 0.65
    assert scoring._apply_rerank(query, rows, 1)
    assert rows == []

    # Arbitrary/stored fields cannot spoof a pre-ignition dense score on the
    # direct scorer path. All success/fallback paths also erase credentials.
    rows = [{"memory": query, "score": 0.2, "_hybrid_score": 0.9,
             "_recall_dense_score": 0.99, "_recall_dense_token": "stored"}]
    assert scoring._apply_rerank(query, rows, 1)
    assert rows == []
    for result in ([], RuntimeError("synthetic reranker failure")):
        def rerank(*args, **kwargs):
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(runtime, "rerank", rerank)
        rows = [{"memory": query, "score": 0.65, "_hybrid_score": 0.9}]
        _prepare_scoring_candidates(rows)
        assert not scoring._apply_rerank(query, rows, 1)
        assert "_recall_dense_token" not in rows[0]
        assert "_recall_dense_score" not in rows[0]
        json.dumps(rows)


def test_corroborated_dense_and_lexical_leader_survives_rerank_conflict(monkeypatch):
    import ducky.mem0_runtime as runtime
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    monkeypatch.setenv("AIDUMEI_RERANK_MIN_RELEVANCE", "0.3")
    query = "alpha bravo charlie delta echo foxtrot golf hotel"
    target = "alpha bravo charlie delta: 60 percent"
    assert scoring.calc_token_overlap_score(query, target) == 0.5
    monkeypatch.setattr(runtime, "rerank", lambda *a, **k: [
        {"index": 0, "relevance_score": 0.0057},
        {"index": 1, "relevance_score": 0.0057},
        {"index": 2, "relevance_score": 0.9}])
    rows = [
        {"id": "target", "memory": target, "score": 0.84, "_hybrid_score": 0.8},
        {"id": "noise", "memory": "unrelated blank output", "score": 0.5, "_hybrid_score": 0.7},
        {"id": "supported", "memory": "alpha bravo charlie", "score": 0.6, "_hybrid_score": 0.6},
    ]
    assert scoring._apply_rerank(query, rows, 3)
    assert [row["id"] for row in rows] == ["target", "supported"]
    assert rows[0]["_hybrid_score"] == 0.8
    assert rows[0]["_rerank_score"] == 0.0057
    assert rows[0]["_rerank_evidence_conflict"] is True
    assert rows[1]["_hybrid_score"] == round(0.6 * (1-scoring.RERANK_WEIGHT) + 0.9*scoring.RERANK_WEIGHT, 4)
    gate = scoring.last_gate_telemetry()["rerank_relevance"]
    assert gate["conflicts"] == 1 and gate["dropped"] == 1


@pytest.mark.parametrize("raw,overlap,shared,accepted", [
    (0.84, 0.5, 4, True), (0.46, 0.5, 4, True),
    (0.4599, 0.5, 4, False), (0.84, 0.4999, 4, False),
    (0.84, 1.0, 1, False), (0.84, 0.5, 3, False),
    (True, 0.5, 4, False), (float("nan"), 0.5, 4, False),
    (float("inf"), 0.5, 4, False), (1.1, 0.5, 4, False),
    (None, 0.5, 4, False), ("0.84", 0.5, 4, False),
])
def test_rerank_conflict_requires_independent_finite_evidence(monkeypatch, raw, overlap, shared, accepted):
    from ducky.recall_evidence import _DENSE_EVIDENCE_TOKEN, rerank_evidence_conflict
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    assert bool(rerank_evidence_conflict({"score": raw}, overlap=overlap, shared_tokens=shared)) is accepted
    assert bool(rerank_evidence_conflict(
        {"score": 0.99, "_recall_dense_score": raw, "_recall_dense_token": _DENSE_EVIDENCE_TOKEN},
        overlap=overlap, shared_tokens=shared)) is accepted
    assert bool(rerank_evidence_conflict(
        {"score": raw, "_recall_dense_score": 0.99, "_recall_dense_token": object()},
        overlap=overlap, shared_tokens=shared)) is accepted
    monkeypatch.delenv("AIDUMEI_RECALL_VERDICT_THRESHOLD")
    assert not rerank_evidence_conflict({"score": raw}, overlap=overlap, shared_tokens=shared)


@pytest.mark.parametrize("lexical_leader,dense_leader", [(False, True), (True, False), (False, False)])
def test_only_joint_pool_leader_can_conflict(monkeypatch, lexical_leader, dense_leader):
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    rows = [
        {"memory": "alpha beta gamma delta", "score": 0.8},
        {"memory": "alpha beta" if lexical_leader else "alpha beta gamma delta epsilon",
         "score": 0.7 if dense_leader else 0.9}]
    assert scoring._rerank_conflicts("alpha beta gamma delta epsilon zeta", rows, {0: 0.01}) == set()


def test_positive_rerank_is_blended_and_stale_conflict_is_cleared(monkeypatch):
    import ducky.mem0_runtime as runtime
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    monkeypatch.setattr(runtime, "rerank", lambda *a, **k: [{"index": 0, "relevance_score": 0.9}])
    rows = [{"memory": "alpha beta gamma delta", "score": 0.8, "_hybrid_score": 0.6,
             "_rerank_evidence_conflict": True}]
    assert scoring._apply_rerank("alpha beta gamma delta", rows, 1)
    assert "_rerank_evidence_conflict" not in rows[0]
    assert rows[0]["_hybrid_score"] == round(0.6*(1-scoring.RERANK_WEIGHT) + 0.9*scoring.RERANK_WEIGHT, 4)
    assert scoring.last_gate_telemetry()["rerank_relevance"]["conflicts"] == 0


def test_conflicts_cannot_exempt_unscored_or_high_rerank_rows():
    rows = [{"id": "low"}, {"id": "high"}, {"id": "unknown"}]
    kept, info = filter_rerank_relevance(rows, {0: 0.01, 1: 0.9}, {0, 1, 2, 99})
    assert kept == rows
    assert info["conflicts"] == 1 and info["unscored"] == 1


@pytest.mark.parametrize("overlap,expected", [(True, "found"), (False, "not_found")])
def test_http_conflict_evidence_preserves_target_without_rescuing_noise(monkeypatch, overlap, expected):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ducky.hot import search as route
    from ducky import mem0_runtime as runtime, memory_workspace as workspace
    monkeypatch.setenv("AIDUMEM_RECALL_SCORE_FLOOR", "0.46")
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    monkeypatch.setenv("AIDUMEI_RERANK_MIN_RELEVANCE", "0.3")
    monkeypatch.setattr(route, "get_memory", lambda: object())
    monkeypatch.setattr(route, "ensure_bank_registered", lambda *a, **k: None)
    monkeypatch.setattr(route, "boost_salience_for_results", lambda *a, **k: None)
    monkeypatch.setattr(route, "_annotate_memory_types", lambda *a, **k: None)
    monkeypatch.setattr(route, "_verbatim_hits", lambda *a, **k: [])
    monkeypatch.setattr(workspace, "ws_lookup", lambda *a, **k: [])
    monkeypatch.setattr(workspace, "ws_feed_from_results", lambda *a, **k: None)
    def rerank(query, docs, top_n):
        runtime.restore_rerank_telemetry({"status": "ok", "latency_ms": 1})
        return [{"index": i, "relevance_score": 0.0057} for i in range(len(docs))]
    monkeypatch.setattr(runtime, "rerank", rerank)
    def hybrid(mem, query, uid, limit, **kwargs):
        rows = [{"id": "target", "memory": "alpha bravo charlie delta: 60 percent" if overlap else "unrelated",
                 "score": 0.84, "_hybrid_score": 0.7, "_rerank_evidence_conflict": True}]
        scoring._apply_rerank(query, rows, limit)
        return rows
    monkeypatch.setattr(route, "lazy_import_hybrid", lambda: hybrid)
    app = FastAPI()
    route.register_search_routes(app)
    body = TestClient(app).post("/search", json={"query": "alpha bravo charlie delta echo foxtrot golf hotel",
                                               "user_id": "alice", "limit": 3}).json()
    assert body["recall_verdict"] == expected
    assert len(body["results"]) == int(overlap)
    assert body["_gate"]["rerank_relevance"]["conflicts"] == int(overlap)
    if overlap:
        assert body["results"][0]["_rerank_score"] == 0.0057
        assert body["results"][0]["_rerank_evidence_conflict"] is True


@pytest.mark.parametrize("value", [None, True, "0.0", float("nan"), float("inf"), -0.1, 1.1])
def test_missing_invalid_scores_remain_unknown(value):
    scores = valid_rerank_scores([{"index": 0, "relevance_score": value}], 1)
    assert scores == {}
    kept, info = filter_rerank_relevance([{"id": "unjudged"}], scores)
    assert len(kept) == 1 and info["unscored"] == 1 and info["dropped"] == 0


def test_duplicate_indices_cannot_choose_the_last_score():
    assert valid_rerank_scores([
        {"index": 0, "relevance_score": 0.01}, {"index": 0, "relevance_score": 0.99},
        {"index": 0, "relevance_score": 0.7}, {"index": True, "relevance_score": 0.9},
        {"index": 4, "relevance_score": 0.9}, None], 1) == {}


def test_threshold_boundary_and_explicit_disable(monkeypatch):
    rows = [{"id": "below"}, {"id": "boundary"}]
    assert filter_rerank_relevance(rows, {0: 0.0999, 1: 0.1})[0] == rows[1:]
    monkeypatch.setenv("AIDUMEI_RERANK_MIN_RELEVANCE", "0")
    assert filter_rerank_relevance(rows, {0: 0, 1: 0.1})[0] == rows


def test_partial_response_preserves_unjudged_candidates(monkeypatch):
    import ducky.mem0_runtime as runtime
    monkeypatch.setattr(runtime, "rerank", lambda *a, **k: [{"index": 0, "relevance_score": 0.01}])
    rows = [{"id": "reject", "_hybrid_score": 0.8},
            {"id": "unknown", "_hybrid_score": 0.6, "_rerank_score": 0.99,
             "_rerank_original_verified": True}]
    scoring._apply_rerank("query", rows, 1)
    assert rows == [{"id": "unknown", "_hybrid_score": 0.6}]
    assert scoring.last_gate_telemetry()["rerank_relevance"]["unscored"] == 1


def test_originals_are_scored_before_quota_and_primary_telemetry_survives(monkeypatch):
    import ducky.mem0_runtime as runtime
    primary = {"status": "ok", "applied": True, "latency_ms": 100}
    runtime.restore_rerank_telemetry(primary)
    calls = []
    def rerank(query, docs, top_n):
        calls.append((query, docs, top_n))
        runtime.restore_rerank_telemetry({"status": "ok", "latency_ms": 50})
        return [{"index": 0, "relevance_score": 0.0057},
                {"index": 1, "relevance_score": 0.92}]
    monkeypatch.setattr(runtime, "rerank", rerank)
    hits = [{"id": "noise", "memory": "unrelated diary"},
            {"id": "quote", "memory": "the requested original wording"}]
    kept = rank_originals("original wording", hits)
    assert len(kept) == 1 and kept[0]["id"] == "quote"
    assert kept[0]["_rerank_original_verified"] is True
    assert calls[0][2] == 2 and "_rerank_score" not in hits[1]
    assert runtime.last_rerank_telemetry() is primary
    assert primary["latency_ms"] == 100 and primary["verbatim"]["latency_ms"] == 50
    assert primary["verbatim"]["relevance"]["dropped"] == 1


@pytest.mark.parametrize("status", ["error", "disabled", "not_configured", "blocked_by_engine_mode"])
def test_originals_fallback_does_not_reuse_old_evidence(monkeypatch, status):
    import ducky.mem0_runtime as runtime
    def rerank(*args, **kwargs):
        runtime.restore_rerank_telemetry({"status": status})
        return []
    monkeypatch.setattr(runtime, "rerank", rerank)
    stale = [{"memory": "quote", "_rerank_score": 0.99,
              "_rerank_original_verified": True}]
    # Stale scores are stripped, never re-verified: a normal query must not
    # present unverified originals when rerank is unavailable (honest empty),
    # while an explicit wording request still falls back to the stale row.
    normal = rank_originals("different query", [dict(row) for row in stale])
    exact = rank_originals("different query 原话", [dict(row) for row in stale])
    assert normal == []
    assert exact == [{"memory": "quote"}]


def test_original_only_verdict_requires_fresh_verification():
    from ducky.hot.search import compute_recall_verdict
    assert compute_recall_verdict([{}], None, 0.46, verified_original=True) == ("found", "rerank_verified_original")
    assert compute_recall_verdict([], 0.8, 0.46, verified_original=True)[0] == "not_found"
    assert compute_recall_verdict([], None, 0.46, vector_leg_failed=True, verified_original=True)[0] == "degraded"

@pytest.mark.parametrize("fused,expected", [(0.25, "not_found"), (0.56, "found")])
def test_fresh_rerank_verdict_uses_fused_score_not_stale_vector(fused, expected):
    from ducky.hot.search import _final_recall_strength, compute_recall_verdict
    rows = [{"score": 0.48, "_hybrid_score": fused}]
    strength = _final_recall_strength(
        rows, {"dropped": 0, "top_score": None, "weak": False}, True)
    assert strength["decision_score"] == fused
    assert strength["decision_basis"] == "fresh_rerank_fused"
    assert compute_recall_verdict(
        rows, strength["decision_score"], 0.46)[0] == expected


def test_current_sdk_does_not_silently_ignore_candidate_budget():
    class CurrentSDK:
        def search(self, query, filters, top_k=20, **kwargs):
            return {"count": top_k, "ignored": kwargs, "scope": filters}
    scope = {"user_id": "alice", "bank_id": "work"}
    assert search_candidates(CurrentSDK(), "query", filters=scope, limit=60) == {
        "count": 60, "ignored": {}, "scope": scope}


def test_legacy_sdk_budget_is_supported_without_retrying_operational_errors():
    class LegacySDK:
        def search(self, query, filters, limit=20):
            return limit
    assert search_candidates(LegacySDK(), "query", filters={}, limit=60) == 60
    class BrokenSDK:
        calls = 0
        def search(self, query, filters, top_k=20, **kwargs):
            self.calls += 1
            raise TypeError("internal service failure")
    memory = BrokenSDK()
    with pytest.raises(TypeError, match="internal service failure"):
        search_candidates(memory, "query", filters={}, limit=30)
    assert memory.calls == 1


@pytest.mark.parametrize("original_score,expected", [(0.0057, "not_found"), (0.95, "found")])
def test_http_response_and_workspace_share_final_relevance_gate(monkeypatch, original_score, expected):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ducky.hot import search as route
    from ducky import mem0_runtime as runtime, memory_workspace as workspace, verbatim_vault as vault
    monkeypatch.setenv("AIDUMEM_RECALL_SCORE_FLOOR", "0.46")
    monkeypatch.setenv("AIDUMEI_RECALL_VERDICT_THRESHOLD", "0.46")
    monkeypatch.setattr(route, "get_memory", lambda: object())
    monkeypatch.setattr(route, "ensure_bank_registered", lambda *a, **k: None)
    monkeypatch.setattr(route, "boost_salience_for_results", lambda *a, **k: None)
    monkeypatch.setattr(route, "_annotate_memory_types", lambda *a, **k: None)
    monkeypatch.setattr(workspace, "ws_lookup", lambda *a, **k: [])
    fed = []
    monkeypatch.setattr(workspace, "ws_feed_from_results", lambda uid, rows, **k: fed.extend(rows))
    def rerank(query, docs, top_n):
        runtime.restore_rerank_telemetry({"status": "ok", "latency_ms": 1})
        return [{"index": i, "relevance_score": original_score if doc == "quote" else 0.0057}
                for i, doc in enumerate(docs)]
    monkeypatch.setattr(runtime, "rerank", rerank)
    def hybrid(*args, **kwargs):
        rows = [{"id": "noise", "memory": "unrelated", "score": 0.6, "_hybrid_score": 0.6}]
        scoring._apply_rerank("query", rows, 3)
        return rows
    monkeypatch.setattr(route, "lazy_import_hybrid", lambda: hybrid)
    monkeypatch.setattr(vault, "verbatim_search", lambda *a, **k: [{"id": "verbatim:1", "memory": "quote"}])
    app = FastAPI()
    route.register_search_routes(app)
    body = TestClient(app).post("/search", json={"query": "quote", "user_id": "alice"}).json()
    assert body["status"] == "ok" and body["recall_verdict"] == expected, body
    assert [row["id"] for row in body["results"]] == (["verbatim:1"] if expected == "found" else [])
    assert [row["id"] for row in fed] == [row["id"] for row in body["results"]]
    assert body["_gate"]["rerank_relevance"]["dropped"] == 1
    assert body["_rerank"]["verbatim"]["applied"] is True
