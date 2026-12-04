"""MMR keeps its ordering while avoiding repeated tokenisation."""
import random

import pytest

from ducky import scoring


def reference_mmr(rows, limit, protect_ignited=False):
    if limit <= 0:
        return []
    if len(rows) <= limit:
        return rows[:limit]
    pool, chosen = list(rows), []
    if protect_ignited:
        import math
        cap = limit + min(sum(bool(it.get("_ignited")) for it in pool), math.ceil(limit * .5))
        for it in list(pool):
            if it.get("_ignited") and len(chosen) < cap:
                chosen.append(it)
                pool.remove(it)
    while pool and len(chosen) < limit:
        best = max(pool, key=lambda it: .7 * it["_hybrid_score"] - .3 * (
            0.0 if it.get("_ignited") else scoring._redundancy(it, chosen)))
        chosen.append(best)
        pool.remove(best)
    return chosen


@pytest.mark.parametrize("protect", [False, True])
def test_mmr_order_matches_previous_algorithm(monkeypatch, protect):
    monkeypatch.setenv("AIDUMEI_MMR_ENABLED", "1")
    monkeypatch.setenv("AIDUMEI_MMR_LAMBDA", ".7")
    rng = random.Random(19)
    pool = [{"id": str(i), "memory": " ".join(rng.choices(
        ["alpha", "alphabet", "beta", "server", "project", "memory"], k=8)),
             "_hybrid_score": rng.random(), "_ignited": i % 11 == 0} for i in range(70)]
    for limit in (1, 7, 25, 69):
        assert [it["id"] for it in scoring.mmr_select(pool, limit, protect_ignited=protect)] == [
            it["id"] for it in reference_mmr(pool, limit, protect)]


def test_large_limit_tokenises_each_candidate_once(monkeypatch):
    monkeypatch.setenv("AIDUMEI_MMR_ENABLED", "1")
    original, calls = scoring._overlap_tokens, []

    def counted(text):
        calls.append(text)
        return original(text)

    monkeypatch.setattr(scoring, "_overlap_tokens", counted)
    pool = [{"id": str(i), "memory": f"topic {i} unique detail",
             "_hybrid_score": 1 - i / 400} for i in range(300)]
    result = scoring.mmr_select(pool, 100)
    assert len(result) == 100
    assert len(calls) == 300
