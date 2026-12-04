"""
ducky.version — aiduMEI 版本信息唯一真相源
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
所有版本号从这里导入，禁止在其他模块硬编码。

本文件只保留：版本号常量、当前版本块、谱系表。逐版本的详细整改叙事
（含旧名 aiduMEM 时代的全部历史条目）统一收录于 CHANGELOG.md ——
v20.4.1a 起不再双写（四方外审 Sonnet #4：version.py 曾长达 1693 行，
实际变成第二份变更日志，与 CHANGELOG 互为腐化源）。

v0.9.1 (f0.9+ · 2026-11-22 · 正式适配 pi + 召回体验收敛)
    当前维护树计数 (2026-12-04, 版本不变): 用例总数 4865 → 5065 (行为 4399 + 脚本/钩子 519 + 守卫 147; pytest --collect-only 实收, 不代表全套通过).
    发布时收集数 4855 → 4865（本版 = 行为 4233 + 脚本/钩子 486 + 守卫 146；另有 23 项 pi Node 行为测试）。
    1. 正式适配 pi（第六个一等宿主）：integrations/pi/ 原生 index.ts 覆盖 before_agent_start 召回、agent_settled 持久写入、session_shutdown 萃取与摘要再落库；manage.mjs 提供 install/check/uninstall。
    2. 持久 outbox、幂等回执、原子写入、重试、held 留证、重启续传与工作区白名单；不读取项目 .env，不自动部署到当前 pi。
    3. 真实 pi 1.6.0 双会话暗号写入与召回通过，最终 provider 请求含 nonce 围栏；17 项 Node 行为测试通过。
    4. fresh rerank verdict 使用 _hybrid_score 融合分，避免旧向量分误判 found。
    5. pi 完全适配（同版补丁）：memory_search/memory_remember 工具与可选 memory_forget；萃取节流按 retry_after_sec 重排；check 报告滞留旧任务；LLM 主备模型链；health 如实报告 native 无本地备胎索引。
    6. 本版只提供升级与安装工具，不自动迁移 Claude Code / 现有助手；目标机器以后执行 integrations/pi/manage.mjs install 即可。
    7. SERVICE_VERSION 0.9.1 / FULL_VERSION f0.9.1；公开 Tag 与 Release 只有 f0.9+，无额外后缀。
    8. 同版维护：重排低分与向量、词面双重首位证据冲突时，保留原复合分并标记 _rerank_evidence_conflict；真实低分仍保留，普通候选照常融合和过滤，不调整部署阈值，需同源质量实测验收。

v0.9.0 (f0.9 · 2026-11-19 · OpenChamber 正式适配 · 公开翻牌)
    用例总数 4818 → 4857（本版 = 行为 4225 + 脚本/钩子 486 + 守卫 146，pytest 收集实测；OpenChamber 适配器为纯 JS，20 项用例走 node --test）。
    1. 正式适配 OpenChamber（第五个一等宿主）：新增 integrations/openchamber/ 三件套——opencodePlugin（session.hook("context") 召回注入）、service（sessionEvents 写入 + 空闲萃取）、manage.mjs（install/check/uninstall）。Windows/Linux/macOS 三平台可用。
    2. 写入线：sessionEvents（turn-finished/turn-failed, content:true）→ 本地 spool 持久化 → 补投 aiduMEI /add（幂等键）。service 环境隔离（OpenChamber 只传 PATH/HOME/temp/locale），配置经 ~/.aidumei-openchamber/config.json 共享。
    3. prompt-pairing：OpenChamber 事件只带最终回复不带用户提问——plugin 在召回时把 prompt 记录到共享文件，service 配对后组合完整对话写入。
    4. 注入线：session.hook("context") 首步召回注入，nonce fence 与 DSH 同款；turn 护栏防 agent loop 重复注入；3 秒超时 + 3 失败熔断。
    5. 萃取线：service 空闲 2 分钟 → /session/distill（keepRunning 常驻）。
    6. manage.mjs：install（API 健康预检 + plugin 落位 + config 写入）/ check（四查）/ uninstall（保留记忆数据与 spool）。
    7. 轻量纪律：52KB 源码、零运行时依赖。
    8. 验收：lab-node 全量 pytest 4787 passed / 0 failed；Windows 真机（windows-host, OpenChamber 2.7.2 / OpenCode 2.3.0）写入暗号 → 跨会话召回；integrations/claude-code/ 与杭州生产 md5 逐字节一致。
    9. CC/Codex/Hermes/DSH 既有接入保持原有语义；归并实验仍默认关闭。
    10. 版本三方对齐：SERVICE_VERSION 0.9.0（pyproject.toml / manifest.json / integrations/openchamber/package.json 同步），FULL_VERSION f0.9.0，公开 Tag/Release 翻牌为 f0.9（LINEAGE 0.9.0 行对外列记 f0.9）。
    11. ducky/env_registry.py、README.md、README_EN.md 与 CHANGELOG.md 同步 OpenChamber 接入文档与兼容记录。

v0.8.3 (f0.8++ · 2026-11-18 · DeepSeek Harness 正式适配 · 公开翻牌)
    用例总数 4806 → 4818（本版 = 行为 4186 + 脚本/钩子 486 + 守卫 146，pytest 收集实测）。
    1. **正式适配 DeepSeek Harness（DSH 0.2.2-rc.3）——aiduMEI 第四个一等宿主**：新增独立 integrations/dsh/（index.mjs 原生 Cordis 插件、manage.mjs 安装/检查/卸载、cli.mjs、mcp-stdio.py stdio MCP 与 README.md），Windows/Linux/macOS 三平台可用，提供首步召回、真实用户轮次写入、空闲会话萃取与 stdio MCP。
    2. Windows 真机全链路验收：native DSH host-smoke PASS（5 会话 × 3 turn、recallSeen、MCP 回路、install/check/uninstall）+ 故障注入 PASS（断网续传 / 取消保序 / 丢 ack 不重放）；Windows 本地独立部署 aiduMEI + DSH 全流程实测，写入暗号 → 跨会话召回正确答案。
    3. DSH 写入可靠性：持久 outbox、稳定幂等键和本地回执；网络故障可重试，永久拒绝保留为 held 任务供核查；进程死亡后重启恢复，死 owner 自动回收。
    4. 默认工作区白名单为空；测试端点与生产凭据、身份及队列隔离。生产 MCP 凭据支持显式文件/环境/.env 兜底；全局关闭时不注册钩子或重放。
    5. MCP bank 默认仅由 AIDUMEI_DEFAULT_BANK_ID 在 DSH stdio 进程中 opt-in；未设置时仍为历史 default，并以 CC 基线清单登记该 additive 改动。
    6. DSH 工作区白名单 8.3 短文件名修复：isAllowedWorkspace 删除原始字符串前缀预检短路，一律先 fs.realpath（Windows 展开短名、解析 junction）后再比对；修复 %TEMP% 的 ADMINI~1 形态根与长名 cwd 永不匹配导致 Windows 真机 recall 静默失效。allowUnscoped 与不可解析路径语义不变。新增回归测试锁定"短名根 + 长名 cwd 必须通过、不存在路径必须拒绝"。
    7. Windows 首启动兼容修复：ducky/mutation_journal.py 的 _sync_directory 在 Windows 上跳过 POSIX 目录 fsync（os.open 目录在 Windows 是 PermissionError，曾令 API 无法首次启动）；NTFS 元数据序由文件系统承担，与 wal_engine.py 既有先例同款。Windows 实机首启动 + 全链路写入/召回实测通过。
    8. 为 deploy/aidumem-embed.service 在 [Unit] 增加 systemd 重启限流，避免 embedding shim 崩溃循环长期伪装为 activating。
    9. 共享真源可靠性修复（CC/Codex/Hermes 共用）：integrations/aidumem-distill.sh 后台锁从固定 /tmp 改为 AIDUMEI_LOCK_DIR → AIDUMEM_LOG_DIR → TMPDIR 依次回落；锁文件打不开（如共享 /tmp 里异主残留锁）不再 || exit 0 静默丢弃提炼，改为记录 lock_unavailable 诊断后继续本次提炼。正常路径语义不变；该文件不在 CC 基线 13 文件保护集内，integrations/claude-code/、integrations/codex/ 逐字节零改动。新变量已登记 ducky/env_registry.py 与 .env.example。
    10. Claude Code、Codex 既有接入保持原有语义。归并实验仍默认关闭。.env.example、ducky/env_registry.py、tests/test_f08pp_dsh_launcher.py、tests/test_v19_4_2_auth_coverage.py、integrations/dsh/test/、integrations/dsh/cc-baseline.json、mcp_server.py 与 README_EN.md 同步覆盖隔离与兼容性。
    11. 版本三方对齐：SERVICE_VERSION 0.8.3（pyproject.toml / manifest.json / integrations/dsh/package.json 同步），FULL_VERSION f0.8.3，公开 Tag/Release 翻牌为 f0.8++（LINEAGE 0.8.2 行对外列记 f0.8++，f0.7+ 系先例）；README.md 与 README_EN.md 版本横幅突出 DeepSeek Harness 适配。

v0.8.2 (f0.8++ 预览候选 · 2026-11-17 · DeepSeek Harness Windows 适配)
    用例总数 4806 → 4818（本版 = 行为 4186 + 脚本/钩子 486 + 守卫 146，pytest 收集实测）。
    1. 新增 integrations/dsh/index.mjs、manage.mjs、cli.mjs、mcp-stdio.py 与 README.md，适配 DSH 0.2.2-rc.3 的原生插件、stdio MCP、安装检查与卸载。
    2. 加入 integrations/dsh/test/ 的实际 DSH 合约和宿主测试；写入采用持久 outbox、稳定幂等键、本地回执、重启恢复与 held 任务。
    3. MCP 凭据隔离：测试 URL 只认测试 token；生产模式支持 AIDUMEI_API_TOKEN_FILE、环境变量与显式 .env 兜底，绝不从测试端点回退生产 token。
    4. MCP bank 默认由 AIDUMEI_DEFAULT_BANK_ID 显式 opt-in；缺省仍用历史 default。mcp_server.py 的共享默认值变化列入 integrations/dsh/cc-baseline.json additive_sha256，CC 回归覆盖未 opt-in 负向对照。
    5. deploy/aidumem-embed.service 在 [Unit] 增加 StartLimitIntervalSec / StartLimitBurst；tests/test_v19_4_2_auth_coverage.py 原有守卫验证段位。
    6. ducky/env_registry.py、.env.example、tests/test_f08pp_dsh_launcher.py、README.md、README_EN.md 与 CHANGELOG.md 更新版本、配置、测试和 CC 兼容记录；公开 Tag 保持 f0.8+。
    7. 修正 f0.8+ 谱系记录的品牌元数据，并使 README、CHANGELOG、manifest.json 与 pyproject.toml 对齐。
    8. 共享真源可靠性修复：integrations/aidumem-distill.sh 后台锁目录按 AIDUMEI_LOCK_DIR → AIDUMEM_LOG_DIR → TMPDIR 回落；锁打不开不再静默丢弃提炼，记 lock_unavailable 后继续。CC 基线 13 文件与 codex 目录零改动；新变量已登记 env_registry 与 .env.example（对应 CHANGELOG v0.8.2 条目 8）。
    9. DSH 工作区白名单 8.3 短文件名修复：isAllowedWorkspace 删除原始字符串前缀预检短路，一律 realpath（Windows 展开短名/解析 junction）后比对；修复 8.3 短名根（%TEMP% 的 ADMINI~1 形态）与长名 cwd 永不匹配导致 Windows 真机 recall 静默失效。allowUnscoped 与不可解析路径语义不变。Windows 真机 host-smoke + 故障注入 PASS，两端单测 9/9（2026-11-18 定位，对应 CHANGELOG v0.8.2）。
    10. 候选期条目；公开翻牌见 v0.8.3。

v0.8.1 (f0.8+ · 2026-11-14 · 四路整合与交接加固)
    用例总数 4535 → 4806(本版 = 行为 4174 + 脚本/钩子 486 + 守卫 146)。
    1. 合并四路 f0.8+ 开发，归并实验默认 off；公开版本仍为 f0.8，本候选尚未部署或发布。
    2. 出处与会话精华使用服务端签章；派生写入复用安全闸门，剥离思考文本，推理努力默认 medium。
    3. 原则 7 就地打码补飞书/Lark 机器人 webhook（含编码形态）；原则 8 命中记录进入可恢复墓碑。
    4. 出站校验将 DNS 检查结果钉到实际连接，并给 SDK 客户端挂校验；缓存解析仍逐地址校验。
    5. CC/Codex 写钩子后台执行，15 秒超时最多重试一次；同一调用复用幂等键，独立回合各用新键。
    6. 召回缓存绑定租户、借阅者、时间窗、会话及写入世代，避免并发写入后旧答案重新入缓存。
    7. rerank 限文档数/字符数/耗时/总预算，带短缓存及熔断；降级状态随响应返回。
    8. 夜间归并保留原行并可恢复；作用域统一走 SQL 构建器；裁判失败不推进下次增量检查点。
    9. 补升级续跑 journal：成功步骤不重跑，失败或中断要求检查，不自动重启或回滚。
    10. 补只读巡检：同时检查完整健康、数据库、日志、Git、进程号及启动时间，NRestarts=0 不再单独证明稳定。
    11. 旧 CC 三条核心钩子接通但缺桥时给警告；新安装仍接四线；无 LLM 客户端的离线档日志降为 debug。
    12. 原生删除墓碑 reason 缺省 memory_delete；排序基准使用真实服务端精华签章，并保证长原话样本超过既有阈值（原来三条不足 160 字）；保留关闭降权必红的反向对照。
    13. 异常捕获收窄、热点拆分，保持既有复杂度/异常/隔离棘轮；新增 logger 保持采集前缀；治理测试数据库不再在收集期污染前序用例，正反顺序均通过。
    14. 20 题真实跨会话 A/B、真实供应商和宿主实机验收、外审及上线审批尚待完成；归并不得据单元测试开启。

v0.8.0 (内部候选 f0.8.0 · 2026-11-09 · 安全加固 + 写入策略按影子周结果开拦截 + Claude Code 记忆桥 · 大仓 Tag/Release 仍为 f0.7+++)
    用例总数 4181 → 4535(本版 = 行为 3907 + 脚本/钩子 482 + 守卫 146)。
    1. 原则 1 两类机器噪声(机器文本、上下文续接说明)在 /add 落库前进墓碑,7 天后擦正文,同轮其他消息照写;回执 gated。
    2. 短确认 / 单字改判 daily,不拦。
    3. 原则 8:命中「不再保存」规则的写入整条不写、不进墓碑,日志只留规则 id。
    4. 会话精华不收模型思考过程:剥 <think>、reasoning 字段不当答案、harmony 分析通道剥离,仍像思考则降级摘要;/add 收到思考文本进墓碑。
    5. 原则 4/5 仍影子,「同一件事」改为至少 2 个共享实词 + 重合度阈值或向量余弦阈值。
    6. 每条拦截可拨回影子(AIDUMEI_WRITE_POLICY_P1/_P8/_THINKING=shadow),AIDUMEI_WRITE_POLICY=off 全关(原则 7 不受影响)。
    7. /update 与后台 auto_memory 环复用同一道拦截。
    8. regression_f07plus 噪声类口径:daily 也算没进长期记忆。
    9. 新增影子周反向样例的虚构等价物与 HTTP 端到端用例。
    10. 安全:出站地址校验(SSRF),DNS 解析后逐地址判私网/回环/元数据,外呼前复检。
    11. 安全:/health 完整视图只给控制台会话与主 token。
    12. 安全:MCP SSE 回环绑定也要 Bearer token。
    13. 安全:改密后 AIDUMEM_UI_PASSWORD 失效;空环境变量不挡 .env;空 AIDUMEM_HOST = 回环;0.0.0.0 不再是可信 Host。
    14. 安全:召回包装等开闭标记带每次一换的 128 位 nonce,伪造围栏转人审。
    15. 安全:出处服务端裁定,调用方只能降格为 inferred。
    16. 安全:列表 limit 钳到 [1, 500],负 offset 归 0;读请求按钥匙限流。
    17. 安全:自编辑合并与 instinct 毕业按钥匙绑定身份设硬围栏。
    18. 安全:多消息 /add 逐条清洗/闸门/出处。
    19. 安全:/forget 墓碑可恢复;墓碑元数据过原则 7;元数据按键名语境打码。
    20. Claude Code 自带记忆桥:PostToolUse 钩子原地打码本项目 CC 记忆文件并经 /add 导入;每日兜底扫描与裁剪;connect_host.py 挂第四条钩子(总超时 30 秒;每个请求 AIDUMEI_CC_BRIDGE_TIMEOUT 缺省 12 秒)。
    21. /health 实体词来源探针认 AIDUMEM_ENV_FILE(与服务启动同一规则 env_file_path)。
    22. connect_host.py --claude-test:回答里出现刚写入的一次性暗号才算过,验完删除测试记忆。
    23. connect_host.py:Claude Code 配置认 CLAUDE_CONFIG_DIR;新增 --project-dir 写/验收项目级配置;不设时行为不变。
    24. Claude Code 钩子脚本在 git 里设可执行位,新守卫要求 integrations/ 下全部 .sh 为 100755。
    25. 记忆桥读嵌套 metadata: 块里的 type(Claude Code 2.1.319),顶层优先、内容哈希不变。
    26. 发布前自审:记忆桥不从项目共享 .claude/settings.json 读 autoMemoryDirectory;MCP SSE 的 websocket 作用域也要凭据;NAT64 内嵌元数据地址放行名单也放不过。

v0.7.6 (内部补丁 f0.7.6 · 2026-11-06 · f0.7++ 外审复审修复:原则 7 识别重写 + 结构与删除收口 · 大仓 Tag/Release 仍为 f0.7++)
    用例总数 4054 → 4181(本版 = 行为 3553 + 脚本/钩子 482 + 守卫 146)。
    1. 原则 7 识别重写:逐字 NFKC、去 Cf/Mn 与韩文填充符、常见拉丁/西里尔/希腊同形字归一,在归一化视图定位后映射回原文替换。
    2. 键名按 _ - . 与驼峰分词判定(userPassword、DB_PASSWORD_PROD、password2);password_hint、max_tokens 不算。
    3. 口令类键下 是/为/is/改成/设为 等均为分隔,纯小写/全大写/中文/带空格口令与 4 位以上数字 PIN 都打码;中文引号与「password for X is」。
    4. 占位符白名单只留真模板(${VAR}、<YOUR_KEY>、xxx、***、changeme 等精确词)。
    5. 新识别:助记词、私钥、Basic 认证、Cookie 头、机器人令牌、AccountKey、sk_test_。
    6. messages 的 role/type 白名单;JSON 字符串形态的 messages 先解析再打码;变更日志 input_json 落库前再打码;顶层 session_id/agent 字符集校验、event_at 必须是时间。
    7. 删除链:单删补 memory_epistemic、evolve 步骤;全删补 evolve_episodes;各库 secure_delete=ON,删除后尽力 WAL checkpoint。
    8. 观点:列表与聚合只计事实租户的观点,upsert 不覆盖他人观点(409);evidence_ids 只收本租户可见 ID。
    9. /api/login 请求体不是 JSON 对象时 400 并计失败;跨租户反馈 404。
    10. 新增用例 127 条:复审报告全部样例反向断言、误报对照、结构与删除残留扫描。

v0.7.5 (内部补丁 f0.7.5 · 2026-11-04 · 第二轮外审 P0 收口:事实层按身份隔离 + 原则 7 补漏 + 删除真删 · 大仓 Tag/Release 仍为 f0.7+)
    用例总数 4007 → 4054(本版 = 行为 3426 + 脚本/钩子 482 + 守卫 146)。
    1. 钥匙强制(AIDUMEI_AGENT_KEY_ENFORCE=1)下事实层进入租户模式:/facts、/opinions 只见本身份行;主人身份保留本人 + 未认领行,但不再等于整库。
    2. /opinions/set 先核事实真实归属,不可见按 404。
    3. 原则 7:零宽/软连字符/全角变体归一化后重扫;DB_PASSWORD= 一类下划线前缀键名、全大写/纯小写口令、JSON 形态、「是：」复合分隔;metadata 字符串值同样打码。
    4. /evolve/feedback 的 query / correction_text 入库前清洗 + 打码。
    5. 口令与令牌比较改为字节比较,非 ASCII 不再 500。
    6. 删除链补 reflections / memory_edits / autodream_log / opinions / facts_dedup_quarantine;元守卫改为静态扫描全部 CREATE TABLE。
    7. /add 入口把消息收敛成 {role, content:str}(多模态 list-content 与杂键不再绕过清洗);后台 auto_memory 走同一闸门;/update 补边界中和与整段拒收。
    8. 启动告警:配了 agent 钥匙但未开强制、主 token 未绑定;控制台图谱面板未定义函数;生产运行态决策模型收编。
    9. 新增用例 47 条:六家报告的绕过样例逐条入库(修复前全部复现)、误报对照、事实层与观点跨身份、反馈打码、list-content、非 ASCII 凭据、派生表删除与静态元守卫、启动告警。

v0.7.4 (内部补丁 f0.7.4 · 2026-11-02 · 过滤词不再误伤本人记忆 + salience 行带真实身份 · 大仓 Tag/Release 仍为 f0.7)
    用例总数 3997 → 4007(本版 = 行为 3379 + 脚本/钩子 482 + 守卫 146)。
    1. CC/Codex 读线过滤词 AIDUMEI_CC_DROP_TERMS 新增豁免名单 AIDUMEI_CC_DROP_TERMS_EXEMPT(| 分隔的身份,整词比对):名单里的身份不过滤自己的记忆;默认空 = 照旧全部过滤。
    2. /search 提权补插 salience 行带上检索作用域(此前落成 default);已有 default 戳的行被本作用域检索到时改成本作用域,别人的行不动。
    3. 原文句柄 verbatim:N 删除时连同它的 salience 行一起清(本租户删到原文才全清,否则只清盖本租户戳的行)。
    4. scripts/salience_relabel.py:存量 default 行按记忆真实主人改戳,默认 dry-run,--apply 先备份;孤儿与歧义只报告不删。
    5. 新增用例:豁免身份保留自己的记忆、其他身份与默认照旧过滤、提权补插带戳、default 戳自愈不抢别人的行、原文句柄删除清 salience 且越权删不动、修复脚本 dry-run/apply。

v0.7.3 (内部补丁 f0.7.3 · 2026-11-02 · 记忆隔离:每个 agent 只碰自己的记忆 · 大仓 Tag/Release 仍为 f0.7)
    用例总数 3984 → 3997(本版 = 行为 3369 + 脚本/钩子 482 + 守卫 146)。
    1. 钥匙身份在每一条已分类路由上都核(此前只在调用跨殿授权的处理函数里核,/stats、/recent、/tombstones、/metrics 等全局路由绕过);user_id 为空按全实例处理;agent 钥匙不做全实例操作。
    2. CC 读/写/萃取线钩子按身份读钥匙文件 <AIDUMEI_KEYS_DIR>/<user_id>.key(默认 ~/.aidumei-keys),运行时读文件不上命令行;没有则用 AIDUMEM_API_TOKEN。
    3. delete_all 只清判定日志,保留「不再保存」规则。
    4. 新增用例:每条路由的钥匙隔离、主钥匙绑定后的路由隔离、delete_all 后规则仍在、三条钩子线的钥匙文件选择与路径穿越防护。

v0.7.2 (内部补丁 f0.7.2 · 2026-11-02 · 「什么值得记」九条原则 + 每个 agent 一把钥匙 · 大仓 Tag/Release 仍为 f0.7)
    用例总数 3907 → 3984(本版 = 行为 3356 + 脚本/钩子 482 + 守卫 146)。
    1. 原则 7 生效:密钥/证件/签名在一切落库前屏蔽为 [redacted:类型];整段邮件原文、超长原文拷贝、只有钥匙的写入 422 拒收。
    2. 原则 1/4/5/6 影子:写入判定、层级、本应替换与冲突裁决只记 write_policy.db(不存正文),不拦不改;拍板确认归当日流水。
    3. 原则 2/3:元数据 condition / source_type / basis;召回标出推断条目;精华提示词不把一次说成习惯。
    4. 原则 8:/api/forget 候选只列不删、按 id 走完整级联,可附「不再保存」规则;删除检查点不再写正文。
    5. 原则 9:召回「少而准」「不带当日流水」两个开关,默认关。
    6. 每个 agent 一把钥匙(外审 S3),默认影子只记账。
    7. 外审 N4:salience/evolve 单删按归属收口。
    8. 门禁台账如实登记:新路由、新表、except 棘轮 567→570、logger 契约 92→95。
    9. 回归:六类逐类不降;新增四类虚构用例。

v0.7.1 (内部补丁 f0.7.1 · 2026-10-30 · 大仓 Tag/Release 仍为 f0.7)
    用例总数 3875 → 3907(本版 = 行为 3279 + 脚本/钩子 482 + 守卫 146)。
    外部两轮审计修复:10 个社区 PR(#38-#43、#45、#46、#48、#49,作者 hermesai8888-creator)+ 维护方两条安全修复。
    1. 数据完整性:同步路由留下的悬挂事务在同线程下一次借出时回滚(原先只记日志,会被下个请求一并提交)。
    2. 安全:服务端 .env 引导解析认 `export KEY=VAL`(原先门禁静默关闭);设了 AIDUMEM_UI_PASSWORD 后作废自动生成口令并删明文文件;
       /stats 不再回传全库正文;移除控制台 GitHub 更新检查(被自家 CSP 拦死,控制台保持零外连)。
    3. 客户端:所有仓内 /add 客户端补 caller_user_id;墓碑恢复脚本、Cursor 钩子、Hermes 插件改打 WP2 后仍存在的路径。
    4. 修复:控制台改密(session 直通)、MCP 自动记忆 owner 查询与「写失败不推游标」、Stop 钩子同轮问答配对、
       配置写入后失效 LLM 缓存、watchdog 启动分支与 bash 3.2 兼容、inotify_simple 平台标记。
    5. 自审补强:watchdog 尊重 systemd、拒绝 root 拉起;改密开启门禁时警告;MCP 重试上限与不重写;改密页文案。
    6. 升级须知:控制台改过的口令会开启 API 门禁(无 token 时警告);设了环境变量口令时无来源标记的旧哈希按自动口令删除。

v0.7.0 (对外 f0.7 · 2026-10-29 维护者授权公开 · 底座更换:native 单库内核默认、mem0 可选)
    用例总数 4310 → 3875(f0.6+++ 路由收敛后重新计数;本版 = 行为 3248 + 脚本/钩子 481 + 守卫 146)。
    1. 内核:native 单库 SQLite 内核成为默认;mem0ai/qdrant-client 改为 requirements-mem0.txt 可选;
       未迁移的旧 mem0 部署自动留在 mem0 并提示迁移。
    2. 数据安全:连带删收窄、租户精确定位、删除真删、facts 查重降级、嵌入锁外计算、派生精华连坐收口。
    3. 安全:召回 nonce 沙箱、注入规则补强、外呼私网拦截补全、distill scope 校验、钩子过滤词可配置。
    4. 门禁与文档:native 基线进门禁、恒绿测试修复、回滚/升级门、私人词扫描与审计模板。
    5. 宿主一键接入 connect_host:三钩子幂等挂载 + 当场验收 + 三态结论 + /health 接线探针。
    6. 心图:记忆体检 /graph/checkup、记忆星云 /graph/nebula;品牌名爱嘟优忆思。
    7. 设置页体检:逐模型真实测试连接、rerank provider 修复、本地 vLLM 预设。
    8. 复核与自审:两轮复核 + 一轮对抗自审全部收口。
    9. 本地档:默认 native;修复 /add 不可召回与墓碑恢复不全。

v0.6.5 (对外 f0.6++ · 2026-10-26 维护者验收翻牌为公开版 · 二期主体:graph_memory
    +图谱API+前端图谱面板+goldenset_v2 真语料打分门+WP9 安全急修 · 2026-10-26)
    用例 4277 → 4308（本版净增 26,无删除;f0.6+++ WP6 遗留小修回归 +5,发版时归入新版本段;以精确提交的收集回执为准;通过结果以运行回执为准）。
    f0.6+++ WP2(发版时归入新版本段):路由白名单收敛(HTTP 路由只留 CC 钩子与控制台在用的面)+不可达代码删除,
    随之删去只测已移除路由/模块的用例;用例总数 4310 → 3875(f0.6+++ 集成 3737;WP2 后 3721;
    集成 updfix + WP3a + native-HTTP + rankfix 后行为 3110 + 脚本/钩子 481 + 守卫 146;
    f0.7 P3 宿主接入后 3800;本地档默认 native 后 3802;P4 心图体检、记忆星云与设置页体检后 3821 = 3194 + 481 + 146;私人词守卫后 3822 = 3195 + 481 + 146;复核修复后 3840 = 3213 + 481 + 146;P5 自审修复后 3862 = 3235 + 481 + 146;部署验收修复后 3867 = 3240 + 481 + 146;CC 催促句过滤后 3871 = 3244 + 481 + 146;派生精华连坐修复后 3873 = 3246 + 481 + 146;mem0 改可选（WP3b）后 3875 = 3248 + 481 + 146)。
    1. graph_memory 数据层:三类真实关系边(update_chain/same_session/co_occurrence),
       不预建全图,租户同款谓词,depth 1-3 展开;env_registry/route_policy 同步。
    2. 图谱 API GET /graph/neighbors + /graph/stats:守卫覆盖幂等写入/租户
       隔离/坏 depth 拒收/update_chain 派生(facts UNIQUE 约束下按 agent_id 分组)。
    3. 前端 graph 面板:renderMap 后置 graph section;边零显「未派生」不冒充。
    4. goldenset_v2 真语料:91 条生产宿主域只读取样,expected_ids 绑真实
       fact_id(prod-<id>);第五关守卫升双级(v1 健全性/v2 打分)。
    5. WP9 安全急修:injection Layer2 中文正则补齐+confusables 折叠、
       core autosink(用户级审计暗礁2)、单删链 history 补清、self_edit 升 warning。
    6. 版本对齐:SERVICE_VERSION 0.6.5, FULL_VERSION f0.6++ 入 LINEAGE。

v0.6.4 (对外 f0.6 双轨 · 一期 f0.6+:记忆内核可换层+黄金集守卫 · 2026-10-25)
    用例总数 4270 → 4303（f0.6.4 净增 7 + WP9 对抗回归集 11，
    以精确提交的收集回执为准；通过结果以运行回执为准）。
    1. memory_kernel 可换层（WP1）：ducky/memory_kernel/（契约+注册表+mem0
       实现+native stub）。**行为逐字不变**——mem0 实现转调现 get_memory 真身
       （同锁同补丁同 journal 同单例）；AIDUMEI_MEMORY_KERNEL 选实现，未知值
       fail-fast、planned 如实抛 NotImplementedError 绝不静默回退。AST 守卫
       盲扫直 import mem0 绕过点（白名单 5 项逐条带理由，只减不增），当场
       抓出 4 个存量点全部登记。27 文件全量 import 迁移**留在 f0.6++ 与
       native 同车**（一期只立接口+守卫+样板，防臃肿纪律）。
    2. 黄金集守卫+push_gate 第五关（WP2）：**如实边界**——v1 语料仍是种子
       占位（expected_ids 为计划 id），此刻接真打分=假绿灯；第五关钉的是
       「集合健全（200 条/五类各 40/id 形态/查重）+判分器契约冒烟（照抄
       答案应满分+缺键必红）」。真实语料回填=f0.6++ WP7（生产宿主域金标准）。
    3. 宿主真实联调（WP3）：钩子真身三钩定位（inject/ingest/萃取线挂
       /data/home/.claude/settings.json）；真实 cc transcript 形态走通读写
       闭环（注入昨晚真实话题命中；真落库 id327-330 含 camelCase sessionId
       与 cc- 前缀双拼坑各一）；联调数据 5 点全部服务端正式 /delete 清零
       （verbatim/search 双零残留）。hook 黑盒止损点：手喂空 {}=法定降级
       出口非缺陷，以 selftest 与真 payload 为准。
    4. 版本对齐：SERVICE_VERSION 0.6.4, FULL_VERSION f0.6.4（LINEAGE 0.6.4 行 full 列=f0.6+，2026-10-25 维护者验收翻牌）；
       PUBLIC_RELEASE_VERSION 保持 f0.6——公开 Tag 翻牌权在维护者：一期
       验收后大仓翻 f0.6+（维护者 2026-10-25 钦定节奏：一期 f0.6+、二期
       f0.6++、毕业才议 f0.7）。

v0.6.3 (对外 f0.6 双轨 · ASGI 端口 flaky 根治 / 召回主链拆分 · 2026-10-23)
    用例总数 4270 → 4270（收集数持平——拆分与测试基建修，不净增；通过结果以
    精确提交的运行回执为准）。
    1. ASGI 真实端口 flaky 根治（tests/test_v20_3_2_release_real_asgi.py）：
       _free_port 的 bind→close→再用有 TOCTOU 窗口，全量并发下端口被抢
       →uvicorn 线程内静默退出→假红（6 轮全量随机红 3 次、单跑 4/4 绿）。
       _RealServer 起不来自动换端口重建（最多 3 次），绝不复用可疑端口。
    2. 召回主链拆分（ducky/engine.py，行为逐字不变）：向量腿抽
       _fetch_vector_candidates（熔断挡位/冷启动探针/备胎/f0.6.1 本地候选
       合并，cc 19）、时间窗抽 _filter_time_window（三级时间戳+time_basis
       三态，cc 18），RecallEngine.search 38→3。顺带清除死变量
       _skip_local_fallback（仅赋值零读取）。
    3. /search 快路拆分（ducky/hot/search.py，行为逐字不变）：workspace
       路径抽 _try_workspace_route（cc 6），search 34→30；随迁清除
       workspace_hits 死导入。
    4. CC 棘轮基线只降不升：engine.search 38→3、hot/search 34→30，四新
       函数全部 ≤25 硬顶（守卫登记实测值）。
    5. 版本对齐：SERVICE_VERSION 0.6.3（pyproject.toml / manifest.json 同步），
       FULL_VERSION f0.6.3 入 LINEAGE；PUBLIC_RELEASE_VERSION 保持 f0.6——
       大仓 Tag/Release 不动（双轨先例），下个公开版本统一升。

v0.6.2 (对外 f0.6 双轨 · 出境知情文档/备份明文声明/event_at 顶层形态/勘误 · 2026-10-23)
    用例总数 4266 → 4270（收集数净增 4：event_at 形态守卫 4 条，各带负向对照；
    通过结果以精确提交的运行回执为准）。
    1. event_at 写读形态对称：ducky/hot/add.py 顶层 event_at 透传（读线
       engine.search 两级都认 metadata.event_at 与 item.event_at，写线此前
       只透传 metadata 形态 → 顶层形态静默丢弃，时间窗退化为 created_at
       基准）。metadata 显式值优先；未传不造默认值。新增守卫
       tests/test_f062_event_at_roundtrip.py（红→绿对照：修复前顶层形态
       复现丢弃）。
    2. 出境通道知情文档 docs/OUTBOUND_CHANNELS.md：六个云出口通道各自
       发送什么字段、触发条件、守门谓词与降级路径逐通道列明（裁决：
       不做脱敏层，只做零成本的知情一半）。零代码行为变化。
    3. 备份明文声明 docs/BACKUP_RESTORE.md：备份=全部记忆明文+数据目录内
       凭据；备份加密不做（密钥同盘=白加密），支持层是持盘机器的全盘加密。
    4. 勘误：f0.6.1 合并修复的注释版本标号 f0.6.2 → f0.6.1（ducky/engine.py
       注释 + tests/test_v20_2_autoshift.py docstring 三处笔误）。
    5. 版本对齐：SERVICE_VERSION 0.6.2（pyproject.toml / manifest.json 同步），
       FULL_VERSION f0.6.2 入 LINEAGE；PUBLIC_RELEASE_VERSION 保持 f0.6——
       大仓 Tag/Release 不动（双轨先例），下个公开版本统一升。

v0.6.5 (对外 f0.6++ · 2026-10-26 维护者验收翻牌为公开版 · 二期主体:graph_memory
    +图谱api+前端 graph 面板+goldenset_v2 真语料 91 条真打分门+WP9 安全急修)
    用例总数 4277 → 4308（净增 26,无删除;f0.6+++ WP6 回归 +5）。详见 §24 任务书 WP5/WP6/WP7/WP9。

v0.6.1 (对外 f0.6.1 · 云腿本地候选合并 · 2026-10-23)
    用例总数 4266 → 4266（收集数持平——改版 1 条守卫用例，不净增）。
    1. 联调实测缺陷修复：ducky/engine.py 云腿走通后把本地腿（mem0_local）
       候选并入候选池统一打分——/add 蒸馏线原文只落本地层，auto 挡只查云
       导致蒸馏线原文在语义改写查询下 not_found。两腿各自同语言（云查云/
       本地查本地），只在打分出口竞争，不跨比向量；同 id 去重防双计，
       cloud 档（_local_off）零开销。守卫 test_full_gear_does_not_double_
       count_local_index 反转为正向：local-only 点必须可召回+双写不重复。
    2. 版本对齐：SERVICE_VERSION 0.6.1（pyproject.toml / manifest.json 同步），
       FULL_VERSION f0.6.1 入 LINEAGE；PUBLIC_RELEASE_VERSION 保持 f0.6——
       维护者裁决大仓 Tag/Release 不动（v20.3.4 双轨先例），main 快进
       先于 Tag 翻牌，下个公开版本统一升。

v0.6.0 (对外 f0.6 · 七路外审整改一次到位 + 两项半落地 · 2026-10-22)
    用例总数 4250 → 4266（收集数，本机 --collect-only 实测；通过结果以精确提交的运行回执为准）。
    1. 正确性：raw_drawer/obsidian 本地向量调用参数错位（cue A01 顺藤+1）、
       遗忘曲线 cron 二次衰减加 salience_at 基准（memoh P0-1）、探针双记账
       去重+排队不记失败（openchamber P1-1）、召回去重键全文哈希、归一化
       单调化、点火豁免上界。
    2. 安全：config 三面统一 require_instance_admin（cue A10 断路同修）、
       换端点必须给新 key 推广四段+私网/元数据拦截+全外呼禁重定向、
       MCP 六个破坏性工具默认不注册、trust 缺省 UNVERIFIED+属性白名单、
       请求级事务清道夫（hark P0-2）、治理 fail-open 改强制 provisional。
    3. 删除与时间线：mem0 history.db 入删除矩阵（hark P1-1）、墓碑快照 TTL
       （forget/erase 语义）、时间窗改事件时间优先、valid_to 数值比较、
       legacy 恢复脚本默认拒绝执行。
    4. 证据与门禁：README/RESULTS 口径对齐+计数勘误（muse S-2/M-6/M-7）、
       conftest proxy 卫生（openchamber P1-3）、limit 钳 500、chunked 实体
       字节硬顶（cue A11）、错误回显默认脱敏。

v0.5.1 (对外 f0.5.1 · 冷启动速断 · 2026-10-21)
    用例总数 4245 → 4250（收集数，本机 --collect-only 实测；通过结果以精确提交的运行回执为准）。
    1. 冷启动速断：ducky/engine.py 云腿「未证明健康」阶段（ducky/gear.py
       ever_succeeded）的试探只给短预算（默认 2s，AIDUMEI_CLOUD_PROBE_BUDGET_SEC
       可调、NaN/负值回退默认出声），超时按失败记账并就地落本地腿；探针执行器
       进程级共享+超时不 join（迟到的结果经回调记账）。云腿成功一次后走原语义。
    2. 载体链收尾：cc-codex 两载体的探针替身与测试隔离夹具
       （tests/test_f051_cold_start_probe.py 自动 flush 探针执行器）。
    3. 版本三方对齐：SERVICE_VERSION 0.5.1（pyproject.toml / manifest.json 同步），
       FULL_VERSION f0.5.1 入 LINEAGE；PUBLIC_RELEASE_VERSION 保持 f0.5——
       大仓公开面不动（沿用 v20.3.4 双轨先例），f0.6 公开时一并翻牌。

v0.5.0 (对外 f0.5 · 外部实锤四修 · 2026-10-21)
    用例总数 4229 → 4250（收集数，本机 --collect-only 实测；通过结果以精确提交的运行回执为准）。
    四项全部来自外部实测报告与用户 issue，逐条独立坐实后修复，零假指控；
    新增回归均退回旧代码做过负向对照。
    1. Windows import 守卫：ducky/mutation_journal.py 顶层裸 import fcntl 改
       try/except 降级（issue #31 / Z指导复测 6.1），文件锁降级进程内锁并
       WARNING 声明不跨进程；新增 AST 守卫 tests/test_f05_posix_import_guard.py
       盲扫顶层裸 POSIX import（负向对照 6 形态齐备）。
    2. 载体身份线：integrations/hermes-plugin/aidumem/__init__.py 申报
       _origin_author_status 三态（fork 审计 F05）；ducky/hot/add.py 对 unknown
       在 memory_epistemic.source 落 author_unknown 注记；不擅自降权（单用户
       桌面场景宿主恒不传，诚实标注≠猜测惩罚）。
    3. 降级表达复位：插件 _degraded_note 把 recall_verdict=degraded 与
       not_found 分开表达（工具响应 + prefetch 两路）；灯坏了不再冒充没记忆。
    4. 欠账重放退避：ducky/dual_index.py 的 pending_embeddings 补
       replay_attempts/next_retry_at（additive，迁移总账登记），指数 1s→60s
       封顶、超 8 次隔离待人工裁决；/health 补 quarantined 与 not_due_backoff；
       AIDUMEI_REPLAY_BACKOFF=0 可关（受控演练逐轮必试），生产默认开。
    5. 取模脚本核对（Z指导复测 6.3 对应项）：scripts/fetch_local_embed_model.py
       为 v20.4 P1-9 清单驱动版，与 fork 报告的 trees 钉死结构不同源；lab 重跑
       核对结论及异常处理行为见 Release 回执（本条为核对项非缺陷修复）。
    6. 文档口径守卫配套：tests/test_v20_2_4_audit_remediation.py 的
       _MKDTEMP_BASELINE 62→63（f0.5 回归文件的一处 mkdtemp 登记在明面）；
       tests/test_v20_1_1_source_guards.py 总账登记 dual_index 退避两列的
       f-string ALTER 与迁移点（登记=人眼审过来源，不是放行）。
    7. 版本三方对齐：SERVICE_VERSION 0.5.0（pyproject.toml / manifest.json 同步），
       FULL_VERSION f0.5 入 LINEAGE；PUBLIC_RELEASE_VERSION 待公开翻牌再升。

v0.4.0.post2 (对外 f0.4++ · cc 载体适配：萃取线接通 / journal 收养工具 / 守护与体检 · 2026-10-16)
    用例总数 4215 → 4229（收集数；新增 12 条 cc 适配回归在 tests/test_f04pp_cc_adaptation.py，2 条 cc 身份兜底回归在 tests/test_v19_4_2_identity_env_fallback.py）。
    宿主从 Hermes 迁到 Claude Code（cc）后的第一用户实机自检收口版：不换模型与决策配置、
    不动 mem0 基座与向量库 schema、不迁记忆数据。2026-10-17 经维护者授权推大仓、打公开
    Tag/Release，f0.4++ 由内部候选翻转为公开正式版（PUBLIC_RELEASE_VERSION 同步升至 f0.4++）。
    新增回归均退回旧代码做过负向对照。
    1. cc 萃取线接通（根因修复）：写线 integrations/claude-code/aidumem-cc-ingest.sh 沉淀补
       _origin_session_id（cc- 前缀），SessionEnd 适配层 integrations/claude-code/aidumem-cc-distill.sh
       从误调 /session/start 改为复用生产验证的真源
       integrations/aidumem-distill.sh（/session/distill 提炼 → /add 落库，继承幂等键/后台化/日志轮转）。
       此前写线不传 session_id，verbatim_turns 1387 条历史原文 session_id 全空，distill_session
       永远圈不到来源——cc 会话精华自上线起从未产生。实测端到端精华可召回（session_id=distill:cc-*）。
    2. Stop 写线注入加固：原 r'''$INPUT''' 拼 heredoc，transcript 含三引号即破语法（静默失败）；
       改环境变量传递，毒样本（三引号/反斜杠/${}/$()）逐字节完整到达 /add 有回归钉死。
    3. journal 遗留收养工具 scripts/adopt_mutation_journal.py：宿主迁移后 mutation_journal.sqlite3
       属遗留库，启动 fail-closed 报 journal_legacy_adoption_required（本侧连续 3 次启动失败实证，
       曾手工救火不可复现）。工具工程化：活体 API 守卫 + .api-process.lock 互斥 + 只读深度核验 +
       幂等跳过 + JSON 回执；历史逐字节保留。负向对照：未收养仍拒启动、活体服务拒收养。
    4. 守护脚本 scripts/aidumei_watchdog.sh：qdrant 容器与 /health 探活（cron 每分钟），拉起后 30s
       复核、连续 5 跳未愈升级告警、绝不盲杀，处置写 logs/watchdog.log；正常心跳零输出防膨胀。
    5. 注入读线误熔断修复：integrations/claude-code/aidumem-cc-inject.sh 探活 0.3s→1s（高峰期
       写向量误超时熔断实证），相关性检索 query 改环境变量传递（原 shell 拼进 -d，prompt 含双引号即破 JSON）。
    6. 本地嵌入备胎就位：装 fastembed 并部署 BAAI/bge-small-zh-v1.5（512 维，离线加载实测通过），
       dual_index_local 欠账循环报错消除；scripts/local_embed_model_sha256.json 的 files_metadata.json
       按 unverified 机制降级（hub 缓存元数据随版本漂移，模型本体 7 项哈希背书、revision 一致）。
    7. 一键体检 scripts/selfcheck_cc.py：固化本轮全面自检（API/版本对齐/Qdrant/journal/hooks/守护/
       fastembed/磁盘），--json 机读、红项非 0 退出；改造前红 3 黄 2 如实报出，修复后逐项转绿。
    8. cc hook 真源入仓 integrations/claude-code/ 三件（读线/写线/萃取线适配层）：宿主是拷贝部署，
       入仓后仓库即真源，升级重部署可核对（钩子是拷贝不是软链的历史教训）。
    9. 版本三方对齐：SERVICE_VERSION 0.4.0.post2（pyproject.toml / manifest.json 同步），FULL_VERSION
       f0.4++ 入 LINEAGE，PUBLIC_RELEASE_VERSION 升至 f0.4++（公开正式版）；.env 的 AIDUMEI_BUILD_SHA
       写本轮精确提交（此前运行的 dff08f3 落后 HEAD 三个 Release，/health 溯源与真实代码脱节）。

v0.4.0.post1 (对外 f0.4+ · 精华线归位 / 供应商拒答恢复 / 无人值守会话策略 · 2026-10-14)
    用例总数 4156 → 4215（收集数；通过结果以精确提交的运行回执为准）。
    1. 抽取阶段被服务商拒答（451 等）时尚未写入任何一条：日志记 not_applied，
       作用域不再被整体闸死，确定性 infer=False 写入恢复（mem0 调用顺序有守卫）。
    2. 内容拒答不计入 LLM 熔断并如实回执；服务故障（503 等）照旧计入。
    3. Hermes v0.22 每轮触发 on_session_end：精华钩子后台作业立即返回，服务端按
       新增来源节流、只提炼新段；finalize/reset 强制出新一代。
    4. 新增 /session/distill/prune：默认只列出被完全覆盖的旧代，apply 走级联与 WAL。
    5. 定时与子代理会话（钩子 platform、插件 agent_context）默认不写也不提炼。
    6. 冒烟补齐 caller_user_id；巡检带时间戳并可选跳变告警；写线失败落持久日志。
    7. 钩子部署自检识别 finalize/reset，且不再把同级其他事件的命令算到上一事件名下。
    8. 接入文档写明 v0.22 钩子语义与 25 秒超时；包版本取 PEP 440 的 0.4.0.post1。

v0.4.0 (对外 f0.4 · 权限、持久写入、恢复与证据交付 · 2026-10-09)
    用例总数 3276 → 4156（收集数；通过结果以冻结提交的门禁回执为准）。
    修复复审确认的作用域、恢复、故障可见性与交付证据缺口。
    决策检索共享请求预算；可选最终证据集合评估仅观察、默认关闭。
    生产验收和公开发布分别留证；Clef 分类使用逐标签 noul 评分与 0.7 门槛。
    1. 统一作用域、凭据绑定和读写授权，覆盖联邦、治理及 MCP 会话。
    2. 持久记录写入意图，模糊结果保留修复状态，禁止盲目重试。
    3. 完整保存删除快照，恢复校验现存行并清理遗忘域的日志正文。
    4. WAL 校验状态、摘要链及回放所有权，坏账明确报 unknown。
    5. 长记录按查询选择证据窗口，统一失败窗口和最终返回条数。
    6. 决策共享请求预算，可选集合评估默认关闭且仅观察。
    7. 生命周期进程锁、健康状态、在线备份及门禁证据完整保留；接线未知与缺写分开呈现。
    8. 缓存淘汰与磁盘删除同锁，提交后记录无正文的可核对依据。
    9. 本地点位标识校验、治理并发重读及惰性建表保留外层事务。
    10. 合法包版本 0.4.0 与安装工具一起验证，对外版本与 Release 为 f0.4。
    11. 中英 README、观测台与登录页统一采用 ☤ 品牌标识。
    12. 删除覆盖独立场景、观察库及历史共库表；MCP 事实查询条数传到真实接口。
    13. Hermes 插件的四类记忆写入显式携带调用者身份，兼容无绑定表与多身份凭据。
    14. Cloudflare 分类从 TYPE_LABELS 生成逐类 noul 问题，最高有效分达到 0.7 才采用。

v0.3.0+decision.2 (对外 f0.3++ · 三 Issue 收口、作用域与完整性加固 · 2026-10-06)
    用例总数 2937 → 3276。
    1. #16：容量合并默认关闭；长文本全文相同才去重，快照失败保留源。
    2. #23：官方 MCP 1.30.0 依赖锁与真实 stdio 发现验证。
    3. #24：重复失败隔离、语义参数、取消清理与异步探针超时；插件只给提示。
    4. 已配置凭据绑定的记忆域注册/管理面统一授权，MCP 身份来自部署。
    5. 所有用户全量删除显式 confirm，客户端与恢复链同步契约。
    6. WAL 跨进程锁、POSIX 目录 fsync、完整性未知暂停；迁移留后续版本。
    7. 注入长度预算、有界正则和无敏感正文日志；中文/编码/压力回归。
    8. 精确提交门禁、生产 HTTP/CLI、发布脱密；模型彩蛋仅公开文档。

v0.3.0 (对外 f0.3 · 四份审计合并整改 · 2026-09-30)
    同版维护：reranker 开关与配置即时生效，新增 15 条行为回归（初次发布时收集 2858 条）。
    用例总数 2385 → 2937（`pytest --collect-only` 实测：行为 2463 + 脚本/钩子 328 + 守卫 146）。
    主题：**先停止误删，再让判据说真话，最后修功能。** 依据四份互相独立的审计
    （内部自审、生产用户视角审计、两份外部审计），逐条核实后收录，详见 CHANGELOG。
    1. 止血：consolidator 淘汰默认只预览；矛盾检测去掉单字反义词、默认只告警；
       /delete 四态如实记账（此前按 status=="ok" 判，日志恒报「删除 0/N」而实际在删）。
    2. 判据归真：授权 /health 增 consolidator 探针与 git_sha；进程级 LLM 并发闸门；
       验收脚本认 venv/、对账真实 crontab、编译全部 .py；cron 按「任务名+仓库根」认主人。
    3. 插件：萃取不再依附易失的 /session/end；降级时仍可用；永久拒收的轮次不拖垮整场。
    4. 服务端：精华随源删除级联、幂等回执按终态结清、合并队列认 _origin_session_id、
       flush 保留 infer 并兜底、类型查询不再把 UUID 当 fact id、原文库提交顺序与回滚、
       墓碑恢复补回向量层。
    5. 公开面与交付：身份闸扫所有 ref 与 tag、容器健康检查与可写配置、系统级端点默认关、
       无凭据公网监听须逐字确认（REST 与 MCP SSE）、谱系措辞归真、运行依赖锁版本。
    每条修复自带负向对照（退回原代码即红）。

v0.2.0 (对外 f0.2 · 接线整改 · 2026-09-28)
    同版维护（2026-09-29）：主动审计整改，不改 f0.2 / 0.2.0 版本号。
    用例总数 2243 → 2385（当前维护树 `pytest --collect-only`；历史发布时的数字见下）。
    主题：**把 v21.2 只修了一半的电路补齐，顺带堵掉文档与验收脚本的脱节。**
    外部用户 Windows 自检反馈，逐条核实后分三类，本版只修「我们的锅」。
    1. 读线不传 session_id：写线带、读线漏 —— 服务端 _req_session_id 顶层就等它，
       缺了 M2 回声抑制热路径静默失效、ingest_conv_reads_24h 恒 0。纯插件侧补
       prefetch 的 /search body «session_id»，服务端零改动。v21.2 M2 同源半修。
    2. 验收脚本 cron 数硬编码 8 而实际 9（v21.2 加了 ingest_wiring）：改为动态
       自比对（TASKS 声明数 vs --list），并修计数正则 [a-z_]→[a-z0-9_]（e2e_smoke
       含数字被漏，正是数出 8 的原因）。
    3. 推荐插件路径缺萃取线：on_session_end 只反思不萃取，distill_made 恒 0。
       补两步（/session/distill 提炼 → /add 落库），与 aidumem-distill.sh 同契约。
       README 顺带标注 rerank 需配 key 才生效（默认不开），消除卖点开箱错觉。
    4. 守卫 5 条（AST 判据 + 负向对照）：读写 session 对称防只修半条电路、cron 数
       不许硬编码且正则覆盖数字名、萃取函数必须真被 _spawn（首版只验字符串存在=
       嵌套定义在也白搭，收紧为验调用，f0.1+ 同款坑）。
    5. 合入生产侧既有改动：mem0ai 2.2.1（保作者身份并入）+ verbatim 批量事务/
       health 超时 5→10s/crud 三处合理直纳；但 bank_contract 的建表 once 缓存是
       缺陷（全局布尔键覆盖不了不同 conn/库，多库场景 no such table，全量测试
       189 连炸），去除并补 AST 守卫。记忆「缓存失效条件压过收益」同款坑。
    当日收集数 2237 → 2243（+5 条 f0.2 接线守卫 + 1 条 once 缓存防复发，每条自带负向对照，全部红→绿）。
    未纳入：用户侧未部署（cron/备份/token）+ Windows 环境不匹配 = 非代码 bug。

v0.1.0 (对外 f0.1 · f 世代首版 · LoCoMo 跑分整改 · 2026-09-23)
    主题：**让原文库记住「事情什么时候发生」，而不是「什么时候存进来」。**
    1. 版本体系换代：对外统一 f*.*（f = future / fantasy / forever）。
       f0.1 非 PEP 440 合法值，故包版本另用 0.1.0，二者由 LINEAGE
       第三列钉死，不许各走各的。
    2. 🔴P0 根因（一）：_iter_turns 只读 message 自带的 timestamp，而真实调用方
       （含 /add 生产链路）把事件时间放在 metadata.recorded_at。
    3. 🔴P0 根因（二）：于是 ts=None → _normalize_ts 无条件回落 now()，把事件
       时间悄悄换成入库时间，且不报错不告警——典型假绿灯。2026-09-22 LoCoMo
       实测：时序题 39% 的证据带着入库时间进了答题上下文。表结构本就分
       recorded_at/created_at，故零 schema 迁移。
    4. 写线：_normalize_ts 加 fallback；store_verbatim 用上一直收着却没用的
       metadata。优先级 逐条 message.timestamp > 批次 metadata.recorded_at > now()。
    5. 读线：build_context 补读**顶层** recorded_at（verbatim 条目无 metadata，
       此前被漏读）。时序题证据时间戳覆盖率 61.0%→100.0%。
    6. 读线·生产末端：integrations/aidumem-inject.sh 渲染召回块时带上日期。
       此前只发正文——库里存着时间、/search 也返回了，却在注入那一刻丢掉，
       模型一问「上次是什么时候」只能猜。存得对、搜得到，但没给模型看。
    7. 防回归：verbatim_search 返回补 created_at。recorded_at 改后承载调用方
       任意格式，extract_timestamp 的 fromisoformat 会失败并回落 0.0，时间衰减
       将静默失效；created_at 恒 ISO 且 key 顺序更靠前，故时间衰减零回归而
       上下文拿到真事件时间。负向对照已钉死。
    8. 部署面（用户审计实锤）：第 6 条一度只躺在仓库里没送到宿主。config.yaml
       实际加载的是遗留名 ~/.hermes/agent-hooks/mem0-inject.sh，集成文档却通篇
       只写 aidumem-inject.sh；钩子是拷贝不是软链，升级不重部署即静默失效。
       已按 config.yaml 声明的真实路径部署并核验 md5 三处一致，文档补「升级必
       重部署 + 先读 config.yaml 认路径」。教训：验仓库文件等于没验。
    9. 防复发（用户审计三处追问）：新增 scripts/check_hook_deployment.py，不认
       文件名只认 config.yaml 声明的路径，按事件认源（否则「改过名+旧内容」会
       被降级放过），零钩子报「没测到」不报「通过」，并已并入 health_check 让
       定时巡检自动带上；注入日期粒度可配 AIDUMEI_INJECT_DATE=day|minute|off；
       scoring 的时间戳优先级抽为具名常量 TIMESTAMP_KEY_PRIORITY 并由守卫钉死
       created_at 必须先于 recorded_at（调换会让时间衰减静默归零）。
    10. README 重写（文档面换代，零代码改动）：删掉头部那串旧版本号功能罗列
        （那是 CHANGELOG 的职责），只留「当前公开版本 f0.1」+ f 世代含义；
        测试表里的旧树标识中性化——保留日期与 commit SHA（可追溯锚点），去掉版本语义。
    11. README 新增「优忆思」释义：MEI = Memory + Engine + Insight，
        优＝优化配置双引擎全自动 / 忆＝记忆底座与记忆逻辑 / 思＝借模型思考力省上下文，
        每条都钉到仓库里真实在跑的代码，不是修辞。
    12. README 新增跑分章节：首次把 LoCoMo 试跑成绩放进门面，含与 LangMem/Zep/
        OpenAI 全上下文/Mem0 的同口径分维度对比表、复现锚点，以及「可以讲/必须
        承认/不能讲」三段解读。短板与强项并列，明确声明试跑非定稿、不宣称 SOTA。
    13. README 新增「下一版本预期」表：每行带状态标记，时序那行写明「根因已修、
        待复跑」——目标列一栏都不是成绩。
    14. docs/BENCHMARKING-POSTURE.md 整页重写：原文开头「本版没有跑分」已随首次
        试跑过期，过期的承诺不许继续挂着装门面。
    15. 新增冲突标记守卫：全仓扫入库文件，行首残留 <<<<<<< / >>>>>>> 即红。
        起因是真事故——一次 merge 后 README 留了两组标记（两侧内容相同，肉眼像
        正常段落）跟着提交推到远端，而门禁五关全绿：静态关只看 Python、测试关
        只比数字、脱密关只找敏感词，没有一关看得见它。守卫刻意不引入新跳过轴
        （无 git 时遍历部署树兜底），自带射程断言与负向对照。
    用例总数 2208 → 2242（+13 条 f0.1 守卫 + 16 条 f0.1+ 整改守卫 + 5 条 f0.2 接线守卫：6 条事件时间回归 + 6 条部署一致性与注入粒度 + 1 条冲突标记，每条自带负向对照，全部红→绿）。
    诚实边界：上述覆盖率由存量数据复算，只证明「读得到」；存量时间**值**仍是
    入库时间，真值须重跑评测。本版不宣称任何新跑分成绩。

[f0.1+ 整改] Layer1 容量合并误删记忆 (2026-09-24)
    性质：P0 数据安全整改，**不升版本号、不打 Tag、不发 Release**，只推 commit。
    故不进上面 v0.1.0 的编号列表 —— 它记的是那次发布的内容，这次不是一次发布。

    auto_merge_similar 名为「合并相似记忆」却一次相似度计算都没有：只按
    metadata.source 分组，把同来源的几百条不同话题记忆当成同类，只留最新 1 条，
    其余真删（用户现场单次删 794~864 条），且直接调 mem0 原生 delete 绕过
    tombstone —— 既删错了又删得找不回来。
    根因不是「少看了 category」：按任何标签分组再删同组旧的，思路本身就毁数据。
    四处改动：source 降为粗分桶、真按内容相似度聚类；AIDUMEI_AUTO_MERGE 默认
    off（宁可库满也不静默删）；删除前留墓碑快照；AST 守卫钉死。
    生产向量库仅 20 条、永不触发、测不出此缺陷，故另造 820 条触发环境对照：
    修复前删 819 条（误删 803），修复后删 16 条（误删 0）。
    同类自查（扫全仓 140 个 .py，扫描器先做负向对照证明射程）找到一处同类：
    instinct_graduation 的 graduate_to_skill 按 category 把 ≤10 条原始记忆蒸馏成
    1 条技能后删原始，同样绕过 tombstone。风险低于容量合并（定时早已禁用、生产
    14 项定时任务中 graduate 相关 0 项、须主动调 API），但查代码时另挖出更重的
    一处：memory.add 的返回值一眼不看就往下删 —— mem0 抽取返空时静默丢弃不抛
    异常，会出现「技能没写成、原始记忆全删光」的净蒸发。
    已修：_add_succeeded 校验写入落库才允许删；删除走墓碑 + 级联；
    POST /graduate 的 dry_run 默认 False → True（破坏性端点默认值掰回安全侧，
    属行为变更）。「升格」按 category 聚类语义上成立，故不加内容相似度判据。
    本次新增 16 条守卫，每条自带负向对照（总数见上面 v0.1.0 段，全仓单一口径）。

v22.0.0 (雷霆审计整改 · 默认从严 · 2026-09-20)
    主题：**身份派生，越权默认拒。**
    11 份雷霆审计（10 外部模型 + 用户）合并后 12 条 P0 全实锤整改：
    1. 众神殿管理面鉴权（grant/revoke/deactivate 须本人或 admin，空 caller 403）。
    2. caller↔凭据绑定第三态（strict/permissive/off），消灭「新 token 未登记即裸奔」。
    3. 众神殿空 caller 收紧：bearer 必须声明身份，session/回环保留主人直连。
    4. 注入边界跨语言一致性（shell 读线前缀同源 + /add 落库前中和）+ NFKC 归一化。
    5. 逃逸门组合闸（INSECURE_PUBLIC∧TRUST_PROXY∧无凭据 → 拒绝启动）。
    6. 治理引擎多语言注入防御（英文高危词表 + CJK 占比乱码检测 + nonce 边界）。
    7. 依赖合一（pyproject 下限对齐 requirements）+ echarts sha256 清单。
    8. 哨兵补全：health 聚合键名盲区 / cron 哨兵 flag / testclient 显式信任 /
       push_gate 装 hook / 三态纪律 / CC 棘轮 / MCP error 三态 / routes_config admin /
       PBKDF2 600k / auto_memory 禁 fallback / 谱系完整性探针。
    9. 哨兵补全：health 聚合键名盲区 / cron 哨兵 flag / testclient 显式信任 /
       push_gate 装 hook / 三态纪律 / CC 棘轮。
    10. B 面收口：MCP error 三态 / routes_config admin / chunked 文档边界 /
        PBKDF2 600k / auto_memory 禁 fallback / 谱系完整性探针。
    11. 产品面 + 元修复：README 卖点证据状态标注 / CHANGELOG Scope Rulings 表 /
        双前缀冻结 / README 状态标签 / 鉴权面普查守卫 / 三态纪律规范 /
        CC 棘轮守卫 / 鉴权负向对照模板。
    用例总数 2143 → 2208（+60，全部红→绿）。

v21.2.0 (Memmy 融改 · 检索层与轨迹学习一次到位 · 2026-09-16)
    主题：**记忆不再自己回声，也不再让同一件事占满名额。**
    调研 MemTensor/memmy-agent（MIT · 1.9k⭐）后只取设计不搬代码，六项一次落地：
    1. M2 回声抑制：sidecar 补溯源三列（schema v9），检索排除「本会话自己刚写入」的记忆。
    2. M4 MMR 多样性：最终截断走 λ·relevance − (1−λ)·redundancy，近义簇不再霸占名额；
       点火条豁免的是冗余惩罚而非排序本身（实现期自查纠正的一处语义错误）。
    3. M6 错误签名通道：pattern_extract 新增第八类硬事实 errsig + 检索侧有界加权。
    4. M1 轨迹级奖励信用分配：episode 两表 + w_i = λ·(1/n) + (1−λ)·归一化(γ^(n−i))，
       任务反馈按轨迹位置回传；**credit 维度默认权重 0** —— 装上不生效，等本仓
       自己的 /evolve/report 数据说话再开（上游参数不盲信）。
    5. M7 episode rollup（默认关）· M8 借阅留痕进事件账本 + 档案第八节「当前生效借阅」。
       用例总数 2048 → 2208（+95 条验收与整改守卫，全部红→绿）。
    6. 审计整改轮（2026-09-17）：溯源打标改走显式 metadata（不再依赖 contextvar
       隐式通道）；补 episode_ok 与 epistemic_session_coverage（7 天窗口）两个探针；
       回声抑制降级升 warning；AGENTS.md 良性判据前置。根因判定：生产 sidecar
       session 全空是**调用方未透传**，非服务端跨线程丢失（三路实验实证）。
    7. 自查轮（2026-09-17）：复审六项翻出 9 处「默认关/旁路/观测缺失掩盖着的空转」——
       dossier 借阅读错键名（revoked_at vs revoked）且漏过期判据；rollup 的 limit
       从未被使用、去重只覆盖前 6 条；MMR 在 boost 前那一刀误杀点火条；workspace
       快路绕开回声抑制；MCP 不传 session；conversation_id 键名两侧不等；降级腿丢
       bank_id/session_id；verbatim 元数据回填静默失败；errsig 正则两份拷贝。
       全部修复并补守卫，生效证据（errsig_hits/credit_applied/echo_suppressed）进遥测。
    8. 范围外缺口收口（2026-09-17）：/search 与 /search_trace 补跨殿借阅校验
       （v21.1 只织入了 recall_chain/session_search/dossier，最主要那条读路径
       收了 caller_user_id 却不校验）；四处授权拒绝统一转 403 并收窄到 HallError
       ——此前被兜成 status:error，无权限与服务端故障混成一件事。空 caller 照旧
       放行，存量调用方零破坏。
    9. 写入活性探针（2026-09-17）：/health 新增 ingest_liveness_ok（读写比判据）、
       新增 scripts/check_ingest_wiring.py 自查、agent_integration_check 补 host-wiring
       判据。由来：一个部署只挂了注入钩子没挂写入钩子，指标全绿却在持续失忆 ——
       本仓所有探针都在看「库里的记忆好不好」，没有一个在看「该进来的进来了吗」。
       文档侧把「两条线」与各宿主挂点写进 AGENT_INTEGRATION.md / 正典 / 双语 README。
    10. 写线补齐（2026-09-17）：上一条只做了「查得出」，这一条补上「装得上」——
        此前本仓根本没有写入侧脚本，config.yaml.snippet 与 INTEGRATION_GUIDE.md
        也只教注册 pre_llm_call，那个失忆的部署是照着我们自己的文档装的。新增
       integrations/aidumem-ingest.sh（Hermes post_llm_call）
        与 integrations/cursor-hook/claude-code-stop-hook.py（Claude Code Stop），与读线共用同一条 .env
        凭据/身份链、必带溯源三件套、失败 exit 0 但 stderr 留痕、各带会吵的
        --selftest（真写一条再回读）。定时清单加 ingest_wiring 哨兵（8 → 9 项）。
        连带修两处既有真缺陷：scripts/health_check.py 每 5 分钟只看 HTTP 200 不读
        health_status/degraded（全仓降级探针对定时哨兵一律不可见，新探针的唯一
        自动消费者是瞎的）；scripts/report.py 装齐门槛写死 < 8，清单一加任务就把「少装
        了新哨兵」判成装齐 —— 两者都改为跟着真实清单现算。
    11. 用户审计整改第二轮（2026-09-17）：写线接上后审计出 5 条、自查又挖出
        2 条更深的。最要命的是检索埋点根本不在主路径上 —— log_search_quality
        只在 recall_funnel 里调用，主 /search 走 mem.search 不经过它，于是
        evolve_queries 里只有 e2e_smoke 每小时一次的巡检记录（生产实测近 24h
        的 24 条全是 aidumei-smoke-*），而写入活性探针正拿这张表当「有人在用」
        的证据 —— 读到的全是自己的心跳，只要一天没聊天就必报写线断了。
        埋点已接到主路径并带 session，判据改用 ingest_conv_reads_24h。
        其余六条：读线从不透传 session（M2 回声抑制在 shell hook 路上一直空转，
        已透传并给探针加第三态）；origin_turn 恒 0（宿主 turn_id 是字符串，
        int() 必然失败，改用会话内 user 轮数）；跳过某轮不留痕（解析段 stderr
        被自己 2>/dev/null 掉了）；check_ingest_wiring.py 样本不足时沉默通过
        （加 --require-judgment）；技术日志污染语义层（两个写线钩子加保守过滤）；
        覆盖率分母混着后台通路会误导读数（分子分母一并报出）。
        evolve_queries 补 origin_session_id，已进迁移总账。
    12. 会话精华萃取（2026-09-17，用户提议落地）：第三条线 —— Hermes
        session_end → integrations/aidumem-distill.sh，会话结束时把「这一程最
        值得记住的事」提炼成一两句单独存一条。每轮写入存的是事实，存不下
        「这一程是怎么回事」。新增 ducky/session_distill.py 与 /session/distill
        端点（只提炼不落库，落库由钩子走 /add —— 精华必须进向量库才召回得到，
        且纯提炼端点可安全重跑）。独立慢衰减泳道 distill(0.3)，故意不复用
        emotion(1.5 快衰减)；情感权重取自既有情绪词表命中数，有界加成
        0.60~0.85，不是新造的分数；LLM 不可用退确定性降级并标 fallback。
        探针 distill_liveness_ok 盯第三条线（有会话却零精华＝没挂）。
        README 双语讲清「自动」自动在哪：三条钩子在说话前/说话后/聊完三个
        时机自己触发，接上之后不需要再对记忆做任何事。
    13. 宿主 mem0 内置插件 provenance 补丁归档（2026-09-18）：补齐宿主侧
        session/turn 三件套透传物料；服务端版本不变。
    14. PR #15 思路吸收与安全重做（2026-09-19）：按真实 `(user_id, bank_id)`
        域契约独立重做 active 域目录、当前域 Markdown dossier 导出与 profile
        联邦展示分组；移除伪 `all` 域、静态 demo 身份、硬编码 caller 与 CSP
        inline style。版本与 Release 不变，仅推 commit。
    落位纠正两处（指导书按公开认知写，实测生产代码后修正）：回声/MMR 落在
    scoring 单一真源而非仅 recall_funnel（主 /search 走 RecallEngine，两路都经打分出口）；
    episode 表进 evolve 库的 ensure_evolve_schema 而非 facts.db 迁移流。

v21.1.1 (文档补丁 · 内存挡位选择指导 + 冷备 v21.2 roadmap · 2026-09-15)
    主题：**让部署 Agent 看懂内存挡位取舍。** 无代码功能变化，测试基线不变。
    1. README.md / README_EN.md 补「按机器内存选挡」指导：auto 常驻热备（+174MB 换断网全量召回韧性）vs cloud（~280MB，无本地备胎）。
    2. README.md / README_EN.md 加冷备 v21.2 roadmap：本地模型不常驻、cloud 故障时加载 + 批量补算存量本地向量、degraded 窗口 ∝ 库大小（中小库实测十几秒）。
    3. 版本号补丁位五文件对齐（pyproject.toml / manifest.json / CHANGELOG.md / README banner 保持两段 v21.1）。
    4. 用例总数 2048 → 2048（纯文档补丁，无新增用例；--collect-only 实测本树）。

v20.4.1 (正式版 · 四方网页外审 + 用户审计整改收口 · 2026-09-09)
    主题：**防线接入链路，复杂度开始回吐。**
    四方网页版外审（GPT Luna / Sonnet 5 / Grok / Gemini 3.8 Flash）经逐条
    file:line 自查：采纳 12 条，驳回 5 条（全部 Gemini 虚构/误判），降级 1 条。
    1. A1 CI 自动触发（Sonnet P0 + Luna P1 双证）：test.yml 恢复
       pull_request 全量 + push→main 精简（pytest job 跳过，PR 已把关、
       直推有本地 push_gate），保留 dispatch/call；触发面守卫同步改判据。
    2. A2 版本口径收口（Luna）：README/README_EN 残留「保持 v20.3」改
       历史时态；新增口径守卫——现在时加粗版本宣称必须等于 SERVICE_VERSION。
    3. B1 ruff 扩门禁（Sonnet）：F401×176 + F541×12 清零，F401/F541 入 select。
    4. B2 圈复杂度（Sonnet，radon 复核全中）：cascade_delete_memory(66)/
       cascade_delete_all(53)/score_and_rank_candidates(61) 拆分至 <15。
    5. B3 version.py 瘦身（Sonnet）：1693 → ≤100 行，叙事归 CHANGELOG。
    6. B4 bandit 噪音清零（Sonnet）：9 处 md5/sha1 补 usedforsecurity=False。
    7. C 面：mcp_server urllib→httpx；ARCHITECTURE(v14) 归档 docs/；
       新增 CONTRIBUTING.md / SECURITY.md；依赖单源评估；CJK BM25 时间表。
    8. 不采纳：Gemini 五条（GHCR 流水线/无注入清洗/幂等不足/无异步队列等）
       全部经 file:line 复核驳回，机制均在仓；Luna 单进程系设计决策，
       状态外置转 v21+ 路线图。
    9. 用例总数 1835 → 1837（--collect-only）。四环 2026-09-09 本树实测：
       开发机 1825+12 / 干净 venv 1812+25 / 生产沙箱 1826+11 / 全轴 1835+1。
    10. b 阶段收口（用户审计 2🔴 根因「整改未部署」）：部署生产后清零
       （冒烟 PASS、readyz 全 true、schema 2→3 平滑）；data_dir_writable
       匿名可见裁决保留（理由入 docs/HEALTH.md）；异步一致性窗口与冷启动
       语义入双语 README 与 AGENTS.md；评审申请须标被审代码位置入 SOP。

v21.1.0 (众神殿地基版 · 多 bot/多 profile 域隔离 + v21.0.1 会话补丁收口 · 2026-09-15)
    主题：**记忆有殿，人格独立——多 bot 各据一殿，跨殿不串味。**（定位①：单主人多分身）
    1. 众神殿殿注册表 + 管理 API（schema v8 pantheon_halls：创建/列出/查/停用软删，删殿不删记忆）。
    2. 跨殿借阅（schema v8 hall_grants：grant/revoke/list，可撤销可过期 fail-closed；主体=user_id 殿）。
    3. 借阅在 core 读路径真生效：SearchRequest 加 caller_user_id，recall_chain/session_search/dossier
       跨殿须持借阅（caller 空/==user_id 放行=读自己殿/主人直连）。
    4. WP-2 反思落对殿：plugin 建/结束会话带当前殿 user_id，session_end 反思不再跑 default 殿。
    5. WP-3 拒绝跨殿会话夺权：session_start 写入前 owner 检查，他殿占用即拒。
    6. WP-5 session_id 白名单校验 + 日志占位（拒空格/换行/URL·SQL 元字符）。
    7. WP-7 reflect 溯源上下文 token 配对复位（无 stale leak）。
    8. S5/S6 plugin 拼 URL quote() + MCP session_start 加回 session_id（三入口契约对齐）。
    9. WP-4 prune 读侧补域：不跨库比矛盾（读侧此前全库拉取）。
    10. WP-6 evolution UUID 跨殿脱敏：reason 与 origin 三件套只对拥有本殿事实者完整可见。
    11. WP-8 债务归真：caller 密码学绑定/WORM 在①定位改判「不适用」；F4–F9「三态开关/
        影子起步」措辞归真为「schema 就位·逻辑未接线」。
    12. WP-9 死代码登记：reflection_candidates/retrieval_weights/superseded_by 三空壳明标预留。
    13. WP-10 防御纵深：出身乘数查询走 scope_clause 补域 / 墓碑恢复列名白名单 / 健康探针非空判。
    14. 守卫：新增 tests/test_v21_1_session_domain.py 与 tests/test_v21_1_pantheon.py 红→绿对照。
    15. 用例总数 2034 → 2048（--collect-only）。
    保留边界：core 路由 user_id 仍自报——①下同一主人多分身、无外部越权威胁。详见
    CHANGELOG「## v21.1.0」段。

v21.0.1 (维护版 · 外部 Agent session 生命周期契约闭环 · 2026-09-14)
    主题：**会话生命周期双向闭环，拒绝静默丢弃。**
    1. ducky/routes_v8.py 的 /session/start 路由与 ducky/pipeline/memory_persistence.py 支持可选 session_id 参数，优先采纳外部 Agent 原生会话 UUID，未传保持 ses_* 兜底。
    2. integrations/hermes-plugin/aidumem/__init__.py 在 initialize 建立双保险契约，解析并对齐服务端响应的 session_id，确保 on_session_end 与后台反思链路 100% 畅通。
    3. 用例总数 2034 → 2034（--collect-only），tests/test_v20_broadcast_session_bank_scope.py 补齐路由参数递进与自定义 session_id 断言，四道门禁全绿。

v21.0 (正式版 · EchoMind 融改：认知治理全量版 · 2026-09-13 开工 · 2026-09-14 收口发布)
    主题：**记忆有出身、有户口、可导出；治理核心开关护航、影子起步。**
    维护者 2026-09-13 拍板一次性全量（施工任务书：wiki v21 文件夹；
    四份外部评估 + 施工方独立复核为据；EchoMind 无 LICENSE，只借思路不搬代码）。
    1. schema v6 总批次：facts.epistemic_mode（默认 'fuzzy'，存量不回填——
       宁缺毋滥）+ facts.superseded_by + knowledge_evolution 溯源三件套
       （兜底建表防新库 ALTER 落空）+ reflection_candidates /
       retrieval_weights 两新表（均带 (user_id, bank_id) 域键）。
       全部 additive；迁移总账 +4 迁移点同步登记。
    2. ducky/epistemic.py：resolve_epistemic 纯函数（零 LLM 成本 source
       映射：用户直述→user_provided / 外部引用→referenced / LLM 推断→
       reasoned / 兜底→fuzzy）；检索乘数四档默认 ×1.15/×1.05/×1.00/×0.85，
       env 可配、非法 fail-closed 回默认（env 注册表 +4 同步）。
    3. 删除链矩阵补两新表显式 clean 裁决并接线 §16 级联清理——
       候选草稿与偏好画像同样在擦除承诺内。
    4. 守卫同步：mkdtemp 基线 54→55；except 棘轮 632→636
       （v6 迁移 4 处容错，与 v5 同型纪律）。
    5. 用例总数 2002 → 2034（--collect-only），新增 41 条全部红→绿对照；
       独立开发机 2022 通过 · 12 跳过（2026-09-14 本树）。
    6. 在途（本段随施工推进持续更新，分项验收以任务书为准）：
       F1 写入路径/检索乘数/探针；F2 provenance 填充与审计端点；
       F3 dossier 导出；F4–F9 治理核心（三态开关：关/影子/开，影子起步）。
    7. v21.0 收口（2026-09-14，生产用户审计 2🔴3🟡3🟢 全闭环）：🔴-1 主链路
       sidecar memory_epistemic 打标（schema v7，infer 诚实映射）+ 打分
       回落链；🔴-2 via_federation 参数归位（共享底层不一刀切）；
       🟡-3 单源精确回填脚本（dry-run 默认，具名来源不碰）；
       🟡-1/2 口径诚实 + 端点 UUID 判据改判；🟢 三项全采纳
       （token 配对复位 / 探针多样性 / 结晶审批提示）。明细见 CHANGELOG。

v20.5.1 (维护版 · 四份审计整合收口 + 发布工程修复 · 2026-09-11)
    主题：**门禁必须真的在场；接缝必须真的接上。**
    四份审计（用户视角生产实测 / Sonnet / Luna / DeepSeek v4.1 Flash 自评）+
    维护者独立增量审计，逐条 file:line 复核后闭环：
    1. 🔴 CI 失防窗口根修：docker-context-secrets 的 grep -c 计数与退出码
       未解耦（无泄漏时 `|| echo 0` 让 leaked="0\n0"，门自 08-28 诞生起
       永不绿；09-09 首跑即红 → workflow 被禁用 → 次日正式版零门禁发布）。
       步骤修正三态（无泄漏绿/有泄漏红/构建失败红），本地 stub 三场景验证；
       scripts/push_gate.sh 焊第五道关：Tests workflow 非 active 立即停推。
    2. 🔴 联邦管理面接缝（根因 R-1 排查）：register/deactivate 补 caller
       门槛（本人或 admin）——upsert 曾可被他人复活已休眠 agent；
       list_agents 补 _require_caller（用户审计 🟡-1）；heartbeat/migrate/tiers
       三端点经评估「有意开放」，理由随码注释在案。
    3. caller↔凭据轻量绑定（T-07）：AIDUMEI_CALLER_BINDINGS（token 指纹 →
       可代表 agent 白名单），未配置时行为逐字不变；配置非法 fail-closed。
    4. 统一作用域 SQL 构建器 ducky/scope_sql.py + 棘轮守卫（183 处手拼片段
       只减不增，30 文件逐一带理由登记）；verbatim/conflict_resolver 首批迁移。
    5. 复杂度回吐：run_add_pipeline 53→7 / write_fact 44→10 /
       funnel_search 41→8（行为逐字不变，子步骤补单测）。
    6. WAL 崩溃/重放幂等矩阵：重放 N 次 == 重放 1 次的不变量入测试。
    7. 打分正确性：scoring.py 三处 `or` 吞显式 0 修正为「缺失才兜底」；
       mem0_sync md5→sha256；/health 新增 mem0 路径一致性探针
       （DATA_DIR 与 qdrant path 脱钩时告警——DEPLOY_DOCKHOLD 记录在案的坑）。
    8. 文档归真：README 头条拆分行为 1787 + 脚本行为 70 + 守卫 136
       （口径脚本可复算）；docs/archive/ 建立，v14 时代 ARCHITECTURE 等
       四份历史文档移入；POSITIONING 租户行加脚注、「10–20 分」标注非实测；
       ONE_LINE_INSTALL 收敛子项经复核驳回（逐字相等守卫钉死，无漂移面）；
       结案陈词「前端零触碰」勘误（4632e4e 实为 8 文件 +977/-118）。
    9. 生产侧随部署执行：潮浪 cron prompt 两处 curl 补 Bearer（用户审计 🔴-1）；
       生产 facts.db 清理 3 条 smoke_sandbox grants 残留（用户审计 🔴-2，先备份）。
    10. 用例总数 1888 → 2002（--collect-only），新增用例全部红→绿对照；
       独立开发机 1981 通过 · 12 跳过（2026-09-11 本树）。
    11. 已知瑕疵如实登记：tests 子集选择（-k）下 test_jia13_verbatim 存在
       顺序依赖（全量套件不受影响，随测试重组一并治理）。

v20.5.0 (正式版 · 三方评审整改收口 · 2026-09-10)
    主题：**说出口的承诺，必须实测成立。**
    三方评审（用户视角端点复现 + Sonnet 5 / Luna 代码审计）各推翻半个核心卖点，
    逐条 file:line 核验全部成立，本轮闭环：
    1. 🔴 谱系串链根修：upsert 改 RETURNING id / 唯一键回查（绝不信任
       lastrowid）；verify 端点补事实行存在性 + 链尾内容对账（幽灵链不再
       报绿灯）；UNIQUE(memory_id,version) 兜底；删除路径补 DELETE 终链；
       diff_summary 去除 fact_key 明文；存量行经 schema v5 回填哈希并补
       BACKFILL 基线（如实声明历史不可追）。
    2. 🔴 授权闭环：grants 三端点强制 caller 校验（本人或 admin），
       created_by/revoked_by 从 caller 派生；空 caller 默认 403，逃生门
       AIDUMEI_ALLOW_IMPLICIT_CALLER=1 显式过渡；谱系/授权查询端点补租户
       归属校验；expires_at 非法值创建即拒、存量按过期处理；未知 scope
       维度 fail-closed。
    3. 措辞归真：「不可篡改」改「可检测篡改（tamper-evident）」——强不可抵赖
       （签名/外部锚定）入 v21 路线图，不在本版承诺。
    4. 工程面：dependency-audit 周 cron 定时化；Dockerfile 补 HEALTHCHECK
       （打 /livez）；新增 scripts/lineage_ghost_cleanup.py 供 v20.5.0a 升级者
       清理幽灵链（默认 dry-run，--apply 先备份再清理再对账）。
    5. 用例总数 1857 → 1888（--collect-only），新增 31 条守卫全部红→绿对照
       （先写复现缺陷的测试，再修到绿）。
    6. 残留边界如实写明：caller 身份仍为自报参数，未与凭据密码学绑定——
       本版闭环防的是同一可信宿主边界内 Agent 的越权与误操作；token→身份
       绑定属 v21。

v20.5 (Preview 预览版 · 可信联邦授权与记忆谱系 + 用户审计整改 · 2026-09-10)
    公开身份 = 20.5 Preview（tag/Release 均为 v20.5-preview），面向外部用户与
    专家开放使用与审计，收集反馈后再升格为不带后缀的正式版本号。
    主题：**从「认知与混合检索引擎」向具备「可信授权治理与密码学级谱系溯源」的可信记忆控制平面跨越。**
    1. 吸收 Walrus 调研精髓，彻底告别仅 shared: bool 的粗粒度标记。
    2. 新增 federation_grants 表与 ducky/federation/grants.py 细粒度授权引擎：
       基于 grantor/grantee/scope/actions/expiry 的零信任访问控制，跨 Agent 越权
       访问默认拒绝（403），支持授权即时撤销（revoke_grant）与自动过期失效。
    3. 新增 memory_lineage 表与 ducky/memory_lineage.py 密码学谱系账本：
       每次事实新增/冲突消解/自演化覆盖，计算 SHA-256 内容散列并链接父哈希，
       形成可检测篡改（tamper-evident）的链式演化历史（version + previous_version_hash）。
       v20.5.0 正式版起 verify 端点补「事实行存在性 + 链尾内容对账」，链不再能
       指向不存在的事实，也不再对绕行改写报绿灯。
    4. facts 表幂等扩充 content_hash/version/previous_version_hash/last_actor。
    5. PEP 织入（federation/routes.py _enforce_grant）：recall/facts-add/
       broadcast/awareness 四端点接受 caller_agent_id，跨 Agent 读写无有效
       Grant 一律 403；单机/本 Agent 回环零破坏放行。
    6. 谱系射程补全：dedup.apply_merge 与 /facts/add 端点补 hash/version
       推进与 lineage 同事务记录（次路径不再绕过版本链）。
    7. 配套登记与守卫对齐：DELETE_CHAIN_MATRIX 豁免登记、_MIGRATION_LEDGER
       迁移点登记、write_endpoint_budgets 路由台账、logger 契约处数、
       except 棘轮基线（609→626，谱系/授权降级钩子）、mkdtemp 位点数基线。
    8. 用例总数 1837 → 1888（--collect-only），Preview 期新增 20 个针对性用例 +
       正式版整改新增 31 条守卫（谱系身份/授权闭环/存量回填/crud 端到端，
       全部红→绿对照）。四环实测数字以 2026-09-10 正式版归档为准。
    9. b 阶段用户审计整改 🔴-1（grants.py _match_scope）：scope 限定维度
       （category/tier/tag/user）调用方未提供时旧逻辑跳过 → 限定被当通配。
       改 fail-closed 白名单：缺维度一律拒绝，端点面同步堵死。
    10. b 阶段用户审计整改 🔴-2（grants.py create_grant）：INSERT OR REPLACE
       允许已撤销/已存在 grant_id 覆盖复活。改显式冲突检查——撤销是终态，
       重授权必须新 ID，审计链不断。
    11. b 阶段用户审计整改 🟡-1（hot/crud.py /update）：按用户审计裁决 fact_value
       正文变更与 federation writer 同字段，补 hash/version 推进 + lineage
       同事务记录。
    12. UI 修复（登录页样式塌陷）：CSP style-src 'self' 打死 login/index 内联
       <style> 元素（登录页无样式白板，生产实锤）——样式收编 css/style.css
       （1029→1162 行），缓存戳 v=6/v=10。
    13. 守卫补射程（第五次发作）：TestNoInlineStyleInFrontend 新增 <style>
       元素形态断言（剥 HTML 注释扫描防字面误伤）；except 棘轮 626→627
       （+1 crud /update lineage 降级钩子）；🟢-2 grantor 校验转正式版前评估。
    14. 生产实测已归档（2026-09-10）：独立开发机 1845+12 / 基础路径 1821+25 /
        生产机沙箱 1877+11 / 全轴齐备 1844+1，总数 1857（--collect-only）。
        详录见 CHANGELOG.md「## v20.5」段。

v20.4.0 (正式版 · 三方审计 P0/P1 整改 · 断点续修四环复测收口 · 2026-09-09)
    详录见 CHANGELOG.md「## v20.4.0」段。
"""
from __future__ import annotations

