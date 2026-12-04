"""Payload-free capacity measurement shared by health and write self-checks."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3


def capacity_state(total: int | None, maximum: int, *, merge_threshold: float = 0.8,
                   reason: str = "") -> dict:
    """Unknown measurements never become a zero-percent healthy capacity."""
    exact = isinstance(total, int) and not isinstance(total, bool) and total >= 0
    pct = total / maximum if exact and maximum > 0 else None
    level = ("unknown" if pct is None else "critical" if pct >= 0.95 else
             "warning" if pct >= 0.90 else "normal")
    return {"total": total if exact else None, "max": maximum,
            "pct": round(pct, 4) if pct is not None else None,
            "needs_merge": bool(pct is not None and pct >= merge_threshold),
            "exact": exact, "level": level,
            "thresholds": {"warning": 0.90, "critical": 0.95},
            **({"reason": reason} if reason else {})}


def native_capacity_snapshot(db_path: str, maximum: int, *, merge_threshold: float = 0.8) -> dict:
    """Read exact per-user/bank counts without creating a kernel or database."""
    if not os.path.isfile(db_path):
        return {"status": "warming_up", "reason": "native_database_not_created",
                "scopes": [], "max": maximum, "level": "unknown"}
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    try:
        rows = conn.execute(
            "SELECT user_id, bank_id, COUNT(*) FROM memories "
            "WHERE expires_at IS NULL OR expires_at='' OR expires_at>=date('now') "
            "GROUP BY user_id, bank_id ORDER BY user_id, bank_id").fetchall()
    finally:
        conn.close()
    scopes = [{"user_id": user, "bank_id": bank,
               **capacity_state(int(total), maximum, merge_threshold=merge_threshold)}
              for user, bank, total in rows]
    ranks = {"normal": 0, "warning": 1, "critical": 2}
    level = max((item["level"] for item in scopes), key=ranks.get, default="normal")
    return {"status": "ok", "scopes": scopes, "max": maximum, "level": level,
            "thresholds": {"warning": 0.90, "critical": 0.95}}
