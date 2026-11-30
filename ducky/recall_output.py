"""Conservative, read-only folding of duplicate recall representations."""
from __future__ import annotations

import json


# Ingestion timestamps describe provenance, not the effective date of a fact.
# Effective dates, versions and epistemic boundaries must still agree.
_FACT_DIMENSIONS = (
    "fact_key", "subject", "predicate", "entity", "entity_id", "scope", "owner",
    "project", "project_id", "context", "context_id", "environment", "event_id",
    "date", "event_date", "event_time", "timestamp", "as_of", "effective_at",
    "valid_at", "valid_from", "valid_to", "valid_until",
    "version", "revision", "memory_type", "layer", "lane", "provenance",
    "epistemic_mode", "source_type", "inferred", "recall_excluded",
)
_SOURCE_FIELDS = (
    "id", "fact_id", "memory_id", "source", "source_id", "source_ref", "source_uri",
    "source_type", "created_at", "updated_at", "timestamp", "user_id", "bank_id",
    "owner", "origin_agent", "origin_session_id", "origin_turn_id", "session_id", "turn_id",
)
_TRANSPORT_METADATA = frozenset(_SOURCE_FIELDS) - {"owner", "timestamp"} | {
    "score", "bm25_score", "access_count", "last_accessed", "salience",
}


def _json_key(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _fold_key(item: dict, user_id: str, bank_id: str):
    text = next((item.get(field) for field in ("memory", "content", "data", "fact_value")
                 if item.get(field)), "")
    if not isinstance(text, str) or not text.strip():
        return None
    md = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    scope = []
    for field, fallback in (("user_id", user_id), ("bank_id", bank_id)):
        # Conflicting top-level and metadata scopes are never silently unified.
        scope.append((item.get(field) or md.get(field) or fallback,
                      md.get(field) or item.get(field) or fallback))
    dimensions = {field: (item.get(field), md.get(field)) for field in _FACT_DIMENSIONS
                  if field in item or field in md}
    # Unknown metadata can carry a fact boundary too. Ignore only known
    # provenance/ranking fields rather than guessing that an unknown key is safe.
    dimensions["metadata"] = {field: value for field, value in md.items()
                              if field not in _TRANSPORT_METADATA}
    # Only boundary whitespace is ignored. Case, punctuation, internal spaces,
    # numbers, negation and every part of a long body remain significant.
    return text.strip(), _json_key(scope), _json_key(dimensions)


def _source_record(item: dict, user_id: str, bank_id: str) -> dict | None:
    md = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    # Authorization comes from this request, never a candidate's own scope claim.
    for field, expected in (("user_id", user_id), ("bank_id", bank_id)):
        for declared in (item.get(field), md.get(field)):
            if declared is not None and declared != "" and declared != expected:
                return None
    scalar = (str, int, float, bool, type(None))
    source = {field: item[field] for field in _SOURCE_FIELDS
              if field in item and isinstance(item[field], scalar)}
    source_md = {field: md[field] for field in _SOURCE_FIELDS
                 if field in md and isinstance(md[field], scalar)}
    if source_md:
        source["metadata"] = source_md
    return source or None


def _source_key(source: dict) -> str:
    md = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
    # Advisory annotations and omitted (but request-validated) scope declarations
    # do not turn one reference into an additional candidate on a later pass.
    identity = {field: source.get(field, md.get(field)) for field in _SOURCE_FIELDS
                if field not in ("source_type", "user_id", "bank_id")
                and (field in source or field in md)}
    return _json_key(identity or source)


def _sources(item: dict, user_id: str, bank_id: str) -> list[dict]:
    own = _source_record(item, user_id, bank_id)
    sources = [own] if own else []
    folded = item.get("_duplicate_fold")
    if isinstance(folded, dict) and folded.get("method") == "full_text" \
            and isinstance(folded.get("sources"), list):
        for item_source in folded["sources"]:
            if not isinstance(item_source, dict):
                continue
            source = _source_record(item_source, user_id, bank_id)
            if source:
                sources.append(source)
    unique = {_source_key(source): source for source in reversed(sources)}
    return list(reversed(unique.values())) or [{"unavailable": True}]


def _fold_metadata(sources: list[dict]) -> dict:
    # This is the evidenced reference count. A supplied counter is never trusted.
    return {"method": "full_text", "candidate_count": len(sources), "sources": sources}


def _sanitize_existing_fold(item: dict, user_id: str, bank_id: str) -> dict:
    if "_duplicate_fold" not in item:
        return item
    replacement = dict(item)
    replacement["_duplicate_fold"] = _fold_metadata(_sources(item, user_id, bank_id))
    return replacement


def fold_recall_candidates(results: list, *, user_id: str = "", bank_id: str = "") -> list:
    """Keep the first ranked complete fact, retaining all duplicate source refs.

    Call before an output-budget cut so existing distinct candidates fill the
    released slots. This never rewrites stored rows, compares prefixes or makes
    a semantic-equivalence guess. Empty bodies remain independent candidates.
    """
    folded = []
    positions = {}
    groups = {}
    for item in results or []:
        if not isinstance(item, dict):
            continue
        # Even a one-row/cache path must not replay arbitrary pre-seeded fields.
        item = _sanitize_existing_fold(item, user_id, bank_id)
        key = _fold_key(item, user_id, bank_id)
        if key is None or key not in positions:
            if key is not None:
                positions[key] = len(folded)
            folded.append(item)
            continue
        index = positions[key]
        representative = folded[index]
        if index not in groups:
            groups[index] = {
                "sources": {_source_key(source): source
                            for source in _sources(representative, user_id, bank_id)},
            }
        group = groups[index]
        for source in _sources(item, user_id, bank_id):
            group["sources"].setdefault(_source_key(source), source)

    # Serialize each source once, rather than rescanning an ever-growing group
    # for every duplicate in the candidate pool.
    for index, group in groups.items():
        # Copy only when adding output metadata; the input candidate stays intact.
        replacement = dict(folded[index])
        replacement["_duplicate_fold"] = _fold_metadata(list(group["sources"].values()))
        folded[index] = replacement
    return folded