# ── f 世代版本规格（f0.1 起，2026-09-23）──────────────────────────────
# 对外版本号统一为 ``f*.*``：f = future / fantasy / forever。
# Tag 与 Release 一律用它。
#
# 为什么还留一个数字版本：``f0.1`` **不是 PEP 440 合法版本**（必须数字开头），
# 放进 pyproject.toml 会让 `pip install` 直接失败。故分两层——
#   SERVICE_VERSION：数字版本，供 pyproject / manifest / 包管理（技术真相源）
#   FULL_VERSION   ：对外品牌版本，供展示 / Tag / Release（对外真相源）
# 两者一一对应，由 LINEAGE 第三列钉死，不许各走各的。
SERVICE_VERSION = "0.9.1"
FULL_VERSION = "f0.9.1"
# f0.6 是「七路外审整改一次到位 + 两项半落地」版。2026-10-22 经维护者
# 授权推大仓、打公开 Tag/Release，版本身份由「内部候选」翻转为「公开
# 正式版」，PUBLIC_RELEASE_VERSION 同步升至 f0.6（与 FULL_VERSION 一致）。
# f0.6.1（2026-10-23）：联调实测缺陷修复——云腿走通后合并本地腿候选，
# 蒸馏线原文在 auto 挡语义改写查询下不再失联。维护者裁决：大仓 Tag/Release
# 保持 f0.6 不动，PUBLIC_RELEASE_VERSION 不随内部补丁翻牌（v20.3.4 双轨
# 先例）；main 快进先于 Tag 翻牌，下个公开版本统一升。
# f0.6++（2026-10-26）：二期主体（graph_memory+图谱 API+前端图谱面板+
# 黄金集 v2 真语料+WP9）三仓推齐，维护者验收钦定翻牌——公开 Tag/Release
# 升至 f0.6++，PUBLIC_RELEASE_VERSION 同步（先验承诺、跑分 before-public 的
# 节奏以维护者指令为准）。
# f0.7（2026-10-29）：native 单库内核成为默认、mem0 改可选；删除真删、宿主一键接入、
# 心图体检、设置页体检、七路外审 + 两轮复核 + 自审全部收口。维护者授权推大仓、
# 打公开 Tag/Release，PUBLIC_RELEASE_VERSION 同步升至 f0.7。
# f0.7.1（2026-10-30）：外部审计（两轮）修复补丁——10 个社区 PR + 两条安全修复。维护者裁决：
# 大仓 Tag/Release 保持 f0.7 不动，PUBLIC_RELEASE_VERSION 不随内部补丁翻牌（f0.6.1 先例）。
# f0.7.2（2026-11-02）：「什么值得记」九条原则（原则 7 生效、其余影子）+ 每个 agent 一把钥匙（影子）。
# 同 f0.7.1：内部补丁，大仓 Tag/Release 与 PUBLIC_RELEASE_VERSION 不动。
# f0.7.3（2026-11-02）：记忆隔离——钥匙身份在每条路由上都核、钩子按身份读钥匙文件、delete_all 保留「不再保存」规则。内部补丁，同上不动。
# f0.7.4（2026-11-02）：读线过滤词可按身份豁免、salience 行带真实身份、原文句柄删除清 salience。内部补丁，同上不动。
# f0.7+（2026-11-02）：维护者授权把 f0.7.1–f0.7.4 合并公开翻牌——大仓 Tag/Release 升至 f0.7+，
# PUBLIC_RELEASE_VERSION 同步；LINEAGE 0.7.4 行对外列记 f0.7+（f0.6+ 先例），FULL_VERSION 保持 f0.7.4（/health 不变）。
# f0.7.5（2026-11-04）：第二轮外审（六家）P0 收口——事实层按身份隔离、原则 7 补漏、删除真删、结构绕过。
# 内部补丁，大仓 Tag/Release 与 PUBLIC_RELEASE_VERSION 不动（维护者已定对外名 f0.7++，翻牌另行授权）。
# f0.7++（2026-11-04）：维护者授权公开翻牌——大仓 Tag/Release 升至 f0.7++，PUBLIC_RELEASE_VERSION 同步；
# LINEAGE 0.7.5 行对外列记 f0.7++（f0.7+ 先例），FULL_VERSION 保持 f0.7.5（/health 不变）。
# f0.7.6（2026-11-06）：f0.7++ 外审复审修复——原则 7 识别重写（归一化视图、键名分词、占位符白名单收窄）、role/JSON 字符串/顶层字段不再绕过、
# 删除链补 memory_epistemic/evolve_episodes、各库 secure_delete + 删除后 WAL checkpoint、观点按事实租户计、登录体非对象 400。
# 内部补丁，PUBLIC_RELEASE_VERSION 不动（维护者已定对外名 f0.7+++，翻牌另行提交）。
# f0.7+++（2026-11-06）：维护者授权公开翻牌——大仓 Tag/Release 升至 f0.7+++，PUBLIC_RELEASE_VERSION 同步；
# LINEAGE 0.7.6 行对外列记 f0.7+++（f0.7++ 先例），FULL_VERSION 保持 f0.7.6（/health 不变）。
# f0.8.0（2026-11-09）：安全加固（SSRF 出站校验、/health 视图分级、MCP SSE 必须 token、出处服务端裁定、读限流、身份硬围栏）、
# 写入策略按影子周结果开拦截（原则 1 噪声、原则 8、思考过程）、Claude Code 自带记忆桥。
# 内部候选，PUBLIC_RELEASE_VERSION 不动（公开翻牌另行决定）。
# f0.8（2026-11-09）：维护者授权公开翻牌——大仓 Tag/Release 升至 f0.8，PUBLIC_RELEASE_VERSION 同步；
# LINEAGE 0.8.0 行对外列记 f0.8（f0.7+++ 先例），FULL_VERSION 保持 f0.8.0（/health 不变）。
# f0.8+（2026-11-14）：四路整合公开版（代码 f0.8.1），PUBLIC_RELEASE_VERSION 同步。
# f0.8++（2026-11-18）：维护者授权公开翻牌——正式适配 DeepSeek Harness（第四个一等宿主）+ Windows 真机全链路验收
# （代码 f0.8.3，含 0.8.2 候选期全部内容），大仓 Tag/Release 升至 f0.8++，PUBLIC_RELEASE_VERSION 同步；
# LINEAGE 0.8.2 行对外列记 f0.8++（f0.7+ 系先例），FULL_VERSION 保持 f0.8.3（/health 不变）。
# f0.9（2026-11-19）：维护者授权公开翻牌——正式适配 OpenChamber（第五个一等宿主：OpenCode plugin
# 召回注入 + sessionEvents service 写入 + 空闲萃取），代码 f0.9.0；大仓 Tag/Release 升至 f0.9，
# PUBLIC_RELEASE_VERSION 同步；LINEAGE 0.9.0 行对外列记 f0.9，FULL_VERSION 保持 f0.9.0（/health 不变）。
PUBLIC_RELEASE_VERSION = "f0.9+"

