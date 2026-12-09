"""
ducky.api_models — FastAPI 请求/响应模型（C 档从 api_server 抽出）
2026-07-21: /add 增加 async_mode 高速选项
2026-08-13: /add 的 messages 兼容 str / list / dict 三种输入
"""

import json
import re
from typing import Any, Dict, List, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ducky.utils import DEFAULT_USER_ID
from ducky.bank_contract import DEFAULT_BANK_ID

# v20.4.0-alpha（P0-1，六方外审复核）：自由文本统一上限，供本模块与各 routes_*
# 的载荷模型共用 —— 上限若各写一份，漏掉的那份不会有人发现（与 v20.2.5
# 「校验落在模型上而不是路由里」同一理由）。
# 依据：/search 的 query 已在 v20.2.5 钉 10,000（查询词量级）；写入侧单条原文
# 生产实测远小于 5 万字符（一条 verbatim 的上限量级，见下方 metadata 4KB 单值注），
# 50,000 给「粘贴长会话」留足余量，同时把「整本小说塞进一条记忆」挡在 422。
# 台账与守卫：ducky/write_endpoint_budgets.py + tests/test_v20_4_add_bounds.py。
TEXT_FIELD_MAX_CHARS = 50_000
MESSAGES_SERIALIZED_MAX_BYTES = 64 * 1024
QUERY_FIELD_MAX_CHARS = 10_000
SHORT_TEXT_MAX_CHARS = 4_096
ID_FIELD_MAX_CHARS = 256

# 上游 mem0 与 aiduMEM 的历史调用方混用了三种形态：
#   1) 纯文本字符串        → "今天开会"
#   2) JSON 字符串         → "[{\"role\":\"user\",\"content\":\"...\"}]"
#   3) OpenAI messages 数组 → [{"role":"user","content":"..."}]
# add.py 内部已有 isinstance 分支处理这三类，这里把模型放开，
# 避免 Pydantic 在进入业务逻辑前就把 list/dict 拒成 422。
# 类型收紧到常见形态，保留 Any 值以兼容历史调用方的自由字段。
Messages = Union[str, List[Dict[str, Any]], Dict[str, Any]]


# v20.1.1（N-2，外审建议采纳）：metadata 形态白名单。
# 顶层 extra="allow" 是**有意的兼容设计**（老调用方多传字段不炸，见
# SearchRequest 的 top_k 教训），保持不动；收紧的是 metadata **内容形态**：
# 它一路透传进 facts / 向量 payload，超长键、嵌套炸弹、二进制垃圾都会
# 永久落库。键允许中英数与 . - _（含 CJK——生产存量有中文键的自由），
# 上限的依据是承载面：qdrant payload 与 facts 列的合理载荷，不是拍脑袋
# 的「看着差不多」——单值 4KB ≈ 一条 verbatim 原文的上限量级，总量 16KB
# ≈ 单条记忆全部旁路元数据的 4 倍余量。
_METADATA_KEY_RE = re.compile(r"^[\w\u4e00-\u9fff.\-]{1,64}$")
_METADATA_MAX_KEYS = 32
_METADATA_MAX_VALUE_CHARS = 4096
_METADATA_MAX_TOTAL_CHARS = 16384
_METADATA_MAX_DEPTH = 2


def _metadata_depth(v: Any, depth: int = 0) -> int:
    if isinstance(v, dict):
        return max([depth + 1] + [_metadata_depth(x, depth + 1) for x in v.values()])
    if isinstance(v, (list, tuple)):
        return max([depth + 1] + [_metadata_depth(x, depth + 1) for x in v])
    return depth


class AddRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    messages: Messages = ""
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    # v0.3++ scope principal.  Empty preserves the single-owner loopback
    # contract; agents must send the principal when they address a named user.
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    metadata: dict = Field(default_factory=dict)

    @field_validator("messages")
    @classmethod
    def _messages_budget(cls, v: Messages) -> Messages:
        # v20.4.0-alpha（P0-1）：v20.2.5 给 /search 加上限后，这里是写入口
        # 唯一裸奔的自由文本载荷（六方外审复核实锤，GLM L-1 的半条）。
        # str 按字符数（与 query 的口径一致）；list/dict 按 JSON 序列化字节数
        # —— 元素多而单元素短的「碎消息轰炸」与「单条超长」是同一种放大。
        if isinstance(v, str):
            if len(v) > TEXT_FIELD_MAX_CHARS:
                raise ValueError(
                    f"messages 长度 {len(v)} 超上限 {TEXT_FIELD_MAX_CHARS} 字符")
        else:
            size = len(json.dumps(v, ensure_ascii=False).encode("utf-8"))
            if size > MESSAGES_SERIALIZED_MAX_BYTES:
                raise ValueError(
                    f"messages 序列化 {size} 字节超上限 {MESSAGES_SERIALIZED_MAX_BYTES}")
        return v

    @field_validator("metadata")
    @classmethod
    def _metadata_shape(cls, v: dict) -> dict:
        if not isinstance(v, dict):
            raise ValueError("metadata 必须是对象")
        if len(v) > _METADATA_MAX_KEYS:
            raise ValueError(f"metadata 键数 {len(v)} 超上限 {_METADATA_MAX_KEYS}")
        total = 0
        for k, val in v.items():
            if not isinstance(k, str) or not _METADATA_KEY_RE.match(k):
                raise ValueError(f"metadata 键名不合法: {str(k)[:80]!r}（允许中英数与 . - _，长度 1-64）")
            piece = str(val)
            if len(piece) > _METADATA_MAX_VALUE_CHARS:
                raise ValueError(f"metadata 键 {k!r} 的值长 {len(piece)} 超单值上限 {_METADATA_MAX_VALUE_CHARS}")
            total += len(k) + len(piece)
        if total > _METADATA_MAX_TOTAL_CHARS:
            raise ValueError(f"metadata 总载荷 {total} 超上限 {_METADATA_MAX_TOTAL_CHARS}")
        if _metadata_depth(v) > _METADATA_MAX_DEPTH:
            raise ValueError(f"metadata 嵌套深度超上限 {_METADATA_MAX_DEPTH}")
        return v
    # true=先回执后台落库；默认 false 保持同步语义（兼容旧调用方）
    async_mode: bool = False
    # v20：显式的免抽取写入开关（mem0 的 infer 参数）。
    # infer=true（默认，生产语义）：LLM 抽取事实后落库。
    # infer=false：跳过 LLM，原文规范化直写；写入链路变成
    #   「同输入 → 同输出」的确定性通路。仓内 speed/pipeline.py:127
    #   的 fastpath 早就在用 infer=False，只是 /add 从未暴露。
    # 这是**公开契约参数**，不是隐藏的 benchmark 模式：调用方显式传，
    # 服务端在响应里回显（见 hot/add.py），无法被静默忽略。
    infer: bool = True
    # v20.3 user-audit remediation: make client retries safely replayable.
    idempotency_key: str = Field(default="", min_length=0, max_length=128)

class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    # v20.2.5（用户实测 Y-NEW2）：此前 limit 无任何约束 —— 实测 limit=-5 与
    # limit=999999 都直通 HTTP 200。当前数据量小所以没炸，量大了
    # limit=999999 就是一次全表扫描。query 同理：10 万字不拒、1.166s 才返回。
    # 校验落在**模型**上而不是路由里：模型是所有调用方的共同入口，
    # 放路由里就得每条路由各写一遍，而漏掉的那条不会有人发现。
    query: str = Field(default=..., max_length=10000)
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    # v21.1 众神殿：跨殿借阅——调用方声明「我是哪座殿」(caller)。空或 ==user_id
    # 表示读自己殿/主人直连（放行）；与 user_id 不同则须持目标殿的有效借阅（否则拒）。
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    limit: int = Field(default=5, ge=1, le=100)
    # MCP 等调用方传的是 top_k；显式接收，避免被 Pydantic 静默丢弃
    # 导致调用方指定数量永远不生效（P2-1 审计发现）。
    # 🔴v20.3.2 正式版（外审 Codex F-03）：top_k 原是裸 int，**覆盖** limit 的 1–100 边界，
    # 一个 top_k=100000 就把向量查询、候选合并、排序、序列化全放大 —— limit 的上限
    # 因此形同虚设。边界落在模型（所有调用方共同入口），与 limit 同顶。0 = 用 limit。
    top_k: int = Field(default=0, ge=0, le=100)
    # P0-4 时间窗口过滤（可选，兼容旧调用方）
    before: str = Field(default="", max_length=64)
    after: str = Field(default="", max_length=64)
    # v21.2 M2 回声抑制：本次会话 id。传了才过滤「本会话自己刚写入的记忆」；
    # 不传 = 不过滤（所有存量调用方零破坏）。宿主侧键名沿用 origin_context
    # 的口径（session_id / hermes_session_id 皆可，路由处归一）。
    session_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    include_test: bool = False


