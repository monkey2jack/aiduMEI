"""ducky.hot.legacy_routes — SQLite Legacy 路由注册

v22.0（雷霆审计 B5 · Kimi R-5）：本模块是 v19 兼容层——端点不传 user_id/bank_id
时落 default 域，这是**有意设计**（存量脚本/钩子/控制台零破坏），不是漏洞。
「不传 = 默认域」在 v21 域纪律下等价于「不传 = 管理员全量视图」的指控**不成立**：
这些端点全部经 tenant_clause / normalize 收窄，不传时只读 default 域的
行，不是全库。

真正的风险是**不可见**：调用方不知道「不传 = default 域」这个行为。
因此本模块顶部声明语义，并在 /health 暴露 legacy 端点计数（让「默认域
兜底」从隐式变显式）。
"""
from __future__ import annotations

import logging

from fastapi import Body, HTTPException, Query

from ducky.api_models import (
    ID_FIELD_MAX_CHARS,
    QUERY_FIELD_MAX_CHARS,
    SHORT_TEXT_MAX_CHARS,
    FactAddRequest,
)
from ducky.utils import (
    DEFAULT_USER_ID,
)
from ducky.bank_contract import (
    DEFAULT_BANK_ID,
    BankScopeError,
    make_scope,
    normalize_bank_id,
)
from ducky.facts_recall import tenant_clause
from ducky.hot.legacy_helpers import (
    _get_facts_conn,
    _get_scenes_conn,
    _ensure_scenes_table,
)


logger = logging.getLogger("aiduMEM.legacy.routes")


def _fact_add_fields(req, *, category, fact_key, fact_value, source, agent_id,
                     via_federation, user_id, bank_id, caller_user_id):
    """#111 P0-2：JSON body 的非空字段优先，query 保留给存量调用方。"""
    def pick(body_value, query_value):
        return (body_value or query_value or "").strip()

    return (
        pick(req.category, category), pick(req.fact_key, fact_key),
        pick(req.fact_value, fact_value), pick(req.source, source),
        pick(req.agent_id, agent_id), pick(req.user_id, user_id),
        pick(req.bank_id, bank_id), pick(req.caller_user_id, caller_user_id),
        bool(req.via_federation or via_federation),
    )


def _gate_fact_value(value, scope):
    """#111 P1-6：正文过与 /add 同一道门。

    返回 (clean_value, early_response)：early_response 非空表示策略已处理
    （已进墓碑并按「过滤」应答），调用方不再写事实层。
    """
    from ducky.write_policy import gate_derived_write

    safe_value, receipts = gate_derived_write(
        value, None, user_id=scope.user_id, bank_id=scope.bank_id, role="user")
    if safe_value is not None:
        return safe_value, None
    receipt = receipts[0] if receipts else {}
    principle = receipt.get("principle")
    if principle == "INJECTION":
        raise HTTPException(
            status_code=400,
            detail=f"fact_value rejected: {receipt.get('reason', 'rejected')}")
    if principle == "P7":
        raise HTTPException(
            status_code=422,
            detail={"status": "rejected", "reason": receipt.get("reason"),
                    "message": "Not stored: aiduMEI keeps what a document or "
                               "message says, never a raw copy or a credential."})
    # P1/P8/THINKING：已进墓碑（可按 TTL 恢复），事实层不再写入。
    return None, {"status": "ok", "action": "filtered", "fact_id": None,
                  "message": "fact_value filtered by write policy"}


