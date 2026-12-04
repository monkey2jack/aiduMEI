"""ducky.hot.add — POST /add + job/coalesce 运维端点"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from functools import partial
import logging
import sqlite3
from datetime import datetime, timezone

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from ducky.api_models import AddRequest
from ducky.mem0_runtime import (
    _normalize_user_id,
    get_memory,
    lazy_import_layer1,
    register_salience_for_add,
)
from ducky.bank_contract import ensure_bank_registered, make_scope
from ducky.failure_ledger import feature_failed
from ducky.api_errors import api_error_detail
from ducky.mutation_journal import MutationUncertain, execute_request, execution_guard
from ducky.mutation_fallback import require_no_sdk_since, sdk_attempt_count as _sdk_attempt_count

logger = logging.getLogger("aiduMEM.hot")


def mutation_error_detail(exc):
    """Content-free error contract shared by /add and /update."""
    return {"status": "repair_required", "mutation_id": exc.mutation_id,
            "reason": exc.reason, "automatic_replay": False,
            "message": "Write outcome requires backend verification; do not blindly retry."}


def _index_direct_results(add_result, *, user_id: str, bank_id: str,
                          category: str | None) -> None:
    """Index every direct-write result in the batch's own bank and type ledger."""
    results = add_result if isinstance(add_result, list) else (
        add_result.get("results") if isinstance(add_result, dict) else [])
    for item in (results if isinstance(results, list) else []):
        if not isinstance(item, dict):
            continue
        memory_id = item.get("id") or item.get("memory_id")
        content = item.get("memory") or item.get("data") or ""
        if not (memory_id and content):
            continue
        try:
            from ducky.text_fts import _index_memory
            _index_memory(memory_id, content, user_id=user_id,
                          category=category, bank_id=bank_id)
        except MutationUncertain:
            raise
        except (ImportError, sqlite3.Error, OSError, RuntimeError,
                ValueError, TypeError) as exc:
            feature_failed("index_memory", exc)
            logger.warning("FTS index on add 失败: %s", type(exc).__name__)
            raise
        try:
            from ducky.memory_types import classify_and_sync_memory
            classify_and_sync_memory(memory_id, content, user_id=user_id,
                                     bank_id=bank_id)
        except MutationUncertain:
            raise
        except (ImportError, sqlite3.Error, OSError, RuntimeError,
                ValueError, TypeError, AttributeError) as exc:
            feature_failed("memory_type_classify", exc)
            logger.warning("六型分类失败: %s", type(exc).__name__)
            raise


def _store_ingress(user_id, bank_id, messages_json, md, _full_text, text_preview):
    """Called only under a durable request/job intent and the scope lock."""
    ensure_bank_registered(make_scope(user_id, bank_id))
    # 📼 v19.4.0 明镜工程 Phase 1: Verbatim Vault 原文保真层
    # 注入防御通过后，把逐字原文并行落库（mem0 抽取之外的第二层）。
    # 幂等去重 + 失败干净降级，绝不阻断主链路。
    try:
        from ducky.verbatim_vault import store_verbatim
        store_verbatim(user_id, messages_json, md, bank_id=bank_id)
    except MutationUncertain:
        raise
    except Exception as _ve:
        feature_failed("store_verbatim", _ve)
        logger.debug(f"📼 [VerbatimVault] 原文落库跳过: {_ve}")

    # f0.3 (C1 / S-1): a session summary records which sources it was
    # derived from, in every engine mode (local/lite never create a
    # vector payload), so deleting a source can cascade to it.
    # No-op for ordinary writes; never raises.
    from ducky.session_distill import record_summary_sources
    record_summary_sources(user_id, bank_id, md, _full_text)
    # Keep the raw record but never promote a probe into facts or local vectors.
    from ducky.write_policy import recall_exclusion_reason
    if recall_exclusion_reason(_full_text, md):
        return

    # 🐙 v16.0 Opus Octopod (opus八爪鱼): 写入前触发隐式冲突检测与消解
    try:
        from ducky.conflict_resolver import scan_and_resolve_text_conflicts
        scan_and_resolve_text_conflicts(text_preview, user_id=user_id, bank_id=bank_id)
    except MutationUncertain:
        raise
    except Exception as _ce:
        logger.warning(f"🐙 [ConflictResolver] 隐式检测异常: {_ce}")

    # 🧩 v20.1 WP-A: 确定性抽取层 —— LLM 之外的第二事实来源。
    # 放在路由层（异步分发之前）：同步 / async job / coalesce 三条
    # 通路都必然经过这里，且看到的是合并前的原始请求文本。
    # LLM 空返回时，日期/版本/指令/偏好等硬事实仍有确定性通路落
    # facts 层（source='pattern_extract'，可按来源精确清除）。
    # 失败进 failure_ledger，绝不阻断主链路。
    try:
        from ducky.pattern_extract import extract_and_store
        extract_and_store(_full_text, user_id=user_id,
                          bank_id=bank_id,
                          recorded_at=md.get("recorded_at"))
    except MutationUncertain:
        raise
    except Exception as _pe:
        feature_failed("pattern_extract", _pe)
        logger.warning(f"🧩 [PatternExtract] 确定性抽取跳过: {_pe}")

    # 🪫 v20.2 自动挡（WP-F/WP-H）：
    # ① 原文本地向量 —— lite 挡语义召回的语料，路由层单点写入
    #    （三条通路全覆盖，与 pattern_extract 同位置哲学），软失败
    #    进欠账绝不阻断。
    # ② lite 挡分流 —— 云嵌入熔断期间完全绕开 mem0 主体（LLM 蒸馏
    #    + 云向量整笔进欠账，升挡后重放走完整管线），确定性层
    #    （pattern facts / verbatim / 本地向量）已在上方全部落完。
    #    挡位如实回给调用方，蒸馏延迟不装没事。
    try:
        from ducky.dual_index import upsert_local_verbatim
        upsert_local_verbatim(user_id, bank_id, _full_text)
    except MutationUncertain:
        raise
    except Exception as _lv:
        feature_failed("dual_index_local", _lv)
        logger.debug(f"🪫 [DualIndex] 原文本地向量跳过: {_lv}")


