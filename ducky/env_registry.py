"""ducky.env_registry — 环境变量名单一真相源（v20.3.2 正式版 · 用户审计 H / GLM F-3）。

**为什么要有这个文件**：本仓环境变量分两套前缀 —— `AIDUMEM_`（冻结兼容的旧前缀）与
`AIDUMEI_`（当前前缀），共 90+ 个，分界没有规律：数据目录是 `AIDUMEM_DATA_DIR`，
引擎挡位是 `AIDUMEI_ENGINE_MODE`。用户凭直觉打字，写错一个字母 —— **不报错、不警告、
按默认值跑**，然后某天发现数据存错了地方。

这不是假想：作者本人在同一个版本里把 `AIDUMEM_DATA_DIR` 写成 `AIDUMEI_DATA_DIR` **踩了两次**
（CHANGELOG 原话「这是同一个坑在本文件里第二次踩」），测试库因此写进了仓库自己的 data/。
至今没有任何守卫拦它。

**做法**：
  · `KNOWN_ENV_VARS` 由 tests/test_v20_3_2_release_env_registry.py 从源码 AST 字符串常量
    自动抽取并断言与本表**完全相等** —— 新增变量忘登记、登记了不存在的名字，都红。
  · 启动时 `warn_unknown_env_vars()` 扫 `os.environ` 里所有 `AIDUME[IM]_*`，不在表里的
    **打 WARNING 并给出最接近的正确名**（difflib）。读世界（真实环境），不读文档。
  · **不做前缀别名回落**（读新前缀名时回落到旧前缀同名）—— 那会让双前缀永久化。
"""
from __future__ import annotations

import difflib
import logging
import os
import re

logger = logging.getLogger("aiduMEM.env_registry")

_PREFIX_RE = re.compile(r"^AIDUME[IM]_[A-Z0-9_]+$")

