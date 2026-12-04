# aiduMEI 版本演进史

## v0.9.1 (f0.9+ · 2026-11-22 · 正式适配 pi + 召回体验收敛 · 公开翻牌)
> 当前维护树计数 (2026-12-04, 版本不变): 用例总数 4865 → 5065 (行为 4399 + 脚本/钩子 519 + 守卫 147; pytest --collect-only 实收, 不代表全套通过).

- 同版维护：重排低分与本次查询的向量、词面双重首位证据冲突时，保留原复合分并显式标记 `_rerank_evidence_conflict`；真实重排低分仍保留，普通候选继续融合和过滤，不调整部署阈值。此保守规则需同源质量实测，不表示模型意见已被证实错误。

> **发布时收集数 4855 → 4865**（行为 4233 + 脚本/钩子 486 + 守卫 146）；pi 原生适配器另有 **23 项 Node 行为测试**。公开 Tag 与 Release 统一且仅为 **f0.9+**，不添加 hotfix/final 等后缀。

- **正式适配 pi（第六个一等宿主）**：新增 `integrations/pi/` 原生 `index.ts`、`manage.mjs`、中文指南与三平台 CI。`before_agent_start` 注入 nonce 围栏记忆；`agent_settled` 从当前活动分支提取真实问答，经持久 outbox 与 `/add` 落库；`session_shutdown` 持久化萃取任务，摘要必须再经 `/add` 写回。
- **可靠性**：稳定幂等键与回执、原子写入、网络故障重试、永久拒绝 held 留证、重启续传、工作区 realpath 白名单、测试凭据与生产隔离；不读取项目 `.env`，不启动工厂级后台资源。
- **真实 pi 验收**：pi 1.6.0 两个独立会话完成暗号写入与跨会话召回，最终 provider 请求确认 nonce 围栏存在；17 项 Node 测试覆盖召回围栏、分支提取、重试、held、重启、摘要落库与安装/卸载。
- **fresh rerank verdict 修复**：fresh rerank 生效后使用 `_hybrid_score` 融合分判 found/not_found，不再让旧向量分把低相关噪声误判为 found；新增 2 个参数化回归用例，Python 总数保持 4857。
- **迁移边界**：本版只提供升级与安装工具，不自动部署到当前 pi，也不迁移 Claude Code / 现有助手；目标机器以后执行 `node integrations/pi/manage.mjs install ...` 即可。
- **pi 完全适配（同版补丁，不升版本号）**：pi 插件新增 `memory_search` / `memory_remember` 工具与可选 `memory_forget`（墓碑可恢复、单进程上限 20），工具只用插件绑定的身份，绝不暴露钥匙，并在系统提示中禁止 curl API；萃取节流改按服务端 `retry_after_sec` 一次性重排、最多 6 次，不再每分钟轮询；`manage.mjs check` 报告被替换状态目录中滞留的任务；LLM 主备模型链（`llm.config.fallbacks`）主模型无内容或异常时依次降级，并发闸门超时不换模型；`/health` 的 `engine_mode_policy` 如实报告 native 内核无本地备胎索引（`local_fallback_index`）。新增 8 个 Python 用例、6 项 Node 用例。
- 版本对齐：SERVICE_VERSION 0.9.1 / FULL_VERSION f0.9.1（pyproject.toml、manifest.json、OpenChamber 与 pi package 同步）；公开版本名只有 **f0.9+**。

## v0.9.0 (f0.9 · 2026-11-19 · 正式适配 OpenChamber · 公开翻牌)

> **用例总数 4818 → 4857**（行为 4225 + 脚本/钩子 486 + 守卫 146，pytest --collect-only 实测，scripts/count_test_kinds.py 可复算；OpenChamber 适配器为纯 JS，20 项用例走 node --test）。f0.9+ 私有候选正在按审计计划收口，发布前以候选全量结果为准。

- **本版头号变更：正式适配 OpenChamber（openchamber/openchamber，v2.6.1+），aiduMEI 的第五个一等宿主**。新增独立 `integrations/openchamber/` 三件套：opencodePlugin（`session.hook("context")` 召回注入）、service（sessionEvents 写入 + 空闲萃取）、manage.mjs（install/check/uninstall）。Windows / Linux / macOS 三平台可用。
- **Windows 真机验收**：OpenChamber 2.7.2 + OpenCode 2.3.0（windows-host 实装）——写入暗号 → 跨会话召回 → 空闲萃取全链 PASS；plugin 加载、service 拉起、召回 API 调用全部实测。
- **写入线**：`sessionEvents`（turn-finished/turn-failed, `content: true`）→ 本地 spool 持久化 → 补投 aiduMEI `/add`（幂等键）。service 环境隔离（OpenChamber 只传 PATH/HOME/temp/locale），配置经 `~/.aidumei-openchamber/config.json` 共享。
- **prompt-pairing**：OpenChamber 事件只带最终回复不带用户提问——plugin 在召回时把 prompt 记录到共享文件（`~/.aidumei-openchamber/prompts/`），service 配对后组合完整对话写入。
- **注入线**：`session.hook("context")` 首步召回注入，nonce fence 与 DSH 同款；turn 护栏防 agent loop 重复注入；3 秒超时 + 3 失败熔断。
- **萃取线**：service 空闲 2 分钟 → `/session/distill`（`keepRunning` 常驻）。
- **manage.mjs**：install（API 健康预检 + plugin 落位 + config 写入）/ check（plugin+config+API+scope 四查）/ uninstall（保留记忆数据与 spool）。
- **轻量纪律**：52KB 源码、零运行时依赖（plugin 在 OpenCode 内 bare import、service 由 OpenChamber 以精简环境拉起）。
- CC/Codex/Hermes/DSH 既有接入保持原有语义（`integrations/claude-code/` 与杭州生产 md5 逐字节一致）；归并实验仍默认关闭。
- 版本三方对齐：SERVICE_VERSION 0.9.0（pyproject.toml / manifest.json / integrations/openchamber/package.json 同步），FULL_VERSION f0.9.0，公开 Tag/Release 翻牌为 **f0.9**（LINEAGE 0.9.0 行对外列记 f0.9）。
- `ducky/env_registry.py`、`integrations/openchamber/README.md`、`README.md` 与 `README_EN.md` 同步 OpenChamber 接入文档、版本横幅与兼容记录；两份 README 的「本版变化」改为 f0.9（OpenChamber 三线说明 + 一条命令接入示例），「接入面」表补 DeepSeek Harness 与 OpenChamber 两行（含各自 manage.mjs 接法与批准入口），「接宿主并验证」补 OpenChamber 用户特例段（不走 `connect_host.py`）。

## v0.8.3 (f0.8++ · 2026-11-18 · 正式适配 DeepSeek Harness · 公开翻牌)

> **用例总数 4806 → 4818**（行为 4186 + 脚本/钩子 486 + 守卫 146，pytest --collect-only 实测，scripts/count_test_kinds.py 可复算）。全量回归 4804 passed / 14 skipped / 0 failed（2026-11-18，summer）。

- **本版头号变更：正式适配 DeepSeek Harness（DSH 0.2.2-rc.3），aiduMEI 的第四个一等宿主**（继 Claude Code、Codex、Hermes 之后）。新增独立 `integrations/dsh/`：`index.mjs`（原生 Cordis 插件）、`manage.mjs`（安装/检查/卸载）、`cli.mjs`、`mcp-stdio.py`（stdio MCP）与 `README.md`，Windows / Linux / macOS 三平台可用，提供首步召回、真实用户轮次写入、空闲会话萃取与 stdio MCP。
- **Windows 真机全链路验收**：native DSH host-smoke PASS（5 会话 × 3 turn、recallSeen、MCP 回路、install/check/uninstall）+ 故障注入 PASS（断网续传 / 取消保序 / 丢 ack 不重放）。Windows 本地独立部署 aiduMEI + DSH 全流程实测：写入暗号 → 跨会话召回正确答案。
- **DSH 写入可靠性**：持久 outbox、稳定幂等键和本地回执；网络故障可重试，永久拒绝保留为 held 任务供核查；进程死亡后重启恢复，死 owner 自动回收。
- 默认工作区白名单为空；测试端点与生产凭据、身份及队列隔离。生产 MCP 凭据支持显式文件/环境/.env 兜底；全局关闭时不注册钩子或重放。
- MCP bank 默认仅由 `AIDUMEI_DEFAULT_BANK_ID` 在 DSH stdio 进程中 opt-in；未设置时仍为历史 `default`，并以 CC 基线清单登记该 additive 改动。
- **DSH 工作区白名单 8.3 短文件名修复（Windows 真机定位）**：`isAllowedWorkspace` 删除原始字符串前缀预检短路，一律先 `fs.realpath`（Windows 展开短名、解析 junction）后再比对；修复 `%TEMP%` 的 `ADMINI~1` 形态根与长名 cwd 永不匹配导致 Windows 真机 recall 静默失效（session 不 eligible、零 HTTP 请求）。`allowUnscoped` 与不可解析路径语义不变。新增回归测试锁定"短名根 + 长名 cwd 必须通过、不存在路径必须拒绝"。
- **Windows 首启动兼容修复**：`ducky/mutation_journal.py` 的 `_sync_directory` 在 Windows 上跳过 POSIX 目录 fsync（`os.open` 目录在 Windows 是 PermissionError，曾令 API 无法首次启动）；NTFS 元数据序由文件系统承担，与 `wal_engine.py` 既有先例同款。Windows 实机首启动 + 全链路写入/召回实测通过。
- 为 `deploy/aidumem-embed.service` 在 `[Unit]` 增加 systemd 重启限流，避免 embedding shim 崩溃循环长期伪装为 activating。
- **共享真源可靠性修复（CC/Codex/Hermes 共用）**：`integrations/aidumem-distill.sh` 后台锁从固定 `/tmp` 改为 `AIDUMEI_LOCK_DIR` → `AIDUMEM_LOG_DIR` → `TMPDIR` 依次回落；锁文件打不开（如共享 `/tmp` 里异主残留锁）不再 `|| exit 0` 静默丢弃提炼，改为记录 `lock_unavailable` 诊断后继续本次提炼。正常路径语义不变；该文件不在 CC 基线 13 文件保护集内，`integrations/claude-code/`、`integrations/codex/` 逐字节零改动。新变量已登记 `ducky/env_registry.py` 与 `.env.example`。
- Claude Code、Codex 既有接入保持原有语义。归并实验仍默认关闭。`.env.example`、`ducky/env_registry.py`、`tests/test_f08pp_dsh_launcher.py`、`tests/test_v19_4_2_auth_coverage.py`、`integrations/dsh/test/`、`integrations/dsh/cc-baseline.json`、`mcp_server.py` 与 `README_EN.md` 同步覆盖隔离与兼容性。
- 版本三方对齐：SERVICE_VERSION 0.8.3（pyproject.toml / manifest.json / integrations/dsh/package.json 同步），FULL_VERSION f0.8.3，公开 Tag/Release 翻牌为 **f0.8++**（LINEAGE 0.8.2 行对外列记 f0.8++，f0.7+ 系先例）。