class SearchResponse(BaseModel):
    # v20 P0-4：必须 extra="allow"。此前严格模式下 FastAPI 按本模型过滤
    # 响应，_workspace_hit 和错误路径的 detail 一直被静默剥掉——调用方
    # 拿到 status:"error" 却看不到 detail。现放行 _recall_path/_rerank/
    # detail 等可观测字段。
    model_config = ConfigDict(extra="allow")

    status: str = "ok"
    results: list = Field(default_factory=list)


class FactAddRequest(BaseModel):
    """#111 P0-2：POST /facts/add 的 JSON body 形态。

    正文原先只走 query，而 h11 的请求行缓冲默认 16 KB——CJK percent-encode
    后约 1,790 字就 400 断连，`Query(max_length=10_000)` 在传输层根本到不了。
    body 形态让同样的预算真正可达；query 形态保留给存量调用方。

    字段全部可空：query 形态与 ScopeRegistrar 在凭据绑定模式下补建模型
    都需要一个无参可构造的契约；合并规则见路由（body 非空值优先）。
    """
    model_config = ConfigDict(extra="forbid")

    category: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    fact_key: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    fact_value: str = Field(default="", max_length=QUERY_FIELD_MAX_CHARS)
    source: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    agent_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    # #111 P1-6：外部宿主镜像按「引用外部」打认知出身，而不是 user_provided
    # （检索乘数最高档）。仅调用方显式声明时生效。
    via_federation: bool = False
    user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)


class DeleteRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    memory_id: str = Field(..., max_length=ID_FIELD_MAX_CHARS)
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)


class TombstoneRestoreRequest(BaseModel):
    """🪦 tombstone 恢复请求（v19.4.0 Mímir 借鉴 B3）"""
    model_config = ConfigDict(extra="allow")

    tombstone_id: int
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)

class GovernanceReviewRequest(BaseModel):
    """🏛️ 治理管线人审请求（v19.4.0 Mímir 借鉴 B1）"""
    model_config = ConfigDict(extra="allow")

    candidate_id: int
    decision: str = Field(..., max_length=64)  # approve | reject
    reason: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)

class OpinionSetRequest(BaseModel):
    """🧭 信念层写入请求（v19.4.0 Mímir 借鉴 B6）"""
    model_config = ConfigDict(extra="allow")

    fact_id: int
    stance: str = Field(..., max_length=64)  # support | oppose | neutral
    confidence: float = 0.5
    evidence_ids: list = Field(default_factory=list, max_length=1000)
    source: str = Field(..., max_length=ID_FIELD_MAX_CHARS)  # 证据来源标识（必填，聚合按来源去重）
    owner: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)


class UpdateRequest(BaseModel):
    # 🟡P0-2：放开额外字段并兼容旧调用方传 data 的写法，
    # 避免 data 被 Pydantic 静默丢弃后把记忆更新成空串。
    model_config = ConfigDict(extra="allow")

    memory_id: str = Field(..., max_length=ID_FIELD_MAX_CHARS)
    user_id: str = Field(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS)
    bank_id: str = Field(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS)
    caller_user_id: str = Field(default="", max_length=ID_FIELD_MAX_CHARS)
    content: str = Field(default="", max_length=TEXT_FIELD_MAX_CHARS)


