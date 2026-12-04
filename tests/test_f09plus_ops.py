from __future__ import annotations

import sqlite3

from ducky.capacity import capacity_state, native_capacity_snapshot
from ducky.layer1_selfcheck import check_capacity


def test_capacity_state_uses_explicit_warning_levels_and_unknown_is_not_zero():
    assert capacity_state(None, 12000)["level"] == "unknown"
    assert capacity_state(None, 12000)["pct"] is None
    assert capacity_state(10800, 12000)["level"] == "warning"
    assert capacity_state(11400, 12000)["level"] == "critical"


def test_native_capacity_counts_all_rows_by_scope(tmp_path):
    path = tmp_path / "memory.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE memories (user_id TEXT, bank_id TEXT, expires_at TEXT)")
        db.executemany("INSERT INTO memories VALUES (?, ?, NULL)", [
            ("alice", "work"), ("alice", "work"), ("alice", "home"), ("bob", "work"),
        ])
    result = native_capacity_snapshot(str(path), 4)
    counts = {(row["user_id"], row["bank_id"]): row["total"] for row in result["scopes"]}
    assert counts == {("alice", "home"): 1, ("alice", "work"): 2, ("bob", "work"): 1}
    assert all(row["exact"] for row in result["scopes"])


def test_capacity_check_uses_native_count_without_get_all():
    class Native:
        supports_scope = True

        def count(self, *, filters):
            assert filters == {"user_id": "alice", "bank_id": "work"}
            return 11400

        def get_all(self, **kwargs):
            raise AssertionError("native capacity must not enumerate payloads")

    result = check_capacity(Native(), "alice", "work")
    assert result["total"] == 11400
    assert result["level"] == "critical"
    assert result["pct"] == 11.4