## v0.8.2 (f0.8++ 候选 · 2026-11-17 · DeepSeek Harness 适配候选)

> 本版为 v0.8.3 公开翻牌前的候选记录，内容并入上方 v0.8.3；此处保留候选期条目以存档时间线。

## v0.8.1 (f0.8+ · 2026-11-14 · 维护更新)

> **用例总数 4535 → 4806**（行为 4174 + 脚本/钩子 486 + 守卫 146，pytest 收集实测）。

- 合并四路 f0.8+ 开发，公开版本为 f0.8+；归并实验默认 off。
- 出处与会话精华使用服务端签章；派生写入复用安全闸门，剥离思考文本，推理努力默认 medium。
- 原则 7 就地打码补飞书/Lark 机器人 webhook（含编码形态）；原则 8 命中记录进入可恢复墓碑。
- 出站校验将 DNS 检查结果钉到实际连接，并给 SDK 客户端挂校验；缓存解析仍逐地址校验。
- CC/Codex 写钩子后台执行，15 秒超时最多重试一次；同一调用复用幂等键，独立回合各用新键。
- 召回缓存绑定租户、借阅者、时间窗、会话及写入世代，避免并发写入后旧答案重新入缓存。
- rerank 限文档数/字符数/耗时/总预算，带短缓存及熔断；降级状态随响应返回。
- 夜间归并保留原行并可恢复；作用域统一走 SQL 构建器；裁判失败不推进下次增量检查点。
- 补升级续跑 journal：成功步骤不重跑，失败或中断要求检查，不自动重启或回滚。
- 补只读巡检：同时检查完整健康、数据库、日志、Git、进程号及启动时间，NRestarts=0 不再单独证明稳定。
- 旧 CC 三条核心钩子接通但缺桥时给警告；新安装仍接四线；无 LLM 客户端的离线档日志降为 debug。
- 原生删除墓碑 reason 缺省 memory_delete；排序基准使用真实服务端精华签章，并保证长原话样本超过既有阈值（原来三条不足 160 字）；保留关闭降权必红的反向对照。
- 异常捕获收窄、热点拆分，保持既有复杂度/异常/隔离棘轮；新增 logger 保持采集前缀；治理测试数据库不再在收集期污染前序用例，正反顺序均通过。
- 20 题隔离跨会话 A/B 已完成；归并维持关闭，任何启用仍须独立实验验收。

## v0.8.0 (f0.8.0 · 2026-11-09 · 安全加固 + 写入策略按影子周结果开拦截 + Claude Code 记忆桥 · 大仓 Tag/Release 翻牌 f0.8)

> **公开翻牌(2026-11-09,纯文档提交,无运行时改动、包版本不变)**:维护者授权把 f0.8.0 公开为 **f0.8**,大仓 Tag/Release `f0.8` 指向本版代码(包 `0.8.0`)。`PUBLIC_RELEASE_VERSION` 升至 f0.8,谱系 0.8.0 行对外列记 f0.8,`FULL_VERSION` 保持 f0.8.0(`/health` 不变)。

> **用例总数 4181 → 4535**（本版 = 行为 3907 + 脚本/钩子 482 + 守卫 146，`pytest --collect-only` 实测，`scripts/count_test_kinds.py` 可复算）。公开翻牌见上。

影子周（11-02 → 11-09，745 条判定）的结论：机器噪声 68/68 判对，短确认有争议，替换/冲突 8/8 误配，会话精华里漏了 27 条模型思考过程。本版只开判对的部分。

- **原则 1 两类机器噪声拦截**：机器文本（`[SILENT]`、`[Image: original …]` 等）与上下文续接说明（`This session is being continued…`）在 `/add` 任何一层落库前拿出来，进墓碑（与删除同一张表、同一条 `/tombstone/restore` 恢复路径），`AIDUMEI_WRITE_POLICY_GATE_TTL_DAYS`（默认 7）天后擦正文；同一轮里的其他消息照常写。回执 `gated` 列出拦下的条目（原则、理由码、墓碑 id，不含正文），判定日志 `mode=enforce`。
- **短确认 / 单字不再判拒收**：「好，那走吧」「改」「好」这类改判 daily（当日流水层），不拦。
- **原则 8 忘记规则拦截**：命中「不再保存」规则的写入整条不写、也不进墓碑；判定日志只留规则 id，不留哈希。
- **会话精华不收模型思考过程**：`llm_client` 剥掉正文里的 `<think>…</think>`，`reasoning` / `reasoning_content` 字段从不当答案；`/session/distill` 再剥 harmony 分析通道，剩下的仍像英文思考（「We need to output…」「Let me think」「The user wants…」）就走确定性降级摘要，metadata 记 `distill_fallback_reason`；`/add` 收到 LLM 模式的精华仍是思考文本时进墓碑（降级摘要引用本人原话，不判）。
- **原则 4/5 仍影子，「同一件事」重做**：只共享「是/不是」「既然」「放行/未放行」这类判断词不再配对；要求去掉判断词与虚词后至少 2 个共享实词且重合度 ≥ `AIDUMEI_WP_TOPIC_MIN_OVERLAP`（0.3），或已存向量余弦 ≥ `AIDUMEI_WP_TOPIC_MIN_COSINE`（0.8）；邻居里普遍出现的词（常被称呼的名字）不算。住处/工作地点按锚点比对不变。
- **每条拦截都能拨回影子**：`AIDUMEI_WRITE_POLICY_P1` / `_P8` / `_THINKING` = `shadow`（默认 `enforce`），不改代码；`AIDUMEI_WRITE_POLICY=off` 全关（原则 7 不受影响）。原则 6 仍关，2/3 只贴标签，9 不变。
- **同一道拦截挂到其他写路径**：`/update`（归属验过再拦，被拦则原记忆不动）与后台 `auto_memory` 环（逐条拦 + 整段比忘记规则）复用 `write_policy.enforce_messages`，墓碑失败照旧写入；新增 `tests/test_f08_gate_paths.py`。
- `benchmarks/regression_f07plus` 噪声类口径：daily 也算「没进长期记忆」。
- 新增用例：影子周反向样例的虚构等价物（68 条机器噪声 → 拦下可恢复；短确认 → daily；8 组替换/冲突误配 → 不提议；思考文本 → 拒收/降级；感情与承诺句 → 保留）、HTTP 端到端（墓碑 7 天、恢复、P8 无残留、环境变量拨回影子）。
- 安全 · 出站地址校验（SSRF）：DNS 解析后逐地址判私网/回环/元数据，尾点与数字写法 fail-closed，保存、`/config/test`、每次外呼前复检；`AIDUMEI_MODEL_ENDPOINT_ALLOW` 支持 CIDR，`AIDUMEI_EGRESS_ALLOW_LOOPBACK=0` 连本机也拦。
- 安全 · `/health` 完整视图只给控制台会话与主 token；agent 钥匙与匿名拿最小公开视图。
- 安全 · MCP SSE 回环绑定也要 Bearer token。
- 安全 · 控制台改密后 `AIDUMEM_UI_PASSWORD` 失效；空环境变量不再挡 `.env`；空 `AIDUMEM_HOST` = 回环；`0.0.0.0` 不再是可信 Host。
- 安全 · 召回包装、沙箱记录与治理评估提示的开闭标记带每次一换的 128 位 nonce；边界中和大小写/空白不敏感；伪造围栏的候选转人审。
- 安全 · 出处服务端裁定：调用方只能降格为 `inferred`；bearer 经 `/update` 改写记为 inferred。
- 安全 · 列表 `limit`/`top_k`/`k` 钳到 `[1, AIDUMEI_LIST_LIMIT_MAX=500]`，负 offset 归 0，`/facts` 分页带 `truncated`；读请求按钥匙限流 `AIDUMEI_RATE_READ_PER_MIN`（默认 600，0 = 关）。
- 安全 · 自编辑合并与 instinct 毕业按钥匙绑定身份设硬围栏（不受 `AIDUMEI_AGENT_KEY_ENFORCE` 影响）。
- 安全 · 多消息 `/add` 逐条清洗/闸门/出处：助手与工具发言记 inferred，纯密钥消息逐条摘除，合批不再把助手发言拍平成用户原话。
- 安全 · `/forget` 墓碑记 `reason=forget` 并返回 `tombstone_id`（TTL 内可恢复）；墓碑元数据过原则 7；元数据按键名语境打码（值像秘密才打）；`secret` 键后 8 位以上数字打码。
- **Claude Code 自带记忆桥（f0.8 ①）**:CC 的 auto-memory 把普通 markdown 写进 `~/.claude/projects/<项目>/memory/`(`MEMORY.md` 索引 + 主题文件),每次会话都读,却绕过 aiduMEI 写入闸门——生产上 187 个文件里 14 个存着明文口令/密钥。不关它,接上它:
  - 新钩子 `integrations/claude-code/aidumem-cc-memory-bridge.sh`(`PostToolUse`,matcher `Write|Edit|MultiEdit`,逻辑在同目录 `cc_memory_bridge.py`,独立集成件、只用标准库,打码器从仓库按单文件加载):被改的文件在**本项目** CC 记忆目录里时,先用原则 7 打码器原地打码(同目录临时文件 + 原子替换,保留权限位与属主),再把主题文件经正常鉴权的 `/add` 写进当前身份(服务端闸门照常生效),metadata 带 `source=cc_auto_memory`、`cc_file`、`cc_sha`。有打码时经 `additionalContext` 提醒模型别把凭据写进记忆文件。
  - 记忆目录按 CC 的口径找:`autoMemoryDirectory` 设置、`CLAUDE_CODE_PROJECT_DIR_NAME`、git 仓库根(子目录与 worktree 共用一份)、transcript 所在项目目录、cwd。只认这些目录下的普通 `.md`:相对路径、`..`、文件或目录软链跳出、记忆目录本身是软链一律不碰。
  - 去重:同一身份同一文件内容哈希没变就跳过(哈希只算 name/description/type 与正文,CC 每次写入盖的 `modified` 时间戳不算);状态丢了时服务端已有同哈希或同正文的记忆也跳过;`/add` 带幂等键。文件改了:新内容写入后删掉这个文件早先导入、哈希不同的记忆。闸门整条拒收(422)的内容记下哈希不再重试;服务端出错不记,下次重试。`MEMORY.md` 只打码不入库;存根文件不入库、不触发取代。`AIDUMEI_CC_BRIDGE_INGEST=0` 只打码。
  - 每日兜底 `scripts/cc_memory_sweep.py`:扫所有项目的记忆目录做同样的事。默认 dry-run;`--apply` 打码 + 入库;`--apply --trim` 再把已导入、未改动、超过 `--days`(默认 14)天的主题文件正文换成一行存根「已存入 aiduMEI：<标题>」(frontmatter 保留),并把 `MEMORY.md` 封顶到 `--index-cap`(默认 80)行——先摘指向存根的条目,再从最早的摘,只摘所指文件已导入的条目。改动前原文备份到 `~/.aidumem/cc-bridge-trash/`。幂等。
  - `connect_host.py` 给 Claude Code 挂第四条钩子(幂等,matcher 挂错会纠正,`--uninstall` 只摘本仓的),`--check` 单列「自带记忆桥」状态;只有 f0.7 三线的老安装 `--check` 会报红,重跑一次 `connect_host.py` 补上。钩子总超时 30 秒，桥与兜底扫每个 HTTP 请求等 `AIDUMEI_CC_BRIDGE_TIMEOUT`（缺省 12）秒——上线实测生产 `/search`（远端嵌入 + 混合召回）4–6 秒，原先写死 5 秒会让导入超时、只打码不入库。
  - 新增用例:路径判定(含穿越/软链逃逸、git 子目录/worktree、自定义目录)、走真路由的端到端探针(本地档 + native,零外呼)、原地打码、入库载荷与线上请求、去重/取代/拒收/出错重试、兜底扫 dry-run 与 apply、裁剪存根与索引封顶、connect_host 挂接与 `--check`。