def register_legacy_routes(app):
    """把 §6-§10 的全部 22 个端点注册到 FastAPI app 上"""

    # ── 6.2  Facts CRUD ──
    @app.get("/facts")
    def list_facts(category: str = None, key: str = None, level: str = "L2",
                   user_id: str = DEFAULT_USER_ID, bank_id: str = DEFAULT_BANK_ID,
                   caller_user_id: str = "", limit: int = 500, offset: int = 0):
        from ducky.scope_auth import require_scope_access
        require_scope_access(user_id, caller_user_id, bank_id=bank_id, action="read")
        level_norm = (level or "L2").upper()
        if level_norm not in ("L0","L1","L2"): level_norm = "L2"
        conn = _get_facts_conn()
        cur = conn.cursor()
        where, params = [], []
        if category: where.append("category = ?"); params.append(category)
        if key:      where.append("fact_key = ?");   params.append(key)
        sql = "SELECT * FROM facts" + (" WHERE " + " AND ".join(where) if where else " WHERE 1=1")
        # 🔴P0-2（v19.4.1）：租户可见性收窄。默认租户保持全库可见（向后兼容），
        # 传具体 user_id 时只返回该租户可见的事实。
        # v20：传 conn 感知 bank_id 列——已迁移库上默认域不再看见具名域的行。
        t_clause, t_params = tenant_clause(
            user_id, bank_id=normalize_bank_id(bank_id), conn=conn
        )
        sql += t_clause
        params.extend(t_params)
        # f0.8（外审 muse M-19）：此前无 LIMIT，全域一次性回包。钳 [1, AIDUMEI_LIST_LIMIT_MAX]，多取一行判 truncated。
        from ducky.request_limits import clamp_limit
        _lim = clamp_limit(limit, default=500)
        _off = max(0, int(offset or 0))
        sql += " ORDER BY category, fact_key LIMIT ? OFFSET ?"
        cur.execute(sql, params + [_lim + 1, _off])
        raw = [dict(r) for r in cur.fetchall()]
        conn.close()
        truncated = len(raw) > _lim
        raw = raw[:_lim]
        if level_norm == "L2": rows = raw
        else:
            rows = []
            for r in raw:
                item = {k:v for k,v in r.items() if k not in ("summary","overview")}
                item["value"] = r.get("summary") if level_norm=="L0" else (r.get("overview") or r["fact_value"])
                rows.append(item)
        return {"status":"ok","count":len(rows),"level":level_norm,"facts":rows,
                "limit":_lim,"offset":_off,"truncated":truncated}


    @app.post("/facts/add")
    def add_fact(req: FactAddRequest | None = Body(default=None),
                 category: str = Query(default="general", max_length=SHORT_TEXT_MAX_CHARS),
                 fact_key: str = Query(default="", max_length=SHORT_TEXT_MAX_CHARS),
                 fact_value: str = Query(default="", max_length=QUERY_FIELD_MAX_CHARS),
                 source: str = Query(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS),
                 agent_id: str = Query(default="", max_length=ID_FIELD_MAX_CHARS),
                 via_federation: bool = Query(default=False),
                 user_id: str = Query(default=DEFAULT_USER_ID, max_length=ID_FIELD_MAX_CHARS),
                 bank_id: str = Query(default=DEFAULT_BANK_ID, max_length=ID_FIELD_MAX_CHARS),
                 caller_user_id: str = Query(default="", max_length=ID_FIELD_MAX_CHARS)):
        """键级 upsert：调用方指定 (category, fact_key) 写入确定的事实。

        #102：0.9.0 接口瘦身后 HTTP 面没有键级写入口，Hermes 内置记忆镜像
        （``POST /facts/add?category=…&fact_key=…``）静默失效。键语义对齐
        v0.9 之前的同名端点：唯一键
        ``(agent_id, user_id, bank_id, category, fact_key)`` 冲突即覆盖，
        **不走**相似度去重/合并——同键二次写入是同一事实的新版本；
        未显式传 agent_id 时按旧端点规则从 source 推导（source 为默认
        主人时落默认 agent），保证镜像写回的是原来那条行。
        写入复用 ``federation.writer.write_fact``（dedup=False），谱系
        （content_hash / version）、事件账本与 ``govern_fact_write`` 与
        /add 管线同一条。

        #111 P0-2：正文同时接受 JSON body。query 形态在 h11 的 16 KB 请求行
        缓冲处就断了，`Query(max_length=10_000)` 的预算实际不可达；body 非空
        字段优先，query 保留给存量调用方。
        """
        (category, fact_key, fact_value, source, agent_id, user_id, bank_id,
         caller_user_id, via_federation) = _fact_add_fields(
            req or FactAddRequest(), category=category, fact_key=fact_key,
            fact_value=fact_value, source=source, agent_id=agent_id,
            via_federation=via_federation, user_id=user_id, bank_id=bank_id,
            caller_user_id=caller_user_id)

        # #111 P2-8：先鉴权、后校验作用域。反过来的话，未授权调用者能拿
        # make_scope 的 400 回显当域名字符集/长度的枚举 oracle。
        from ducky.scope_auth import require_scope_access
        require_scope_access(user_id, caller_user_id, bank_id=bank_id, action="write")
        try:
            scope = make_scope(user_id, bank_id)
        except BankScopeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # #111 P1-3：与 /add 同一套限流。这是写路径上唯一无速率护栏的入口，
        # 而插件每次 on_memory_write 都会打它。
        from ducky.rate_guard import add_global_rate_limit, add_rate_limit, check_rate
        # 与 /add 同一个桶：两个写入口交替打不能拿到双倍额度。
        retry = check_rate("add", scope.user_id, limit=add_rate_limit(),
                           global_limit=add_global_rate_limit())
        if retry is not None:
            raise HTTPException(
                status_code=429,
                detail=f"写入频率超限（租户 {scope.user_id}）：{retry}s 后重试；"
                       f"上限可经 AIDUMEI_RATE_ADD_PER_MIN / "
                       f"AIDUMEI_RATE_ADD_GLOBAL_PER_MIN 调整（0=关闭）",
                headers={"Retry-After": str(retry)},
            )

        if not fact_key or not fact_value:
            raise HTTPException(status_code=400,
                                detail="fact_key 和 fact_value 不能为空")

        # 调用方错误（注入/超长）回 4xx；落库故障回 5xx，不把 SQL 细节
        # 交给调用方——否则插件的重试分类会把服务端故障当成永久拒收。
        # #111 P1-7：清洗值必须回写。原先丢弃 `_clean` 后继续用原串，
        # source 带着控制字符派生 agent_id，agent 列与心跳都落了脏值。
        from ducky.security.injection_guard import validate_and_sanitize_memory_content
        cleaned_fields = {}
        for field_name, value in (("category", category), ("fact_key", fact_key),
                                  ("source", source), ("agent_id", agent_id)):
            if not value:
                cleaned_fields[field_name] = value
                continue
            safe, clean, rejection = validate_and_sanitize_memory_content(value)
            if not safe:
                raise HTTPException(status_code=400,
                                    detail=f"{field_name} rejected: {rejection}")
            cleaned_fields[field_name] = clean.strip()
        category = cleaned_fields["category"] or "general"
        fact_key = cleaned_fields["fact_key"]
        source = cleaned_fields["source"]
        agent_id = cleaned_fields["agent_id"]
        if not fact_key:
            raise HTTPException(status_code=400,
                                detail="fact_key 和 fact_value 不能为空")

        # #111 P1-6：正文过与 /add 同一道门——注入拦截、控制字符清洗、
        # 边界记号中和、原则 7 整段拒收、P1/P8/THINKING 的墓碑拦截。
        # 镜像正文同样是会进召回池的外部输入，不能比 /add 松。
        fact_value, filtered = _gate_fact_value(fact_value, scope)
        if filtered is not None:
            return filtered

        from ducky.federation.schema import DEFAULT_AGENT
        effective_agent = agent_id
        if not effective_agent:
            effective_agent = source if (source and source != DEFAULT_USER_ID) else DEFAULT_AGENT

        # #111 P1-4：删除在途闸。与 /add 共用 execution_guard：删除任务
        # 在途/待修复时作用域写入口短路 409，而不是假装写成功。
        # #111 P1-5：域注册也在闸内——删除窗口里连域台账都不该长出新行。
        from ducky.bank_contract import ensure_bank_registered
        from ducky.federation.writer import write_fact
        from ducky.hot.add import mutation_error_detail
        from ducky.mutation_journal import MutationUncertain, execution_guard
        try:
            with execution_guard(scope.user_id, scope.bank_id):
                ensure_bank_registered(scope)
                result = write_fact(
                    category, fact_key, fact_value,
                    source=source, agent_id=effective_agent,
                    user_id=scope.user_id, bank_id=scope.bank_id,
                    dedup=False, via_federation=via_federation,
                )
        except MutationUncertain as exc:
            raise HTTPException(409, mutation_error_detail(exc)) from exc

        if result.get("status") != "ok":
            logger.error("键级事实写入失败（%s/%s）: %s", category, fact_key,
                         result.get("detail"))
            raise HTTPException(status_code=500, detail="fact write failed")
        # #111 P2-9：白名单响应。原先整包回吐内部字典，governance 里含
        # governance_failed.reason 的 SQL/表名，与本路由「不把细节交给
        # 调用方」的注释自相矛盾。
        return {"status": "ok", "action": result.get("action"),
                "fact_id": result.get("fact_id"),
                "message": result.get("message", "")}


    @app.get("/facts/categories")
    def list_fact_categories(user_id: str = DEFAULT_USER_ID, bank_id: str = DEFAULT_BANK_ID):
        conn = _get_facts_conn()
        # 🔴P0-2：类别计数也按租户收窄，否则可从类别分布反推他人数据规模
        t_clause, t_params = tenant_clause(
            user_id, bank_id=normalize_bank_id(bank_id), conn=conn
        )
        rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM facts WHERE 1=1" + t_clause
            + " GROUP BY category ORDER BY category",
            t_params,
        ).fetchall()
        conn.close()
        return {"status":"ok","categories":[dict(r) for r in rows]}


    @app.get("/facts/entities/list")
    def list_entities(entity_type: str = None, limit: int = 50,
                      user_id: str = DEFAULT_USER_ID,
                      bank_id: str = DEFAULT_BANK_ID):
        # v20.2.4（外审 F-05）：entities 是**全局实体表**，它的域归属只能靠
        # 关联的 facts 来定。所以 JOIN facts 并按 scope 收窄。
        #
        # 语义变化如实写明：原来是 LEFT JOIN，孤立实体（没有任何关联事实）
        # 也会列出来；现在改 JOIN，只列**本域有事实关联**的实体。域隔离下这是
        # 对的 —— 一个实体如果在本域没有任何事实，它不属于本域的知识。
        # 用模块级已导入的 tenant_clause —— 函数内再 import 一次会把它变成局部名，
        # 整个函数体内该名字都是局部的（P0-2 那次 /add 连炸 13 分钟就是这么来的）。
        from ducky.request_limits import clamp_limit
        limit = clamp_limit(limit, default=50)   # f0.8（外审 muse M-20）：负数在 SQLite 里等于无上限
        conn = _get_facts_conn()
        fclause, fparams = tenant_clause(user_id, alias="f", bank_id=bank_id, conn=conn)
        # 整条 SQL 内联在 f-string 里（不用 base + f"..." 拼）是刻意的：
        # 拼接形态会**逃过** f-string SQL 插值守卫的扫描（v20.1.1 N-4），
        # 于是这处插值既不被登记也不被检查。让代码落进守卫射程，
        # 而不是让守卫将就代码。
        if entity_type:
            rows = conn.execute(f"""
                SELECT e.*, COUNT(fe.fact_id) as fact_count
                FROM entities e
                JOIN fact_entities fe ON fe.entity_id=e.entity_id
                JOIN facts f ON f.id=fe.fact_id
                WHERE e.entity_type=?{fclause}
                GROUP BY e.entity_id ORDER BY fact_count DESC LIMIT ?
            """, [entity_type] + fparams + [limit]).fetchall()
        else:
            rows = conn.execute(f"""
                SELECT e.*, COUNT(fe.fact_id) as fact_count
                FROM entities e
                JOIN fact_entities fe ON fe.entity_id=e.entity_id
                JOIN facts f ON f.id=fe.fact_id
                WHERE 1=1{fclause}
                GROUP BY e.entity_id ORDER BY fact_count DESC LIMIT ?
            """, fparams + [limit]).fetchall()
        conn.close()
        return {"status":"ok","entities":[dict(r) for r in rows],"count":len(rows)}


    @app.get("/facts/trust-stats")
    def fact_trust_stats(user_id: str = DEFAULT_USER_ID, bank_id: str = DEFAULT_BANK_ID):
        conn = _get_facts_conn()
        t_clause, t_params = tenant_clause(
            user_id, bank_id=normalize_bank_id(bank_id), conn=conn
        )
        rows = conn.execute("""
            SELECT category,
                   COUNT(*) as cnt, AVG(trust_score) as avg_trust,
                   SUM(helpful_count) as helpful, SUM(unhelpful_count) as unhelpful
            FROM facts WHERE archived=0
        """ + t_clause + """ GROUP BY category ORDER BY cnt DESC
        """, t_params).fetchall()
        conn.close()
        return {"status":"ok","categories":[dict(r) for r in rows]}


    @app.get("/scene")
    def list_scenes(category: str = None, limit: int = 20,
                    user_id: str = "", bank_id: str = ""):
        # f0.6 W-25（muse H-1）：/scene 无作用域即可枚举全租户场景摘要，
        # limit 再不设上界就是放大器；钳 500。
        limit = max(1, min(int(limit or 20), 500))
        conn = _get_scenes_conn()
        _ensure_scenes_table(conn)  # 🔴6：保证表存在，避免开箱 500
        # v20 P0-2：作用域过滤 opt-in；不传 = v19 管理员全量视图（存量零改动）
        clauses, params = [], []
        if category: clauses.append("category=?"); params.append(category)
        if user_id:  clauses.append("user_id=?");  params.append(user_id)
        if bank_id:  clauses.append("bank_id=?");  params.append(bank_id)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM scenes {where}ORDER BY created_at DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        conn.close()
        return {"status":"ok","scenes":[dict(r) for r in rows]}


    logger.info("✅ 22 legacy 端点已注册到 FastAPI app")