def _native_kernel() -> bool:
    from ducky.mem0_runtime import native_kernel_active
    return native_kernel_active()


def _write_mode():
    from ducky.engine_mode import cloud_leg_enabled
    from ducky.gear import current_mode
    return "local" if not cloud_leg_enabled() else current_mode()


def _local_response(mode, user_id, bank_id, messages, metadata):
    if mode == "local":
        return {"status": "ok", "action": "local_only", "engine_mode": "local",
                "detail": "本地档：按部署配置写入本地原文、硬事实和索引"}
    from ducky.dual_index import enqueue_cloud_add
    enqueue_cloud_add({"messages": messages, "metadata": dict(metadata)}, user_id, bank_id)
    return {"status": "ok", "action": "deferred_distillation", "engine_mode": "lite",
            "detail": "硬事实与原文已落库，云端蒸馏已入欠账，待恢复后补算"}


def _mark_job_failed(job_id):
    from ducky.add_speed import job_update
    try:
        job_update(job_id, status="error")
    except (OSError, sqlite3.Error, RuntimeError, KeyError):
        # The durable queued/started record remains recoverable on startup.
        logger.error("Cannot persist failed job state: %s; repair required", job_id)


def _admit_job(job_id, user_id, bank_id, callback):
    try:
        with execution_guard(user_id, bank_id, job_ids=[job_id]):
            return callback()
    except Exception as exc:
        _mark_job_failed(job_id)
        raise MutationUncertain(job_id) from exc


def _direct_write(mem, uid, msgs, meta, infer_effective, *, bank_id, note=None):
    """确定性直写（layer1 之外的兜底通路）。infer_effective 由
    调用方决定：非 LLM 故障透传调用方的 infer（v20 纪律——显式
    免抽取不许偷偷变回 LLM 抽取）；LLM 故障/挡位 open 强制
    False（否则 fallback 里还藏着一次 mem0 内部 LLM 调用 ——
    2026-08-26 实弹里网关恰好复活才没暴露的洞）。"""
    from ducky.origin_context import set_origin_from_metadata, reset_origin, is_session_summary
    attempts_before = _sdk_attempt_count(uid, bank_id)
    _origin_token = set_origin_from_metadata(meta)  # v21 收口 🟢-1：token 配对
    try:
        try:
            add_result = mem.add(msgs, user_id=uid, metadata=meta,
                                 infer=infer_effective)
        except MutationUncertain:
            raise
        except Exception as _de:
            # fallback 自身纯化：直写内层再撞 LLMError（infer=True
            # 且 LLM 恰在此刻死）→ 上报挡位并就地降为 infer=False，
            # 绝不让 fallback 自己 500。非 LLM 异常照旧上抛。
            if type(_de).__name__ != "LLMError":
                raise
            require_no_sdk_since(attempts_before, uid, bank_id, _de)
            from ducky.gear import is_content_rejection, record_llm_failure
            _rejected = is_content_rejection(_de)
            if not _rejected:
                record_llm_failure(str(_de))
            logger.warning("直写内层 LLM 失败（%s），就地降为确定性直写",
                           "服务商拒绝本条内容" if _rejected else type(_de).__name__)
            # v20.2.5（用户实测 🟢）：把降级语义说人话 —— 用户看到 skipped_llm_error
            # 不知道自己的内容到底存没存进去。原文已落库、蒸馏待补，
            # 这两件事都得说出来。机器可读的枚举值保留在 code 里。
            note = note or ("skipped_llm_content_rejected" if _rejected else "skipped_llm_error")
            add_result = mem.add(msgs, user_id=uid, metadata=meta,
                                 infer=False)
        # v21.2 M2/M1：复位**之前**先把 origin 捞出来 —— 下面的
        # sidecar 打标与 episode 登记都要用它，复位后就读不到了。
        from ducky.origin_context import get_origin as _get_origin
        _origin_snapshot = _get_origin()
    finally:
        reset_origin(_origin_token)
    # 🏷️ v21.0 收口（生产用户审计 🔴-1）：主链路 mem0 产物的出身
    # 登记进 sidecar——infer 用过 LLM 即 reasoned，直写即 user_provided。
    try:
        from ducky.epistemic import stamp_memory_refs
        _rs = add_result if isinstance(add_result, list) else (add_result.get("results") if isinstance(add_result, dict) else [])
        _refs = [r.get("id") or r.get("memory_id") for r in _rs if isinstance(r, dict)]
        # v22.1（建议一）：is_bot=True 的记忆默认降权——
        # 多 bot 协作或群聊场景，转述内容可能误记为「用户的原始偏好」，
        # 身份认知倒挂。bot 记忆标 fuzzy（而非 reasoned），检索排序靠后。
        # f0.5（fork 审计 F05）：身份注记的落库点在 layer1._index_after_add
        # （真实缝位——layer1 吞掉 mem0 results 后路由层拿不到 ref；CLI 实测
        # 2026-10-21 证明本函数的同名 stamp 是死缝位，生产零日志）。这里只
        # 保留 is_bot 降权判定（v22.1 语义），author_unknown 注记见 layer1。
        _is_bot = bool((meta or {}).get("_origin_is_bot"))
        _declared_inferred = (meta or {}).get("source_type") == "inferred"
        _mode = "fuzzy" if _is_bot else ("reasoned" if infer_effective or is_session_summary(meta)
                                         or _declared_inferred else "user_provided")
        _epi_source = str((meta or {}).get("_origin_agent") or "add")
        stamp_memory_refs([r for r in _refs if r],
                          _mode,
                          user_id=uid, bank_id=bank_id,
                          source=_epi_source,
                          origin=_origin_snapshot)
        # v21.2 M1：同一批 refs 登记为本 session 当前 episode 的一步。
        # 无 session_id（cron / 后台作业）一律不记 —— 轨迹统计只认
        # 真有会话的写入，不许被无主写入稀释。失败留待核验。
        try:
            from ducky.evolve_mem import record_episode_step
            record_episode_step([r for r in _refs if r],
                                session_id=_origin_snapshot[1],
                                user_id=uid, bank_id=bank_id)
        except MutationUncertain:
            raise
        except Exception as _ee:
            logger.warning("episode step 登记失败: %s", type(_ee).__name__)
            raise
    except MutationUncertain:
        raise
    except Exception as _se:
        logger.warning("epistemic sidecar 打标失败: %s", type(_se).__name__)
        raise
    register_salience_for_add(add_result, user_id=uid, bank_id=bank_id)
    # A queued batch owns this bank, regardless of which later
    # request registered the process-global callback.
    _index_direct_results(add_result, user_id=uid, bank_id=bank_id,
                          category=(meta or {}).get("category"))
    out = {"status": "ok", "action": "direct"}
    if note:
        # 诚实注记（additive，不动既有契约）：这条写入没做蒸馏。
        out["distillation"] = note
        # v20.2.5（用户实测 🟢）：机器可读的枚举值留在 `distillation`
        # 不动（既有调用方在判等），人话另开一个字段。
        # 用户看到裸的 `skipped_llm_error` 不知道自己的内容到底存没存
        # 进去 —— 而答案是「原文已落库、蒸馏待补」，这两件事都得说。
        _human = {
            "skipped_llm_error": "LLM 暂不可用：原文与硬事实已落库，"
                                 "语义蒸馏待恢复后补算",
            "skipped_llm_content_rejected": "模型服务商拒绝处理这段内容：原文与硬事实已落库，"
                                            "本条不做语义蒸馏",
            "deferred_distillation": "LLM 挡位打开：本次跳过蒸馏，"
                                     "原文已落库，恢复后补算",
            "local_only": "本地档：仅写本地索引，未使用任何云端服务",
        }.get(note)
        if _human:
            out["distillation_note"] = _human
    return out


