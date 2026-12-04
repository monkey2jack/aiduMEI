"""ducky.hot.search — /search /search_trace"""
from __future__ import annotations

import logging
import os
import sqlite3

from fastapi import FastAPI, HTTPException

from ducky.api_models import SearchRequest, SearchResponse
from ducky.api_errors import error_envelope


def _verbatim_hits(query, uid, limit, bank_id):
    """原文层证据。native 内核本身就存原话,原文层是重复副本,不再占结果配额。"""
    from ducky.mem0_runtime import native_kernel_active
    if native_kernel_active():
        return []
    from ducky.verbatim_vault import verbatim_search
    return verbatim_search(query, uid, limit=limit, bank_id=bank_id)


def _query_fingerprint(q: str) -> str:
    """P2-18（v20.3.2 正式版）：INFO 日志不落用户查询原文 —— 日志是第八个泄露面。
    只留 sha1 前 10 位，够在同一份日志里把「同一查询多次召回」串起来。"""
    import hashlib
    return hashlib.sha1((q or "").encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()[:10]
from ducky.mem0_runtime import (
    _normalize_user_id,
    boost_salience_for_results,
    get_memory,
    lazy_import_funnel,
    lazy_import_hybrid,
)
from ducky.bank_contract import (
    ensure_bank_registered,
    make_scope,
    vector_item_in_bank,
    vector_scope_filters,
)

logger = logging.getLogger("aiduMEM.hot")


def _observe_final_evidence(query, rows, user_id, bank_id):
    """Optional observation must never turn a working recall into an error."""
    try:
        from ducky.decision_assessment import assess_evidence
        _, observation = assess_evidence(query, rows, user_id, bank_id, final=True)
        return observation
    except Exception as exc:
        return {"status": "unknown", "reason": "assessment_error",
                "error_type": type(exc).__name__, "action": "observe_only", "applied": False}


def _annotate_memory_types(results: list, *, user_id: str = "default",
                           bank_id: str = "default") -> None:
    """把六型分类结果回填到检索结果（P2-3 / v19.2.0：单次 SQL 批量加载，消除 N+1 读查询）。

    - 只读账本，单次 SQL 批量加载，不触发任何 LLM 调用，检索性能不受影响；
    - 每条结果写入 memory_type 字段；账本无记录时默认 FACTS。
    - ref 命中优先级：mem0 UUID（主链写时）→ fact:{fact_id}（backfill 写时）。
    - 失败静默降级（检索优先，分类失败不阻断召回）。
    """
    if not results:
        return
    try:
        # v20.2.4（外审 F-15）：键构造收敛到 memory_type_ref（此前这里和 scoring
        # 各写一份，规则不同），查询带上 scope（此前用默认 scope，命名 bank 查不到）。
        from ducky.memory_types import get_batch_memory_types, memory_type_ref

        ref_list = []
        item_ref_map = []
        for item in results:
            if not isinstance(item, dict):
                continue
            ref = memory_type_ref(item)
            if ref:
                ref_str = str(ref)
                ref_list.append(ref_str)
                item_ref_map.append((item, ref_str))
            else:
                item["memory_type"] = "FACTS"

        if ref_list:
            type_map = get_batch_memory_types(ref_list, user_id=user_id, bank_id=bank_id)
            for item, ref_str in item_ref_map:
                item["memory_type"] = type_map.get(ref_str, "FACTS")
    except Exception:
        return


def _apply_time_window_to_trace(result: dict, before: str, after: str) -> dict:
    """对 funnel trace 的 results 做 P0-4 时间窗口客户端过滤。

    funnel 返回结构为 {status, trace, results, ...}；这里复用 engine
    的时间归一化逻辑，失败则原样返回（降级不阻断检索）。
    """
    try:
        results = result.get("results") or []
        if not isinstance(results, list):
            return result
        _filter_results_by_time(results, before, after)
        result["results"] = results
        if "trace" in result and isinstance(result["trace"], dict):
            result["trace"]["final_count"] = len(results)
        return result
    except Exception:
        return result


def _filter_results_by_time(results: list, before: str, after: str) -> None:
    """原地过滤 results，剔除不在 before/after 窗口内的候选（P0-4）。

    与 engine.RecallEngine.search 的窗口过滤同一套四级时间戳回退语义。
    """
    try:
        from ducky.engine import extract_timestamp

        if not before and not after:
            return
        b_prefix = None
        a_prefix = None
        try:
            from ducky.engine import _parse_time_boundary
            b_prefix = _parse_time_boundary(before)
            a_prefix = _parse_time_boundary(after)
        except Exception:
            from ducky.engine import _date_prefix
            b_prefix = _date_prefix(before)
            a_prefix = _date_prefix(after)

        kept = []
        for item in results:
            if not isinstance(item, dict):
                continue
            ts = extract_timestamp(item)
            prefix = ""
            if ts > 0:
                from datetime import datetime, timezone
                prefix = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
            if not prefix:
                kept.append(item)  # 无时间戳保守保留
                continue
            if b_prefix and prefix > b_prefix:
                continue
            if a_prefix and prefix < a_prefix:
                continue
            kept.append(item)
        results[:] = kept
    except Exception:
        return


# ── 召回强度标注（v20 P0-6 同案）────────────────────────────────────────────
#
# 生产实测的分数分布（生产实例，8 个探针）：
#     真问题  top = 0.558 / 0.560 / 0.662 / 0.651
#     纯噪声  top = 0.457 / 0.423 / 0.466
# 两组不重叠，也就是说**嵌入是有区分力的**。（第一次测时我拿「zzz9x9x9x 不存在的
# 话题」当噪声，它拿到 0.589 —— 但那句里带着「不存在的话题」四个真词，压根不是噪声。
# 一个选坏了的探针差点让我得出「分数毫无区分力」的相反结论。）
#
# 真实缺陷是：**纯噪声照样返回满额结果，且没有任何「这批很弱」的信号**。
# 用户拿到 5 条分数 0.40–0.47 的东西，和拿到 5 条 0.66 的东西，在响应里长得一模一样。
#
# 为什么只标注、不默认过滤：8 个数据点定不出一个生产阈值 —— 那正是「拍脑袋常数」。
# 默认过滤一旦把阈值定高，丢掉的是真记忆，比多返回几条噪声严重得多。所以：
#   · 默认（floor=0）：只标注，不丢任何结果，行为与整改前逐字节一致；
#   · 部署方显式设 `AIDUMEM_RECALL_SCORE_FLOOR` 才启用过滤，且过滤掉几条要报出来。
_SCORE_FLOOR_ENV = "AIDUMEM_RECALL_SCORE_FLOOR"


def _score_floor() -> float:
    """读取召回下限；显式设了就用它，**没设则回落到已标定的置信下限**。

    🔴 社区 Issue #5（2026-08-29）：这里原本「未设 = 0.0 = 只标注不过滤」，
    于是出现了一个自相矛盾的局面 —— 部署方明明已经用
    ``AIDUMEI_RECALL_VERDICT_THRESHOLD`` 声明了「低于这个分就不可信」
    （生产实测配的是 0.46，那是拿真实查询分布标定出来的），
    系统也照此把整批结果判成 ``not_found``，**却仍然把它们原样返回**。
    「我知道这批不靠谱」和「我照样给你」同时成立。

    实机实测（2026-08-29，生产库三条样本）：

      查询「复盘召回质量」 → 真相关 0.7165 · 无关 0.4062 · 无关 0.3870
      查询「量子色动力学的渐近自由」 → 三条全无关 0.2862 / 0.2819 / 0.2362

    以 0.46 为下限，两个查询同时得到正确结果（前者只留真相关那条，
    后者空手）。**这个数不是拍脑袋的**，它是部署方已经标定并在用的那一个。

    **回落而不是新造一个默认值**，理由是单一真相源：一个部署对「多少分算可信」
    只该有一个说法。要关掉过滤，显式写 ``AIDUMEM_RECALL_SCORE_FLOOR=0``。

    值非法时打 warning 而不是静默当 0 —— 「设了一个打错的阈值」和「没设」
    在行为上一样，但在意图上完全不同（铁律 13）。
    """
    raw = (os.environ.get(_SCORE_FLOOR_ENV) or "").strip()
    if not raw:
        return _verdict_threshold()
    try:
        v = float(raw)
    except ValueError:
        logger.warning("%s=%r 不是数字，本次按不过滤处理（只标注）", _SCORE_FLOOR_ENV, raw[:20])
        return 0.0
    if not (0.0 <= v <= 1.0):
        logger.warning("%s=%s 超出 [0,1]，本次按不过滤处理（只标注）", _SCORE_FLOOR_ENV, v)
        return 0.0
    return v


def _fresh_rerank_allowed(recall_path: str) -> bool:
    from ducky.mem0_runtime import last_rerank_telemetry
    telemetry = last_rerank_telemetry() or {}
    return (recall_path == "hybrid" and telemetry.get("status") == "ok"
            and telemetry.get("applied") is True)


def _final_recall_strength(results: list, main: dict, allow_rerank: bool) -> dict:
    strength = annotate_recall_strength(results, allow_rerank=allow_rerank)
    strength["dropped"] += main["dropped"]
    if strength["top_score"] is None:
        strength["top_score"] = main["top_score"]
        strength["weak"] = main["weak"]
    if allow_rerank and "decision_score" not in strength:
        fused = [float(row["_hybrid_score"]) for row in results
                 if isinstance(row, dict)
                 and isinstance(row.get("_hybrid_score"), (int, float))]
        if fused:
            # Once fresh rerank evidence has been applied, the old vector score
            # no longer represents final relevance. In particular, unscored
            # tail rows inherit the weakest rerank signal; letting their raw
            # vector score decide the verdict turns rejected noise into found.
            strength.update(decision_score=max(fused),
                            decision_basis="fresh_rerank_fused")
    return strength


def annotate_recall_strength(results: list, floor: float | None = None,
                             *, allow_rerank: bool = False) -> dict:
    """给召回结果打强度标注，返回随响应下发的元信息。

    返回 `{"top_score", "floor", "weak", "dropped"}`：
      · `top_score` —— 本次最高分（无结果时 None，**不是 0.0**：0.0 会被读成
        「有结果但都是 0 分」，那是另一件事）
      · `weak`      —— 最高分低于 floor（floor=0 时恒 False）
      · `dropped`   —— 被 floor 过滤掉的条数（floor=0 时恒 0）
    """
    f = _score_floor() if floor is None else floor
    scores = [r.get("score") for r in results if isinstance(r, dict)]
    nums = [float(x) for x in scores if isinstance(x, (int, float))]
    top = max(nums) if nums else None
    dropped = 0
    from ducky.recall_evidence import rerank_rescues
    rescued = [r for r in results if isinstance(r, dict)
               and rerank_rescues(r, f, enabled=allow_rerank)]
    if f > 0.0 and results:
        keep = [r for r in results
                if not isinstance(r, dict)
                or not isinstance(r.get("score"), (int, float))
                or float(r["score"]) >= f or any(r is x for x in rescued)]
        dropped = len(results) - len(keep)
        results[:] = keep
    info = {
        "top_score": round(top, 4) if top is not None else None,
        "floor": f,
        "weak": bool(top is not None and f > 0.0 and top < f),
        "dropped": dropped,
    }
    if rescued:
        # Preserve raw top_score for diagnostics; the verdict uses the accepted
        # evidence score, so a rescued result cannot also be labelled not_found.
        info.update(rerank_rescued=len(rescued),
                    decision_score=max([float(top or 0)] + [r["_hybrid_score"] for r in rescued]),
                    decision_basis="vector_or_strong_rerank", weak=False)
    return info


# ── 召回弃答信号（v20.1 WP-C）─────────────────────────────────────────
# 「5 条 0.66」和「5 条 0.12」在响应里长得一样是 v20 修过的（_recall_strength），
# 但「空结果」仍然是一个词说两件事：库里确实没有 vs 嵌入服务挂了召回空转。
# recall_verdict 把它拆成三态，且**故障先于缺失** —— 组件坏了绝不冒充「查无此忆」。
_VERDICT_THRESHOLD_ENV = "AIDUMEI_RECALL_VERDICT_THRESHOLD"


def _verdict_threshold() -> float:
    """not_found 的置信下限；未设置或非法一律 0.0（= 只有空结果才判 not_found）。

    默认 0.0 不是偷懒，是纪律：本机没有足够查询分布去定一个生产阈值，
    拍脑袋常数会把真记忆判成「没有」。校准值属于部署配置决策，用生产侧
    沙箱的真实查询分布算分位数后再设。值非法时打 warning 不静默（铁律 13：
    「设了一个打错的阈值」和「没设」行为一样、意图完全不同）。
    """
    raw = (os.environ.get(_VERDICT_THRESHOLD_ENV) or "").strip()
    if not raw:
        return 0.0
    try:
        v = float(raw)
    except ValueError:
        logger.warning("%s=%r 不是数字，本次按 0.0 处理（只有空结果才判 not_found）",
                       _VERDICT_THRESHOLD_ENV, raw[:20])
        return 0.0
    if not (0.0 <= v <= 1.0):
        logger.warning("%s=%s 超出 [0,1]，本次按 0.0 处理", _VERDICT_THRESHOLD_ENV, v)
        return 0.0
    return v


def compute_recall_verdict(
    results: list,
    top_score: float | None,
    threshold: float,
    *,
    vector_leg_failed: bool = False,
    recall_path: str = "hybrid",
    verified_original: bool = False,
) -> tuple[str, str]:
    """三态判定：(verdict, basis)。判定顺序就是契约 —— degraded 先于 not_found。

    · degraded  —— 空结果由故障产生（向量腿断 / 混合召回整体降级后仍空）。
                   这时「没有」是不可知，不是不存在。
    · not_found —— 真空结果，或最高分低于显式配置的置信下限
                   （结果照常返回，verdict 只是随行判语，不越权丢数据）。
    · found     —— 有结果且过线。
    """
    if not results:
        if vector_leg_failed or recall_path == "mem0_degraded":
            return "degraded", "empty_after_leg_failure"
        return "not_found", "empty_results"
    if verified_original:
        return "found", "rerank_verified_original"
    if threshold > 0.0 and (top_score is None or top_score < threshold):
        if vector_leg_failed:
            return "degraded", "weak_after_leg_failure"
        return "not_found", "below_threshold"
    return "found", "scored"


def _req_session_id(req) -> str:
    """Read the current session from the request or its origin metadata."""
    sid = str(getattr(req, "session_id", "") or "")
    if sid:
        return sid
    try:
        from ducky.origin_context import extract_origin_fields
        _agent, sid2, _turn = extract_origin_fields(
            getattr(req, "__pydantic_extra__", None) or {},
            getattr(req, "metadata", None))
        return sid2
    except (ImportError, KeyError, AttributeError, ValueError, TypeError):
        return ""


def _log_search_result(req, results: list, started_at: float) -> None:
    """Count each completed /search once, including the Workspace fast path."""
    import time as _t
    try:
        from ducky.evolve_mem import log_search_quality as _log_sq
        _log_sq(req.query, results,
                latency_ms=int((_t.time() - started_at) * 1000),
                gate_passed=True,
                origin_session_id=_req_session_id(req))
    except (ImportError, sqlite3.Error, OSError, ValueError, TypeError):
        # Observability must not turn an otherwise successful read into a 500.
        pass


def _bound_workspace_hits(hits: list, *, before: str, after: str,
                          limit: int, user_id: str = "", bank_id: str = "") -> dict | None:
    """Apply Hybrid's time, score and count bounds to a Workspace candidate set."""
    if not hits:
        return None
    _filter_results_by_time(hits, before, after)
    strength = annotate_recall_strength(hits)
    if hits:
        from ducky.recall_output import fold_recall_candidates
        hits[:] = fold_recall_candidates(hits, user_id=user_id, bank_id=bank_id)
        del hits[limit:]
    return strength


def _try_workspace_route(req, uid: str, bank_id: str, effective_limit: int,
                         _search_t0: float):
    """Workspace 快路——f0.6.3 自 /search 主链拆出，行为逐字不变。

    命中且 verdict==found 时返回响应 dict；未命中（含 ImportError、缓存
    被拒落 Hybrid）返回 None。回声抑制与三态字段集判据不许动。
    """
    from ducky.memory_workspace import ws_lookup
    from ducky.decision import telemetry as decision_telemetry
    ws_hits = ws_lookup(uid, req.query, bank_id=bank_id)
    # A changed decision policy cannot use old workspace scores.
    from ducky.decision import workspace_hits as decision_workspace_hits
    ws_hits = decision_workspace_hits(ws_hits, uid)
    from ducky.write_policy import filter_recall_candidates
    ws_hits = filter_recall_candidates(ws_hits, include_test=req.include_test)
    # v21.2.0 审计整改轮：workspace 是「最近访问/刚写入」的热缓存
    # —— 回声最可能出现的**正是**这里，而这条分支提前 return，
    # 整条绕开了打分出口里的回声抑制。不在这里补一刀，M2 在热路径上
    # 等于不存在（而且这条路最快、最常命中，用户感知最强）。
    # 复用同一份判据与同一个 sidecar 查询，session 为空不过滤。
    _ws_sid = _req_session_id(req)
    _ws_echo_dropped = 0
    if ws_hits and _ws_sid:
        from ducky.scoring import echo_suppress_enabled as _echo_on
        if _echo_on():
            from ducky.scoring import _load_echo_refs, _drop_echo
            _before = len(ws_hits)
            ws_hits = _drop_echo(
                ws_hits, _load_echo_refs(ws_hits, _ws_sid, uid, bank_id))
            _ws_echo_dropped = _before - len(ws_hits)
    # A rejected cache candidate must fall through to Hybrid.
    ws_strength = _bound_workspace_hits(
        ws_hits, before=req.before, after=req.after,
        limit=effective_limit, user_id=uid, bank_id=bank_id)
    if not ws_hits:
        return None
    boost_salience_for_results(ws_hits, uid, bank_id)
    _annotate_memory_types(ws_hits, user_id=uid, bank_id=bank_id)
    from ducky.write_policy import annotate_and_filter
    annotate_and_filter(ws_hits)      # f0.7+ 原则 3/6：快路同样标出处与层级（只标不滤）
    # v20.1 整改轮（R-06 · 外审 z P2-04）：本分支的三态字段集
    # 必须与 hybrid 分支一致 —— 上层按「有 confidence 才信」
    # 决策时，缺字段的 found 会被漏判或误判。
    ws_verdict, ws_basis = compute_recall_verdict(
        ws_hits, ws_strength["top_score"], _verdict_threshold(),
        recall_path="workspace",
    )
    if ws_verdict == "found":
        ws_basis = "workspace_hit"
    _log_search_result(req, ws_hits, _search_t0)
    observation = _observe_final_evidence(req.query, ws_hits, uid, bank_id)
    return {
        "status": "ok", "results": ws_hits,
        "_workspace_hit": True,
        "_recall_path": "workspace",
        "_rerank": {"status": "not_invoked"},
        "_decision": decision_telemetry(),
        "_evidence_assessment": observation,
        "_recall_strength": ws_strength,
        "_recall_legs": {"workspace": "hit"},
        # 如实说明这条快路没走打分出口：MMR 多样性与错误签名
        # 加权在 workspace 命中时不生效（回声抑制已在上面补过）。
        "_bypassed": {"scoring": True, "mmr": True, "errsig": True,
                      "echo_suppress": False,
                      "echo_dropped": _ws_echo_dropped},
        # 热缓存命中仍须经过分数下限和判语阈值。
        "recall_verdict": ws_verdict,
        "verdict_basis": ws_basis,
        "engine_mode": __import__("ducky.gear", fromlist=["current_mode"]).current_mode(),
        "recall_confidence": ws_strength["top_score"],
    }


def _annotate_rerank_degradation(resp, rerank_telem):
    _rr_deg = [t.get("status") for t in (rerank_telem, rerank_telem.get("verbatim"))
               if isinstance(t, dict) and t.get("status") in ("timeout", "budget_exhausted", "circuit_open")]
    if _rr_deg:
        resp["_rerank_degraded"] = _rr_deg[0]


def _effective_limit(req):
    return min(req.top_k if req.top_k and req.top_k > 0 else req.limit, 100)


def _cached_search(req, uid, bank_id, limit, started_at):
    from ducky import search_cache
    key = search_cache.make_key(
        user_id=uid, bank_id=bank_id,
        caller=str(getattr(req, "caller_user_id", "") or ""),
        query=req.query, limit=limit,
        before=req.before, after=req.after, session_id=_req_session_id(req), include_test=req.include_test)
    cached = search_cache.get(key, uid)
    if cached is not None:
        _log_search_result(req, cached.get("results") or [], started_at)
    return key, cached


def _engine_mode_fields(telemetry):
    from ducky.engine_mode import cloud_leg_enabled
    from ducky.gear import gear_status

    gear = gear_status()
    leg = telemetry.get("vector_leg")
    local = not cloud_leg_enabled() or leg in ("local", "local_fallback", "fts_only")
    mode = "lite" if local else gear["mode"]
    fields = {"engine_mode": mode}
    if telemetry.get("degradation_reason"):
        fields["degraded"] = [telemetry["degradation_reason"]]
    if mode == "lite":
        fields["engine_mode_reason"] = gear.get("last_shift_reason")
        fields["confidence_scale"] = "lexical" if leg == "fts_only" else "local-bge-small-zh"
    return fields


def register_search_routes(app: FastAPI) -> None:

    @app.post("/search", response_model=SearchResponse)
    def search(req: SearchRequest):
        """搜索记忆 — Workspace 优先 → 混合召回（Hybrid）→ Salience boost"""
        import time as _t
        _search_t0 = _t.time()
        # v20.2.5（用户实测 Y-NEW1）：空 query 不再返回随机记忆。
        #
        # 实测 `POST /search {"query":""}` → HTTP 200 + 1 条 score 0.496 的结果。
        # 用户搜了个空却拿到一条记忆，第一反应是「我搜了个寂寞？」，第二反应是
        # 怀疑召回是不是一直在瞎给。gate 端点早有 empty_query 处理，主路由没有。
        #
        # 用**判语**而不是 422：空搜索不是客户端错误，它是一次「没有可查的东西」
        # —— 与既有三态（found / not_found / degraded）同一个体系，调用方
        # 一处判断全覆盖，不必为它单开一条异常分支。
        if not (req.query or "").strip():
            return {
                "status": "ok",
                "results": [],
                "recall_verdict": "empty_query",
                "recall_confidence": 0.0,
                "verdict_basis": "query 为空，未执行召回",
            }
        try:
            # 注意：/search 是显式搜索 API，不走 relevance gate（gate 用于对话上下文注入）
            # v20 P0-4：每请求重置 rerank 遥测——线程复用时上一请求的残留
            # 会被误读成本次的重排序结局。
            from ducky.mem0_runtime import last_rerank_telemetry, reset_rerank_telemetry, start_rerank_budget
            reset_rerank_telemetry()
            # f0.8+ C：本请求所有 rerank 外呼共用一个时间预算（AIDUMEI_RERANK_BUDGET_MS）。
            start_rerank_budget()
            # f0.6.3：workspace_hits 随快路拆进 _try_workspace_route，这里只留遥测两件。
            from ducky.decision import reset_telemetry, telemetry as decision_telemetry
            reset_telemetry()
            # v21.2.0 审计整改轮：闸门/生效遥测同样每请求重置 —— 线程复用时
            # 上一请求的残留会被读成本次的（与 rerank 同一条教训）。
            from ducky.scoring import last_gate_telemetry, reset_gate_telemetry
            reset_gate_telemetry()
            # v20.1 WP-C：召回腿遥测与 rerank 同规矩——每请求重置，
            # 线程复用时上一请求的腿断残留不许被读成本次的。
            from ducky.engine import last_recall_telemetry, reset_recall_telemetry
            reset_recall_telemetry()
            # v21.2.0 审计整改轮（范围外缺口收口）：跨殿检索须持借阅。
            # v21.1 把借阅织进了 recall_chain / session_search / dossier，
            # 但 /search —— 最主要的那条 core 读路径 —— 收了 caller_user_id
            # 却从不校验：调用方声明了自己是哪座殿，声明被 Pydantic 安静收下
            # 然后丢弃，「声明了」与「没声明」行为逐字节相同，无 403 无日志。
            # 空 caller / caller==user_id 照旧放行（主人直连），故存量调用方零破坏。
            from ducky.pantheon import authorize_cross_hall, HallError
            try:
                authorize_cross_hall(req.user_id, getattr(req, "caller_user_id", ""),
                                     bank_id=req.bank_id, action="read")
            except HallError as _hall_err:
                # 只收窄到 HallError —— DB / 导入故障不是「你没有借阅」，
                # 它们该落到通用 except 变成故障响应。
                # 403 而不是 500/status:error —— 「你没有这个殿的借阅」是一次
                # 明确的拒绝，与「服务端出故障」必须分得开（dossier 那处已是
                # 这个写法，这里对齐）。
                raise HTTPException(status_code=403, detail=str(_hall_err))
            recall_path = "hybrid"
            mem = get_memory()
            scope = make_scope(req.user_id, req.bank_id)
            uid = _normalize_user_id(scope.user_id)
            bank_id = scope.bank_id
            ensure_bank_registered(make_scope(uid, bank_id))
            effective_limit = _effective_limit(req)

            # f0.8+ C：同一用户同一问题短时间内重复来（宿主预取 + 回合开头召回、
            # 客户端超时重试）直接回放上一份干净答案。鉴权已在上面做完；该用户
            # 有写入就整份作废（见 ducky/search_cache.py）。
            from ducky import search_cache
            _cache_key, _cached = _cached_search(req, uid, bank_id, effective_limit, _search_t0)
            if _cached is not None:
                return _cached

            try:
                # f0.6.3：workspace 快路拆为模块级函数（行为逐字不变）。命中
                # 且 found 直接返回其响应；未命中返回 None 落 hybrid 主路。
                from ducky.memory_workspace import ws_feed_from_results  # noqa: F401  (沿用原导入探针语义)
                _ws_resp = _try_workspace_route(req, uid, bank_id, effective_limit, _search_t0)
                if _ws_resp is not None:
                    search_cache.put(_cache_key, uid, _ws_resp)
                    return _ws_resp
            except ImportError:
                pass

            results = []
            # v20.3.2：模型层已 le=100，这里再 clamp 一次 —— 内部调用方可能绕过 Pydantic。
            try:
                hybrid = lazy_import_hybrid()
                hybrid_kwargs = {
                    "before": req.before, "after": req.after,
                    "bank_id": bank_id, "session_id": _req_session_id(req),
                    "include_test": req.include_test,
                }
                # Keep compatibility with older in-process adapters while
                # passing provenance controls to the current implementation.
                try:
                    import inspect
                    signature = inspect.signature(hybrid)
                    if "include_test" not in signature.parameters and not any(
                            param.kind is inspect.Parameter.VAR_KEYWORD
                            for param in signature.parameters.values()):
                        hybrid_kwargs.pop("include_test")
                except (TypeError, ValueError):
                    hybrid_kwargs.pop("include_test", None)
                results = hybrid(mem, req.query, uid, effective_limit, **hybrid_kwargs)
                logger.info("🔍 hybrid 召回: query_len=%d query_fp=%s user_id=%s bank_id=%s → %d 条", len(req.query), _query_fingerprint(req.query), _normalize_user_id(req.user_id), req.bank_id, len(results))
            except Exception as e:
                recall_path = "mem0_degraded"
                logger.debug(f"混合召回不可用，降级 mem0 搜索: {e}")
                raw = mem.search(req.query, filters=vector_scope_filters(uid, bank_id), top_k=min(max(effective_limit * 3, 20), 300))   # v20.3.2：扇出硬顶，不靠输入边界间接保证
                if isinstance(raw, dict) and raw.get("native_embedding_error"):
                    from ducky.engine import _set_recall_telemetry
                    reason = raw["native_embedding_error"]
                    _set_recall_telemetry(vector_leg="fts_only", error=reason, degradation_reason=reason)
                results = raw.get("results", raw) if isinstance(raw, dict) else raw
                # 🔴v20：默认域不下推 bank_id（下推=清空存量），命名域的点在这里剔除。
                results = [it for it in (results or []) if vector_item_in_bank(it, bank_id)]
                if req.before or req.after:
                    # 降级路径也必须兑现 P0-4 时间窗口，否则混合召回一挂
                    # before/after 就被静默丢弃，时间推理返回错误结果。
                    _filter_results_by_time(results, req.before, req.after)
                logger.info("🔍 mem0 裸搜: query_len=%d query_fp=%s user_id=%s bank_id=%s → %d 条", len(req.query), _query_fingerprint(req.query), _normalize_user_id(req.user_id), req.bank_id, len(results))

            boost_salience_for_results(results, uid, bank_id)
            _annotate_memory_types(results, user_id=_normalize_user_id(req.user_id),
                                   bank_id=getattr(req, "bank_id", "default") or "default")

            # Reject weak main results before they consume the original-text
            # quota. Only this request's successful rerank may rescue a result.
            _allow_rr = _fresh_rerank_allowed(recall_path)
            _main_strength = annotate_recall_strength(results, allow_rerank=_allow_rr)
            # Workspace, older adapters and degraded bare search share the same
            # output fold. Do this before fusion/precision cuts can spend slots.
            from ducky.write_policy import filter_recall_candidates
            from ducky.recall_output import fold_recall_candidates
            results = filter_recall_candidates(results, include_test=req.include_test)
            results = fold_recall_candidates(results, user_id=uid, bank_id=bank_id)

            # 📼 v19.4.0 明镜工程 Phase 1: Verbatim Vault 原文证据融合
            # 在既有召回结果之上，并行检索原文层并融合返回（主干优先、保留配额、
            # 失败干净降级）。让召回的不只是蒸馏后的事实，还有说过的原话。
            try:
                from ducky.verbatim_relevance import original_lookup_query
                v_hits = _verbatim_hits(original_lookup_query(req.query), uid, max(20, effective_limit), bank_id)
                # v21.2 M2：原文腿在打分**之后**融合，绕过了 scoring 里的回声
                # 抑制 —— 不在这里补一刀，向量腿滤掉的那句话会被原文腿原样送
                # 回来（实机冒烟实测到的漏网）。verbatim 行自带 session_id，
                # 零新增查询；session 为空或开关关闭时一律不过滤。
                _sid = _req_session_id(req)
                if v_hits and _sid:
                    from ducky.scoring import echo_suppress_enabled
                    if echo_suppress_enabled():
                        v_hits = [h for h in v_hits
                                  if str(h.get("session_id") or "") != _sid]
                if v_hits:
                    from ducky.verbatim_relevance import merge_originals
                    results = merge_originals(results, v_hits, req.query, effective_limit, uid, bank_id)
            except Exception as _ve:
                logger.debug(f"📼 [VerbatimVault] 原文融合跳过: {_ve}")

            # v20 P0-4：召回路径与 rerank 三态随响应返回——「降级裸搜」和
            # 「重排序其实没生效」此前只活在服务端日志里，调用方无从察觉。
            rerank_telem = last_rerank_telemetry() or {"status": "not_invoked"}
            # v21.2.0 审计整改轮：`last_gate_telemetry()` 此前**全仓零消费** ——
            # 闸门拦了多少、M2/M4/M6/M1 到底生没生效，全写进了一条死路。
            # 本轮审计的结论是「要有数据面旁证」，那就得先让证据到得了调用方。
            gate_telem = last_gate_telemetry()
            # f0.7+ 原则 3/6/9：每条标出处（推断条目 inferred=true）与层级；
            # 「不带当日流水」「少而准」两个开关默认关（影子期只标不滤）。
            # Cover degraded bare-search results as well as the scored path.
            if _req_session_id(req):
                from ducky.scoring import echo_suppress_enabled, _load_echo_refs, _drop_echo
                if echo_suppress_enabled():
                    results = _drop_echo(results, _load_echo_refs(
                        results, _req_session_id(req), uid, bank_id))
            from ducky.write_policy import annotate_and_filter
            results = fold_recall_candidates(results, user_id=uid, bank_id=bank_id)
            results = annotate_and_filter(results, effective_limit)
            from ducky.write_policy import filter_recall_candidates
            results = filter_recall_candidates(results, include_test=req.include_test)
            # Enforce the public output budget even on a degraded backend or
            # an adapter that returned more rows than requested.
            del results[effective_limit:]
            # v20：召回强度随响应下发。整改前「5 条 0.66」和「5 条 0.42」
            # 在响应里长得一模一样，调用方无从判断这批东西值不值得信。
            strength = _final_recall_strength(results, _main_strength, _allow_rr)
            try:
                from ducky.memory_workspace import ws_feed_from_results
                ws_feed_from_results(uid, results, bank_id=bank_id)
            except ImportError:
                pass
            if strength["dropped"]:
                logger.info("召回下限过滤掉 %d 条（floor=%s, top=%s）",
                            strength["dropped"], strength["floor"], strength["top_score"])
            # v20.1 WP-C：三态判语随响应下发。上层 Agent 据此决定「引用记忆 /
            # 承认没有 / 报告记忆系统故障」—— 三种回应，不该由一个空列表通吃。
            recall_telem = last_recall_telemetry()
            verdict, verdict_basis = compute_recall_verdict(
                results,
                strength.get("decision_score", strength["top_score"]),
                _verdict_threshold(),
                # v20.2：云腿断但本请求已落本地腿——备胎拿出货就是 found
                # （engine_mode=lite 如实标注）；备胎空手 = 系统能力受损，
                # 仍判 degraded，绝不冒充「查无此忆」。
                vector_leg_failed=recall_telem.get("vector_leg") in ("failed", "fts_only", "local_fallback"),
                recall_path=recall_path,
                verified_original=any(row.get("_rerank_original_verified") is True for row in results),
            )
            if verdict == "degraded":
                logger.warning("召回判语 degraded：%s（vector_leg=%s）",
                               verdict_basis, recall_telem.get("error", "-"))
            observation = _observe_final_evidence(req.query, results, uid, bank_id)
            resp = {
                "status": "ok", "results": results,
                "_recall_path": recall_path,
                "_rerank": rerank_telem,
                "_decision": decision_telemetry(),
                "_evidence_assessment": observation,
                "_gate": gate_telem,
                "_recall_strength": strength,
                "_recall_legs": recall_telem,
                "recall_verdict": verdict,
                "verdict_basis": verdict_basis,
                "recall_confidence": strength.get("decision_score", strength["top_score"]),
            }
            resp.update(_engine_mode_fields(recall_telem))
            # f0.8+ C：rerank 超时 / 预算用完 / 熔断时结果是未重排的，顶层明示一个标记。
            _annotate_rerank_degradation(resp, rerank_telem)

            # v21.2.0：检索埋点必须落在**主路径**上。
            # 此前 log_search_quality 只在 recall_funnel 里调用，而主 /search
            # 走的是 mem.search + 融合，根本不经过 funnel —— 于是 evolve_queries
            # 里只有定时器自检的记录，真实对话的检索一次都没被记过。写入活性
            # 探针拿这张表当「有人在用」的证据，读到的却全是自己的巡检心跳。
            # （同一课第三次：挂钩要落在真实缝位上，不是看着像的那个地方。）
            # 失败静默：观测不该拖垮被观测的东西。
            _log_search_result(req, results, _search_t0)
            if not resp.get("degraded") and verdict != "degraded":
                search_cache.put(_cache_key, uid, resp)
            return resp
        except HTTPException:
            # P1-4 教训：HTTPException 必须先放行 —— 否则上面跨殿借阅拒绝
            # 刚 raise 的 403 会被这里吞掉再包成 {"status":"error"}，
            # 「无权限」与「服务端故障」又混成一件事。
            raise
        except Exception as e:
            logger.error(f"search 失败: {e}")
            return {"status": "error", "results": [], **error_envelope(e)}
        finally:
            # 线程会被复用：预算不许漏给同线程的下一个非 /search 调用方。
            from ducky.mem0_runtime import clear_rerank_budget
            clear_rerank_budget()

    @app.post("/search_trace")
    def search_trace(req: SearchRequest):
        """搜索记忆 + Recall Funnel trace（带分阶段耗时）"""
        try:
            from ducky.decision import reset_telemetry
            reset_telemetry()
            from ducky.pantheon import authorize_cross_hall, HallError
            try:
                authorize_cross_hall(req.user_id, getattr(req, "caller_user_id", ""),
                                     bank_id=req.bank_id, action="read")
            except HallError as _hall_err:
                raise HTTPException(status_code=403, detail=str(_hall_err))
            mem = get_memory()
            effective_limit = _effective_limit(req)
            scope = make_scope(req.user_id, req.bank_id)
            result = lazy_import_funnel()(mem, req.query, _normalize_user_id(scope.user_id), effective_limit, bank_id=scope.bank_id, session_id=_req_session_id(req))
            # P0-4：与 /search 保持一致的时间窗口过滤。funnel 若返回
            # results 列表，这里做一次客户端过滤，不改变 trace 结构。
            if req.before or req.after:
                result = _apply_time_window_to_trace(result, req.before, req.after)
            return result
        except ImportError:
            raise HTTPException(503, "Recall Funnel 模块未就绪")
        # P1-4（v19.4.1）：先放行 HTTPException —— 否则注入拦截的 400
        # 会被下面的 except Exception 吞掉再包成 500，调用方无法区分
        # 「内容被拒」与「服务端故障」（实机冒烟：注入拦截返回 500）。
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"search_trace 失败: {e}")
            return {
                "status": "error",
                "trace": {"stages": [], "total_ms": 0, "final_count": 0},
                "results": [],
                **error_envelope(e),
            }