KNOWN_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_ALLOW_IMPLICIT_CALLER",
    "AIDUMEI_BANK_ID",
    "AIDUMEI_DEFAULT_BANK_ID",  # f0.8++: MCP process opt-in; unset keeps the historical default.
    "AIDUMEI_LOCK_DIR",  # f0.8++: distill hook flock directory; unset falls back to log dir, then TMPDIR.
    # f0.3 (O-3)：维护 cron 的可选降权用户（scripts/update_crontab.sh，
    # root 安装时给写数据的任务加 runuser -u <user> --）
    "AIDUMEI_CRON_RUN_AS",
    "AIDUMEI_CALLER_BINDINGS",
    # v22.0（雷霆审计 A2）：caller↔凭据绑定第三态（strict/permissive/off）
    "AIDUMEI_CALLER_BINDING_MODE",
    # v22.0（雷霆审计 B4）：testclient 显式信任开关（默认信任，设 0 拒）
    "AIDUMEI_TEST_CLIENT_TRUST",
    # v22.0（雷霆审计 A7）：组合逃逸门二次确认（值须逐字等于监听地址）
    "AIDUMEI_I_CONFIRM_PUBLIC_NO_AUTH",
    # f0.6（七路外审整改）：MCP 破坏性工具显式开关（默认不注册）
    "AIDUMEI_MCP_DANGEROUS_TOOLS",
    # f0.6 W-19：墓碑快照 TTL 天数（0=永不过期，默认 30）
    "AIDUMEI_TOMBSTONE_TTL_DAYS",
    # f0.6 W-32：对外错误附原始异常正文（默认 0=只给类别）
    "AIDUMEI_EXPOSE_RAW_ERRORS",
    # f0.6 W-22：遗留恢复脚本知情确认（逐字值见脚本内提示）
    "AIDUMEI_LEGACY_RESTORE_ACK",
    # f0.6.1：出处矩阵灰度开关（on 时 Bearer 调用方不采信自报"用户亲述"）
    "AIDUMEI_ORIGIN_POLICY",
    # f0.6.4：记忆内核选择（mem0=现行；native=f0.6++ 计划）；未知值 fail-fast
    "AIDUMEI_MEMORY_KERNEL",
    # f0.6++ WP9:core_memory 占位自动沉淀开关(默认 on)
    "AIDUMEI_CORE_AUTOSINK",
    "AIDUMEI_CORE_STALENESS_DAYS",
    "AIDUMEI_CORE_VECTOR_INDEX",
    "AIDUMEI_ENGINE_MODE",
    # f0.7：自家内网/tailnet 模型机(vLLM 等)端点放行名单,逗号分隔主机名/IP
    "AIDUMEI_MODEL_ENDPOINT_ALLOW",
    "AIDUMEI_GATE_BRANCH",  # scripts/push_gate.sh: delivery branch; default main.
    "AIDUMEI_GATE_REMOTE",  # scripts/push_gate.sh: delivery remote; default origin.
    "AIDUMEI_GATE_EVIDENCE_DIR",
    "AIDUMEI_RERANK_RESCUE_THRESHOLD",
    "AIDUMEI_RERANK_MIN_RELEVANCE",
    # f0.1+：Layer1 容量自动合并三件套。AIDUMEI_AUTO_MERGE **默认 off** ——
    # 该逻辑曾按 metadata.source 一刀切删记忆（用户单次被删 794~864 条），
    # 判据已改为内容相似度，但默认仍不自动删：宁可库满告警，不替用户删数据。
    "AIDUMEI_AUTO_MERGE",
    "AIDUMEI_MCP_LOOP_GUARD",
    "AIDUMEI_MCP_LOOP_GUARD_THRESHOLD",
    "AIDUMEI_MCP_LOOP_GUARD_WINDOW_S",
    "AIDUMEI_MCP_LOOP_GUARD_COOLDOWN_S",
    "AIDUMEI_MAX_CAPACITY",
    "AIDUMEI_CAPACITY_THRESHOLD",
    # v21 preview F1：epistemic 检索乘数四档（非法值 fail-closed 回默认，见 ducky/epistemic.py）
    "AIDUMEI_EPISTEMIC_MULT_USER_PROVIDED",
    "AIDUMEI_EPISTEMIC_MULT_REFERENCED",
    "AIDUMEI_EPISTEMIC_MULT_REASONED",
    "AIDUMEI_EPISTEMIC_MULT_FUZZY",
    # v21.2 Memmy 融改（M1 轨迹信用 / M2 回声抑制 / M4 MMR / M6 错误签名 / M7 rollup）
    "AIDUMEI_ECHO_SUPPRESS",
    # v21.2.0 写入活性探针判据阈值（读写比）
    "AIDUMEI_INGEST_MIN_READS",
    "AIDUMEI_DISTILL_MIN_SESSIONS",
    "AIDUMEI_DISTILL_MIN_MEMORIES",
    "AIDUMEI_DISTILL_MAX_SOURCE",
    "AIDUMEI_DISTILL_MIN_NEW_SOURCES",
    "AIDUMEI_DISTILL_MIN_INTERVAL_SEC",
    # f0.3（C2）：已结清幂等回执的保留天数（默认 7，1..3650；非法值回退默认并进 config_errors）
    "AIDUMEI_IDEMPOTENCY_TTL_DAYS",
    "AIDUMEI_MMR_ENABLED",
    "AIDUMEI_MMR_LAMBDA",
    "AIDUMEI_ERRSIG_BONUS",
    "AIDUMEI_CREDIT_WEIGHT",
    "AIDUMEI_ROLLUP_ENABLED",
    "AIDUMEI_EPISODE_GAMMA",
    "AIDUMEI_EPISODE_LAMBDA",
    "AIDUMEI_EPISODE_DELTA",
    "AIDUMEI_EPISODE_HALF_LIFE_DAYS",
    "AIDUMEI_EPISODE_MIN_TRACE_VALUE",
    "AIDUMEI_FACTS_WATERMARK",
    "AIDUMEI_FEDERATION_ADMINS",
    "AIDUMEI_GEAR_COOLDOWN_SEC",
    "AIDUMEI_GEAR_PROBE_INTERVAL_SEC",
    "AIDUMEI_GEAR_RECOVER_SUCCESSES",
    "AIDUMEI_GEAR_TRIP_FAILURES",
    "AIDUMEI_LLM_GEAR_COOLDOWN_SEC",
    "AIDUMEI_LLM_GEAR_RECOVER_SUCCESSES",
    "AIDUMEI_LLM_GEAR_TRIP_FAILURES",
    "AIDUMEI_LLM_API_KEY",
    "AIDUMEI_EMBEDDER_API_KEY",
    "AIDUMEI_RERANKER_API_KEY",
    "AIDUMEI_DECISION_API_KEY",
    "AIDUMEI_SEARCH_TIMEOUT",
    "AIDUMEI_LOCAL_EMBED_CACHE",
    "AIDUMEI_LOGIN_FAILURES_PER_MIN",
    "AIDUMEI_LOGIN_MAX_TRACKED_IPS",
    "AIDUMEI_PATTERN_EXTRACT",
    "AIDUMEI_PENDING_WARN_LEVEL",
    "AIDUMEI_PORT",
    "AIDUMEI_RATE_ADD_PER_MIN",
    "AIDUMEI_RATE_DELETE_ALL_PER_MIN",
    # v20.4.0 P1：限流兜底全局桶（未配 user_id 时按全局桶挡 user_id 轮换）
    "AIDUMEI_RATE_ADD_GLOBAL_PER_MIN",
    "AIDUMEI_RATE_DELETE_ALL_GLOBAL_PER_MIN",
    # f0.6+++ rankfix：native 下长原话降权（1.0 关闭）
    "AIDUMEI_RAW_TURN_WEIGHT",
    "AIDUMEI_RECALL_EVIDENCE_GATE",
    "AIDUMEI_RECALL_MIN_HYBRID",
    "AIDUMEI_RECALL_VERDICT_THRESHOLD",
    "AIDUMEI_SALIENCE_FLOOR",
    "AIDUMEI_SALIENCE_HALF_LIFE_DAYS",
    "AIDUMEI_SCAN_PUBLIC_WORDLIST",
    "AIDUMEI_SCAN_REVIEWED_PUBLIC",
    "AIDUMEI_SCAN_WORDLIST",
    "AIDUMEI_SCAN_WORDS",
    "AIDUMEI_TRUST_PROXY",
    "AIDUMEI_TRUSTED_HOSTS",
    "AIDUMEI_TYPE_DECAY",
    "AIDUMEM_ALLOW_INSECURE_PUBLIC",
    "AIDUMEM_API_BASE",
    "AIDUMEM_API_PORT",
    "AIDUMEM_API_TOKEN",
    "AIDUMEM_BACKUP_ROOT",
    "AIDUMEM_CONFIG_FILE",
    "AIDUMEM_CONFIG_READONLY",
    "AIDUMEM_CONSOLIDATION_INTERVAL_HOURS",
    "AIDUMEM_COOKIE_SECURE",
    "AIDUMEM_DATA_DIR",
    "AIDUMEM_DATE_KEYWORDS",
    "AIDUMEM_DEFAULT_AGENT_ID",
    "AIDUMEM_DEFAULT_AGENT_NAME",
    "AIDUMEM_DEFAULT_USER_ID",
    "AIDUMEM_USER_ID",
    "AIDUMEM_URL",  # Existing shell-hook URL, also pinned by CLI acceptance.
    "AIDUMEM_ENTITY_KEYWORDS",
    "AIDUMEM_ENV_FILE",
    "AIDUMEM_HOME",
    "AIDUMEI_INTEGRATION_MODE",
    "AIDUMEM_HOST",
    "AIDUMEM_HOST_ERROR_LOG",
    "AIDUMEM_HOST_LAST_ID",
    "AIDUMEM_HOST_MEMORY_MD",
    "AIDUMEM_HOST_STATE_DB",
    "AIDUMEM_INJECTION_GUARD_MODE",
    "AIDUMEM_L0_CATEGORIES",
    "AIDUMEM_L1_PREFIXES",
    "AIDUMEM_LEGACY_USER_IDS",
    "AIDUMEM_LLM_PUBLIC_BASE",
    "AIDUMEM_LLM_TUNNEL_BASE",
    "AIDUMEM_LOG_DIR",
    "AIDUMEM_MAX_MEMORY_CHARS",
    "AIDUMEM_PERSONA_ENABLED",
    "AIDUMEM_PUBLIC_DOCS",
    "AIDUMEM_PYTHON",
    "AIDUMEM_RECALL_SCORE_FLOOR",
    "AIDUMEM_RECENCY_LAMBDA",
    "AIDUMEM_REFINE_ENABLED",
    "AIDUMEM_REFLECT_ENABLED",
    "AIDUMEM_REFLECT_INTERVAL_HOURS",
    "AIDUMEM_REFLECT_ON_SESSION_END",
    "AIDUMEM_RERANK_WEIGHT",
    "AIDUMEM_ROUTER_DB_PATH",
    "AIDUMEM_ROUTER_KEY_SUFFIX",
    "AIDUMEM_ROUTER_MODELS",
    "AIDUMEM_ROUTER_SSH_HOSTS",
    "AIDUMEM_ROUTER_SSH_KEY",
    "AIDUMEM_ROUTER_SSH_STRICT",
    "AIDUMEM_ROUTER_USAGE_ENABLED",
    "AIDUMEM_SELF_EDIT_ENABLED",
    "AIDUMEM_SERVER_KEYWORDS",
    "AIDUMEM_SERVICE",
    "AIDUMEM_SESSION_TTL_SECONDS",
    "AIDUMEM_SIGMOIDAL_TEMP",
    "AIDUMEM_SKILL_GROWTH_ENABLED",
    "AIDUMEM_SQLITE_VEC_EXTENSION",
    "AIDUMEM_SQLITE_VEC_PATH",
    "AIDUMEM_STRICT_TENANT",
    "AIDUMEM_SYNC_STATE",
    "AIDUMEM_TYPE_CLASSIFY_ENABLED",
    "AIDUMEM_UI_PASSWORD",
    "AIDUMEM_UPSTREAM",
    "AIDUMEM_VECTOR_BACKEND",
    # f0.3 身份闸：白名单模式下额外放行的项目身份（`Name <email>`，`;` 分隔）
    "AIDUMEI_IDENTITY_ALLOWLIST",
    # f0.3 系统级端点族（不在租户轴上）：默认全关，显式 true 才放行（ducky/system_endpoints.py）
    "AIDUMEI_CRYSTALS_ENABLED",
    "AIDUMEI_CODE_GRAPH_ENABLED",
    "AIDUMEI_EVOLVE_ADMIN_ENABLED",
    "AIDUMEI_SKILL_DRAFTS_ENABLED",
))

