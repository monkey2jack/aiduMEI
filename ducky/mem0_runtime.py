"""
ducky.mem0_runtime — mem0 单例 + 用量追踪 + lazy 模块 + salience 辅助
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
C 档 (2026-07-19) 从 api_server 抽出，语义不变。
对外仍由 api_server 再导出 get_memory，兼容 legacy_routes 的
`from api_server import get_memory`。
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from ducky.memory_salience import on_memory_accessed, on_memory_added

logger = logging.getLogger("aiduMEM.runtime")

from ducky.utils import BASE_DIR, LOG_DIR, DEFAULT_USER_ID, mem0_config_path

USAGE_FILE = os.path.join(LOG_DIR, "llm_usage.json")
MEM0_CONFIG = mem0_config_path()   # v20.2.4 F-22：支持 AIDUMEM_CONFIG_FILE


def _clear_qdrant_lock():
    """启动前清理 Qdrant 残留锁文件，防止服务崩溃后锁死"""
    try:
        # v20.3.2（外审 Gemini P2-3）：部署方设了 AIDUMEM_DATA_DIR 时，锁文件在那边，
        # 硬编码 BASE_DIR/data 会去清一个不存在的路径 —— 崩溃重启后真锁清不掉。
        from ducky.utils import DATA_DIR as _DATA_DIR
        qdrant_path = os.path.join(_DATA_DIR, "qdrant")
        lock_file = os.path.join(qdrant_path, ".lock")
        if os.path.exists(lock_file):
            os.remove(lock_file)
            logger.info("🔓 Qdrant 残留锁文件已清理")
    except Exception as e:
        logger.warning(f"Qdrant 锁清理跳过: {e}")

# ═══════════════════════════════════════════════
# §1  LLM & Embedding 用量追踪
# ═══════════════════════════════════════════════
_usage_lock = threading.Lock()
_llm_usage: dict = {}


def _load_usage():
    global _llm_usage
    if os.path.exists(USAGE_FILE):
        try:
            with open(USAGE_FILE) as f:
                _llm_usage = json.load(f)
        except Exception:
            _llm_usage = {}


def _save_usage():
    with open(USAGE_FILE, "w") as f:
        json.dump(_llm_usage, f, indent=2)


def _ensure_today() -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if today not in _llm_usage:
        _llm_usage[today] = {}
    return today


def _track_llm_usage(input_tokens: int, output_tokens: int, total_tokens: int):
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault(
            "llm", {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        )
        d["calls"] += 1
        d["input_tokens"] += input_tokens
        d["output_tokens"] += output_tokens
        d["total_tokens"] += total_tokens
        _save_usage()


def _track_embed_usage(total_tokens: int):
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault("embedding", {"calls": 0, "total_tokens": 0})
        d["calls"] += 1
        d["total_tokens"] += total_tokens
        _save_usage()


def _track_rerank_tokens(input_tokens: int = 0, total_tokens: int = 0):
    """记录 rerank 的 token 消耗（provider 响应带 usage 时调用；不计 calls）。

    v20 拆分：此前 provider 各自 +1 calls，但只有响应里带 usage 字段才会
    调用——Cohere 从来不带，导致 /usage 里 Cohere 一次都没"发生过"。
    现在 calls/failures/latency 统一由 rerank() 本体记账（每次真实外呼
    恰好一次），这里只加 token。
    """
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault(
            "rerank",
            {"calls": 0, "input_tokens": 0, "total_tokens": 0,
             "failures": 0, "latency_ms_sum": 0.0, "providers": {}},
        )
        d["input_tokens"] = d.get("input_tokens", 0) + input_tokens
        d["total_tokens"] = d.get("total_tokens", 0) + total_tokens
        _save_usage()


def _track_rerank_usage(provider: str = "", latency_ms: float = 0.0, failed: bool = False):
    """每次真实 rerank 外呼记一笔：calls / failures / 耗时 / 按 provider 细分。"""
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault(
            "rerank",
            {"calls": 0, "input_tokens": 0, "total_tokens": 0,
             "failures": 0, "latency_ms_sum": 0.0, "providers": {}},
        )
        d["calls"] = d.get("calls", 0) + 1
        d["failures"] = d.get("failures", 0) + (1 if failed else 0)
        d["latency_ms_sum"] = round(d.get("latency_ms_sum", 0.0) + latency_ms, 1)
        prov = d.setdefault("providers", {}).setdefault(provider or "unknown", {"calls": 0, "failures": 0})
        prov["calls"] += 1
        if failed:
            prov["failures"] += 1
        _save_usage()


def _track_decision_usage(task: str = "", input_tokens: int = 0, latency_ms: float = 0.0,
                          failed: bool = False, model: str = ""):
    """Count actual decision requests; cached decisions do not add calls."""
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault(
            "decision",
            {"calls": 0, "input_tokens": 0, "total_tokens": 0,
             "failures": 0, "latency_ms_sum": 0.0, "models": {}},
        )
        d["calls"] = d.get("calls", 0) + 1
        d["input_tokens"] = d.get("input_tokens", 0) + input_tokens
        d["total_tokens"] = d.get("total_tokens", 0) + input_tokens
        d["failures"] = d.get("failures", 0) + int(failed)
        d["latency_ms_sum"] = round(d.get("latency_ms_sum", 0.0) + latency_ms, 1)
        mod = d.setdefault("models", {}).setdefault(
            model or "unknown", {"calls": 0, "input_tokens": 0, "failures": 0})
        mod["calls"] += 1
        mod["input_tokens"] += input_tokens
        mod["failures"] += int(failed)
        _save_usage()


def track_vision_usage(input_tokens: int = 0, output_tokens: int = 0, total_tokens: int = 0):
    """追踪多模态 Vision API 用量（v18.3）"""
    today = _ensure_today()
    with _usage_lock:
        d = _llm_usage[today].setdefault("vision", {"calls": 0, "total_tokens": 0})
        d["calls"] += 1
        d["total_tokens"] += total_tokens or (input_tokens + output_tokens)
        _save_usage()


# ═══════════════════════════════════════════════
# §1b Reranker（懒加载配置 + requests 直发）
# ═══════════════════════════════════════════════

# ---------------------------------------------------------------------------
# Reranker provider registry
# Each entry knows how to: build the HTTP request, parse the response.
# Return shape: a list of {index, relevance_score} sorted descending.
# ---------------------------------------------------------------------------

_rerank_session = None


def _rerank_http():
    """复用 keep-alive 会话：每次新建 TLS 在生产实测 ~0.4s/次（f0.6+++ WP6）。"""
    global _rerank_session
    if _rerank_session is None:
        import requests
        _rerank_session = requests.Session()
    return _rerank_session


def _rerank_http_error(r) -> None:
    """非 200 一律抛错（只带状态码，不带响应体——响应体可能回显凭据错误详情）。

    v20 之前非 200 返回 []，401（key 失效）和「真没相关文档」在调用方
    完全无法区分，key 过期后重排序静默消失、检索质量悄悄退化。
    """
    if r.status_code != 200:
        raise RuntimeError(f"rerank HTTP {r.status_code}")


def _rerank_openai_rerank(cfg: dict, query: str, documents: list, top_n: int) -> list[dict]:
    """OpenAI-compatible rerank endpoint"""
    req = _rerank_http()
    r = req.post(
        f"{cfg['base_url']}/rerank",
        allow_redirects=False,  # f0.6 W-12：禁重定向（同 llm/decision 段）
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        },
        json={
            "model": cfg["model"],
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
        },
        timeout=cfg.get("_timeout", 10),
    )
    _rerank_http_error(r)
    results = r.json().get("results", [])
    meta = r.json().get("meta", {})
    tokens = meta.get("tokens", {})
    if tokens:
        _track_rerank_tokens(input_tokens=tokens.get("input_tokens", 0),
                             total_tokens=tokens.get("input_tokens", 0))
    return [{"index": x["index"], "relevance_score": x.get("relevance_score")} for x in results]


def _rerank_jina(cfg: dict, query: str, documents: list, top_n: int) -> list[dict]:
    """Jina AI rerank endpoint"""
    req = _rerank_http()
    r = req.post(
        "https://api.jina.ai/v1/rerank",
        allow_redirects=False,  # f0.6 W-12：禁重定向
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json={
            "model": cfg.get("model") or "jina-reranker-v3",
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
        },
        timeout=cfg.get("_timeout", 10),
    )
    _rerank_http_error(r)
    results = r.json().get("results", [])
    usage = r.json().get("usage", {})
    if usage.get("total_tokens"):
        _track_rerank_tokens(input_tokens=usage["total_tokens"],
                             total_tokens=usage["total_tokens"])
    return [{"index": x["index"], "relevance_score": x.get("relevance_score")} for x in results]


def _rerank_cohere(cfg: dict, query: str, documents: list, top_n: int) -> list[dict]:
    """Cohere / rerank endpoint"""
    req = _rerank_http()
    r = req.post(
        "https://api.cohere.com/v1/rerank",
        allow_redirects=False,  # f0.6 W-12：禁重定向
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        },
        json={
            "model": cfg.get("model") or "rerank-v3.5",
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
            "return_documents": False,
        },
        timeout=cfg.get("_timeout", 10),
    )
    _rerank_http_error(r)
    data = r.json()
    results = data.get("results", [])
    # Cohere 按 search_units 计费而非 token；此前这条路径从不记账，
    # /usage 里 Cohere 一次都"没发生过"。计入 token 栏并如实按单位记。
    units = (data.get("meta") or {}).get("billed_units", {}).get("search_units", 0)
    if units:
        _track_rerank_tokens(input_tokens=0, total_tokens=int(units))
    return [{"index": x["index"], "relevance_score": x.get("relevance_score")} for x in results]


def _rerank_openai_compatible(cfg: dict, query: str, documents: list, top_n: int) -> list[dict]:
    """Generic OpenAI-compatible rerank endpoint (e.g. Azure, vLLM, LiteLLM rerank)."""
    req = _rerank_http()
    base = cfg['base_url'].rstrip('/')
    url = f"{base}/rerank" if not base.endswith('/rerank') else base
    r = req.post(
        url,
        allow_redirects=False,  # f0.6 W-12：禁重定向
        headers={"Authorization": f"Bearer {cfg['api_key']}",
                 "Content-Type": "application/json"},
        json={
            "model": cfg["model"],
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
        },
        timeout=cfg.get("_timeout", 10),
    )
    _rerank_http_error(r)
    data = r.json()
    results = data.get("results", [])
    usage = data.get("usage", {})
    if usage and usage.get("total_tokens"):
        _track_rerank_tokens(input_tokens=usage["total_tokens"],
                             total_tokens=usage["total_tokens"])
    return [{"index": x["index"], "relevance_score": x.get("relevance_score")} for x in results]


RERANK_PROVIDERS = {
    "siliconflow": _rerank_openai_rerank,
    "jina": _rerank_jina,
    "cohere": _rerank_cohere,
    "openai_compatible": _rerank_openai_compatible,
    # aliases — make config forgiving
    "sf": _rerank_openai_rerank,
    "openai": _rerank_openai_compatible,
    "azure": _rerank_openai_compatible,
    "vllm": _rerank_openai_compatible,
    "litellm": _rerank_openai_compatible,
}

# default provider back-compat: old configs without provider field
DEFAULT_RERANK_PROVIDER = "openai_compatible"


def _load_rerank_config() -> dict:
    """Read the latest small config file on every call, including across workers.

    Atomic configuration saves take effect on the next request. Keeping no
    process cache also makes direct file replacement and key rotation effective.
    An in-flight request may finish with the configuration it already read.
    """
    try:
        raw = {}
        if os.path.exists(MEM0_CONFIG):
            with open(MEM0_CONFIG, encoding="utf-8") as f:
                raw = json.load(f)
        section = raw.get("rerank") or raw.get("reranker") or {}
        resolved = _resolve_api_keys({"rerank": {"config": section.get("config") or {}}})
        rc = resolved["rerank"]["config"]
        return {
            # Older configurations without a switch remain automatic.
            # Invalid non-boolean values fail closed instead of turning on.
            "enabled": section.get("enabled", True) is True,
            "provider": section.get("provider") or DEFAULT_RERANK_PROVIDER,  # f0.7：null 也回落默认(UI 首配会写 null)
            "model": rc.get("model", ""),
            "base_url": rc.get("openai_base_url", ""),
            "api_key": rc.get("api_key", ""),
        }
    except Exception as e:
        logger.warning("rerank config load failed: %s", type(e).__name__)
        return {"enabled": False, "config_error": type(e).__name__}


# v20 P0-4：rerank 逐请求遥测。线程本地——FastAPI 同步端点每个请求跑在
# 独立线程里，/search 链路（search → hybrid → scoring → rerank）全程同线程，
# 请求开头 reset、结尾读取即可拿到本次请求的真实 rerank 结局；
# 线程复用带来的跨请求残留由 reset_rerank_telemetry() 消除。
_rerank_tls = threading.local()


def reset_rerank_telemetry() -> None:
    _rerank_tls.last = None


def last_rerank_telemetry() -> Optional[dict]:
    return getattr(_rerank_tls, "last", None)


def restore_rerank_telemetry(telemetry: dict) -> None:
    """Keep primary and supplemental rerank stages independently observable."""
    _rerank_tls.last = telemetry


def rerank_config_status() -> dict:
    """/health 用：只报「配没配、配的谁」，绝不吐 key/base_url 内容。"""
    cfg = _load_rerank_config()
    provider = str(cfg.get("provider", DEFAULT_RERANK_PROVIDER))
    # 与 rerank() 的判定保持同一条规则：jina/cohere 端点写死官方 URL，
    # 不需要 base_url。两处不一致会让 /health 报「未配置」而实际在跑。
    needs_base_url = provider.lower() not in ("jina", "cohere")
    configured = bool(cfg.get("api_key")) and (bool(cfg.get("base_url")) or not needs_base_url)
    out = {"configured": configured, "enabled": cfg.get("enabled", True)}
    if cfg.get("config_error"):
        out["error"] = cfg["config_error"]
    if configured:
        out["provider"] = cfg.get("provider", DEFAULT_RERANK_PROVIDER)
        out["model"] = cfg.get("model", "")
    return out


# ── f0.8+ C：召回延迟治理（plan ⑨）────────────────────────────────────────
# 生产 /search p50 4.3s / p95 7.2s，reranker 单次均值 2.2–2.5s。实测（bge-reranker-v2-m3
# @ SiliconFlow）耗时主要随「文档条数 × 长度」走：30 条×3000 字 ≈1.85s，30×800 ≈0.95s，
# 20×800 ≈0.7s，单次底噪 ≈0.6s。所以四件事：
#   1. 送审前裁剪：每条截到 AIDUMEI_RERANK_DOC_CHARS（默认 800 字），条数封顶
#      AIDUMEI_RERANK_MAX_DOCS（默认 24，调用方按原分数排好序再送）；
#   2. 时间预算：/search 每请求设一个总预算（AIDUMEI_RERANK_BUDGET_MS，默认 1500），
#      主排序与原文层排序共用；单次外呼超时 = min(剩余预算, AIDUMEI_RERANK_TIMEOUT_MS)。
#      超时返回空 → 调用方保留未重排的结果，遥测 status=timeout、degraded=true；
#   3. 熔断：连续 AIDUMEI_RERANK_BREAKER_FAILS 次超时/失败后，AIDUMEI_RERANK_BREAKER_COOLDOWN_S
#      秒内直接跳过（status=circuit_open），冷却后放一次试探；
#   4. 结果缓存：键 = provider+model+query+每条送审文本的哈希，内容寻址，写入后
#      候选变了键就变，无需失效；TTL AIDUMEI_RERANK_CACHE_TTL_S（默认 300，0 关）。
_RR_DEGRADED = ("timeout", "budget_exhausted", "circuit_open")
_rr_cache_lock = threading.Lock()
_rr_cache: "dict[str, tuple[float, list]]" = {}
_RR_CACHE_MAX = 256
_rr_breaker = {"fails": 0, "open_until": 0.0}
_rr_breaker_lock = threading.Lock()


def _rr_env(name: str, default: float, lo: float, hi: float) -> float:
    from ducky.env_config import float_env
    return float_env(name, default, minimum=lo, maximum=hi)


def rerank_limits() -> dict:
    """当前生效的裁剪 / 预算参数（每次读 env，便于热调与测试）。"""
    return {
        "doc_chars": int(_rr_env("AIDUMEI_RERANK_DOC_CHARS", 800, 0, 100000)),
        "max_docs": int(_rr_env("AIDUMEI_RERANK_MAX_DOCS", 24, 0, 1000)),
        "timeout_ms": _rr_env("AIDUMEI_RERANK_TIMEOUT_MS", 2500, 100, 60000),
        "budget_ms": _rr_env("AIDUMEI_RERANK_BUDGET_MS", 1500, 0, 60000),
        "cache_ttl_s": _rr_env("AIDUMEI_RERANK_CACHE_TTL_S", 300, 0, 86400),
        "breaker_fails": int(_rr_env("AIDUMEI_RERANK_BREAKER_FAILS", 3, 0, 1000)),
        "breaker_cooldown_s": _rr_env("AIDUMEI_RERANK_BREAKER_COOLDOWN_S", 30, 0, 3600),
    }


def start_rerank_budget(budget_ms: Optional[float] = None) -> None:
    """路由层每请求调用一次：本请求所有 rerank 外呼共用的截止时间。0 = 不设预算。"""
    ms = rerank_limits()["budget_ms"] if budget_ms is None else float(budget_ms)
    _rerank_tls.deadline = (time.monotonic() + ms / 1000.0) if ms > 0 else None


def clear_rerank_budget() -> None:
    _rerank_tls.deadline = None


def _rr_remaining_s() -> Optional[float]:
    deadline = getattr(_rerank_tls, "deadline", None)
    return None if deadline is None else deadline - time.monotonic()


def rerank_cache_clear() -> None:
    with _rr_cache_lock:
        _rr_cache.clear()
    with _rr_breaker_lock:
        _rr_breaker.update(fails=0, open_until=0.0)


def _rr_cache_key(cfg: dict, query: str, docs: list, top_n: int) -> str:
    import hashlib
    h = hashlib.sha256()
    for part in (cfg.get("provider", ""), cfg.get("model", ""), cfg.get("base_url", ""), query, str(top_n)):
        h.update(str(part).encode("utf-8", "replace") + b"\x00")
    for d in docs:
        h.update(hashlib.sha256(str(d).encode("utf-8", "replace")).digest())
    return h.hexdigest()


def _rr_cache_get(key: str, ttl: float) -> Optional[list]:
    if ttl <= 0:
        return None
    with _rr_cache_lock:
        hit = _rr_cache.get(key)
        if hit is None:
            return None
        if time.monotonic() - hit[0] > ttl:
            _rr_cache.pop(key, None)
            return None
        return [dict(x) for x in hit[1]]


def _rr_cache_put(key: str, out: list, ttl: float) -> None:
    if ttl <= 0 or not out:
        return
    with _rr_cache_lock:
        if len(_rr_cache) >= _RR_CACHE_MAX:
            for k in sorted(_rr_cache, key=lambda k: _rr_cache[k][0])[:_RR_CACHE_MAX // 4]:
                _rr_cache.pop(k, None)
        _rr_cache[key] = (time.monotonic(), [dict(x) for x in out])


def _rr_breaker_open(limits: dict) -> bool:
    if limits["breaker_fails"] <= 0:
        return False
    with _rr_breaker_lock:
        until = _rr_breaker["open_until"]
        if until and time.monotonic() < until:
            return True
        if until:
            # 冷却结束：放这一次当试探（half-open）；再失败立即重新打开。
            _rr_breaker["open_until"] = 0.0
            _rr_breaker["fails"] = max(0, limits["breaker_fails"] - 1)
        return False


def _rr_breaker_record(ok: bool, limits: dict) -> None:
    with _rr_breaker_lock:
        if ok:
            _rr_breaker.update(fails=0, open_until=0.0)
            return
        _rr_breaker["fails"] += 1
        if limits["breaker_fails"] > 0 and _rr_breaker["fails"] >= limits["breaker_fails"]:
            _rr_breaker["open_until"] = time.monotonic() + limits["breaker_cooldown_s"]
            logger.warning("rerank 连续 %d 次超时/失败，熔断 %.0fs（期间返回未重排结果）",
                           _rr_breaker["fails"], limits["breaker_cooldown_s"])


_rr_pool = None
_rr_pool_lock = threading.Lock()


def _rr_call_bounded(handler, cfg: dict, query: str, docs: list, top: int, timeout_s: float) -> list:
    """Wall-clock bound on one provider call.

    The HTTP read/connect timeouts do not cover name resolution or a slow TLS
    re-handshake after a dropped keep-alive connection (on the production host
    one DNS lookup alone is ~1 s), so the call runs on a small worker pool and
    the request thread waits at most ``timeout_s``.  A call that overruns keeps
    running in the background until its own HTTP timeout; its result is dropped."""
    global _rr_pool
    if _rr_pool is None:
        with _rr_pool_lock:
            if _rr_pool is None:
                from concurrent.futures import ThreadPoolExecutor
                _rr_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rerank")
    from concurrent.futures import TimeoutError as _FutTimeout
    fut = _rr_pool.submit(handler, cfg, query, docs, top)
    try:
        return fut.result(timeout=timeout_s + 0.05)
    except _FutTimeout:
        fut.cancel()
        raise TimeoutError(f"rerank exceeded {timeout_s * 1000:.0f}ms")


def _is_timeout(exc: BaseException) -> bool:
    try:
        import requests
        if isinstance(exc, requests.exceptions.Timeout):
            return True
    except ImportError:
        pass
    return isinstance(exc, TimeoutError)


def _is_retryable_rerank_connection(exc: BaseException) -> bool:
    """Retry a failed read-only connection, never a timeout or TLS rejection."""
    if _is_timeout(exc):
        return False
    try:
        import requests
        if isinstance(exc, requests.exceptions.SSLError):
            return False
        if isinstance(exc, requests.exceptions.ConnectionError):
            return True
    except ImportError:
        pass
    return isinstance(exc, ConnectionError)


def _rr_call_with_connection_retry(handler, cfg: dict, query: str, docs: list,
                                   top: int, timeout_s: float, telem: dict) -> list:
    """At most two attempts share the original call and request deadlines."""
    deadline = time.monotonic() + timeout_s
    try:
        from requests.exceptions import ConnectionError as RequestsConnectionError
    except ImportError:
        connection_errors = (ConnectionError,)
    else:
        connection_errors = (ConnectionError, RequestsConnectionError)
    backoff_s = 0.05
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        request_remaining = _rr_remaining_s()
        if request_remaining is not None:
            remaining = min(remaining, request_remaining)
        call_cfg = dict(cfg, _timeout=(min(remaining, 3.05), remaining))
        telem["attempts"] = attempt + 1
        try:
            return _rr_call_bounded(handler, call_cfg, query, docs, top, remaining)
        except connection_errors as exc:
            if attempt or not _is_retryable_rerank_connection(exc):
                raise
            remaining = deadline - time.monotonic()
            request_remaining = _rr_remaining_s()
            if request_remaining is not None:
                remaining = min(remaining, request_remaining)
            if remaining < backoff_s + 0.15:
                telem["retry_skipped"] = "budget_exhausted"
                raise
            telem.update(retries=1, retry_reason="connection", retry_wait_ms=50)
            time.sleep(backoff_s)
    raise AssertionError("unreachable rerank retry state")


def rerank(query: str, documents: list[str], top_n: int = 10) -> list[dict]:
    """
    调用配置好的 reranker 做重排序。返回 [{index, relevance_score}, ...] 按分数降序。
    失败返回空列表，不阻断检索主链路——但结局必须可观测：
    「未配置 / 调用失败 / 真空结果」三态记入线程本地遥测与 /usage 账本，
    绝不折叠成同一个静默的 []。f0.8+ C 再加三态：timeout / budget_exhausted /
    circuit_open（均带 degraded=true，调用方保留未重排结果）。
    只送前 max_docs 条（调用方须先按原分数排序），每条截到 doc_chars 字；
    返回的 index 永远指向调用方传入的 documents。
    支持: OpenAI-compatible / Jina / Cohere
    """
    telem: dict = {"status": "not_configured", "provider": None, "latency_ms": 0.0}
    _rerank_tls.last = telem
    if not documents:
        telem["status"] = "skipped_empty_input"
        return []
    # v20.2.4（外审 F-03）：本地档拦下云 rerank。三态遥测里如实记一态，
    # 绝不折叠进 not_configured —— 「没配」和「档位不让」是两件事。
    from ducky.engine_mode import cloud_egress_allowed
    if not cloud_egress_allowed("rerank"):
        telem["status"] = "blocked_by_engine_mode"
        return []
    cfg = _load_rerank_config()
    if cfg.get("config_error"):
        telem.update(status="config_error", error=cfg["config_error"])
        return []
    if not cfg.get("enabled", True):
        telem["status"] = "disabled"
        return []
    api_key = cfg.get("api_key", "")
    base_url = cfg.get("base_url", "")
    provider = cfg.get("provider", DEFAULT_RERANK_PROVIDER)
    # Jina/Cohere 端点是写死的官方 URL，不需要 base_url；只有
    # OpenAI-compatible 系需要。未配置判定按 provider 区分。
    needs_base_url = provider.lower() not in ("jina", "cohere")
    if not api_key or (needs_base_url and not base_url):
        telem["status"] = "not_configured"
        return []
    handler = RERANK_PROVIDERS.get(provider.lower(), _rerank_openai_compatible)
    telem["provider"] = provider
    telem["model"] = cfg.get("model", "")

    limits = rerank_limits()
    docs = [str(d if d is not None else "") for d in documents]
    if limits["max_docs"] and len(docs) > limits["max_docs"]:
        telem["docs_capped"] = len(docs) - limits["max_docs"]
        docs = docs[:limits["max_docs"]]
    if limits["doc_chars"]:
        clipped = sum(1 for d in docs if len(d) > limits["doc_chars"])
        if clipped:
            telem["docs_clipped"] = clipped
            docs = [d[:limits["doc_chars"]] for d in docs]
    telem["sent"] = len(docs)
    top = min(top_n, len(docs))

    key = _rr_cache_key(cfg, query, docs, top)
    cached = _rr_cache_get(key, limits["cache_ttl_s"])
    if cached is not None:
        telem.update(status="ok", cached=True, returned=len(cached))
        return cached

    if _rr_breaker_open(limits):
        telem.update(status="circuit_open", degraded=True)
        return []
    remaining = _rr_remaining_s()
    timeout_s = limits["timeout_ms"] / 1000.0
    if remaining is not None:
        if remaining < 0.15:
            telem.update(status="budget_exhausted", degraded=True,
                         budget_ms=limits["budget_ms"])
            return []
        timeout_s = min(timeout_s, remaining)
    telem["timeout_ms"] = round(timeout_s * 1000)
    call_cfg = dict(cfg, _timeout=(min(timeout_s, 3.05), timeout_s))
    t0 = time.time()
    try:
        if needs_base_url:
            from ducky.security.egress import guard_url
            guard_url(base_url, "rerank")  # f0.8：外呼前复检目的地址
        out = _rr_call_with_connection_retry(handler, call_cfg, query, docs, top, timeout_s, telem)
        telem["latency_ms"] = round((time.time() - t0) * 1000, 1)
        telem["status"] = "ok" if out else "empty"
        telem["returned"] = len(out)
        _track_rerank_usage(provider=provider, latency_ms=telem["latency_ms"], failed=False)
        _rr_breaker_record(True, limits)
        _rr_cache_put(key, out, limits["cache_ttl_s"])
        return out
    except Exception as e:
        telem["latency_ms"] = round((time.time() - t0) * 1000, 1)
        _track_rerank_usage(provider=provider, latency_ms=telem["latency_ms"], failed=True)
        _rr_breaker_record(False, limits)
        if _is_timeout(e):
            telem.update(status="timeout", degraded=True, error="timeout")
            logger.info("rerank (%s) 超时 %.0fms，本次返回未重排结果", provider, timeout_s * 1000)
            return []
        telem.update(status="error", degraded=True)
        telem["error"] = str(e)[:200]
        logger.warning(f"rerank ({provider}) 调用失败: {e}")
        return []


_load_usage()


def mem0_patch_status():
    """给 /health 用：mem0 补丁层实际台账（哪条打上了、哪条没打上、救回多少次）。"""
    try:
        from ducky.mem0_patches import patch_status
        return patch_status()
    except Exception as e:
        return {"ok": False, "problems": ["patch_layer_import"],
                "patches": {}, "counters": {}, "error": str(e)}


def get_llm_usage() -> dict:
    """/usage 端点用：返回当前用量快照。"""
    return _llm_usage


# ═══════════════════════════════════════════════
# §2  mem0 SDK 加载（延迟初始化）
# ═══════════════════════════════════════════════
# f0.7 WP3b：mem0 改为可选依赖（pip install ".[mem0]"）。不再在模块加载时 import ——
# native 内核（默认）进程里从不加载 mem0；只有真正初始化 mem0 内核时才按需加载。
Memory = None
_SDK_TRIED = False


def _load_mem0_sdk():
    """按需加载 mem0 SDK；未安装返回 None（调用方报明确错误）。测试可直接 monkeypatch Memory。"""
    global Memory, _SDK_TRIED
    if Memory is not None or _SDK_TRIED:
        return Memory
    _SDK_TRIED = True
    try:
        from mem0 import Memory as _M
        Memory = _M
        logger.info("✅ mem0 SDK loaded")
    except Exception as e:
        logger.error(f"mem0 SDK 加载失败（mem0 内核需要 pip install '.[mem0]'）: {e}")
    return Memory

m = None  # 模块级单例（延迟填充）
_mem_init_lock = threading.Lock()
_lazy_lock = threading.Lock()


def _patch_usage_tracking(mem_instance):
    """兼容入口：真正的补丁逻辑已收敛到 ducky.mem0_patches（单一真相源）。

    历史坑（v20.0pre 修）：本函数原先把用量追踪打在 `mem_instance.client` 上，
    而 mem0 的 Memory 类根本没有 `client` 属性 —— OpenAI 客户端挂在
    `Memory.llm.client` / `Memory.embedding_model.client` 上。于是补丁常年空转，
    而 get_memory() 仍无条件打印「用量追踪已激活」。更深一层：即使挂载点写对，
    原先 `_orig_create(self, *args)` 的绑定写法会多传一个位置参数，抛
    TypeError 而根本到不了网络 —— 因为挂载点先错，这一层从未暴露。
    """
    try:
        from ducky.mem0_patches import apply_all
        return apply_all(mem_instance)
    except Exception as e:
        # 补丁层自身塌了也不能让 mem0 起不来，但绝不许静默（铁律 8）
        logger.error(f"mem0 补丁层加载失败，基座将以未打补丁状态运行: {e}")
        return {"ok": False, "problems": ["patch_layer_import"],
                "patches": {}, "counters": {}}


def _resolve_api_keys(cfg: dict) -> dict:
    """替换 __SF_KEY__ 占位符为真实 key — 所有密钥从文件读取，禁止硬编码

    v20.4.0-alpha（P1-7，六方外审 GLM M-1 残余）：密钥此前**只能**明文落在
    mem0_config_local.json —— 数据目录被共享卷/备份带走时密钥跟着扩散。
    新增 env 覆盖且**优先级最高**：AIDUMEI_LLM_API_KEY / AIDUMEI_EMBEDDER_API_KEY /
    AIDUMEI_RERANKER_API_KEY 非空时直接生效（连占位符都不必再写）；
    未设时走原有 JSON → 密钥文件回退链，老部署零变化。
    """
    import copy
    cfg = copy.deepcopy(cfg)
    base = BASE_DIR

    env_llm = os.environ.get("AIDUMEI_LLM_API_KEY", "").strip()
    env_emb = os.environ.get("AIDUMEI_EMBEDDER_API_KEY", "").strip()
    env_rerank = os.environ.get("AIDUMEI_RERANKER_API_KEY", "").strip()

    emb_sec = cfg.get("embedder")
    if isinstance(emb_sec, dict) and isinstance(emb_sec.get("config"), dict):
        if env_emb:
            emb_sec["config"]["api_key"] = env_emb
        else:
            emb_key = emb_sec["config"].get("api_key", "")
            if emb_key == "__SF_KEY__" or not emb_key:
                kp = os.path.join(base, ".sf_key")
                if os.path.exists(kp):
                    with open(kp) as f:
                        emb_sec["config"]["api_key"] = f.read().strip()

    llm_sec = cfg.get("llm")
    if isinstance(llm_sec, dict) and isinstance(llm_sec.get("config"), dict):
        if env_llm:
            llm_sec["config"]["api_key"] = env_llm
        else:
            llm_key = llm_sec["config"].get("api_key", "")
            if llm_key == "__SF_KEY__" or llm_key == "__LLM_KEY__" or not llm_key:
                kp = os.path.join(base, ".llm_key")
                if os.path.exists(kp):
                    with open(kp) as f:
                        llm_sec["config"]["api_key"] = f.read().strip()

    rerank_cfg = cfg.get("rerank")
    if isinstance(rerank_cfg, dict) and isinstance(rerank_cfg.get("config"), dict):
        if env_rerank:
            rerank_cfg["config"]["api_key"] = env_rerank
        else:
            rk = rerank_cfg["config"].get("api_key", "")
            if rk == "__SF_KEY__" or not rk:
                kp = os.path.join(base, ".sf_key")
                if os.path.exists(kp):
                    with open(kp) as f:
                        rerank_cfg["config"]["api_key"] = f.read().strip()
    return cfg


_legacy_map_announced = False


def _normalize_user_id(user_id: str) -> str:
    """规范化 user ID：历史版本使用过自定义名字，现统一并入**当前默认身份**，保证与存量库兼容。

    历史私有 user_id 不写进仓库：通过环境变量 AIDUMEM_LEGACY_USER_IDS
    （逗号分隔）由部署方按各自存量库配置，映射后老数据才能被新查询召回。
    不再硬编码 admin/user 映射，避免未来真实用户被静默并进默认分区。

    v19.4.2 之一：首次调用时自报一次映射状态。
    脱敏把映射规则整个交给了环境变量，而「没配」和「配好了」在行为上
    长得一模一样——都是安静地什么都不做。区别只在某天有人问
    「我那批老记忆怎么搜不到了」。所以让它开口说一句。

    v19.4.2 之二：映射目标由字面量 "default" 改为 DEFAULT_USER_ID。
    原先无论部署方把默认身份配成什么，历史 id 一律被并进字面量 default——
    于是「把老数据映射到我当前的身份」这件事根本做不到：配了
    AIDUMEM_LEGACY_USER_IDS 反而让老 id 的查询被劫持到一个第三方分区，
    比不配更糟。改后：默认身份未配置时 DEFAULT_USER_ID 就是 "default"，
    行为与旧版逐字节一致；配置了才落到部署方自己的分区。
    """
    global _legacy_map_announced
    if not user_id:
        return DEFAULT_USER_ID
    legacy = set()
    extra = os.getenv("AIDUMEM_LEGACY_USER_IDS", "")
    if extra:
        legacy = {x.strip().lower() for x in extra.split(",") if x.strip()}
    if not _legacy_map_announced:
        _legacy_map_announced = True
        if legacy:
            logger.info(
                "历史 user_id 映射已启用：%d 个 id 将并入 %s", len(legacy), DEFAULT_USER_ID
            )
        else:
            logger.info(
                "历史 user_id 映射未启用（AIDUMEM_LEGACY_USER_IDS 未设）。"
                "若存量库里有旧分区的数据，它们不会被当前身份召回。"
            )
    return DEFAULT_USER_ID if user_id.lower() in legacy else user_id


def _assert_vector_store_inside_sandbox(cfg: dict) -> None:
    """测试沙箱内禁止向量腿逃逸（v20.1 整改轮 R-17 · 外审 w P1-③）。

    conftest 只重定向了 `AIDUMEM_DATA_DIR`（SQLite 面），而 mem0 配置里的
    嵌入式 Qdrant `path` 是**绝对路径**，env 重定向盖不住它 —— 在沙箱里跑
    带真 mem0 的用例，向量会直接写穿到配置指向的真实库。生产向量库里的
    alice/bob/test_user 测试点（外审 w 实测）就是这么进去的。

    判据：数据目录带测试沙箱前缀（conftest 的 DIR_PREFIX）时，本地向量库
    路径必须在沙箱目录之内，否则**拒绝初始化并点名那条路径**。
    生产/常规部署（无沙箱前缀）完全不受影响；远端 Qdrant（host/url 配置、
    无本地 path）不属于本守卫射程 —— 那是部署方显式指定的外部服务。
    """
    data_dir = os.environ.get("AIDUMEM_DATA_DIR", "")
    if "aidumei_test_data_" not in os.path.basename(data_dir.rstrip("/")):
        return
    vs_cfg = ((cfg.get("vector_store") or {}).get("config") or {})
    path = vs_cfg.get("path")
    if not path:
        return
    real_path = os.path.realpath(str(path))
    real_dir = os.path.realpath(data_dir)
    if not (real_path == real_dir or real_path.startswith(real_dir + os.sep)):
        raise RuntimeError(
            "测试沙箱内拒绝连接沙箱外的本地向量库："
            f"vector_store.config.path={path!r} 不在 AIDUMEM_DATA_DIR 沙箱内。"
            "带真 mem0 的用例请把向量库路径指进沙箱（否则测试点会写穿真实库）"
        )


class Mem0NotConfiguredError(HTTPException):
    """mem0 从未启用；删除链可以安全跳过这一层。

    这是初始化边界的类型契约，不是对任意初始化异常的事后解释。它同时继承
    ``HTTPException``，让普通 API 调用保留可操作的 503；删除链则能精确捕获
    这个类型，而不必从 HTTP 状态码或异常字符串事后猜测。配置损坏、配置不
    完整、凭据失效、服务不可达与 SDK 错误都不能构造此异常。
    """

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(
            status_code=503,
            detail=(
                "记忆写入依赖的向量后端尚未配置："
                "请复制 mem0_config_local.json.example 为 mem0_config_local.json，"
                "填入 embedding / LLM 凭据；用 GET /health 查看 degraded 与 "
                "degraded_details。"
                f"（原因：{reason}）"
            ),
        )


_CONFIG_EXAMPLE = "mem0_config_local.json.example"
PLACEHOLDER_HINTS = ("your_", "replace_", "change_me", "<", "xxx", "placeholder")


def is_placeholder_key(value: str) -> bool:
    """凭据值是否仍是样例占位符。"""
    normalized = (value or "").strip().lower()
    return not normalized or any(h in normalized for h in PLACEHOLDER_HINTS)


def _read_resolved_mem0_config() -> dict:
    """读取并解析 mem0 配置；这是初始化与状态探针共用的唯一入口。"""
    path = mem0_config_path()
    if not os.path.isfile(path):
        raise Mem0NotConfiguredError("config_file_missing")
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    # API-key file fallback is part of the production configuration path; do
    # not let a malformed top-level value be mistaken for an absent backend.
    return _resolve_api_keys(cfg)


def _mem0_builtin_default_paths() -> tuple[str, str]:
    """mem0 内建默认的（本地 Qdrant path, history_db_path）——配置缺省时真生效的值。

    探针实读默认值而不是抄常量：mem0 升级改了默认时探针跟着走，不让
    「以为的默认」与「运行时的默认」裂成两个真相源。读不到（mem0 未装、
    构造签名变了）才回落 mem0ai 2.0.20 实测值——那两个默认本来就在
    DATA_DIR 之外，回落不改变判定方向。
    """
    qdrant_default, history_default = "/tmp/qdrant", os.path.expanduser("~/.mem0/history.db")
    try:
        from mem0.configs.base import MemoryConfig
        history_default = str(MemoryConfig().history_db_path)
    except (ImportError, AttributeError, TypeError, ValueError):
        pass
    try:
        from mem0.vector_stores.configs import VectorStoreConfig
        vs_cfg = VectorStoreConfig().config
        path = vs_cfg.get("path") if isinstance(vs_cfg, dict) else getattr(vs_cfg, "path", None)
        if path:
            qdrant_default = str(path)
    except (ImportError, AttributeError, TypeError, ValueError):
        pass
    return qdrant_default, history_default


def get_history_db_path() -> str:
    """f0.6 W-18（hark P1-1）：返回 mem0 history.db 的生效路径。

    优先配置文件里的 history_db_path，缺省回落 mem0 内建默认
    （_mem0_builtin_default_paths 探针实读）。供删除链 §19 按域清历史行。
    """
    try:
        cfg = _read_resolved_mem0_config()
        hist = (cfg.get("history_db_path") or "").strip()
        if hist:
            return os.path.expanduser(hist)
        llm = cfg.get("llm") or {}
        hist = str((llm.get("config") or {}).get("history_db_path") or "").strip()
        if hist:
            return os.path.expanduser(hist)
    except Exception:
        pass
    _, history_default = _mem0_builtin_default_paths()
    return history_default


def vector_path_consistency() -> dict:
    """mem0 向量库/历史库路径 vs AIDUMEM_DATA_DIR 生效值的一致性探针（v20.5.1 · T-10）。

    立案背景（docs/DEPLOY_DOCKHOLD.md 记录在案的坑）：改 ``AIDUMEM_DATA_DIR``
    只重定向 SQLite 面，mem0 配置里的 ``vector_store.config.path`` 与
    ``history_db_path`` 是独立配置项，不会被跟着重写。两者不指向同一持久根时，
    向量库写进旧位置且**没有任何症状**——服务正常起、接口正常答，容器重建
    后数据消失。runtime_paths 探针此前只查「能写」（data_dir_writable），
    本探针查「写对地方」。只观测、不拒启：不一致给 WARNING，由运维裁决。

    判据（可复算）：
      · 相对路径按**进程 CWD** 解析——与 qdrant-client / sqlite 运行时的真实
        解析一致（模板里的 ``./data/...`` 就是这个语义，Dockhold 上它被解析到
        /app/data 正是事故原形）；
      · realpath 后等于 DATA_DIR 或位于其下 → 一致；
      · 远端 Qdrant（配了 host/url、无本地 path）不在射程——那是部署方显式
        指定的外部服务（与 _assert_vector_store_inside_sandbox 同一边界）；
      · 配置缺省的字段按 mem0 内建默认路径判定——缺省不等于不写别处。

    返回 dict，由 /health 挂到 probes.runtime_paths.path_consistency：
    status ∈ ok / warning / skipped（无配置）/ error（配置不可读）。
    永不抛异常——探针失败不许拖垮 /health。
    """
    try:
        cfg = _read_resolved_mem0_config()
    except Mem0NotConfiguredError as exc:
        return {"status": "skipped", "reason": exc.reason,
                "checks": {}, "mismatched": [], "warning": None}
    except (OSError, ValueError, TypeError) as exc:
        # 配置损坏/不可读是部署故障：诚实报 error，不冒充 ok，也不拖垮 /health
        return {"status": "error", "reason": str(exc)[:120],
                "checks": {}, "mismatched": [], "warning": None}
    if not isinstance(cfg, dict):
        return {"status": "error", "reason": "config_root_not_object",
                "checks": {}, "mismatched": [], "warning": None}

    from ducky.utils import DATA_DIR  # 调用时读：/reload 与测试 monkeypatch 都取生效值
    data_root = os.path.realpath(DATA_DIR)

    vs_sec = cfg.get("vector_store")
    vs_cfg = vs_sec.get("config") if isinstance(vs_sec, dict) else {}
    if not isinstance(vs_cfg, dict):
        vs_cfg = {}
    qdrant_default, history_default = _mem0_builtin_default_paths()
    items: list[dict] = []
    if vs_cfg.get("path"):
        items.append({"key": "vector_store.config.path", "path": str(vs_cfg["path"]),
                      "origin": "configured"})
    elif vs_cfg.get("host") or vs_cfg.get("url"):
        items.append({"key": "vector_store.config.path", "path": None,
                      "origin": "remote"})
    else:
        items.append({"key": "vector_store.config.path", "path": qdrant_default,
                      "origin": "mem0_builtin_default"})
    if cfg.get("history_db_path"):
        items.append({"key": "history_db_path", "path": str(cfg["history_db_path"]),
                      "origin": "configured"})
    else:
        items.append({"key": "history_db_path", "path": history_default,
                      "origin": "mem0_builtin_default"})

    mismatched: list[str] = []
    for item in items:
        raw = item["path"]
        if raw is None:  # 远端向量库：部署方显式指定的外部服务，不在本探针射程
            item["under_data_dir"] = None
            continue
        real = os.path.realpath(os.path.expanduser(raw))
        item["under_data_dir"] = real == data_root or real.startswith(data_root + os.sep)
        if not item["under_data_dir"]:
            mismatched.append(item["key"])

    out = {
        "status": "ok",
        "checks": {item["key"]: item for item in items},
        "mismatched": mismatched,
        "warning": None,
    }
    if mismatched:
        out["status"] = "warning"
        out["warning"] = (
            "mem0 配置里的 %s 不在 AIDUMEM_DATA_DIR 生效值（%s）之下：改 DATA_DIR "
            "只搬 SQLite，向量库/历史库会写进旧位置且无症状——把 mem0 配置的这两项 "
            "一并指向持久盘（见 docs/DEPLOY_DOCKHOLD.md）"
            % ("、".join(mismatched), data_root)
        )
    return out


def _is_placeholder_mem0_config(cfg: dict) -> bool:
    """只把完整的生产形状样例配置认作「从未配置」。

    顶层 ``embedder.api_key`` 等旧/错误形状不会被误认成已配置；它会继续进入
    mem0 初始化并作为配置错误失败。这样状态探针与真实加载路径不会各自发明
    一套配置解释。
    """
    sections = []
    for name in ("embedder", "llm"):
        section = cfg.get(name)
        if not isinstance(section, dict) or not isinstance(section.get("config"), dict):
            return False
        config = section["config"]
        # Missing required fields is a malformed/incomplete deployment, not the
        # complete sample users have never edited.  Let mem0 surface that as a
        # real initialization failure instead of making deletion skip it.
        if "api_key" not in config:
            return False
        sections.append(config["api_key"])
    return bool(sections) and all(is_placeholder_key(key) for key in sections)


def _load_mem0_config() -> dict:
    """读取真实配置，并只在明确的「从未配置」形态抛专用异常。"""
    cfg = _read_resolved_mem0_config()
    if _is_placeholder_mem0_config(cfg):
        raise Mem0NotConfiguredError("placeholder_credentials")
    return cfg


def native_kernel_active() -> bool:
    """AIDUMEI_MEMORY_KERNEL=native:旧的 Qdrant 直摸点(本地备胎索引/payload 同步/lite 挡)据此分支。"""
    from ducky.memory_kernel import configured_kernel    # 单一真源（含本地档默认 native）
    return configured_kernel() == "native"


def get_memory():
    """内核句柄入口(全仓 get_memory 触点都经此)。AIDUMEI_MEMORY_KERNEL 缺省/mem0 时
    逐字走原 mem0 单例;native/shadow 交给 memory_kernel 注册表。"""
    from ducky.memory_kernel import configured_kernel
    if configured_kernel() == "mem0":
        return _get_mem0_memory()
    from ducky.memory_kernel import get_memory as _kernel_get_memory
    return _kernel_get_memory()


def _warn_stored_endpoints(cfg: dict) -> None:
    """f0.8（外审 muse M-08）：手改文件/备份还原进来的端点从不经 PUT 校验。mem0 SDK 内部的
    openai 客户端不经 guard_url，这里在初始化时对存量配置做一次同口径校验并大声告警（不拒启动：
    改错了让服务起不来比告警更伤；运行时自家外呼点各自复检）。"""
    try:
        from ducky.security.egress import audit_config_endpoints
        for line in audit_config_endpoints(cfg):
            logger.warning("⚠️ 出站端点校验未通过（存量配置）：%s", line)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("stored endpoint audit skipped: %s", exc)


def _guard_sdk_clients(mem) -> list[str]:
    """f0.8+（外审 R3-07）：mem0 SDK 内部的 openai 客户端不经本仓外呼点。给它们底层的 httpx
    客户端挂 request 钩子，每次外呼前同样 guard_url（含钉住解析）。挂不上的大声告警，不拒启动。"""
    from ducky.security.egress import attach_httpx_guard
    attached, missed = [], []
    for name in ("llm", "embedding_model"):
        part = getattr(mem, name, None)
        if part is None:
            continue
        sdk = getattr(part, "client", None)
        httpx_client = getattr(sdk, "_client", None)
        if httpx_client is not None and attach_httpx_guard(httpx_client, f"mem0_{name}"):
            attached.append(name)
        else:
            missed.append(name)
    if missed:
        logger.warning("⚠️ mem0 SDK 外呼没能挂上出站校验（%s）：这些请求只受启动时的存量配置校验保护",
                       ", ".join(missed))
    return attached


def _get_mem0_memory():
    """延迟初始化 mem0 单例，绑定到 sys 命名空间防止跨模块双重导入。"""
    global m
    with _mem_init_lock:
        if hasattr(sys, "_aidumem_singleton") and sys._aidumem_singleton is not None:
            m = sys._aidumem_singleton
            return m
        if m is not None:
            sys._aidumem_singleton = m
            return m
        try:
            # 必须先加载配置：无配置时即使 mem0 SDK 未装，删除链也能收到
            # 明确的 Mem0NotConfiguredError；SDK 缺失本身则仍是真故障。
            cfg = _load_mem0_config()
            if _load_mem0_sdk() is None:
                raise RuntimeError("mem0 SDK 未安装：mem0 内核需要 pip install '.[mem0]'（默认 native 内核不需要）")
            _assert_vector_store_inside_sandbox(cfg)
            _warn_stored_endpoints(cfg)
            # 启动时清理 Qdrant 锁（与生产环境对齐：先读配置再清理）
            _clear_qdrant_lock()
            m = Memory.from_config(cfg)
            _guard_sdk_clients(m)
            _patch_state = _patch_usage_tracking(m)
            try:
                from ducky.add_speed import patch_llm_for_speed
                patch_llm_for_speed(m)
            except Exception as pe:
                logger.warning(f"speed patch on init skip: {pe}")
            from ducky.mutation_journal import install_memory_journal
            install_memory_journal(m)
            sys._aidumem_singleton = m
            # 不再无条件宣称「已激活」—— 按补丁层的实际台账说话（铁律 7 宣称即承诺）
            _p = (_patch_state or {}).get("patches", {})
            _summary = ", ".join(f"{k}={v.get('status')}" for k, v in _p.items()) or "补丁台账为空"
            if (_patch_state or {}).get("ok"):
                logger.info(f"✅ mem0 初始化成功（补丁层: {_summary}）")
            else:
                logger.error(
                    f"⚠️ mem0 初始化完成，但补丁层有问题项 "
                    f"{(_patch_state or {}).get('problems')}（补丁层: {_summary}）"
                )
            return m
        except Mem0NotConfiguredError:
            logger.info("mem0 后端未配置，按零凭据首跑路径返回 503")
            raise
        except Exception as e:
            m = None  # never retain a partially initialized, unjournaled writer
            logger.error(f"mem0 初始化失败: {e}")
            raise HTTPException(503, _mem0_unavailable_detail(e))


def mem0_backend_configured() -> tuple[bool, str]:
    """通过真实配置加载路径报告 mem0 是否明确启用。"""
    try:
        cfg = _read_resolved_mem0_config()
    except Mem0NotConfiguredError as exc:
        return False, exc.reason
    except Exception as exc:
        # 文件存在但读不了/不是合法 JSON，或密钥解析失败：这是部署故障，
        # 不能让删除链把它当成「没启用」。
        logger.warning("mem0 配置读取失败（按真故障处理，不降级）: %s", exc)
        return True, "config_unreadable"
    if _is_placeholder_mem0_config(cfg):
        return False, "placeholder_credentials"
    return True, "configured"


def is_backend_not_configured(exc: BaseException) -> bool:
    """兼容查询：只有专用异常才代表「后端从未配置」。

    删除链不调用此函数；它保留给旧集成方时，必须继续拒绝裸 RuntimeError、
    HTTPException(503) 以及任何其他事后猜测。
    """
    return isinstance(exc, Mem0NotConfiguredError)


def _mem0_unavailable_detail(exc: Exception) -> str:
    """把 mem0 初始化失败翻译成**调用方能照着做**的一句话。

    🔴 参赛前自查 N-1：这里原先是 `f"mem0 不可用: {e}"` + HTTP 500，
    于是第一次拿到这个项目的人，第一个动作（写一条记忆）换来的是：

        500 {"detail":"mem0 不可用: Using SOCKS proxy, but the 'socksio'
             package is not installed. Make sure to install httpx using ..."}

    这句话**是真的，但对他没有用** —— 它说的是 httpx 内部的事，没说
    「你还没配 key」，也没说「不配 key 也有一条路能走」。第一印象就此定型。

    两处改动：
      · 状态码 500 → **503**。这不是服务端故障，是**依赖未就绪**；
        500 会让调用方以为撞上了 bug，503 才是「先去把依赖配好」。
      · 正文给出**缺什么 / 去哪配 / 不配怎么办**三件事，原始异常保留在末尾
        （运维还要靠它定位），但不再是唯一内容。
    """
    raw = str(exc)
    low = raw.lower()
    if "api" in low and "key" in low or "unauthorized" in low or "401" in low:
        cause = "嵌入/LLM 服务的凭据缺失或无效"
    elif "socks" in low or "proxy" in low:
        cause = "出站代理配置导致 HTTP 客户端无法建立连接"
    elif "connect" in low or "timeout" in low or "resolve" in low:
        cause = "嵌入/LLM 服务地址不可达"
    else:
        cause = "mem0 初始化未能完成"
    return (
        f"记忆写入依赖的向量后端尚未就绪：{cause}。"
        f"① 复制 {_CONFIG_EXAMPLE} 为 mem0_config_local.json 并填入你的 "
        f"embedding / LLM 凭据；② 用 GET /health 查看 degraded 与 "
        f"degraded_details 确认还缺什么。原始错误：{raw[:160]}"
    )


def reset_memory_singleton() -> None:
    """/reload 用：清空模块级 + sys 级单例。"""
    global m
    m = None
    if hasattr(sys, "_aidumem_singleton"):
        sys._aidumem_singleton = None
    if native_kernel_active():           # /reload 同代换新 native 单例(重读 embedder 配置)
        from ducky.memory_kernel.impl_native import reset_native_singletons
        reset_native_singletons()


def is_mem_ready() -> bool:
    return m is not None or getattr(sys, "_aidumem_singleton", None) is not None


# ═══════════════════════════════════════════════
# §3  延迟导入缓存（避免循环引用）
# ═══════════════════════════════════════════════
_layer1 = None
_funnel = None
_hybrid = None


def lazy_import_layer1():
    global _layer1
    if _layer1 is None:
        with _lazy_lock:
            if _layer1 is None:
                from ducky.layer1_selfcheck import layer1_add_wrapper
                _layer1 = layer1_add_wrapper
    return _layer1


def lazy_import_funnel():
    global _funnel
    if _funnel is None:
        with _lazy_lock:
            if _funnel is None:
                from ducky.recall_funnel import funnel_search
                _funnel = funnel_search
    return _funnel


def lazy_import_hybrid():
    global _hybrid
    if _hybrid is None:
        with _lazy_lock:
            if _hybrid is None:
                from ducky.hybrid_recall import hybrid_search
                _hybrid = hybrid_search
    return _hybrid


# ═══════════════════════════════════════════════
# §4  salience 辅助
# ═══════════════════════════════════════════════
def register_salience_for_add(add_result, user_id: str = "", bank_id: str = ""):
    """mem0.add() 返回后注册显著性；失败交由请求/job 持久记录待核验。

    v20 P0-2：调用方把写入作用域一并传来，salience 行盖 (user_id, bank_id)
    戳——conflict.py 分域配对靠它。不传 = default 域（v19 行为）。
    """
    results = add_result if isinstance(add_result, list) else (add_result or {}).get("results", [])
    for r in results or []:
        if not isinstance(r, dict):
            continue
        mid = r.get("id") or r.get("memory_id", "")
        content = r.get("memory") or r.get("data") or ""
        if mid:
            on_memory_added(mid, content=content, user_id=user_id, bank_id=bank_id)


def boost_salience_for_results(results, user_id: str = "", bank_id: str = ""):
    """搜索结果 salience 提权（f0.7.4：带上检索作用域，补插的行不再落 default）"""
    if results is None:
        return
    for r in (results if isinstance(results, list) else results.get("results", [])):
        if isinstance(r, dict):
            mid = r.get("id") or r.get("memory_id", "")
            if mid:
                on_memory_accessed(mid, user_id=user_id, bank_id=bank_id)