# v20 deliberately has no current mythological codename.  Keep the symbols as
# ``None`` for old integrations that import them, but all public/runtime
# contracts use the two-part version and DISPLAY_NAME instead.
CODENAME = None
CODENAME_ZH = None
DISPLAY_NAME = f"aiduMEI {FULL_VERSION}"

# 架构定位
ARCHITECTURE = "Production-Grade AI Wisdom & Long-Term Memory Engine with 3-Layer Injection Defense, Multi-Store Consistency & Unified Scoring"

# 历史版本谱系（最新在前）
LINEAGE = (
    ("0.9.1", "", "f0.9+", "f0.9.1（公开 f0.9+，2026-11-22 维护者授权翻牌）：正式适配 pi（第六个一等宿主：before_agent_start 召回注入、agent_settled 持久写入、session_shutdown 萃取与摘要再落库）；fresh rerank verdict 使用融合分；真实 pi 1.6.0 双会话验收与 17 项 Node 测试 · 2026-11-22"),
    ("0.9.0", "", "f0.9", "f0.9.0（公开 f0.9，2026-11-19 维护者授权翻牌）：正式适配 OpenChamber（第五个一等宿主：OpenCode plugin 召回注入 + sessionEvents service 写入 + 空闲萃取），Windows 真机验收（OpenChamber 2.7.2 / OpenCode 2.3.0）；轻量纪律 52KB 零运行时依赖 · 2026-11-19"),
    ("0.8.3", "", "f0.8++", "f0.8.3（公开 f0.8++，2026-11-18 维护者授权翻牌）：正式适配 DeepSeek Harness 0.2.2-rc.3（第四个一等宿主：原生插件+stdio MCP+持久 outbox 写入+空闲萃取），Windows 真机全链路验收+故障注入 PASS；8.3 短文件名白名单修复；mutation_journal Windows 目录 fsync 兼容 · 2026-11-18"),
    ("0.8.2", "", "f0.8.2", "f0.8++ 候选：独立 DSH 原生插件、持久写入队列与 stdio MCP；CC 接入语义保持不变，归并默认关闭 · 2026-11-17"),
    ("0.8.1", "", "f0.8+", "f0.8+：四路整合、安全修复、重试幂等、缓存世代与运维加固；归并默认关闭 · 2026-11-14"),
    ("0.8.0", "", "f0.8", "公开 f0.8(2026-11-09 维护者授权翻牌,代码 f0.8.0):安全加固:出站地址校验(SSRF)、/health 完整视图只给控制台与主 token、MCP SSE 回环也要 token、开闭标记带 nonce、出处服务端裁定、列表钳制与读限流、自编辑/instinct 身份硬围栏、多消息逐条闸门、/forget 墓碑可恢复;写入策略按影子周结果开拦截(原则 1 机器噪声进墓碑、原则 8 忘记规则、会话精华不收思考过程,均可拨回影子);Claude Code 自带记忆桥(打码 + 导入 + 每日兜底);connect_host 认 CLAUDE_CONFIG_DIR/--project-dir、--claude-test 要真召回暗号;钩子脚本可执行位;探针认 AIDUMEM_ENV_FILE · 2026-11-09"),
    ("0.7.6", "", "f0.7+++", "公开 f0.7+++(2026-11-06 维护者授权翻牌,代码 f0.7.6):f0.7++ 外审复审修复:原则 7 识别重写(逐字 NFKC + 去 Cf/Mn + 同形字;键名按驼峰/下划线分词;是/为/is/改成等分隔;中文与带空格口令;占位符白名单只留真模板;助记词/私钥/Basic/Cookie/机器人令牌/短 PIN);role 白名单、JSON 字符串 messages 先解析再打码、变更日志落库前再打码、顶层 session/agent/event_at 校验;删除链补 memory_epistemic 与 evolve_episodes;各库 secure_delete + 删除后 WAL checkpoint;观点列表/聚合按事实租户计、不覆盖他人观点;evidence_ids 校验;登录体非对象 400 · 2026-11-06"),
    ("0.7.5", "", "f0.7++", "公开 f0.7++(2026-11-04 维护者授权翻牌,代码 f0.7.5):第二轮外审 P0 收口:钥匙强制下事实层按身份隔离、/opinions/set 核事实真实归属;原则 7 补零宽/全角/下划线键名/全大写与纯小写口令/JSON/metadata;/evolve/feedback 打码;非 ASCII 凭据不再 500;删除链补派生全文表 + 元守卫静态扫描;多模态消息与后台自动记忆走同一写入闸门 · 2026-11-04"),
    ("0.7.4", "", "f0.7+", "公开 f0.7+(2026-11-02 维护者授权翻牌,代码 f0.7.4):读线过滤词按身份豁免(AIDUMEI_CC_DROP_TERMS_EXEMPT,默认空=全部过滤),本人记忆不再被自己的人设词挡掉;/search 提权补插的 salience 行带检索作用域,不再落 default;原文句柄删除连 salience 行一起清;scripts/salience_relabel.py 修存量(默认 dry-run) · 2026-11-02"),
    ("0.7.3", "", "f0.7.3", "记忆隔离:钥匙身份在每一条路由上都核(全局路由 /stats /recent /tombstones /metrics 等不再绕过),user_id 为空按全实例处理,agent 钥匙不做全实例操作;CC 钩子按身份读钥匙文件 <AIDUMEI_KEYS_DIR>/<user_id>.key;delete_all 保留「不再保存」规则 · 2026-11-02"),
    ("0.7.2", "", "f0.7.2", "「什么值得记」九条原则:写入前屏蔽密钥/证件/签名并拒收原文拷贝(生效),值得性/层级/替换/冲突判定影子记账,出处与条件元数据,/api/forget 候选只列、按 id 彻底删,召回少而准开关(默认关);每个 agent 一把钥匙(影子);外审 N4 单删按归属收口 · 2026-11-02"),
    ("0.7.1", "", "f0.7.1", "外部两轮审计修复补丁:同步路由悬挂事务借出时回滚、控制台改密、客户端补 caller 与 WP2 后路径、MCP 自动记忆 owner 与游标、Stop 钩子同轮配对、/stats 不再回传全库正文、配置写入失效 LLM 缓存、watchdog 修复;服务端 .env 认 export 前缀、环境变量口令作废自动口令、移除控制台外连更新检查 · 2026-10-30"),
    ("0.7.0", "", "f0.7", "底座更换（2026-10-29 维护者授权公开）:native 单库 SQLite 内核成为默认、mem0 改可选 extra;删除真删(派生连坐收口)、宿主一键接入 connect_host、心图体检与记忆星云、设置页逐模型测试连接;七路外审+两轮复核+自审收口 · 2026-10-29"),
    ("0.6.5", "", "f0.6++", "二期主体（2026-10-26 维护者验收翻牌为公开版）:记忆图谱 graph_memory(三类真实关系边)+图谱 API+前端图谱面板+黄金集 v2 真语料(91 条)真打分门初版 + WP9 安全急修 · 2026-10-26"),
    ("0.6.4", "", "f0.6+", "一期 f0.6+（2026-10-25 维护者验收翻牌）：记忆内核可换层 memory_kernel(行为逐字不变,mem0 实现转调真身+native stub)+AST 守卫拦绕过点(白名单 5 项)+黄金集守卫与 push_gate 第五关(语料回填前为健全性级) · 2026-10-25"),
    ("0.6.3", "", "f0.6.3", "ASGI 真实端口 TOCTOU flaky 根治（起不来换端口重建）+ 召回主链拆分（向量腿/时间窗/快路三函数，search CC 38→3）+ CC 基线只降不升 · 2026-10-23"),
    ("0.6.2", "", "f0.6.2", "event_at 顶层形态透传（写读对称）+ 出境通道知情文档 + 备份明文声明 + f0.6.1 标号勘误 · 2026-10-23"),
    ("0.6.1", "", "f0.6.1", "联调实测缺陷修复：云腿走通后合并本地腿候选（蒸馏线原文在 auto 挡语义改写查询下不再失联；同 id 去重防双计，cloud 档零开销）· 2026-10-23"),
    ("0.6.0", "", "f0.6", "七路外审整改一次到位：正确性四真雷（raw_drawer 参数错位/遗忘曲线时间基准/探针双记账/事务清道夫）+ 身份线收口（config admin 凭据化/MCP 破坏性工具默认关）+ 删除语义（mem0 history 入矩阵/墓碑 TTL/时间窗事件时间优先）+ 证据口径对齐 · 2026-10-22"),
    ("0.5.1", "", "f0.5.1", "冷启动速断：云腿未证明健康阶段的试探预算（2s 默认，env 可调），超时就地落本地腿——重启后前两轮失忆收口 · 2026-10-21"),
    ("0.5.0", "", "f0.5", "外部实锤四修：Windows import 守卫（issue #31）+ 载体身份线 author_unknown（fork F05）+ 降级表达复位（fork F06）+ 欠账重放指数退避（复测 6.2）· 2026-10-21"),
    ("0.4.0.post2", "", "f0.4++", "Claude Code carrier adaptation: extraction line wired, journal adoption tool, watchdog · 2026-10-16"),
    ("0.4.0.post1", "", "f0.4+", "Essence cadence for per-turn session-end, provider-refusal recovery, unattended-session policy · 2026-10-14"),
    ("0.4.0", "", "f0.4", "Scoped authorization, durable mutation repair, recovery and evidence budgets · 2026-10-09"),
    ("0.3.0+decision.2", "", "f0.3++", "Three issue closeout · caller scope authorization · WAL integrity lock · 2026-10-06"),
    ("0.3.0+decision.1", "", "f0.3+", "Optional automatic decision tasks with scoped fallback · 2026-10-03"),
    ("0.3.0", "", "f0.3", "四份审计合并整改 · 停止误删/判据归真/插件萃取三修/服务端五修/身份闸与容器交付 · 2026-09-30"),
    ("0.2.0", "", "f0.2", "接线整改（外部用户反馈）· 读线补 session_id 令 M2 回声抑制生效 / 推荐插件路径补萃取线 / 验收脚本 cron 数动态对齐 · 2026-09-28"),
    ("0.1.0", "", "f0.1", "f 世代首版 · LoCoMo 跑分整改：verbatim 事件时间根因修复（写线/读线/时间衰减防回归）· 2026-09-23"),
    ("22.0.0", "", "v22.0", "雷霆审计整改 · 众神殿鉴权/绑定 strict/注入边界/逃逸门组合闸/治理多语言/有界评估池/依赖合一/产品面收口 · 2026-09-20"),
    ("21.2.0", "", "v21.2.0", "Memmy 融改 · 回声抑制/MMR/错误签名/轨迹级奖励 · 2026-09-16"),
    ("21.1.1", "", "v21.1.1", "文档补丁 · 内存挡位选择指导 + 冷备 v21.2 roadmap · 2026-09-15"),
    ("21.1.0", "", "v21.1", "众神殿地基版 · 多 bot/多 profile 域隔离（读侧补域/evolution 跨殿脱敏）+ v21.0.1 会话补丁收口 · 2026-09-15"),
    ("21.0.1", "", "v21.0.1", "补丁版 · 外部 Agent session 生命周期契约闭环（/session/start 接收 session_id）· 2026-09-14"),
    ("21.0", "", "v21.0", "正式版 · EchoMind 融改认知治理全量版 + 生产用户审计收口 · 2026-09-14"),
    ("20.5.1", "", "v20.5.1", "维护版 · 四份审计整合收口 · CI失防根修 · 联邦接缝与作用域构建器 · 2026-09-11"),
    ("20.5.0", "", "v20.5.0", "正式版 · 三方评审整改收口（授权闭环/谱系身份/存量基线）· 2026-09-10"),
    ("20.5", "", "v20.5-preview", "Preview 预览版 · Grants+Lineage+用户审计整改+UI修复 · 2026-09-10"),
    ("20.4.1", "", "v20.4.1", "正式版 · 四方网页外审+用户审计整改 · CI接入链路/复杂度回吐/版本源单源化 · 2026-09-09"),
    ("20.4.0", "", "v20.4.0-alpha", "alpha 阶段快照 · 六方外审整改 · 对外声称与外界对账 · 开工 2026-09-08"),
    ("20.3", "", "v20.3.2", "正式版 · 五方外审整改 · 一致性与底层 · 2026-09-03（pre 09-01 · beta 09-02）"),
    ("20.3.1", "", "v20.3.1", "九份审计整改 · 仪器读世界 · 2026-09-01"),
    ("20.3.0", "", "", "优忆思 · Agent 入口与可操作性 · 生效自证"),
    ("20.2.5", "", "", "两份审计整改 · F-03 假修复真修 · 删除三态 · Ruff 进门禁"),
    ("20.2.4", "", "", "差异化时效衰减 · 纠正语只登记不判决 · 收益面如实标注"),
    ("20.2.3", "", "", "外部审计整改 · 入门依赖补齐/配置雷全仓拆除/登录爆破护栏"),
    ("20.2.2", "", "", "LLM 蒸馏腿挡位化 · 传输层盲重试掐除 · 断供写入确定性直写秒回"),
    ("20.2.1", "", "", "自动挡外审整改 · 拆配置雷/启动重放兜底/verbatim 单删闭合/重放防自我复制"),
    ("20.2.0", "", "", "智慧引擎自动挡 · 双引擎/熔断切换/挡位诚实 · 断供演练实机验证后公开"),
    ("20.1.1", "", "", "公开后外审加固 · 限流护栏/metadata 白名单/R-18 删除链/守卫三连"),
    ("20.1.0", "", "", "确定性兜底与诚实召回 · 五份外审 R-01~R-17 闭合后公开"),
    ("20.0.1", "", "", "mem0ai 2.0.19 兼容 · 删除链孤儿清理 · 私有预发布"),
    ("20.0", "", "", "全量记忆域隔离 · 可复现评测 · 后端契约与数据生命线"),
    ("19.5.0", "Athena", "雅典娜", "脱敏闸门 · 七面扫描器焊入发布链 · 空词表拒绝运行 · 负向对照可证伪"),
    ("19.4.3", "Athena", "雅典娜", "发布卫生 · 发行包也是公开面 · 与 v19.4.2 行为等价"),
    ("19.4.2", "Athena", "雅典娜", "守卫扩面 · 集成件凭据贯通 · 元测试锁死守卫射程 · 崩溃循环可见"),
    ("19.4.1", "Athena", "雅典娜", "审计补丁 · 鉴权贯通与租户闭环 · 静默失败终结 · 删除权兑现 · 宣称即承诺"),
    ("19.4.0", "Athena", "雅典娜", "明镜工程 Phase 1 · 原文保真层 · 生产审计修复 · 注入框架服务端自防御 · LLM 通道根治 · 治理账本无死角"),
    ("19.3.3", "Athena", "雅典娜", "审计回归修复 · 测试断言对齐 · 发布链接续"),
    ("19.3.2", "Athena", "雅典娜", "legacy 路由 import 修复 · /facts/add 500 根治"),
    ("19.3.1", "Athena", "雅典娜", "审计修复 · 静默异常可观测 · 占位符根除 · 版本号全量对齐"),
    ("19.3.0", "Athena", "雅典娜", "架构大一统 · 召回打分单一真相源 · 单例加锁治理 · 模块解耦与防线统一"),
    ("19.2.1", "Athena", "雅典娜", "生产热修复 · 深度复验"),
    ("19.2.0", "Athena", "雅典娜", "安全筑基 · 一致闭环 · 观测透明 · 检索提质 · 架构收敛 · 实事求是"),
    ("19.1.2", "Athena", "雅典娜", "审计补丁自审修复 · MCP 鉴权兼容 · 六型回填生效"),
    ("19.1.1", "Athena", "雅典娜", "审计补丁 · 接口安全 · MCP 契约 · 版本号诚信"),
    ("19.1", "Athena", "雅典娜", "审计修复 · 联邦隔离 · 主链接线 · 卖点诚信"),
    ("19.0", "Athena", "雅典娜", "从记忆到智慧 · 主动反思 · 记忆自编辑 · 递归精炼 · Skill生长 · 人格记忆基座"),
    ("18.3", "Zeus", "宙斯", "多模态感知 · 无损秒级升级 · Obsidian 双链联动"),
    ("18.2", "Zeus", "宙斯", "可视化洞察 · aiduMEI 控制台 · 品牌升级 · 全量审计"),
    ("18.1", "Zeus", "宙斯", "检索自进化 · EvolveMem 反馈闭环"),
    ("18.0", "Zeus", "宙斯", "原味抽屉 · 代码图谱 · 五大竞品精华融合"),
    ("17.0", "Themis", "忒弥斯", "治理秩序 · 事件账本 · 敏感分档 · Mímir三借鉴"),
    ("16.0", "Opus Octopod", "opus八爪鱼", "冲突消解 · 树状记忆 · 技能结晶"),
    ("15.1", "Kalliope", "卡利俄佩", "代码瘦身 · FTS去重 · legacy精简"),
    ("15.0", "Iris", "伊里斯", "官方通道 · 惰性热载 · 静默归零"),
    ("14.0", "Aegis", "埃癸斯", "零硬编码 · 隐私护盾 · 开箱可部署"),
    ("13.0", "Pantheon", "万神殿", "多 Agent 联邦 · MoE 门控"),
    ("12.0", "Chronos", "克罗诺斯", "双时间轴有效期"),
    ("11.0", "Hyperion", "海伯利安", "线程本地连接池 · 性能纪元"),
    ("9.1", "Mnemosyne", "谟涅摩绪涅", "潮浪并忆 · 双策分档"),
)