# ── f0.3 整改（consolidator / 矛盾检测 / LLM 并发闸门 / 发布溯源）────────────
# 单独成块再并入 KNOWN_ENV_VARS：几条整改线并行往本文件登记时互不改同一行。
_F03_CONSOLIDATOR_ENV_VARS: frozenset[str] = frozenset((
    # scripts/consolidator.py：淘汰档位 off | dry-run（默认）| apply
    "AIDUMEI_CONSOLIDATOR_EVICT",
    # ducky/salience/conflict.py：矛盾处置档位 off | warn（默认）| apply；每组比对上限
    "AIDUMEI_CONFLICT_PENALTY_MODE",
    # f0.8+：夜间归并（off/shadow/on）与阈值、每晚上限、运行小时
    "AIDUMEI_CONSOLIDATE_MODE",
    "AIDUMEI_CONSOLIDATE_MIN_COSINE",
    "AIDUMEI_CONSOLIDATE_MAX_NEW",
    "AIDUMEI_CONSOLIDATE_HOUR",
    "AIDUMEI_CONFLICT_MAX_PAIRS_PER_LANE",
    # ducky/llm_client.py：进程级 LLM 并发上限与等位超时（call_llm 与 mem0 抽取共用）
    "AIDUMEI_LLM_MAX_CONCURRENCY",
    "AIDUMEI_LLM_SLOT_TIMEOUT_SEC",
    # ducky/dual_index.py：欠账重放指数退避开关（f0.5 / 复测 6.2）；=0 关退避
    "AIDUMEI_REPLAY_BACKOFF",
    # ducky/engine.py：云腿冷启动试探预算秒（f0.5.1）
    "AIDUMEI_CLOUD_PROBE_BUDGET_SEC",
    # scripts/report.py：24h LLM 降级率告警阈值
    "AIDUMEI_LLM_DEGRADED_WARN_RATIO",
    # ducky/hot/health.py：授权 /health 的 git_sha 兜底来源（非 git 检出时才用；git HEAD 优先）
    "AIDUMEI_BUILD_SHA",
    # scripts/public_history_preflight.py: owner-only release scan policy paths.
    "AIDUMEI_HISTORY_SCAN_WORDLIST",
    "AIDUMEI_PUBLIC_FIXTURE_MANIFEST",
    # ducky/session_distill.py：会话精华推理力度（f0.8+ C；默认 medium，off 不发送）
    "AIDUMEI_DISTILL_REASONING_EFFORT",
    # ducky/mem0_runtime.py：rerank 延迟治理（f0.8+ C）——送审裁剪、单次超时、每请求总预算、
    # 结果缓存 TTL、熔断阈值与冷却
    "AIDUMEI_RERANK_DOC_CHARS",
    "AIDUMEI_RERANK_MAX_DOCS",
    "AIDUMEI_RERANK_TIMEOUT_MS",
    "AIDUMEI_RERANK_BUDGET_MS",
    "AIDUMEI_RERANK_CACHE_TTL_S",
    "AIDUMEI_RERANK_BREAKER_FAILS",
    "AIDUMEI_RERANK_BREAKER_COOLDOWN_S",
    # ducky/search_cache.py：/search 重复查询短缓存 TTL 秒（f0.8+ C；0 关）
    "AIDUMEI_SEARCH_CACHE_TTL_S",
    # ducky/security/egress.py：外呼复检的 DNS 解析结果复用秒数（f0.8+ C；默认 60，0 关）
    "AIDUMEI_EGRESS_DNS_CACHE_S",
    # scripts/decision_compare.py: evaluation-only credentials and model
    # selector. These are never service configuration and are not persisted.
    "AIDUMEI_EVAL_DREX_API_KEY",
    "AIDUMEI_EVAL_JEV_API_KEY",
    "AIDUMEI_EVAL_CLEF_API_KEY",
    "AIDUMEI_EVAL_CLEF_MODEL",
    "AIDUMEI_EVAL_CLOUDFLARE_ACCOUNT_ID",
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F03_CONSOLIDATOR_ENV_VARS

# ── f0.4+（WP3）：健康巡检跳变告警 ───────────────────────────────────────────
# scripts/health_check.py 读前三个；后四个是它**传给**告警命令的上下文
# （写进子进程环境，命令里按名取用，所以同属对外契约）。
_F04P_ALERT_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_ALERT_COMMAND",
    "AIDUMEI_ALERT_SUPPRESS_SEC",
    "AIDUMEI_ALERT_STATE_FILE",
    "AIDUMEI_ALERT_STATUS",
    "AIDUMEI_ALERT_PREVIOUS_STATUS",
    "AIDUMEI_ALERT_SUMMARY",
    "AIDUMEI_ALERT_HOME",
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F04P_ALERT_ENV_VARS


# ── f0.4++（cc 载体适配）：一键体检 + 守护探针 ────────────────────────────────
# scripts/selfcheck_cc.py 与 scripts/aidumei_watchdog.sh 读的部署坐标。
# AIDUMEI_URL 是本服务地址（与 hooks 用的 AIDUMEM_URL 同义，但脚本侧统一走
# 新前缀 AIDUMEI_，避免新增旧前缀变量触发 FROZEN_LEGACY_AIDUMEM 冻结守卫）。
_F04PP_CC_OPS_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_URL",
    "AIDUMEI_INSTALL_DIR",
    "AIDUMEI_QDRANT_URL",
    "AIDUMEI_QDRANT_CONTAINER",
    # f0.7.1：watchdog 的 systemd 单元名覆盖与 root 强制开关
    "AIDUMEI_SYSTEMD_UNITS",
    "AIDUMEI_WATCHDOG_ALLOW_ROOT",
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F04PP_CC_OPS_ENV_VARS

# ── f0.7+（什么值得记 · 每 agent 一把钥匙）─────────────────────────────────
# 写入判定默认影子（shadow/off）；原则 7 的屏蔽默认开（on/off 只是逃生口）；
# 召回两个开关默认关；钥匙身份校验默认影子（0 记账 / 1 拒绝）。
_F07PLUS_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_WRITE_POLICY",
    # f0.8 ②：开了拦截的原则逐条可拨回影子（enforce|shadow，默认 enforce）+ 拦下条目的墓碑天数
    "AIDUMEI_WRITE_POLICY_P1",
    "AIDUMEI_WRITE_POLICY_P8",
    "AIDUMEI_WRITE_POLICY_THINKING",
    "AIDUMEI_WRITE_POLICY_GATE_TTL_DAYS",
    # f0.8 ②：原则 4/5「同一件事」的话题重合门槛（词元重合度 / 向量余弦）
    "AIDUMEI_WP_TOPIC_MIN_OVERLAP",
    "AIDUMEI_WP_TOPIC_MIN_COSINE",
    "AIDUMEI_SECRET_GUARD",
    "AIDUMEI_WRITE_MAX_RAW_CHARS",
    "AIDUMEI_RECALL_EXCLUDE_DAILY",
    "AIDUMEI_RECALL_PRECISE",
    "AIDUMEI_RECALL_PRECISE_K",
    "AIDUMEI_RECALL_PRECISE_RATIO",
    "AIDUMEI_AGENT_KEYS_FILE",
    "AIDUMEI_AGENT_KEY_ENFORCE",
    "AIDUMEI_KEYS_DIR",          # f0.7.3：钩子侧按身份找钥匙文件的目录（服务端不读）
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F07PLUS_ENV_VARS

# ── f0.8 ①（Claude Code 自带记忆桥 · 兜底扫）────────────────────────────────
# 宿主侧脚本 scripts/cc_memory_sweep.py 读（服务端不读）；钩子本体在 integrations/
# 下是独立集成件，它读的 AIDUMEI_CC_* 见 integrations/claude-code/aidumem-cc-memory-bridge.sh 头注释。
_F08_CC_BRIDGE_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_CC_BRIDGE_TRASH",   # 裁剪前原文备份目录（缺省 ~/.aidumem/cc-bridge-trash）
    "AIDUMEI_CC_TRIM_DAYS",      # 主题文件超过多少天才可存根（缺省 14）
    "AIDUMEI_CC_BRIDGE_TIMEOUT", # 桥/兜底扫每个 HTTP 请求超时秒数（缺省 12）
    "AIDUMEI_CC_INDEX_CAP",      # MEMORY.md 行数上限（缺省 80）
    "AIDUMEI_CC_MEMORY_ROOTS",   # f0.8+（R3-02）：项目级 autoMemoryDirectory 的白名单（冒号分隔）
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F08_CC_BRIDGE_ENV_VARS


# ── f0.8（安全清单）──────────────────────────────────────────────────────────
_F08_SEC_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_EGRESS_ALLOW_LOOPBACK",   # 外呼端点允许字面回环（默认 1；0 = 连本机模型也拦）
    "AIDUMEI_LIST_LIMIT_MAX",          # 列表/检索 limit 上限（默认 500）
    "AIDUMEI_RATE_READ_PER_MIN",       # 读路径按钥匙限流（默认 600/min；0 = 关）
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | _F08_SEC_ENV_VARS


# ── 前缀学说（v20.4.0-alpha · P1-10，六方外审 Qwen 独见实锤）─────────────────
# `AIDUMEM_` = 冻结兼容旧前缀，`AIDUMEI_` = 当前前缀。新变量一律 AIDUMEI_。
# FROZEN_LEGACY_AIDUMEM 是旧前缀的**冻结快照**：新增旧前缀变量、快照里的名字
# 从真相源消失，tests/test_v20_4_env_prefix.py 都红。
FROZEN_LEGACY_AIDUMEM: frozenset[str] = frozenset((
    "AIDUMEM_ALLOW_INSECURE_PUBLIC",
    "AIDUMEM_API_BASE",
    "AIDUMEM_API_PORT",
    "AIDUMEM_API_TOKEN",
    "AIDUMEM_BACKUP_ROOT",
    "AIDUMEM_CONFIG_FILE",
    "AIDUMEM_CONFIG_READONLY",
    "AIDUMEM_CONSOLIDATION_INTERVAL_HOURS",
    "AIDUMEM_COOKIE_SECURE",
    "AIDUMEM_DATA_DIR",
    "AIDUMEM_DATE_KEYWORDS",
    "AIDUMEM_DEFAULT_AGENT_ID",
    "AIDUMEM_DEFAULT_AGENT_NAME",
    "AIDUMEM_DEFAULT_USER_ID",
    # Existing shell-hook identity, now also read by MCP (not a new variable).
    "AIDUMEM_USER_ID",
    # Existing shell-hook URL, now also passed by CLI acceptance (not a new variable).
    "AIDUMEM_URL",
    "AIDUMEM_ENTITY_KEYWORDS",
    "AIDUMEM_ENV_FILE",
    "AIDUMEM_HOME",
    "AIDUMEM_HOST",
    "AIDUMEM_HOST_ERROR_LOG",
    "AIDUMEM_HOST_LAST_ID",
    "AIDUMEM_HOST_MEMORY_MD",
    "AIDUMEM_HOST_STATE_DB",
    "AIDUMEM_INJECTION_GUARD_MODE",
    "AIDUMEM_L0_CATEGORIES",
    "AIDUMEM_L1_PREFIXES",
    "AIDUMEM_LEGACY_USER_IDS",
    "AIDUMEM_LLM_PUBLIC_BASE",
    "AIDUMEM_LLM_TUNNEL_BASE",
    "AIDUMEM_LOG_DIR",
    "AIDUMEM_MAX_MEMORY_CHARS",
    "AIDUMEM_PERSONA_ENABLED",
    "AIDUMEM_PUBLIC_DOCS",
    "AIDUMEM_PYTHON",
    "AIDUMEM_RECALL_SCORE_FLOOR",
    "AIDUMEM_RECENCY_LAMBDA",
    "AIDUMEM_REFINE_ENABLED",
    "AIDUMEM_REFLECT_ENABLED",
    "AIDUMEM_REFLECT_INTERVAL_HOURS",
    "AIDUMEM_REFLECT_ON_SESSION_END",
    "AIDUMEM_RERANK_WEIGHT",
    "AIDUMEM_ROUTER_DB_PATH",
    "AIDUMEM_ROUTER_KEY_SUFFIX",
    "AIDUMEM_ROUTER_MODELS",
    "AIDUMEM_ROUTER_SSH_HOSTS",
    "AIDUMEM_ROUTER_SSH_KEY",
    "AIDUMEM_ROUTER_SSH_STRICT",
    "AIDUMEM_ROUTER_USAGE_ENABLED",
    "AIDUMEM_SELF_EDIT_ENABLED",
    "AIDUMEM_SERVER_KEYWORDS",
    "AIDUMEM_SERVICE",
    "AIDUMEM_SESSION_TTL_SECONDS",
    "AIDUMEM_SIGMOIDAL_TEMP",
    "AIDUMEM_SKILL_GROWTH_ENABLED",
    "AIDUMEM_SQLITE_VEC_EXTENSION",
    "AIDUMEM_SQLITE_VEC_PATH",
    "AIDUMEM_STRICT_TENANT",
    "AIDUMEM_SYNC_STATE",
    "AIDUMEM_TYPE_CLASSIFY_ENABLED",
    "AIDUMEM_UI_PASSWORD",
    "AIDUMEM_UPSTREAM",
    "AIDUMEM_VECTOR_BACKEND",
))

# 运行期拼出来的名字：源码里只出现**前缀**（以 `_` 结尾的字符串常量），完整名由
# 业务键拼接（core_memory.py：AIDUMEI_CORE_STALENESS_DAYS_ + 块名大写）。
# 这类前缀不是变量名，单独登记；is_known_env_name 对它做前缀匹配。
DYNAMIC_ENV_PREFIXES: frozenset[str] = frozenset((
    "AIDUMEI_CORE_STALENESS_DAYS_",
))


# f0.7 P1：宿主钩子（integrations/claude-code/*.sh）从服务 .env 里读的名字。
# 服务进程本身不读，但合法地写在 .env.example 里（钩子从那份 .env 取值），
# 故并入 KNOWN_ENV_VARS 让文档守卫与启动期未知名告警都认。是否真被钩子读，见
# tests/test_f07_p1_security.py::test_hook_env_names_are_read_by_hooks。
HOOK_ENV_VARS: frozenset[str] = frozenset((
    "AIDUMEI_CC_DROP_TERMS",
    "AIDUMEI_CC_DROP_TERMS_EXEMPT",   # f0.7.4：不做过滤词过滤的身份
    # f0.8+ P0-1：Claude Code 钩子的总开关 / 测试隔离 / 写入白名单（服务端不读）
    "AIDUMEI_HOOKS",                  # off = 全部钩子静默跳过
    "AIDUMEI_TEST_URL",               # 测试开关：只连这个隔离实例，不用生产凭据
    "AIDUMEI_TEST_TOKEN",             # 测试实例的 token（可空）
    "AIDUMEI_CC_ALLOW_DIRS",          # 写入白名单（冒号分隔目录）
    "AIDUMEI_CC_HOOK_BG",             # 写线后台入口（钩子内部用；验收时前台跑）
    "AIDUMEI_HOOK_INPUT",             # 钩子把载荷经环境变量交给 python / 后台进程（零拼接）
))
KNOWN_ENV_VARS = KNOWN_ENV_VARS | HOOK_ENV_VARS


def is_known_env_name(name: str) -> bool:
    """完整名在表里，或以某个已登记的动态前缀开头且后面还有内容。"""
    if name in KNOWN_ENV_VARS:
        return True
    return any(name.startswith(p) and len(name) > len(p) for p in DYNAMIC_ENV_PREFIXES)


def _scan_source(root) -> tuple[frozenset[str], frozenset[str]]:
    """从源码 AST **字符串常量**抽 AIDUME?_ 变量名（守卫与生成器共用同一实现）。

    只看 AST 常量 → 注释天然排除；再排除 docstring（模块/函数/类首条 Expr 常量）；
    排除 ducky/version.py（版本叙事，里面故意写着踩过的错名）。
    shell 脚本与 deploy/ 单元文件按正则抽（部署面读的变量也算已知）。
    """
    import ast
    import pathlib as _pl
    root = _pl.Path(root)
    rx = re.compile(r"AIDUME[IM]_[A-Z0-9_]+")
    found: set[str] = set()
    py_files = [p for p in (root / "ducky").rglob("*.py") if p.name != "version.py"]
    py_files += [root / "api_server.py", root / "mcp_server.py", root / "mem0_sync.py"]
    py_files += list((root / "scripts").glob("*.py"))
    for f in py_files:
        if not f.exists():
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        doc_ids: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                        and isinstance(first.value.value, str):
                    doc_ids.add(id(first.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                found.update(rx.findall(node.value))
    for f in list((root / "scripts").glob("*.sh")) + list((root / "deploy").rglob("*")):
        if f.is_file():
            try:
                found.update(rx.findall(f.read_text(encoding="utf-8", errors="ignore")))
            except Exception:
                pass
    names = frozenset(n for n in found if not n.endswith("_"))
    prefixes = frozenset(n for n in found if n.endswith("_"))
    return names, prefixes


def extract_env_names_from_source(root) -> frozenset[str]:
    """源码真正读的**完整**变量名集合（守卫断言 == KNOWN_ENV_VARS）。"""
    return _scan_source(root)[0]


def extract_dynamic_prefixes_from_source(root) -> frozenset[str]:
    """源码里以 `_` 结尾的前缀常量集合（守卫断言 == DYNAMIC_ENV_PREFIXES）。"""
    return _scan_source(root)[1]


def unknown_env_vars(environ=None) -> dict[str, list[str]]:
    """返回 {未知变量名: [最接近的已知名, ...]}。纯函数，供守卫与启动共用。"""
    env = os.environ if environ is None else environ
    out: dict[str, list[str]] = {}
    for key in env:
        if _PREFIX_RE.match(key) and not is_known_env_name(key):
            out[key] = difflib.get_close_matches(key, KNOWN_ENV_VARS, n=3, cutoff=0.6)
    return out


def warn_unknown_env_vars(environ=None) -> dict[str, list[str]]:
    """启动期出声：设了本系统不读的 AIDUME?_ 变量 = 大概率是拼错了前缀或名字。"""
    found = unknown_env_vars(environ)
    for key, near in found.items():
        hint = f"；你是不是想设 {near[0]}？" if near else ""
        logger.warning(
            "⚠️ 环境变量 %s 不在本系统的已知清单里，**不会被读取**（会静默按默认值跑）%s",
            key, hint,
        )
    return found