def _run_pipeline(mem, uid, msgs, meta, *, bank_id, infer):
    # Every batch carries its own explicit scope; no last-request closure.
    # ⚙️ v20.2.2 LLM 腿挡位：open 态不再逐请求撞超时——直接
    # 确定性直写秒回（原文/硬事实/云向量照落，内容照样可召回；
    # 欠的只是蒸馏精修，故障账本与事件账本可查）。closed/half-open
    # 走真实蒸馏，半开拿真实写入当探针（命门教训）。
    # native 内核 /add 只存原话(不调 LLM,蒸馏走 /session/distill):按 infer=False 走,不给 LLM 挡位记假信号
    from ducky.mem0_runtime import native_kernel_active
    batch_infer = bool(infer) and not native_kernel_active()
    attempts_before = _sdk_attempt_count(uid, bank_id)
    from ducky.origin_context import set_origin_from_metadata, reset_origin
    _origin_token = set_origin_from_metadata(meta)  # v21 收口 🟢-1：token 配对
    from ducky.gear import record_llm_failure, record_llm_success, should_try_llm
    try:
        _try_llm = should_try_llm()
    except MutationUncertain:
        raise
    except Exception:
        _try_llm = True
    try:
        if not _try_llm and batch_infer:
            return _direct_write(mem, uid, msgs, meta, False, bank_id=bank_id,
                                 note="skipped_llm_gear_open")
        _r = lazy_import_layer1()(
            mem, msgs, uid, meta,
            bank_id=bank_id, infer=batch_infer,
        )
        # 成功信号只在 LLM 真被使用过时上报（infer=False 的
        # layer1 整段跳过 LLM——记成功就是假信号）。
        if batch_infer:
            record_llm_success()
        # 🏷️ v21.0 收口：主链路打标在 layer1 _index_after_add
        # （本包装器吞掉 results，路由层拿不到 ref）
        return _r
    except MutationUncertain:
        raise
    except Exception as e:   # P2-5（v19.4.1）：ImportError 是 Exception 子类，元组冗余
        feature_failed("index_memory", e)
        logger.warning("Layer 1 failed; checking durable evidence before fallback")
        # 信号纯净（Y2 教训的写侧版）：只有 LLMError 形态计入
        # LLM 腿；FTS/salience 等非 LLM 崩溃不许污染挡位。
        if type(e).__name__ == "LLMError" and _sdk_attempt_count(uid, bank_id) == attempts_before:
            require_no_sdk_since(attempts_before, uid, bank_id, e)
            from ducky.gear import is_content_rejection
            _rejected = is_content_rejection(e)
            if not _rejected:
                record_llm_failure(str(e))
            return _direct_write(mem, uid, msgs, meta, False, bank_id=bank_id,
                                 note=("skipped_llm_content_rejected" if _rejected
                                       else "skipped_llm_error"))
        # A later index/gear failure does not prove the SDK wrote nothing.
        # Let the outer request/job journal hold the operation for repair.
        raise
    finally:
        reset_origin(_origin_token)  # 🟢-1：配对复位（含降级分支返回前）


def _execute_batch(mem, uid, msgs, meta, job_ids, *, bank_id="default", infer=True):
    """合并包 / 单条异步包统一执行，并把结果回写到所有关联 job。"""
    jids = list(job_ids or [])
    with execution_guard(uid, bank_id, job_ids=jids):
        return _run_batch(mem, uid, msgs, meta, jids, bank_id=bank_id, infer=infer)


def _run_batch(mem, uid, msgs, meta, jids, *, bank_id, infer):
    from ducky.add_speed import job_update
    try:
        return _run_batch_inner(mem, uid, msgs, meta, jids, bank_id=bank_id, infer=infer, job_update=job_update)
    finally:
        # f0.8+ C：后台批次在 HTTP 响应之后才落库 —— 中间件那次作废早了，这里再作废一次。
        try:
            from ducky.search_cache import invalidate_user
            invalidate_user(uid)
        except (ImportError, OSError, ValueError, TypeError, RuntimeError):
            pass