- **`/health` 实体词来源探针认 `AIDUMEM_ENV_FILE`**：探针以前只读代码目录下的 `.env`，`.env` 放在别处的部署被误报 `no_env_file` / `overridden`。现在与服务启动同一条规则（`ducky/utils.py` 新增 `env_file_path`：`AIDUMEM_ENV_FILE` 优先，否则代码目录）；新增 `tests/test_f08_env_file_probe.py`。
- **`connect_host.py --claude-test` 要真召回**：f0.7 只看 `claude -p` 退出码 0 且有输出，Claude 回一句「看不到记忆」也判绿。现在先经写线存一条一次性暗号、等服务能搜到，再问 claude 暗号是什么——回答里出现这枚暗号才算过；服务端搜不到就不调用 claude；验完删掉测试记忆。
- **`connect_host.py` 认 `CLAUDE_CONFIG_DIR` 与项目级配置**：设了 `CLAUDE_CONFIG_DIR` 时接入、`--check`、`--uninstall` 都用 `$CLAUDE_CONFIG_DIR/settings.json`（与记忆桥 `claude_home` 同一规则），以前一律写 `~/.claude`，Claude Code 读不到；新增 `--project-dir PATH` 改写/验收该项目的 `.claude/settings.json`。不设时行为不变。新增 `tests/test_f08_connect_host_claude.py`。
- **Claude Code 钩子脚本可执行**：`integrations/claude-code/*.sh` 在 git 索引里设为 100755（此前 100644，照文档直接写脚本路径或手工执行会 Permission denied）；新守卫 `tests/test_f08_integration_sh_mode.py` 要求 `integrations/` 下所有 `.sh` 都是 100755。
- **记忆桥认 Claude Code 2.1.319 frontmatter**：`type` 挪进嵌套 `metadata:` 块后也能读到（`cc_type`）；顶层 `type` 优先，内容哈希只看顶层键，已导入的文件不会重导。
- **发布前自审补三处**：记忆桥不再从项目共享的 `.claude/settings.json` 读 `autoMemoryDirectory`（随仓库提交的文件能把记忆目录指到 `~/` 或仓库本身，桥会把那里被改的任意 `.md` 改写并导入记忆；CC 自己也不从项目共享设置接受这一项，项目 local 与用户设置照旧）；MCP SSE 认证包装对 websocket 作用域同样要凭据（此前非 http 作用域一律直通，只有 lifespan 该直通）；出站校验识别 NAT64 前缀 `64:ff9b::/96` 内嵌的元数据地址，放行名单也放不过。新增 `tests/test_f08_self_audit.py`。

## v0.7.6 (f0.7.6 · 2026-11-06 · f0.7++ 外审复审修复 · 原则 7 识别重写 + 结构与删除收口 · 大仓 Tag/Release 翻牌 f0.7+++)

> **公开翻牌(2026-11-06,纯文档提交,无运行时改动、包版本不变)**:维护者授权把 f0.7.6 公开为 **f0.7+++**,大仓 Tag/Release `f0.7+++` 指向本版代码(包 `0.7.6`)。`PUBLIC_RELEASE_VERSION` 升至 f0.7+++,谱系 0.7.6 行对外列记 f0.7+++,`FULL_VERSION` 保持 f0.7.6(`/health` 不变)。

> **用例总数 4054 → 4181**(本版 = 行为 3553 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

f0.7++ 外部复审:七条 P0 中事实层隔离、观点授权、凭据比较、删除链确认已堵上;原则 7 打码、反馈打码、结构绕过只修了一部分,另有新问题。本版补齐。

- **原则 7 识别重写**:识别视图改为逐字 NFKC,去掉全部格式/组合控制字符(双向控制、变体选择符、标签字符、韩文填充符等),常见拉丁/西里尔/希腊同形字归一;在视图上定位、映射回原文替换,其余文字原样保留。
- **键名按词判定**:按 `_ - .` 与驼峰把键名拆词,`userPassword`、`dbPassword`、`DB_PASSWORD_PROD`、`password2`、`openaiApiKey` 都算凭据键;`password_hint`、`max_tokens` 这类不算。
- **口令类键不再看值长相**:`是 / 为 / is / 改成 / 设为 / 换成` 等都算分隔;纯小写、全大写、小写下划线、中文、带空格(引号内取到闭合)、半全角混排的口令都打码;口令与 PIN 键下 4 位以上数字也打码。中文引号「」『』“”、`=>`、`——`、「password for X is」、中文无分隔写法。
- **占位符白名单收窄**:只放行真模板(`${VAR}`、`<YOUR_KEY>`、`xxx`、`***`、`changeme` 等精确词),全大写纯字母、小写下划线串不再当占位符。
- **新识别类型**:助记词、私钥、`Basic` 认证、`Cookie:` 头、机器人令牌、`AccountKey=`、`sk_test_`。
- **结构绕过**:messages 的 `role` / `type` 白名单,其他值改为 `user` / `text`;字符串形态的 messages 先解析再打码(`\u` 转义不再绕过);变更日志 `input_json` 落库前再打码一遍;顶层 `session_id` / `agent` 只收 `[A-Za-z0-9._:-]{1,128}`,`event_at` 必须能解析成时间。
- **删除更干净**:单删补 `memory_epistemic`、evolve 步骤;全删补 `evolve_episodes`;各库开 `secure_delete`,删除结束后尽力 `wal_checkpoint(TRUNCATE)`,已删正文不再留在 WAL 文件里。
- **观点**:列表与聚合只计事实所属租户的观点;同一来源名不再覆盖他人观点(409);`evidence_ids` 只收本租户可见的 ID,否则 400。
- `/api/login` 请求体不是 JSON 对象时 400 并计入失败次数;跨租户反馈 404(原为 200 + 错误文案)。
- 新增用例 127 条:复审报告全部样例反向断言(修复前全部复现)、误报对照、结构与删除残留扫描。

## v0.7.5 (f0.7.5 · 2026-11-04 · 第二轮外审 P0 收口 · 大仓 Tag/Release 翻牌 f0.7++)

> **公开翻牌(2026-11-04,纯文档提交,无运行时改动、包版本不变)**:维护者授权把 f0.7.5 公开为 **f0.7++**,大仓 Tag/Release `f0.7++` 指向本版代码(包 `0.7.5`)。`PUBLIC_RELEASE_VERSION` 升至 f0.7++,谱系 0.7.5 行对外列记 f0.7++,`FULL_VERSION` 保持 f0.7.5(`/health` 不变)。

> **用例总数 4007 → 4054**(本版 = 行为 3426 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

f0.7+ 第二轮外部审计(六家,2026-11-03/04)报告的问题里,影响隔离、凭据和删除承诺的部分。

- **钥匙强制下事实层按身份隔离**:租户模式此前只认 `AIDUMEI_CALLER_BINDINGS` / strict 绑定。纯「一 agent 一钥匙 + `AIDUMEI_AGENT_KEY_ENFORCE=1`」 部署里,事实层仍按单主人宽松语义——任何钥匙用自己的 `user_id` 调 `/facts`,就能读到主人身份与「未认领」行的全部事实。现在由已绑定钥匙认证的请求进入租户模式:只见本身份的行;主人身份(`DEFAULT_USER_ID` 与占位拼写)保留本人 + 未认领行,但不再等于整库。未绑定的主 token、控制台会话照旧(单主人部署无变化)。
- **`/opinions/set` 核事实真实归属**:此前只核请求体自报的 `owner`,`fact_id` 是自增整数,别的身份可以往你的事实上写观点、翻转聚合判定。现在事实不在 owner 可见范围内按 404。
- **原则 7 补漏**:在去掉零宽/软连字符、全角字母数字转半角的视图上重扫;键名左边界允许下划线前缀(`DB_PASSWORD=`、`XXX_API_KEY=`、`aws_secret_access_key`);口令类键名下纯字母口令(明确用 `:` `=` 赋值、且不是 required/expired 这类状态词)也打码,全大写带数字的值不再当占位符;JSON 形态(`"api_key": "…"`)与「是：」复合分隔;`max_token=4096` 这类纯数字参数不误伤。`/add` 的 metadata 字符串值同样打码。
- **`/evolve/feedback`**:`query` / `correction_text` 入库前清洗 + 打码。
- **凭据比较不再被非 ASCII 打崩**:主 token、`X-API-Token`、控制台口令、MCP SSE 改为 UTF-8 字节比较;此前中文口令登录 500、任何带 ≥0x80 字节的鉴权头每请求 500(且发生在登录失败计数之前)。
- **删除真删**:`reflections`(反思洞察全文)、`memory_edits`(自编辑前后全文)、`autodream_log`(合并全文)、`opinions`、`facts_dedup_quarantine` 进入删除矩阵并补清理腿;此前 delete_all 报 committed 而这些全文留在库里且不在 not_cleared。删除元守卫改为静态扫描 `ducky/` 下全部 `CREATE TABLE`,懒建表不再逃逸。
- **写入闸门不再被结构绕过**:`/add` 入口把消息收敛成 `{role, content:str}`——多模态 list-content 只取文本段,`name` / `tool_call_id` 等杂键丢弃;此前三道结构遍历只认字符串 content,list-content 原文先落原文柜再 500。后台 `auto_memory` 环改走同一组闸门;`/update` 补边界记号中和与整段拒收。
- 启动告警:配了 agent 钥匙但 `AIDUMEI_AGENT_KEY_ENFORCE` 未开、或主 token 未绑定。控制台图谱面板调用未定义函数的 bug、中间件重复 return。生产运行态决策模型收编进树。
- 新增用例 47 条:六家报告的绕过样例逐条入库(修复前全部复现)、误报对照、事实层与观点跨身份、反馈打码、list-content、非 ASCII 凭据、派生表删除与静态元守卫、启动告警。

## v0.7.4 (f0.7.4 · 2026-11-02 · 过滤词不再误伤本人记忆 + salience 行带真实身份 · 大仓 Tag/Release 翻牌 f0.7+)

> **公开翻牌(2026-11-02,纯文档提交,无运行时改动、包版本不变)**:维护者授权把 f0.7.1–f0.7.4 四个内部补丁合并为公开版本 **f0.7+**,大仓 Tag/Release `f0.7+` 指向本版代码(包 `0.7.4`)。`PUBLIC_RELEASE_VERSION` 升至 f0.7+,LINEAGE 0.7.4 行对外列记 f0.7+(f0.6+ 先例);`FULL_VERSION` 保持 f0.7.4,`/health` 输出不变。

> **用例总数 3997 → 4007**(本版 = 行为 3379 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

f0.7.3 上线后真实会话里查出的两处身份口径问题。

- **读线过滤词按身份豁免**:`AIDUMEI_CC_DROP_TERMS` 原本用来挡别的 agent 的人设词、机器名进本会话,但对所有身份都生效——同一服务里的「本人」身份,自己含人设词的记忆在自己的会话里也被丢掉(能搜到、注入时没了)。新增 `AIDUMEI_CC_DROP_TERMS_EXEMPT`(`|` 分隔的身份名,整词比对,可由服务 `.env` 兜底):名单里的身份不做过滤词过滤。默认空 = 所有身份照旧过滤,不配置就不放宽。CC 与 Codex 读线同口径。身份隔离仍靠每个 agent 一把钥匙,过滤词只是附加一层。
- **salience 行带真实身份**:`/search` 给结果提权时,没有 salience 行会补插一行,原先不带作用域,被列默认值记成 `default`(原文句柄 `verbatim:N` 与部分 agent 的记忆)。现在补插盖检索方的 `(user_id, bank_id)`;已有 `default` 戳的行被本作用域检索到时改成本作用域,已有真实主人的行不动。
- **原文句柄删除清 salience**:用 `verbatim:N` 删除原文时连同它的 salience 行一起删(本租户确实删到原文才全删,否则只删盖本租户戳的行)。
- **存量修复脚本** `scripts/salience_relabel.py`:把 `default` 行按记忆真实主人改戳(`verbatim:N` 看原文表,其余看 memory.db / text_fts.db)。默认只报告;`--apply` 先备份 salience.db 再改。找不到主人的孤儿、多个主人的歧义行只报告,从不删除。
- 新增用例:豁免身份保留自己的记忆、其他身份与默认照旧过滤(CC/Codex 两条读线,含从服务 .env 读名单)、提权补插带戳、default 戳自愈不抢别人的行、原文句柄删除清 salience 且越权删不动、修复脚本 dry-run/apply/孤儿不删/歧义不猜。

## v0.7.3 (内部补丁 f0.7.3 · 2026-11-02 · 记忆隔离:每个 agent 只碰自己的记忆 · 大仓 Tag/Release 仍为 f0.7)

> **用例总数 3984 → 3997**(本版 = 行为 3369 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

两个 agent 共用一个服务时,让各自的记忆从根上隔开。

- **钥匙身份在每一条路由上都核**:f0.7.2 只在调用跨殿授权的处理函数里核对钥匙绑定,`/stats`、`/recent`、`/tombstones`、`/events/history`、`/write-policy/verdicts`、`/dossier`、`/metrics`、`/usage`、`/config` 等路由会放过别的 agent。现在路由注册层统一核:目标 `user_id` 必须在钥匙绑定里,`user_id` 为空(老代码里意为「全部租户」)按全实例处理;agent 钥匙(含绑了身份的主钥匙)不做全实例操作,留给控制台登录。影子模式(`AIDUMEI_AGENT_KEY_ENFORCE=0`)照旧只记账;同一请求的重复记账去重。
- **钩子按身份读钥匙文件**:CC 读线/写线/萃取线解析出身份 `<user_id>` 后,若 `<AIDUMEI_KEYS_DIR>/<user_id>.key`(默认 `~/.aidumei-keys`)存在就用它,运行时读文件、不上命令行、不进日志;身份名只认安全字符,防路径穿越;没有钥匙文件则照旧用 `AIDUMEM_API_TOKEN`。
- **delete_all 保留「不再保存」规则**:只清本域判定日志;「不再保存此类」是对以后的指令,清空记忆不应悄悄撤销它。
- 新增用例:每条路由的钥匙隔离(自己 200、别人/全局/管理 403、影子只记账)、主钥匙绑定后的路由隔离、delete_all 后规则仍在、三条钩子线的钥匙文件选择与路径穿越防护。

## v0.7.2 (内部补丁 f0.7.2 · 2026-11-02 · 「什么值得记」九条原则 + 每个 agent 一把钥匙 · 大仓 Tag/Release 仍为 f0.7)

> **用例总数 3907 → 3984**(本版 = 行为 3356 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

写入时按九条原则给每条记忆做判定(见 [docs/WRITE_POLICY.md](docs/WRITE_POLICY.md))。**原则 7 直接生效,其余默认影子模式**:只判定、只记日志,不拦、不改,观察约一周确认不误杀后再逐条打开。

- **原则 7 永远不记(生效)**:密钥、令牌、私钥、证件号、卡号、签名图在一切落库之前换成 `[redacted:类型]`(原文柜、全文索引、事实、向量、幂等载荷、变更日志都只见屏蔽后的正文;`/update` 等走内容校验的写入同样屏蔽);整段邮件原文、超过 `AIDUMEI_WRITE_MAX_RAW_CHARS`(默认 20000)的原文拷贝、只有一把钥匙的写入整条 422 拒收。`AIDUMEI_SECRET_GUARD=off` 只是逃生口。
- **原则 1/4/5/6 影子判定**:每条写入记 `verdict(keep/daily/reject)`、层级 `profile/topic/daily`、本应替换的旧记忆与冲突裁决(本人直说 > 推断,新 > 旧,说不清 → 待确认),写进 `<DATA_DIR>/write_policy.db`(0600,只存 id/哈希/标签,不存正文)。`GET /api/write-policy/verdicts` 查询,`scripts/write_policy_replay.py` 对存量数据只读重放。「批准,做起来」这类拍板确认归当日流水,不当寒暄丢掉;承诺/约定类说法归长期画像层。
- **原则 2/3 元数据**:每条记忆加 `condition`(场合/地点/人)、`source_type=direct|inferred` 与 `basis`;会话精华标为推断;`/search` 每条带 `inferred`,CC/Codex 读线钩子给推断条目加「(推断)」;会话精华提示词禁止把一次说成习惯、把「通常」说成「总是」。
- **原则 8 说忘就彻底忘**:`POST /api/forget` 按查询只列候选、按 id 才删(与 `/delete` 同一条级联,含派生精华与判定日志),可附「不再保存此类」规则(写入时比对,影子);删除检查点不再把正文写进只追加的 `mem_mutations.wal`。
- **原则 9 召回少而准**:`AIDUMEI_RECALL_PRECISE` / `AIDUMEI_RECALL_EXCLUDE_DAILY` 两个开关,默认关(实测「不带当日流水」会让回归分大幅下降,先看影子数据)。
- **每个 agent 一把钥匙(外审 S3)**:`scripts/agent_keys.py create` 生成钥匙,只写进 0600 文件一次、不打印,服务端只存 sha256;钥匙绑定可代表的身份,默认影子(`AIDUMEI_AGENT_KEY_ENFORCE=0`)只给身份对不上的请求记账,全部换上自己的钥匙后再设 1。
- **外审 N4**:salience / evolve 两层只按 memory_id 定位,单删时只在本租户主层确实认领到该记忆后才级联,否则只碰盖着本租户戳的行;salience/evolve 不再单独算作「删到了」。
- **门禁台账(如实登记)**:新增 4 条路由入路由清单与写端点预算台账;write_policy.db 四张新表入迁移总账;wal_engine 一处 id 占位串入 f-string SQL 登记;`except Exception` 棘轮 567 → 570(+3,均为「影子标签绝不许打断写入/召回」,其余 8 处收窄到具体异常);logger 契约 92 → 95(新模块沿用 `aiduMEM.*` 前缀,采集规则不用改);作用域谓词一律走 `scope_clause`,手拼棘轮不升;CC 棘轮不升(新增分支拆进小函数)。
- **回归**:真实回归集 v3 六类逐类与 f0.7.1 一致;新增四类(噪声不入库 / 推断不当事实 / 忘记后不复活 / 旧说法被替换)虚构用例 `benchmarks/regression_f07plus.json`。

## v0.7.1 (内部补丁 f0.7.1 · 2026-10-30 · 大仓 Tag/Release 仍为 f0.7)

> **用例总数 3875 → 3907**(本版 = 行为 3279 + 脚本/钩子 482 + 守卫 146,`pytest --collect-only` 实测,`scripts/count_test_kinds.py` 可复算)。

外部两轮审计修复补丁。社区 PR #38–#43、#45、#46、#48、#49(作者 @hermesai8888-creator)按维护流程并入,另加两条安全修复。

- **数据完整性**:同步路由(add/search/update/delete)留下的悬挂事务,在同线程下一次借出连接时回滚;原先只记日志,下一个请求的 `commit()` 会把半截写入一并提交(#38)。
- **安全**:服务端 `.env` 引导解析认 `export KEY=VAL`,与 `parse_env_file` 一致(原先门禁静默关闭);设置 `AIDUMEM_UI_PASSWORD` 后自动生成的口令作废,哈希与明文文件删除;`/stats` 不再回传全库记忆正文(#49);移除控制台 GitHub 更新检查(被自家 CSP 拦死,控制台保持零外连,替代 #44)。
- **客户端契约**:所有仓内 `/add` 客户端补 `caller_user_id`(#40);墓碑恢复脚本、Cursor 钩子、Hermes 插件改打 WP2 后仍存在的路径,并加守卫测试(#41)。
- **自审补强**:watchdog 识别 systemd 启动形态、单元由 systemd 管理时不拉起、拒绝 root 拉起,`.env` token 认 `export`;MCP 自动记忆暂时性失败重试 3 轮后放行游标、回退重试不重写已成功会话;控制台改密页文案与错误显示修正。
- **升级须知**:① 控制台改密现在能成功,改过的口令会开启 API 门禁——未设 `AIDUMEM_API_TOKEN` 的回环部署,无凭据钩子/MCP/cron 将 401,改密响应会给出警告;② 设了 `AIDUMEM_UI_PASSWORD` 时,无来源标记的旧版口令哈希文件按自动口令处理并删除。
- **修复**:控制台改密走 session 直通(#39);MCP 自动记忆 owner 查询修正、写失败不推游标(#42);Stop 钩子只取同一轮的回答(#43);配置写入后失效 LLM 缓存(#46);watchdog 启动分支与 bash 3.2 兼容(#48);`inotify_simple` 补 Linux 平台标记(#45)。

## v0.7.0 (对外 f0.7 · 2026-10-29 维护者授权公开 · 底座更换:native 单库内核默认、mem0 可选)

> **用例总数 4310 → 3875**（f0.6+++ 路由收敛后重新计数;本版 = 行为 3248 + 脚本/钩子 481 + 守卫 146(`pytest --collect-only` 实测,三桶口径 `scripts/count_test_kinds.py` 可复算）。全量套件 3844 通过 / 31 跳过(含 mem0 旧内核路径,需加装 `requirements-mem0.txt`)。
>
> 质量口径:真实使用回归集 v3(私有,不公开)逐类不降;公开仓带同结构的虚构回归集(`benchmarks/build_public_regression.py` 生成)。本版起 README 不再引用任何公开跑分名次。

- **内核**:native 单库 SQLite 内核成为所有档位的默认;`mem0ai` / `qdrant-client` 移出主依赖,改为 `requirements-mem0.txt` 与 `pip install ".[mem0]"`;默认进程不加载 mem0。未迁移的旧 mem0 部署(无 `memory.db` 且 mem0 历史有数据)自动留在 mem0 并在日志提示迁移(`scripts/migrate_to_native.py`);回退走 `scripts/native_to_mem0_resync.py`。
- **数据安全(P0)**:同文连带删收窄到显式副本;内核按 (id, user_id, bank_id) 定位,跨租户歧义拒绝;删除真删(facts 单一真源、history 原文清除、墓碑纳入 TTL);facts 唯一索引建前查重降级;嵌入在锁外计算;派生精华连坐只跟随实际删除的原文行。
- **安全(P1)**:召回统一 nonce 沙箱包裹;注入规则补强(指代、持久化指令、诱导工具、命令链);外呼私网拦截补全(IP 归一化、100.64/10 等);/session/distill 显式 scope 校验。CC 钩子过滤词改为可配置(`AIDUMEI_CC_DROP_TERMS`),不再写死在仓库。
- **门禁与文档(P2)**:push_gate 回归关按 native 跑并提交 native 基线;修恒绿测试与隔离问题;回滚/升级门补齐;私人词扫描(`benchmarks/.scan_words` 或 `AIDUMEI_SCAN_WORDS`,不入库)+ 守卫测试;`docs/AUDIT_TEMPLATE.md`。
- **宿主一键接入(P3)**:`scripts/connect_host.py` 自动识别 Claude Code / Codex / Hermes,备份后幂等写入读、写、萃取三条钩子,当场写入暗号→新会话召回验收,首行给出「服务 ✅/❌ · 宿主接入 ✅/❌」,未接入退出码非零;/health 增加宿主接线探针与 30 分钟无写入告警;install.txt 改为调用它。
- **心图(P4)**:`GET /graph/checkup` 记忆体检(重复/过时/冲突)、`GET /graph/nebula` 记忆星云、点选看图谱邻居;品牌名统一为「爱嘟优忆思」。
- **设置页体检(P4c)**:「测试连接」对 LLM / Vision / Embedding / Reranker / 决策模型逐个最小真实调用(POST /config/test,不回显密钥);修复首次保存 rerank provider 写成 null;本地 vLLM 预设与 `AIDUMEI_MODEL_ENDPOINT_ALLOW` 放行。
- **复核与自审(P5/P6)**:两轮定向复核与一轮对抗自审的全部必修与建议项收口;evolve_queries 原文查询清空;CC 钩子剥除宿主自动催促句。
- **本地档**:`ENGINE_MODE=local` 且未指定内核时默认 native;修复 native + local 档 /add 不可召回、本地档删除后墓碑恢复只恢复全文索引的问题。

## v0.6.5 (对外 f0.6++ · 2026-10-26 维护者验收翻牌为公开版 · 二期主体:graph_memory+图谱API+前端图谱面板+goldenset_v2 真语料打分门+WP9 安全急修)

>
>


- **graph_memory(数据层)**:三类真实关系边(update_chain / same_session / co_occurrence),不预建全图,租户同款谓词,depth 1-3 展开;graph_stats/API 已接 env_registry 与 route_policy(scope read 宣称)。
- **图谱 API**:`GET /graph/neighbors` + `GET /graph/stats`;守卫覆盖 幂等写入/租户隔离/坏 depth 拒收/update_chain 派生真路径。
- **前端图谱面板**:renderMap 后置 graph section;边零时决不冒充空图(empty≠pending,如实显示「未派生」)。
- **goldenset_v2 真语料**:91 条从生产宿主域只读取样(五类不齐,如实 partial),expected_ids 绑真实 fact_id(prod-<id>);守卫升级至双 v1+v2(v1 健全性级/v2 打分级)。
- **WP9 安全急修**:injection Layer2 中文正则补齐(hark F-01)、confusables 同形字折叠、core autosink(用户级审计暗礁2)、单删链 history 补清、self_edit 降级升 warning。
- **WAL append 增量化尝试已回滚,不在本次 commit**:破坏 reconcile/replay 消费面(39 红)后回退,详见 WP9 讨论内的 revert record,记入 backlog 独立工程项。

## v0.6.4 (对外 f0.6 双轨 · 一期 f0.6+:记忆内核可换层+黄金集守卫 · 2026-10-25)

> **用例总数 4270 → 4303**（收集数净增 7：kernel 契约守卫 4 + 黄金集守卫 3，以精确提交的收集回执为准；通过结果以运行回执为准）。

- **记忆内核可换层 `ducky/memory_kernel/`（WP1，行为逐字不变）**：契约（结构钉住，native 落地时升 ABC）+ 注册表 + mem0 实现 + native stub。**mem0 实现转调现 `get_memory` 真身**——同锁/同补丁/同 journal/同 sys 单例，零语义分叉。`AIDUMEI_MEMORY_KERNEL` 选实现：未知值 **fail-fast**、planned（native）如实抛 KernelNotImplemented **绝不静默回退**。AST 守卫盲扫直 import mem0 绕过点，白名单 5 项逐条带理由只减不增（当场抓出 mem0_patches/mutation_journal/tombstone×2 四个存量点全部登记）。台账同步：env_registry 登 AIDUMEI_MEMORY_KERNEL；logger 契约 103→106（+aiduMEM.memory_kernel×3）。**27 文件全量 import 迁移留在 f0.6++ 与 native 同车**——一期只立接口+守卫+样板，防臃肿纪律。
- **黄金集守卫 + push_gate 第五关（WP2）**：gate 新增独立 goldenset 步（秒级零 token）。**如实边界**：v1 语料 200 条仍是种子占位（expected_ids 为计划 id），此刻接真打分=假绿灯——第五关钉「集合健全（五类各 40/查询查重/id 形态）+判分器契约冒烟（照抄答案应满分+缺键必红）」，真实语料回填=f0.6++ WP7（生产宿主域金标准）。
- **宿主真实联调（WP3，维护者钦定最高优先）**：钩子真身定位成功（`/data/home/.claude/settings.json` 三钩子：UserPromptSubmit→inject 读线 / Stop→ingest 写线 / SessionEnd→萃取线）；以真实 cc transcript 形态走通 **读线（注入昨晚真实话题命中）**、**写线（真 transcript 落库 id327-330，含 camelCase sessionId 勘误与 cc- 前缀双拼坑各一）**、读写闭环（inject 命中刚写入 2 处）；联调数据 5 个点全部服务端正式 /delete 清零（verbatim 残留 0、search 残留 0）。hook 黑盒调试止损点：手喂空 `{}`=法定降级出口非缺陷，以 selftest 与真 payload 为准。
- **版本对齐**：包版本 `0.6.4`（`pyproject.toml` / `manifest.json` 同步），LINEAGE 0.6.4 行 full 列=**f0.6+**（2026-10-25 维护者验收翻牌，Tag/Release 已发）；**版本节奏维护者钦定：二期=f0.6++、毕业三达标才议 f0.7**。

## v0.6.3 (对外 f0.6 双轨 · ASGI 端口 flaky 根治 / 召回主链拆分 · 2026-10-23)

> **用例总数 4270 → 4270**（收集数持平——拆分与测试基建修，不净增；通过结果以精确提交的运行回执为准）。

- **ASGI 真实端口 flaky 根治 `tests/test_v20_3_2_release_real_asgi.py`**：`_free_port` 的 bind→close→再用有 TOCTOU 窗口——全量并发下端口被其它子进程抢走，uvicorn 在线程内 bind 失败**静默退出**，就绪循环要么撞别人的 socket（断言拿假响应）要么 10s 假红（本日 6 轮全量随机红 3 次、单跑 4/4 绿的元凶）。修法：`_RealServer` 起不来就**换端口重建**（最多 3 次），绝不复用可疑端口。
- **召回主链拆分 `ducky/engine.py`（行为逐字不变）**：向量腿抽 `_fetch_vector_candidates`（熔断挡位/冷启动探针/超时记账去重/就地落本地备胎/f0.6.1 本地候选合并/bank 复筛，cc 19）；时间窗抽 `_filter_time_window`（三级时间戳+time_basis 三态，cc 18）；`RecallEngine.search` **CC 38→3**。顺带清除死变量 `_skip_local_fallback`（仅赋值零读取）。
- **/search 快路拆分 `ducky/hot/search.py`（行为逐字不变）**：workspace 命中路径抽 `_try_workspace_route`（回声抑制+三态字段集，cc 6），`search` **34→30**；随迁清除 `workspace_hits` 死导入（F401）。
- **CC 棘轮基线只降不升**：四新函数全部 ≤25 硬顶，基线登记实测值（f0.6.2 注释里的「拆分目标 f0.7」提前兑现）。
- **版本对齐**：包版本 `0.6.3`（`pyproject.toml` / `manifest.json` 同步），对外 f0.6.3 入 `ducky/version.py` LINEAGE；**大仓 Tag/Release 保持 `f0.6` 不动**（双轨先例），下个公开版本统一升。

## v0.6.2 (对外 f0.6 双轨 · 出境知情文档/备份明文声明/event_at 顶层形态/勘误 · 2026-10-23)

> **用例总数 4266 → 4270**（收集数净增 4：event_at 形态守卫 4 条，各带负向对照；通过结果以精确提交的运行回执为准）。

- **event_at 写读形态对称**：`ducky/hot/add.py` 顶层 `event_at` 透传（读线 `engine.search` 两级都认 `metadata.event_at` 与顶层 `event_at`，写线此前只透传 metadata 形态 → 顶层形态被静默丢弃，`before/after` 时间窗退化为 created_at 基准，补录旧事漂移）。metadata 显式值优先；未传不造默认值。新增守卫 `tests/test_f062_event_at_roundtrip.py`——红→绿对照：修复前顶层形态用例真实复现丢弃（1 红），修复后 4 绿（含「不传不造」负向对照）。
- **出境通道知情文档 `docs/OUTBOUND_CHANNELS.md`**：六个云出口通道（LLM 蒸馏 / 云嵌入 / rerank / vision / decision / 云向量库）各自触发条件、端点形态、**实际外发字段**、守门谓词与降级路径逐通道列明；local 挡硬断开边界与密钥去向一并写清（裁决：不做脱敏层，只做零成本的知情一半）。零代码行为变化。
- **备份明文声明 `docs/BACKUP_RESTORE.md`**：备份=全部记忆明文+数据目录内凭据，须按活数据同等敏感对待；备份加密不做（密钥同盘=白加密），支持层是持盘机器的全盘加密；推荐 `AIDUMEI_*_API_KEY` env 覆盖让密钥不落盘。
- **勘误**：f0.6.1 合并修复的注释版本标号 `f0.6.2` → `f0.6.1`（`ducky/engine.py` 注释与 `tests/test_v20_2_autoshift.py` docstring 共三处笔误，误标的是还没发生的版本）。
- **版本对齐**：包版本 `0.6.2`（`pyproject.toml` / `manifest.json` 同步），对外 f0.6.2 入 `ducky/version.py` LINEAGE；**维护者裁决延续：大仓 Tag/Release 保持 `f0.6` 不动，`PUBLIC_RELEASE_VERSION` 不随内部补丁翻牌**（v20.3.4 双轨先例），下个公开版本统一升。

## v0.6.1 (对外 f0.6.1 · 云腿本地候选合并 · 2026-10-23)

> **用例总数 4266 → 4266**（收集数持平——改版 1 条守卫用例，不净增；通过结果以精确提交的运行回执为准）。

- **联调实测缺陷修复（真实宿主链路联调挖出）**：`ducky/engine.py` 云腿走通后把本地腿（mem0_local）候选**并入候选池统一打分**。此前 `/add` 蒸馏线原文只落本地层（f0.1 verbatim 双保险设计），auto 挡只查云集合 → 蒸馏线原文在语义改写查询下 not_found（联调实测：锚点「本周五下午三点…复盘」查「复盘会议几点」空手，`/add/raw` 双写路径同型查询 found）。修法不跨比向量：两腿各自同语言（云查云/本地查本地），只在打分出口竞争；同 id 去重防双计（云命中优先）；cloud 档（`_local_off`）零开销。守卫 `test_full_gear_does_not_double_count_local_index` 反转为正向：local-only 点必须可召回 + 双写不重复。
- **版本对齐**：包版本 `0.6.1`（`pyproject.toml` / `manifest.json` 同步），对外 f0.6.1 入 LINEAGE；**维护者裁决：大仓 Tag/Release 保持 `f0.6` 不动，`PUBLIC_RELEASE_VERSION` 不随内部补丁翻牌**（v20.3.4 双轨先例）——`main` 快进先于 Tag 翻牌，用户从 main 安装即得修复、从 f0.6 Release 安装不受影响，下个公开版本统一升。

## v0.6.0 (对外 f0.6 · 七路外审整改一次到位 + 两项半落地 · 2026-10-22)

> **用例总数 4250 → 4266**（本机 `--collect-only` 收集实测；通过结果以精确提交的运行回执为准）。

> **范围**：muse / openchamber / wabi / ccdd / memoh / cue / hark 七路外审全部实锤项一次修齐；四颗真雷（A01 参数错位 / P0-1 遗忘曲线 / S-1 身份线 / 探针双记账）已逐行坐实并修复。防臃肿四纪律全程执行（零新增依赖、零新增常驻、资源对账达标）。分项见 version.py 当前版本块。两项半（黄金集基线/事件时刻/出身策略）一次性闭环。
> **logger 契约**：+1 处 `aiduMEM.api_errors`（W-32 对外错误脱敏的日志通道）——生产采集按 `aiduMEM.*` 前缀过滤，新 site 自动入管道。

- **正确性止血**：raw_drawer/obsidian 本地向量调用参数错位修复（cue A01 + 同款顺藤）· 遗忘曲线 `salience_at` 时间基准+存量回填（memoh P0-1）· 探针双记账去重+排队不记失败（openchamber P1-1）· 请求级事务清道夫（hark P0-2）· 召回去重键全文哈希 · 归一化单调化 · 点火豁免上界。
- **安全收口**：config 三面 admin 判据统一 `require_instance_admin`（muse S-1 / wabi F-01 / cue A10 断路同修）· 换端点必须给新 key 推广 llm/embedder/rerank/vision + 私网与 169.254 元数据拦截 + 全外呼禁重定向 · MCP 六个破坏性工具默认不注册（hark P0-3）· trust 缺省 UNVERIFIED+属性白名单 · 治理 fail-open 改强制 provisional（cue A04）。
- **删除与时间线**：mem0 history.db 入删除矩阵+级联 §19（hark P1-1）· 墓碑快照 TTL（`AIDUMEI_TOMBSTONE_TTL_DAYS`，forget/erase 语义分离）· 时间窗改事件时间优先（hark P1-4）· valid_to 数值比较（memoh P2-8）· legacy 恢复脚本默认拒绝执行（cue A08）。
- **两项半落地**：黄金集质量基线 benchmarks/goldenset.py + goldenset_v1.json（200 条对抗查询+零 token 判分器）· 事件时刻 event_at 写读线全链路贯通（写线透传，读线三级优先：显式事件时刻 > 记录时刻 > 入库时刻，来源标注三态）· 出身策略灰度开关 AIDUMEI_ORIGIN_POLICY。
- **证据与门禁**：README/RESULTS 口径对齐+计数勘误 4245/4250（muse S-2/M-6）· 对抗拒答量纲勘误（M-7）· conftest proxy 卫生（openchamber P1-3，带死代理 44 红复测全绿）· limit 全面上限 500（M-1）· chunked 实体字节硬顶（cue A11）· 对外错误默认脱敏（W-32 折衷：业务校验类留原文，库层异常只给类别）。
- **裁决销案**：CI 维持关闭（维护者裁决）；商标名保持现状；release_scan 盲区实证为误报销案。
- **版本对齐**：包版本 `0.6.0`（`pyproject.toml` / `manifest.json` 同步），对外 f0.6 入 `ducky/version.py` LINEAGE；2026-10-22 经维护者授权推大仓，`PUBLIC_RELEASE_VERSION` 同步翻牌升至 f0.6（公开正式版）。

## v0.5.1 (对外 f0.5.1 · 冷启动速断 · 2026-10-21)

> **用例总数 4245 → 4250**（本机 `--collect-only` 收集实测；通过结果以精确提交的运行回执为准）。
> ⚠️ **f0.6 勘误**：上一节（v0.5.0）的终点是 4250，本节起点写 4245 与之互斥——两处至少一处与实测不符（v0.5.1 净增 5 条用例，中间若有删除也无记录）。以 v0.5.0 终点 **4229 → 4250** 为准；本节起点 4245 系笔误，保留原文于此供审计对账（muse M-6）。

- **冷启动速断（独立复测报告排序第一的体感缺陷）**：重启后熔断器从 closed 起步，首查云嵌入要陪默认超时（复测实测 12-15s），宿主 6s 预算已放弃 → 前两轮对话必无记忆。现在云腿「未证明健康」阶段（本进程尚无一次成功）的试探只给短预算（默认 2s，`AIDUMEI_CLOUD_PROBE_BUDGET_SEC` 可调）：预算内没回来按失败记账、本请求**就地落本地腿**（本地腿 p50≈0.35s）；探针若迟到，其结果经回调记账，下一个请求受益。云腿成功一次后行为与 v20.2 原语义逐字相同（零包装零开销）。
- **验收**（涉及文件：`ducky/engine.py` / `ducky/gear.py` / `manifest.json` / `pyproject.toml` / `tests/test_f051_cold_start_probe.py`）：慢云腿（10s 替身）场景本请求 <5s 返回且走本地腿；proven 云腿路径不包预算（负向对照）；探针执行器进程级共享+测试隔离刷净（防邻接用例排队串扰）；体量语义：不新增组件/依赖/常驻线程，备胎模型加载时机提前只在云端不健康时发生。
- **版本**：包 `0.5.1`，Tag/Release f0.5.1（小仓）；大仓版本号不动（公开面保持 f0.5，本补丁随下个公开版本合并——沿用 v20.3.4 双轨先例）。

## v0.5.0 (对外 f0.5 · 外部实锤四修 · 2026-10-21)

> **用例总数 4229 → 4250**（本机 `--collect-only` 收集实测；通过结果以精确提交的运行回执为准）。

> **四项全部来自外部实测报告与用户 issue，逐条独立坐实后修复，零假指控。**

- **Windows import 守卫（issue #31 + Z指导复测 6.1）**：`ducky/mutation_journal.py` 顶层裸 `import fcntl` 是全仓唯一漏配点——`import ducky` 在 Windows 上直接 ModuleNotFoundError，连 Fork 审计方都因它跑不了全量测试。改为 try/except ImportError 降级（与 llm_client.py 同款范式），文件锁降级为进程内锁并 WARNING 声明「Windows 不跨进程」。新增 AST 守卫 `test_f05_posix_import_guard.py` 盲扫顶层裸 POSIX import（负向对照 6 形态齐备）。
- **载体身份线接通（fork 审计 F05）**：插件接了 `turn_author` 但宿主不传时，空串曾冒充「已证实是真人」。现在插件显式申报 `_origin_author_status`（known/unknown/empty）；服务端对 unknown 写入在 sidecar 落 `author_unknown` 注记 + WARNING 可观测——**不擅自降权**（单用户桌面场景宿主一直不传，错降权会误伤全部存量写入；诚实标注 ≠ 猜测惩罚）。
- **降级表达复位（fork 审计 F06）**：服务端三态裁决（found/not_found/degraded）在 Hermes 插件被吞——`recall_verdict=degraded`（灯坏了）被翻译成 "No relevant memories found."（馆里没这本书）。现在 `_search` 工具响应与 prefetch 上下文都把降级连同组件明细如实透出（负向对照：真 not_found 仍是原文案）。
- **欠账重放指数退避（Z指导复测 6.2）**：一条坏账曾在 2 秒内被重试 200 次（约 100 次/秒），无退避无熔断。`pending_embeddings` 补 `replay_attempts`/`next_retry_at` 两列（additive，守卫总账已登记），失败 1s→2s→4s…封顶 60s；超 8 次隔离待人工裁决（`next_retry_at=9999-12-31`，复用修复语义不新增状态机）；/health 补 `quarantined` 与 `not_due_backoff` 两个可见面。`AIDUMEI_REPLAY_BACKOFF=0` 可关（演练场景逐轮必试），默认开。
- **取模脚本重跑核对（复测 6.3）**：本仓 `scripts/fetch_local_embed_model.py` 清单驱动版（v20.4 P1-9）结构与 fork 的 trees 钉死不同源，lab 实跑核对见 Release 回执。
- **版本对齐**：包版本 `0.5.0`（`pyproject.toml` / `manifest.json` 同步），对外 f0.5 入 `ducky/version.py` LINEAGE；2026-10-21 经维护者授权推大仓，`PUBLIC_RELEASE_VERSION` 同步翻牌升至 f0.5（公开正式版）。本轮涉及实现文件：`ducky/mutation_journal.py` / `ducky/dual_index.py` / `ducky/hot/add.py` / `integrations/hermes-plugin/aidumem/__init__.py`；新增守卫 `tests/test_f05_posix_import_guard.py` 与回归 `tests/test_f05_carrier_and_backoff.py`；既有守卫账面同步：`tests/test_v20_1_1_source_guards.py`（f-string/迁移总账登记退避两列）、`tests/test_v20_2_4_audit_remediation.py`（mkdtemp 基线 62→63）。
- **版本**：包 `0.5.0`（PEP 440），对外 f0.5；Tag/Release 待停点授权。


## [载体接入] Codex CLI 原生 hook 三线接通（2026-10-17）

> **性质：新增 Codex CLI（≥ 0.163）载体接入与文档，不改 aiduMEI 自身版本号、不打 tag、不发 release。** 不动服务端契约 / Qdrant schema / 决策模型 / 记忆数据，改动全部落在 `integrations/codex/`、aiduCAT 宿主配置与文档。Codex CLI 0.163 起原生支持 lifecycle hooks，事件模型与 Claude Code 对齐（`UserPromptSubmit` 读线 / `Stop` 写线 / `SessionEnd` 萃取线），因此三线架构原样复用——无需轮询会话库、无需解析 transcript。

- **三线真源入仓** `integrations/codex/` 三件：`aidumem-codex-inject.sh`（读线，`/api/core-memory` + `/search`）/ `aidumem-codex-ingest.sh`（写线，`/add`）/ `aidumem-codex-distill.sh`（萃取线薄适配层，复用久经生产验证的真源 `integrations/aidumem-distill.sh`，不重写萃取逻辑）。身份解析优先级与 Hermes / cc 版逐行同源，新增环境变量一律走 `AIDUMEI_CODEX_*` 前缀（`AIDUMEI_CODEX_SESSION_PREFIX` / `AIDUMEI_CODEX_SPOOL_DIR`），不碰 `AIDUMEM_*` 冻结集。
- **写线原话走 spool 配对（不走 transcript）**：Codex 官方明确声明 `transcript_path`「不是稳定接口、格式可能随版本变」，依赖它会重蹈「字段一变形就静默返回空」的覆辙。改为读线暂存 prompt、写线按 `turn_id` 取回（`AIDUMEI_CODEX_SPOOL_DIR`），transcript 仅作 spool 缺失时的尽力兜底，格式完全自控。
- **SessionEnd 萃取线后台化**：Codex 的 SessionEnd 超时上限 3s 且**始终同步**（`async:true` 无效），萃取真源内部 setsid 后台化、本层 <100ms 返回，提炼在后台完成，不阻塞宿主退出。
- **hook 信任门槛（最大静默失败源）**：Codex 非 managed hook 必须在 TUI `/hooks` 审阅并 trust 才运行，未信任时**静默不执行**——探针全绿但记忆不进。无头场景（aiduCAT bridge / CI / cron）没有 TUI，须由宿主在 `codex exec` 传 `--dangerously-bypass-hook-trust`；实测该开关写进 `config.toml` **不生效**，只有 CLI flag 有效（0.163.0）。
- **aiduCAT 宿主侧适配**：`profile-schema.ts` 新增 `codex.bypassHookTrust`，`argv.ts` 据此自动追加 `--dangerously-bypass-hook-trust`，`adapter.ts` / `agent-runtime.ts` 贯通，`codex-argv.test.ts` 补 2 条回归；tsc 干净、单测通过、`pnpm build` 完成。profile 里设 `codex.bypassHookTrust=true` 即可，无需手改 argv。
- **本机接线与端到端验收**：`/data/home/.codex/hooks.json` 挂载三线，并修复此前损坏的 `[mcp_servers.aidumei]`（改用 venv python + `mcp_server.py` + env token/user）。实测记忆沉淀带 `metadata._origin_session_id=codex-*`，萃取线 distill 日志 `source` 计数命中（session-id 逐字一致），仅因 turn 数未达阈值而跳过——符合预期，非失败。
- **文档**：新增 `integrations/codex/README.md`（安装 / 与 cc 版差异 / 验收 / 回滚），`integrations/INTEGRATION_GUIDE.md` 补「接入 Codex CLI」段与 Codex 回滚块，`README.md` 接入面表与三线对照表补 Codex CLI 行。

## v0.4.0.post2（对外 f0.4++ · 2026-10-16）

用例总数 4215 → 4229（2026-10-16 `pytest --collect-only`；新增 12 条 cc 适配回归在 tests/test_f04pp_cc_adaptation.py，另 2 条 cc 身份兜底回归在 tests/test_v19_4_2_identity_env_fallback.py）；这是收集数，通过结果以精确提交的运行回执为准，记录在 Release 说明。

本版是 cc（Claude Code）载体适配收口版：宿主从 Hermes 迁到 Claude Code 后，第一用户实机自检暴露的记忆回路缺口全部根因级修复，不更换模型与决策配置、不动 mem0 基座与向量库 schema、不做记忆数据迁移。新增回归均退回旧代码做过负向对照。2026-10-17 经维护者授权推大仓、打公开 Tag/Release，f0.4++ 由内部候选翻转为公开正式版（PUBLIC_RELEASE_VERSION 同步升至 f0.4++）。

- cc 萃取线接通（根因修复）：写线 integrations/claude-code/aidumem-cc-ingest.sh 沉淀 /add 补 `_origin_session_id`（`cc-` 前缀口径），SessionEnd 适配层 integrations/claude-code/aidumem-cc-distill.sh 从误调 `/session/start`（导致同一会话反复「Session 创建」、提炼从未发生）改为复用久经生产验证的真源 integrations/aidumem-distill.sh（两步走：/session/distill 只提炼 → /add 落库，继承幂等键、后台化与日志轮转）。此前 cc 写线不传 session_id，verbatim_turns 里 1387 条历史原文 session_id 全空，distill_session 永远圈不到来源——cc 会话精华自上线起从未产生（静默失败铁律的活案例）。实测端到端：3 轮原文 → SessionEnd → 提炼 queued job → 精华可召回（metadata `session_id=distill:cc-*`），且写线/萃取线口径由同一条断言钉死逐字一致。
- Stop 写线注入加固：原实现用 `r'''$INPUT'''` 把 hook payload 拼进 python heredoc，transcript 含三引号即破语法（写线静默失败）。改为环境变量传递；毒样本（三引号/双引号/反斜杠/`${}`/`$()`/大括号）逐字节完整到达 /add 有回归钉死（tests/test_f04pp_cc_adaptation.py）。
- journal 遗留收养工具 scripts/adopt_mutation_journal.py：宿主间整体迁移 data/ 后 mutation_journal.sqlite3 属「遗留库」，服务启动 fail-closed 报 `journal_legacy_adoption_required`（本侧 2026-10-16 09:39 连续 3 次启动失败实证，当时以一次性手工收养救火——不可复现、无回执、绕过了写入者停止核验）。工具将收养工程化：活体 API 守卫 + `.api-process.lock` 互斥 + 只读深度核验（quick_check/schema/状态集合/防重复收养）+ 幂等跳过 + JSON 回执；历史记录逐字节保留，收养后深度完整性核验 ok。负向对照：未收养遗留库仍拒绝启动、活体服务拒绝收养。
- 守护脚本 scripts/aidumei_watchdog.sh：qdrant 容器与 API /health 探活（crontab 每分钟一跳），容器不在即 `docker start`、进程不在即拉起（cd 铁律经 start-aidumei.sh），探活超时给足 5s 防预热期误判；拉起后 30s 复核、进程在但连续 5 跳未愈升级显著告警，绝不盲杀；每次处置写 logs/watchdog.log 留痕，正常心跳零输出防日志膨胀。
- 注入读线误熔断修复：integrations/claude-code/aidumem-cc-inject.sh 探活超时 0.3s → 1s（2026-10-16 19:10 服务高峰期写向量时 0.3s 探活误超时触发熔断实证；1s 仍远小于宿主 hook 8s 上限），相关性检索 query 改环境变量传递（原 shell 字符串拼进 `-d '{"query":"$PROMPT"}'`，prompt 含双引号即破 JSON）。
- 本地嵌入备胎就位：安装 fastembed（local-embed extra）并部署 BAAI/bge-small-zh-v1.5 模型（512 维 · 91MB · 离线加载与 512 维嵌入实测通过），dual_index_local 欠账重放循环报错消除；scripts/local_embed_model_sha256.json 的 files_metadata.json 条目按清单自带 unverified 机制降级——该文件是 huggingface_hub 自动生成的缓存元数据，随 hub 版本漂移而非模型内容变化（新环境取模期望 6a13b7… 实得 b48cf7…），模型本体 5 blobs + refs/main + trees 共 7 项逐字节 sha256 背书、revision 号一致，钉死元数据哈希会把换了 hub 版本的新部署全部误卡。
- 一键体检脚本 scripts/selfcheck_cc.py：把本轮全面自检固化（API 健康/版本对齐/Qdrant 各 collection 点数与 restart 策略/journal 证据链/hooks 三线挂载与语义/守护 crontab/fastembed/磁盘与数据规模），`--json` 机读、红项非 0 退出；改造前基线红 3 黄 2 全部如实报出，修复后逐项转绿。
- cc hook 真源入仓 integrations/claude-code/ 三件（aidumem-cc-inject.sh 读线 / aidumem-cc-ingest.sh 写线 / aidumem-cc-distill.sh 萃取线适配层）：宿主 ~/.claude/hooks/ 是拷贝部署（钩子是拷贝不是软链的历史教训），入仓后「仓库即真源」，升级重部署可用 scripts/check_hook_deployment.py 同款思路核对。
- 版本三方对齐：SERVICE_VERSION 0.4.0.post2（pyproject.toml / manifest.json 同步），FULL_VERSION f0.4++ 入 LINEAGE 谱系，PUBLIC_RELEASE_VERSION 升至 f0.4++（公开正式版）；部署时 .env 的 AIDUMEI_BUILD_SHA 写入本轮精确提交——此前运行的 dff08f3（2026-10-05）落后仓库 HEAD 三个 Release，/health 溯源字段与真实代码脱节。

## v0.4.0.post1（对外 f0.4+ · 2026-10-14）

用例总数 4156 → 4215（2026-10-14 `pytest --collect-only`；行为 3585、脚本/钩子 484、守卫 146）；这是收集数，通过结果以精确提交的运行回执为准，记录在 Release 说明。

本版只修 f0.4 上线后真实使用暴露的问题，不更换模型与决策配置。新增回归均退回旧代码做过负向对照。

- 供应商拒答不再锁死记忆域：2026-10-14 生产上一轮对话在抽取阶段被服务商拒绝（HTTP 451），日志记为 `repair_required`，随后同域新写入全部 409，同样的事 10-10 也发生过。mem0 的抽取错误发生在任何写入之前（`tests/test_f04p_prewrite_extraction.py` 用已安装 mem0 源码的调用顺序守卫钉住，并以故意前移写入的副本做负向对照），因此只对 `mem0_add` 上 mem0 自己的抽取 `LLMError` 记 `not_applied`（`provider_rejected_before_write`），作用域保持可写；确定性 `infer=False` 写入恢复工作（f0.4 的日志曾把这次尝试当作 SDK 已动手，导致降级被拒）。真实 mem0 + OpenAI SDK + 路由的端到端回归中，旧代码复现了 409。
- 内容拒答（451 或服务商内容策略码）不计入 LLM 熔断，回执为 `skipped_llm_content_rejected` 并附人话说明；503 等服务故障照旧计入，作为区分对照。
- 精华线适配 Hermes v0.22：宿主每轮触发 `on_session_end`，钩子改为后台作业并立即返回 `{}`，同会话 flock 互斥（无 flock 时由服务端幂等键兜底），诊断写入带时间戳的持久日志。服务端按新增来源节流（`AIDUMEI_DISTILL_MIN_NEW_SOURCES` 默认 6，`AIDUMEI_DISTILL_MIN_INTERVAL_SEC` 默认 7200），只提炼尚未覆盖的新段；`force` 用于 `on_session_finalize` / `on_session_reset`（后者以 `extra.old_session_id` 定位被结束的会话）。生产此前 79 个会话产生 280 条精华，同一程最多被重提炼 9 次。
- 新增 `POST /session/distill/prune`：默认只列出「来源被同会话更新一代完全覆盖」的旧精华；`apply=true` 走与 `/delete` 相同的级联和 WAL，枚举不完整时拒绝执行；按 delete 权限授权，路由普查已登记。
- 定时与子代理会话（钩子 payload 的 `platform`、插件 `initialize` 的 `agent_context` 为 `cron`/`subagent`）默认不写记忆、不提炼，读取不受影响；`AIDUMEI_SKIP_PLATFORMS` 可改，置空即恢复写入。插件对宿主的 `flush` 上下文始终不写，与 Hermes MemoryProvider 契约一致。
- 监控：`scripts/e2e_smoke.py` 的 `/add`、flush 与清理补齐 `caller_user_id`（f0.4 起该冒烟每小时 403）；`scripts/health_check.py` 输出带时间戳，可选 `AIDUMEI_ALERT_COMMAND` 在正常与异常之间切换时执行一次（同状态 6 小时抑制，非法配置回退默认），告警命令失败不改变巡检结论；写线失败另记 `aidumem-ingest.log`。
- `scripts/check_hook_deployment.py` 识别 finalize/reset 事件，并修正解析：hooks 下同级的其他事件不再被算作上一个事件的命令（旧解析会把无关脚本记到萃取线名下）。
- 文档：接入指南与 `config.yaml.snippet` 写明 v0.22 钩子语义（逐轮 end、finalize/reset 边界、30 秒回调上限、钩子是拷贝）、注册三事件与 25 秒超时；`.env.example` 与环境变量注册表补齐新变量。包版本采用 PEP 440 的 `0.4.0.post1`（品牌版本的 `+` 不进包版本，避免 Release 附件名把 `+` 改成 `.`）。

升级与回退见 [f0.4 运维说明](docs/F04_UPGRADE.md) 的 f0.4+ 一节。

---

> 📚 **更早版本（aiduMEM 白皮书时代 ~ v0.3.0，共 85 个章节）**：已整体迁至 [docs/CHANGELOG-archive-v9-v03.md](docs/CHANGELOG-archive-v9-v03.md)，内容零删改——旧品牌名 aiduMEM / duMem 的全部历史记载都在归档里，只增不改的传统由该文件延续。