def _run_batch_inner(mem, uid, msgs, meta, jids, *, bank_id, infer, job_update):
    try:
        for jid in jids:
            job_update(jid, status="running")
        result = _run_pipeline(mem, uid, msgs, meta or {}, bank_id=bank_id,
                               infer=infer)
        # 标注 coalesce 信息到 result.details
        if isinstance(result, dict):
            details = dict(result.get("details") or {})
            if (meta or {}).get("coalesced"):
                details["coalesced"] = True
                details["coalesce_count"] = (meta or {}).get("coalesce_count")
                details["coalesce_reason"] = (meta or {}).get("coalesce_reason")
                details["coalesce_profile"] = (meta or {}).get("coalesce_profile")
                result = {**result, "details": details}
        payload = {"status": "done", "result": result}
        if jids:
            primary, *rest = jids
            job_update(primary, **payload)
            for jid in rest:
                job_update(
                    jid,
                    status="done",
                    result={
                        **(result if isinstance(result, dict) else {"status": "ok"}),
                        "coalesce_follower": True,
                        "primary_job_id": primary,
                    },
                )
        return result
    except Exception as be:
        logger.error(f"add batch failed jobs={jids}: {be}")
        for jid in jids:
            _mark_job_failed(jid)
        raise


def _dispatch_async(req, background_tasks, job_id, messages_json, md, infer_flag,
                    text_preview, run_batch, finalize):
    from ducky.add_speed import coalesce_should_buffer, coalesce_enqueue, job_update
    # 短句连发 → 合并队列（省 LLM）
    should, why = coalesce_should_buffer(
        req.user_id, messages_json, md, async_mode=True
    )
    if should:
        enq = coalesce_enqueue(
            req.user_id, messages_json, md, job_id=job_id,
            bank_id=req.bank_id,          # F-04：scope 随 batch 落库
            infer=infer_flag,
        )
        # 若顺带带出已到期的旧包 / 满额包，立刻后台执行
        batches = []
        if enq.get("merged_ready") and enq.get("messages"):
            batches.append({
                "user_id": enq.get("user_id") or req.user_id,
                "bank_id": enq.get("bank_id") or req.bank_id,
                "infer": bool(enq.get("infer", infer_flag)),
                "messages": enq["messages"],
                "metadata": enq.get("metadata") or md,
                "job_ids": enq.get("job_ids") or [job_id],
            })
        for extra_batch in (enq.get("also_ready") or []):
            batches.append(extra_batch)

        for b in batches:
            background_tasks.add_task(
                run_batch,
                b["user_id"],
                b["messages"],
                b.get("metadata") or {},
                b.get("job_ids") or [],
                bank_id=b.get("bank_id") or req.bank_id,
                infer=bool(b.get("infer", infer_flag)),
            )

        if enq.get("buffered"):
            job_update(
                job_id,
                status="coalescing",
                result={
                    "status": "coalescing",
                    "action": "coalesce_buffered",
                    "count": enq.get("count"),
                    "key": enq.get("key"),
                    "profile": enq.get("profile"),
                    "idle_sec": enq.get("idle_sec"),
                    "window_sec": enq.get("window_sec"),
                },
            )
            # Accepted input is durable; backend completion still awaits ACK.
            return finalize({
                "status": "accepted",
                "durable": False,
                "accepted_durable": True,
                "action": "coalesce_buffered",
                "job_id": job_id,
                "infer": infer_flag,
                "message": "短句已入合并队列，空闲后一次总结落库",
                "preview": text_preview,
                "coalesce": {
                    "count": enq.get("count"),
                    "key": enq.get("key"),
                    "profile": enq.get("profile"),
                    "idle_sec": enq.get("idle_sec"),
                    "window_sec": enq.get("window_sec"),
                },
            }, provisional=True)
        # 当前句触发了满额即时冲刷
        return finalize({
            "status": "accepted",
            "durable": False,
            "accepted_durable": True,
            "action": "coalesce_flushed",
            "job_id": job_id,
            "infer": infer_flag,
            "message": "合并包已提交后台总结落库",
            "preview": text_preview,
            "coalesce": {
                "count": enq.get("count"),
                "reason": enq.get("flush_reason"),
                "key": enq.get("key"),
                "profile": enq.get("profile"),
            },
        }, provisional=True)

    # 不进合并：单条异步
    def _bg_job(jid=job_id, msgs=messages_json, meta=md,
                uid=req.user_id, bid=req.bank_id, inf=infer_flag):
        run_batch(uid, msgs, meta, [jid], bank_id=bid, infer=inf)

    background_tasks.add_task(_bg_job)
    return finalize({
        "status": "accepted",
        "durable": False,
        "accepted_durable": True,
        "action": "async_queued",
        "job_id": job_id,
        "infer": infer_flag,
        "message": "已收下，后台正在总结落库",
        "preview": text_preview,
        "coalesce_skip": why,
    }, provisional=True)


def register_add_routes(app: FastAPI) -> None:
    @app.post("/add")
    def add(req: AddRequest, background_tasks: BackgroundTasks = None, request: Request = None):
        """写入记忆 — 高速路径：计时 / 快路径 / 缓存 / 会话合并 / 可选异步回执

        async_mode=true（或 body 里 "async": true）时：
          立刻返回 accepted + job_id，后台完成 LLM 抽取落库。
        短句连发（async）：进入 coalesce 队列，idle/window 到后合并一次 LLM。
        默认同步：完整抽取后返回，兼容旧调用方。
        """
        # Only pre-intent validation failures release this request's claim.
        # Once work is durable, its repair/replay receipt remains authoritative.
        _idem_claimed: list = []
        durable_owned: list = []
        _gate_receipts: list = []      # f0.8 ②：被开了拦截的原则拿走的条目（回执，不含正文）

        def _release_failed_claim():
            if durable_owned or not _idem_claimed:
                return
            k, uid, bid = _idem_claimed.pop()
            try:
                from ducky import idempotency
                idempotency.release(k, uid, bid,
                                    claimed_at=idempotency.claim_token(idempotency_state))
            except Exception as _re:
                logger.warning(f"失败出口释放幂等键失败（key={k}）: {_re}")

        try:
            # v20.3.1（九份审计 P1-1）：Idempotency-Key header 支持。
            # Release Notes 曾宣称 header 形态，实际只认 body 字段 —— 照
            # 发布说明集成的调用方（网关/SDK 重试语义都走 header）静默失去
            # 幂等保护。header 优先级低于 body 显式值，两路同键不冲突。
            if request is not None and not req.idempotency_key:
                header_key = (request.headers.get("idempotency-key") or "").strip()
                if header_key:
                    req.idempotency_key = header_key
            # 🔴P1-4: 统一规范化 user_id，杜绝脏租户与空租户写入
            scope = make_scope(req.user_id, req.bank_id)
            req.user_id = _normalize_user_id(scope.user_id) if scope.user_id else "default"
            req.bank_id = scope.bank_id
            from ducky.scope_auth import sanitize_memory_structure
            req = req.model_copy(update={"metadata": sanitize_memory_structure(req.metadata)})
            # f0.7+ 原则 7：最先屏蔽密钥/证件片段——幂等载荷、变更日志、异步作业都只见屏蔽后的正文。
            from ducky import write_policy
            # f0.7.5：先把消息收敛成 {role, content:str}（多模态 / 杂键不再绕过清洗），
            # metadata 字符串值同样过原则 7（结案留账 #3）。
            # f0.7.6（外审 R2-09）：字符串形态的 JSON messages 先还原成结构再打码——
            # 按纯文本打码时 `\u0070assword` 这类 JSON 转义认不出，原文会进幂等载荷与变更日志。
            # f0.8+（外审 R3-05）：精华签名按调用方交来的原文验（打码 / 清洗之前）
            _seal_src = req.messages
            if isinstance(req.messages, str) and req.messages.strip().startswith(("[", "{")):
                try:
                    _parsed = json.loads(req.messages)
                except ValueError:
                    _parsed = None
                if isinstance(_parsed, (list, dict)):
                    req = req.model_copy(update={"messages": _parsed})
            req = req.model_copy(update={
                "messages": write_policy.normalize_message_shapes(req.messages),
                "metadata": write_policy.redact_metadata(req.metadata)})
            _early_msgs, _early_kinds = write_policy.redact_messages_struct(req.messages)
            if _early_kinds:
                req = req.model_copy(update={"messages": _early_msgs})
            # v0.3++ A1：所有租户写入口经过同一 caller/scope 政策点。
            # action=write 禁止借用只读 grant 替他殿写入。
            from ducky.scope_auth import require_scope_access
            require_scope_access(req.user_id, req.caller_user_id,
                                 bank_id=req.bank_id, action="write")
            # v20.1.1（N-1）：写路径限流——拦失控循环，不拦正常流量
            # （默认 120/min，生产 14 天分钟峰值 35 的 3.4 倍）。
            from ducky.rate_guard import add_global_rate_limit, add_rate_limit, check_rate
            # v20.4.0（P1-8 · Kimi P2-3）：叠加进程级全局桶 —— 轮换 user_id
            # 绕不过总量上限。
            _retry = check_rate("add", req.user_id, limit=add_rate_limit(),
                                global_limit=add_global_rate_limit())
            if _retry is not None:
                raise HTTPException(
                    status_code=429,
                    detail=f"写入频率超限（租户 {req.user_id}）：默认护栏用于拦截失控循环，"
                           f"{_retry}s 后重试；上限可经 AIDUMEI_RATE_ADD_PER_MIN / "
                           f"AIDUMEI_RATE_ADD_GLOBAL_PER_MIN 调整（0=关闭）",
                    headers={"Retry-After": str(_retry)},
                )
            # v20.3 user-audit P2: retries must not create duplicate memories.
            from ducky import idempotency
            idempotency_payload = deepcopy({
                "messages": req.messages,
                "user_id": req.user_id,
                "bank_id": req.bank_id,
                "infer": req.infer,
                "async_mode": req.async_mode,
                "metadata": req.metadata,
            })
            idempotency_state = idempotency.claim(
                req.idempotency_key, req.user_id, req.bank_id, idempotency_payload
            )
            if idempotency_state["action"] == "replay":
                response = dict(idempotency_state.get("response") or {})
                response["idempotency_replayed"] = True
                response["request_id"] = idempotency_state["key"]
                return response
            if idempotency_state["action"] == "pending":
                raise HTTPException(409, {
                    "status": idempotency_state.get("reason") or "pending",
                    "mutation_id": idempotency_state.get("job_id"),
                    "automatic_replay": False,
                    "message": "Request is in flight or requires verified repair before retry.",
                })
            if idempotency_state["action"] == "new" and idempotency_state.get("key"):
                _idem_claimed.append(
                    (req.idempotency_key, req.user_id, req.bank_id))
            if idempotency_state["action"] == "conflict":
                raise HTTPException(
                    409,
                    "idempotency_key is already bound to a different payload",
                )

            def _finalize_and(resp: dict, provisional: bool = False) -> dict:
                """v20.3.1（九份审计 P0-5）：早返回路径的幂等收口。

                上一版 finalize 只挂在同步完整路径的末尾，local/lite/async
                三类早返回全部漏落账 —— response_json 恒 NULL，客户端在
                TTL 内重试被判 pending 而不是 replay，幂等保护恰在 local
                档（用户最可能首跑的档）失效。每条早返回构造完响应都
                过这里：落账 + 回填 request_id，一个实现不抄五遍。

                Async hand-offs are provisional. The durable job journal
                remains authoritative even if legacy key settlement fails.
                """
                if _gate_receipts and "gated" not in resp:
                    resp = {**resp, "gated": list(_gate_receipts)}
                if req.idempotency_key and idempotency_state["action"] != "disabled":
                    from ducky import idempotency
                    resp = {**resp, "request_id": req.idempotency_key}
                    idempotency.finalize(
                        req.idempotency_key, req.user_id, req.bank_id, resp,
                        claimed_at=idempotency.claim_token(idempotency_state),
                        provisional=provisional,
                    )
                    _idem_claimed.clear()  # P0-1：已落账/已移交作业，失败释放不再适用
                return resp


            from ducky.add_speed import (
                ensure_coalesce_worker,
                job_create,
                load_speed_cfg,
                messages_to_text,
                patch_llm_for_speed,
                register_coalesce_flusher,
            )

            mem = get_memory()
            patch_llm_for_speed(mem)

            # 解析 messages
            if isinstance(req.messages, str):
                try:
                    messages_json = json.loads(req.messages) if req.messages.strip().startswith(("[", "{")) else req.messages
                except ValueError:
                    # 收窄自 except Exception：这里唯一可能抛的是 json 解析失败
                    # （JSONDecodeError 继承 ValueError）。原来的宽捕获会连带
                    # 吞掉 MemoryError / KeyboardInterrupt 之外的一切系统级异常，
                    # 让「进程出事」伪装成「这串文本不是 JSON」。降级本身是对的，
                    # 不是 JSON 就按纯文本存，所以无需记录。
                    messages_json = req.messages
            else:
                messages_json = req.messages

            # 兼容 async / async_mode
            async_flag = bool(getattr(req, "async_mode", False))
            extra = getattr(req, "__pydantic_extra__", None) or {}
            # v20：免抽取写入开关。默认 True＝生产语义不变。
            infer_flag = bool(getattr(req, "infer", True))
            if not async_flag and isinstance(extra, dict):
                async_flag = bool(extra.get("async") or extra.get("async_mode"))
            # metadata 里也可带 async
            md = dict(req.metadata or {})
            # v20: bank scope is carried as explicit metadata for mem0/Qdrant
            # payloads and for every downstream storage layer.  It is never
            # inferred from a table name or a free-form user string.
            md["bank_id"] = req.bank_id
            # f0.8：source_type / basis 是服务端保留字段——调用方只能降格为 inferred，不能自封 direct
            write_policy.neutralize_client_provenance(md)

            # 🧬 v21 F2：溯源三件套进 md 保留键（调用方显式传了优先；
            # 缺省留空——如实，不编造）。同步/async job/coalesce 三条
            # 通路共享这一份 md，各自在 _run_pipeline 入口落 context。
            from ducky.origin_context import extract_origin_fields
            _oa, _os, _ot = extract_origin_fields(extra, md)
            md.setdefault("_origin_agent", _oa)
            md.setdefault("_origin_session_id", _os)
            md.setdefault("_origin_turn", _ot)
            # f0.7.6（外审 R2-10）：metadata 里自带的溯源键同样过字符集白名单
            from ducky.origin_context import safe_origin_id
            for _k in ("_origin_agent", "_origin_session_id"):
                md[_k] = safe_origin_id(md.get(_k))
            # f0.8+（外审 R3-05 / R3-08）：会话精华身份只认服务端签名；来源由谁断言由服务端按凭据记下
            from ducky import distill_seal
            distill_seal.settle(md, _seal_src, req.user_id, req.bank_id)
            # Keep old idempotency wire digests and signed-summary validation
            # intact; unwrap only after those checks, before every storage path.
            from ducky.pi_envelope import clean_pi_messages
            messages_json, _pi_unwrapped = clean_pi_messages(messages_json, md)
            if _pi_unwrapped and not messages_to_text(messages_json).strip():
                raise HTTPException(422, {"status": "rejected",
                                          "reason": "pi_bridge_envelope_only",
                                          "automatic_replay": False,
                                          "message": "Not stored: bridge envelope contains no user content."})
            if _pi_unwrapped:
                md["pi_envelope_policy"] = "aiduCAT-v1"
            md["role_asserted_by"] = write_policy.caller_assertion()

            # Completed summaries must not be extracted a second time or
            # coalesced with other generations. This also covers older hooks.
            from ducky.origin_context import is_session_summary
            if is_session_summary(md):
                infer_flag = False
                md["no_coalesce"] = True

            # P0-1 写入侧自动时间戳（与生产环境对齐）：
            # 调用方未显式传 recorded_at 时自动补 UTC ISO 时间，供
            # 时间过滤（before/after）和三级时间戳回退使用。
            # 注意：仅新写入路径需要该时间戳。md 会被透传给 memory.add
            # 与 self-edit 合并路径的 memory.update；若在这里统一补上，
            # 合并会把旧记忆的 recorded_at 覆盖成「现在」，破坏 before/
            # after 时间推理。因此只在新增落库时补，合并不受影响。
            md.setdefault("recorded_at", datetime.now(timezone.utc).isoformat())
            # f0.6.1：event_at（事件发生时间）显式透传——调用方补录旧事时用；未传不造
            # （与 recorded_at 的语义分界：recorded_at=记录时刻兜底，event_at=事实发生时刻）
            # f0.6.2：顶层 event_at 同样透传（读线 engine.py 三级优先两级都认
            # item["event_at"]/item["metadata"]["event_at"]，写线此前只透传
            # metadata 形态 → 顶层形态被静默丢弃，写读形态不对称）。metadata
            # 显式传优先；未传不造默认值。
            _event_at = (req.metadata or {}).get("event_at")
            if _event_at is None and isinstance(extra, dict):
                _event_at = extra.get("event_at")
            # f0.7.6（外审 R2-10）：event_at 必须能解析成时间，否则丢弃（不透传任意字符串）
            from ducky.origin_context import safe_event_at
            _event_at = safe_event_at(_event_at)
            if _event_at is not None:
                md["event_at"] = _event_at
            else:
                md.pop("event_at", None)
            # f0.6.1 出处矩阵灰度开关（hark P1-2 / cue A12 的落点）：
            # on 时客户端自报的 _origin_is_bot 不再采信为"用户亲述"凭证——
            # Bearer 调用方一律按 ai_inferred 处理，user_provided 只留给
            # UI 会话主人（require UI session）。默认 off 保持现行为。
            if os.environ.get("AIDUMEI_ORIGIN_POLICY", "0").strip().lower() in ("1", "true", "yes"):
                from ducky.security.auth import current_request_auth_kind
                if current_request_auth_kind() == "bearer":
                    md["_origin_is_bot"] = 1
                    md.pop("_origin_agent", None) or md.setdefault("_origin_agent", "bearer-caller")

            # --- 🚀 v18.3 核心：原生多模态支持 (Phase 2) ---
            media_url = md.get("media_url") or md.get("image_url") or (extra.get("media_url") if isinstance(extra, dict) else None)
            vision_caption = ""
            if media_url:
                # 检查 Vision 模块开关
                try:
                    # f0.6.1：os 已在模块顶层导入（本轮补）——此处的函数内
                    # import os 会遮蔽顶层名，让同函数前段的 os 引用炸
                    # UnboundLocalError（94 条连坐失败根因），删。
                    from ducky.mem0_runtime import MEM0_CONFIG
                    if os.path.exists(MEM0_CONFIG):
                        with open(MEM0_CONFIG) as f:
                            _cfg = json.loads(f.read())
                            _features = _cfg.get("_features", {})
                            if not _features.get("vision", True):
                                logger.info("多模态 Vision 模块已禁用，跳过解析")
                                media_url = None  # 置空，走普通文本路径
                except (ImportError, OSError, ValueError, TypeError) as _fe:
                    logger.warning(f"读取 features 配置失败: {_fe}")

            if media_url:
                try:
                    from ducky.pipeline.memory_vision import extract_vision_caption
                    vision_caption = extract_vision_caption(media_url)
                    # 🟢23：vision 失败时返回以「图片解析失败」开头的字符串（非异常），
                    # 此前被无条件当作正常 caption 拼进 messages 落库，让失败信息变成一条记忆。
                    # 这里显式识别失败前缀，失败则不拼接、不回写 metadata。
                    if vision_caption and not vision_caption.startswith("图片解析失败"):
                        logger.info(f"成功提取多模态 Caption: {vision_caption[:50]}...")
                        # 把 caption 合并到 messages 供下游写入 DB
                        if isinstance(messages_json, list):
                            messages_json.append({"role": "user", "content": f"[附带多模态分析]: {vision_caption}"})
                        elif isinstance(messages_json, dict):
                            messages_json["content"] = f"{messages_json.get('content', '')}\n[附带多模态分析]: {vision_caption}"
                        else:
                            messages_json = f"{messages_json}\n[附带多模态分析]: {vision_caption}"

                        # 回写 metadata，以便底层能够存到新的 DB column
                        md["media_url"] = media_url
                        md["vision_caption"] = vision_caption
                    else:
                        logger.warning(f"多模态解析失败，跳过 caption 落库: {vision_caption}")
                except Exception as ve:
                    logger.error(f"多模态提取失败: {ve}")
            # ---------------------------------------------

            if not async_flag:
                async_flag = bool(md.pop("async", False) or md.pop("async_mode", False))

            # 2026-07-21：Hermes/飞书写入默认异步（体感起飞）
            # - force_sync=true 可强制同步
            # - async_sources / hermes category 自动 async
            # - async_default=true 时全局默认异步（仍可 force_sync 关掉）
            speed_cfg = load_speed_cfg()
            force_sync = bool(md.pop("force_sync", False) is True or md.get("sync") is True)
            if force_sync:
                async_flag = False
            elif not async_flag:
                src = str(md.get("source") or md.get("caller") or "").lower()
                cat = str(md.get("category") or "").lower()
                auto_sources = {
                    str(x).lower()
                    for x in (speed_cfg.get("async_sources") or [
                        "mem0_sync", "hermes", "hermes_memory",
                        "chat", "auto_memory", "memory_md",
                        "memory_trim", "user_trim", "cron", "cron_lesson", "state_archive",
                    ])
                }
                # 亲密/日记类 category 也默认异步（才能进 coalesce intimate）
                intimate_cats = {
                    str(k).lower()
                    for k, v in (speed_cfg.get("coalesce_profile_by_category") or {}).items()
                    if str(v).lower() == "intimate"
                }
                if (
                    src in auto_sources
                    or cat in auto_sources
                    or cat == "hermes_memory"
                    or cat in intimate_cats
                ):
                    async_flag = True
                elif bool(speed_cfg.get("async_default")):
                    async_flag = True

            from ducky.security.injection_guard import (
                neutralize_messages_struct,
                sanitize_messages_struct,
                validate_and_sanitize_memory_content,
            )
            _full_text = messages_to_text(messages_json)
            _is_safe, _, _rejection = validate_and_sanitize_memory_content(_full_text)
            if not _is_safe:
                logger.warning(f"🛡️ [InjectionGuard] POST /add 拦截注入: {_rejection}")
                raise HTTPException(
                    400,
                    f"Memory content rejected: {_rejection}. "
                    "If this is legitimate verbatim text (e.g. a quoted prompt-injection sample), "
                    "set AIDUMEM_INJECTION_GUARD_MODE=log_only to store it with a warning instead of "
                    "blocking.",
                )

            # v20.4.0（P1-9 · Kimi P2-1）：检测通过后**保结构**清洗控制字符，
            # 让 verbatim / pattern_extract / dual_index / mem0 / FTS 全部下游
            # 消费同一份净化字节 —— 与 /add/raw 落库 sanitized 的语义对齐。
            # （换行/回车/制表符保留；结构化 messages 只洗 content 字段。）
            messages_json = sanitize_messages_struct(messages_json)

            # v22.0（雷霆审计 A6）：控制字符清洗后，把正文里一切能伪装成
            # <memory> 边界的字面量中和（零宽字符打断）——落库前必须做，
            # 否则召回侧 shell 读线一看到 <memory> 就当「已包装」直接透传。
            messages_json = neutralize_messages_struct(messages_json)
            # f0.7+ 原则 7（直接拦，不走影子）：密钥/证件/签名只屏蔽那一段，整段邮件/超长原文拷贝整条拒收。
            # 在一切落库（原文柜、FTS、事实、向量）之前做，所以哪一层都拿不到原值。
            messages_json, _redacted = write_policy.redact_messages_struct(messages_json)
            _redacted = list(_early_kinds) + list(_redacted)
            messages_json, _dropped = write_policy.drop_secret_only_turns(messages_json)
            if _dropped:
                _redacted.append("secret_only_turn")
            _full_text = messages_to_text(messages_json)
            _block = write_policy.hard_block_reason(_full_text, summary=is_session_summary(md))
            if _block:
                write_policy.log_hard_block(user_id=req.user_id, bank_id=req.bank_id, reason=_block,
                                            text=_full_text, md=md)
                raise HTTPException(422, {"status": "rejected", "reason": _block,
                                          "message": "Not stored: aiduMEI keeps what a document or message "
                                                     "says, never a raw copy or a credential."})
            if _redacted:
                md["redacted"] = sorted(set(_redacted))
                logger.warning("🛡️ [WritePolicy] 写入前屏蔽 %d 处敏感片段: %s", len(_redacted),
                               ",".join(sorted(set(_redacted))))
            # f0.8 ②：开了拦截的原则（P1 机器噪声两类、P8 忘记黑名单、精华里的思考过程）在一切落库
            # 之前把那几条拿出去——P1/P8/思考过程进墓碑 7 天可恢复（f0.8+ R3-04）。其余照常写。
            messages_json, _gated = write_policy.enforce_messages(
                messages_json, md, user_id=req.user_id, bank_id=req.bank_id)
            if _gated:
                _gate_receipts.extend(_gated)
                logger.info("🛡️ [WritePolicy] 拦下 %d 条: %s", len(_gated),
                            ",".join(f"{g['principle']}:{g['reason']}" for g in _gated))
                if write_policy.nothing_left(messages_json):
                    return _finalize_and({"status": "ok", "action": "gated", "gated": _gated,
                                          "results": []})
                _full_text = messages_to_text(messages_json)
            text_preview = _full_text[:120]

            mode = _write_mode()
            # Probe-tagged turns stay durable as raw records, but must not
            # spend an LLM call or create derived facts/core/vector entries.
            from ducky.write_policy import recall_exclusion_reason
            effective_infer = infer_flag and not recall_exclusion_reason(_full_text, md)
            use_async = async_flag and background_tasks is not None and mode not in ("local", "lite")
            run_batch = partial(_execute_batch, mem)
            if mode not in ("local", "lite"):
                register_coalesce_flusher(run_batch)
                ensure_coalesce_worker()

            def _apply_validated():
                durable_owned.append(True)
                _store_ingress(req.user_id, req.bank_id, messages_json, md, _full_text, text_preview)
                if mode == "local" and _native_kernel():
                    # f0.7 P3（实验机从零安装实测）：native 没有本地备胎索引（dual_index 对 native 关闭），
                    # 本地档若照旧只走 _local_response，写入就落不进任何可召回的库——宿主写了等于没写。
                    # native /add 本就只存原话、不调 LLM，零外呼承诺不受影响；向量在本地档降为 FTS-only。
                    out = _direct_write(mem, req.user_id, messages_json, md, False, bank_id=req.bank_id)
                    return _finalize_and({**out, "infer": False, "engine_mode": "local"})
                if mode in ("local", "lite"):
                    return _finalize_and(_local_response(
                        mode, req.user_id, req.bank_id, messages_json, md))
                if use_async:
                    return _dispatch_async(req, background_tasks, job_id, messages_json,
                                           md, effective_infer, text_preview, run_batch, _finalize_and)
                out = _run_pipeline(mem, req.user_id, messages_json, md,
                                    bank_id=req.bank_id, infer=effective_infer)
                return _finalize_and({**out, "infer": infer_flag})

            if use_async:
                job_id = job_create({
                    "text_preview": text_preview, "user_id": req.user_id,
                    "bank_id": req.bank_id, "messages": messages_json,
                    "metadata": md, "infer": infer_flag,
                    "original_request": idempotency_payload,
                    "idempotency": idempotency.job_binding(
                        idempotency_state, req.idempotency_key, req.user_id, req.bank_id),
                })
                durable_owned.append(True)
                return _admit_job(job_id, req.user_id, req.bank_id, _apply_validated)
            return execute_request(req.user_id, req.bank_id, idempotency_payload,
                                   _apply_validated, request_key=req.idempotency_key)
        except MutationUncertain as exc:
            _release_failed_claim()  # scope refusal before our own intent can release safely
            raise HTTPException(409, mutation_error_detail(exc)) from exc
        # P1-4（v19.4.1）：先放行 HTTPException —— 否则注入拦截的 400
        # 会被下面的 except Exception 吞掉再包成 500，调用方无法区分
        # 「内容被拒」与「服务端故障」（实机冒烟：注入拦截返回 500）。
        except HTTPException:
            _release_failed_claim()  # P0-1：拒绝（400/503/...）不许押着幂等键
            raise
        except Exception as e:
            _release_failed_claim()  # only safe before any durable intent
            feature_failed("index_memory", e)
            feature_failed("store_verbatim", e)
            logger.error(f"add 失败: {e}")
            raise HTTPException(500, api_error_detail(e))


