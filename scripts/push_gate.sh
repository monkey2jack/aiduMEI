#!/usr/bin/env bash
# 推送前闸门 —— 四道关不过就**不推**。
# 立此脚本的原因：我把 `git push` 无条件串在闸门后面跑，闸门报了「硬敏感命中 1 次」
# 我没读退出码，带着命中把提交推进了小仓。铁律 0 写着「任一面命中 → 立即停推」，
# 而我用一条 `&&` 把那句话作废了。纪律靠记性执行，早晚会失效一次 —— 焊成脚本。
set -e
umask 077
TOP=$(git rev-parse --show-toplevel)
# Keep official Git config and helper context unexported, never in test children.
LIVE_GIT_CONFIG_NAMES=()
LIVE_GIT_CONFIG_VALUES=()
while IFS= read -r git_config_var; do
  case "$git_config_var" in
    GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS|GIT_CONFIG_KEY_*|GIT_CONFIG_VALUE_*|MIRASIM_GIT_SESSION|MIRASIM_GIT_HELPER_URL|MIRASIM_GIT_SHARED)
      LIVE_GIT_CONFIG_NAMES+=("$git_config_var")
      LIVE_GIT_CONFIG_VALUES+=("${!git_config_var}")
      unset "$git_config_var" ;;
  esac
done < <(compgen -A variable)
with_live_git_config() (
  for ((i=0; i<${#LIVE_GIT_CONFIG_NAMES[@]}; i++)); do
    export "${LIVE_GIT_CONFIG_NAMES[$i]}=${LIVE_GIT_CONFIG_VALUES[$i]}"
  done
  "$@"
)
GIT_LOCAL_VARS=$(git rev-parse --local-env-vars)
while IFS= read -r git_local_var; do
  [[ -z "$git_local_var" ]] || unset "$git_local_var"
done <<< "$GIT_LOCAL_VARS"
cd "$TOP"
GATE_EVIDENCE_BASE="${AIDUMEI_GATE_EVIDENCE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/aidumei/gates}"
mkdir -p "$GATE_EVIDENCE_BASE"
GATE_TMP=$(mktemp -d "$GATE_EVIDENCE_BASE/run.XXXXXXXX")
SCAN_WORDLIST="${AIDUMEI_SCAN_WORDLIST:-$HOME/.config/aidumei/f02_full_scan_words.txt}"
SCAN_PUBLIC_WORDLIST="${AIDUMEI_SCAN_PUBLIC_WORDLIST:-$HOME/.config/aidumei/f02_public_identifiers.txt}"
SCAN_REVIEWED_PUBLIC="${AIDUMEI_SCAN_REVIEWED_PUBLIC:-$HOME/.config/aidumei/f02_reviewed_public_lines.txt}"
unset ALL_PROXY all_proxy http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
# v20.3.2 正式版（用户审计 C）：解释器不许写死 `.venv/`。生产是 `venv/`（无点），
# 这条闸门在生产从来跑不起来 —— 而 acceptance_check.sh 里早有正确的探测链，
# 本文件没用上（「惯用法存在不等于被一致套用」）。现在同一条链。
PY="${AIDUMEM_PYTHON:-}"
if [[ -z "${PY}" ]]; then
  for cand in ./.venv/bin/python ./venv/bin/python; do
    if [[ -x "${cand}" ]]; then PY="${cand}"; break; fi
  done
fi
if [[ -z "${PY}" ]]; then
  for cand in python3 python3.12 python3.11 python3.10; do
    if command -v "${cand}" >/dev/null 2>&1 && "${cand}" -c "import pytest" >/dev/null 2>&1; then
      PY="${cand}"; break
    fi
  done
fi
[[ -n "${PY}" ]] || { echo "🛑 [停推] 找不到带 pytest 的解释器（设 AIDUMEM_PYTHON）"; exit 1; }
fail() { echo "🛑 [停推] $1"; exit 1; }
finish_gate() {
  gate_exit=$?
  trap - EXIT
  if "$PY" scripts/gate_receipt.py finish "$TOP" "$GATE_TMP" \
    --exit-code "$gate_exit" --skipped "${GATE_SKIPPED:-}"; then
    receipt_exit=0
  else
    receipt_exit=$?
  fi
  echo "  门禁原始日志与自动回执：$GATE_TMP"
  if [[ "$gate_exit" -ne 0 ]]; then exit "$gate_exit"; fi
  exit "$receipt_exit"
}
trap finish_gate EXIT
"$PY" scripts/gate_receipt.py begin "$TOP" "$GATE_TMP"
# Verify the actual destination before expensive tests; no SHA/HEAD override.
DELIVERY_SHA=$(with_live_git_config "$PY" scripts/delivery_scope.py \
  --remote "${AIDUMEI_GATE_REMOTE:-origin}" --branch "${AIDUMEI_GATE_BRANCH:-main}" \
  --receipt "$GATE_TMP/delivery-scope.json") || fail "Delivery range is unverifiable"
gate_step() {
  step_name=$1
  shift
  "$PY" scripts/gate_receipt.py step "$TOP" "$GATE_TMP" --name "$step_name" -- "$@"
}

# v20.4.0（三方审计 P0-3 · 动态审计 🔴-3）：门禁结论必须带解释器口径 ——
# 「四道关全过」在换一个解释器后就不成立，不写清在哪个环境过的，
# 结论就是不可复现的。每次跑先自报家门。
echo "  ── 门禁口径：PY=${PY} ($("$PY" -c 'import sys; print(sys.version.split()[0], "@", sys.prefix)')) ──"
echo "     可选轴：$("$PY" - <<'EOF'
mods = ["ruff", "mcp", "fastembed", "nltk", "regex"]
present = []
for m in mods:
    try:
        __import__(m); present.append(m)
    except Exception:
        pass
print("+".join(present) if present else "无")
EOF
)"

gate_step tests "$PY" -m pytest tests/ -q --junitxml="$GATE_TMP/tests.xml" || fail "测试关未过（私有日志已保留）"

# v20.2.5：静态关。只拦**真缺陷类** —— F821 未定义名（运行时 NameError，
# 本版就抓到一条被 except 吞了很久的）、F811 重复定义。
# v20.4.0-alpha（P2-14）：F841「算了不用」24 处存量已清零（此前走登记制是因为
# 存量混着无害残留，一次全拦会逼人绕过整道关 —— 那个前提已不存在），
# W/UP015 空白与冗余 open mode 卫生同批清零；四类一并进门禁，与
# pyproject.toml [tool.ruff.lint] select 保持一致。
# v20.4.1：F401（未使用导入，存量 176 处）与 F541（无占位符 f-string，12 处）
# 清零后入门禁；兼容门面的故意 re-export 走 `# noqa: F401` / `__all__` 登记，
# 不在误删射程内。
if "$PY" -c "import ruff" >/dev/null 2>&1; then
  gate_step static "$PY" -m ruff check ducky/ api_server.py mcp_server.py scripts/ conftest.py tests/ \
      --select F821,F811,F841,F401,F541,W,UP015 --output-format concise \
      || fail "静态关未过（F821/F811/F841/F401/F541/W/UP015 全清零后入门禁；私有日志已保留）"
  echo "  ✅ 静态关：F821/F811/F841/F401/F541/W/UP015 零命中"
else
  # 生产 venv 不装 lint 工具。**显式 SKIP 并计入**，不许静默当过（那就是假绿灯），
  # 也不许假红（那会逼人绕过整道关）。开发机推送前必须装 ruff。
  echo "  ⚪ 静态关：SKIP（本解释器无 ruff；此关由开发机推送前承担）"
  GATE_SKIPPED="${GATE_SKIPPED:-}static "
  echo "ruff unavailable" > "$GATE_TMP/ruff.log"
  "$PY" scripts/gate_receipt.py record "$TOP" "$GATE_TMP" --name static --exit-code 0 --skipped ruff_unavailable
fi
echo "  ✅ 测试关：$(tail -1 "$GATE_TMP/tests.log")"

gate_step compile "$PY" -m compileall -q ducky api_server.py mcp_server.py mem0_sync.py tests scripts benchmarks \
  || fail "编译关未过"
echo "  ✅ 编译关：0 语法错误"

# f0.6+++（WP1）：第五关——真实使用回归集 v3（零 token、本地、<60 秒、逐类不降）。
gate_step goldenset env AIDUMEI_MEMORY_KERNEL=mem0 "$PY" -m benchmarks.regression \
  --baseline benchmarks/regression_v3_baseline.json \
  || fail "回归集关未过（v3 某类得分低于基线；私有日志已保留）"
# f0.7 P2-1（外审 qwen F-3 / ds A-08）：生产内核是 native——门禁必须按 native 再跑一遍、对 native 基线。
gate_step goldenset_native env AIDUMEI_MEMORY_KERNEL=native "$PY" -m benchmarks.regression \
  --baseline benchmarks/regression_v3_baseline_native.json \
  || fail "回归集关（native）未过（v3 某类得分低于 native 基线；私有日志已保留）"
echo "  ✅ 回归集关：v3 逐类不降（mem0 + native）"


# bash 3.2（macOS 自带 /bin/bash）没有 mapfile/readarray 内建 —— 用 while read 装数组，两边都跑得通。
files=()
while IFS= read -r _f; do [[ -n "${_f}" ]] && files+=("${_f}"); done < <({ git ls-files; git ls-files --others --exclude-standard; } | sort -u)
txt=(); for f in "${files[@]}"; do
  case "$f" in *.png|*.jpg|*.jpeg|*.gif|*.ico|*.webp|*.woff|*.woff2|*.ttf|*.gz|*.zip|*.pyc);;
  *) [[ -f "$f" ]] && txt+=("$f");; esac
done
AIDUMEI_SCAN_WORDLIST="$SCAN_WORDLIST" AIDUMEI_SCAN_PUBLIC_WORDLIST="$SCAN_PUBLIC_WORDLIST" \
  AIDUMEI_SCAN_REVIEWED_PUBLIC="$SCAN_REVIEWED_PUBLIC" \
  gate_step tree-scan "$PY" scripts/release_scan.py --redact-report "${txt[@]}" \
  || fail "脱密关·面①未过：$(grep -E '^总计(基线继承公开标识|逐行复核公开标识|扫描覆盖跳过|硬敏感命中) =' "$GATE_TMP/tree-scan.log" | tr '\n' ' ')"
echo "  ✅ 脱密关面①：$(grep -E '^总计(基线继承公开标识|逐行复核公开标识|扫描覆盖跳过|硬敏感命中) =' "$GATE_TMP/tree-scan.log" | tr '\n' ' ')（射程 ${#txt[@]}）"

# Every message newly delivered to the verified target stays in scope.
git log --format='%B' "$DELIVERY_SHA"..HEAD > "$GATE_TMP/messages.txt" 2>"$GATE_TMP/git-log.log" \
  || fail "Commit message delivery range is unreadable"
if [ -s "$GATE_TMP/messages.txt" ]; then
  AIDUMEI_SCAN_WORDLIST="$SCAN_WORDLIST" AIDUMEI_SCAN_PUBLIC_WORDLIST="$SCAN_PUBLIC_WORDLIST" \
    AIDUMEI_SCAN_REVIEWED_PUBLIC="$SCAN_REVIEWED_PUBLIC" \
    gate_step message-scan "$PY" scripts/release_scan.py --redact-report "$GATE_TMP/messages.txt" \
    || fail "脱密关·面②（提交信息）未过"
  echo "  ✅ 脱密关面②：$(grep -E '^总计(基线继承公开标识|逐行复核公开标识|扫描覆盖跳过|硬敏感命中) =' "$GATE_TMP/message-scan.log" | tr '\n' ' ')"
else
  gate_step message-scan "$PY" -c 'print("No new commit messages in verified range")'
fi
# f0.3：身份面补齐标签 tagger（指着 HEAD 或落在新范围内的附注标签），
# 并启用白名单模式——新提交与新标签的身份只许是项目身份或 GitHub noreply
# （额外项目身份用 AIDUMEI_IDENTITY_ALLOWLIST='Name <email>' 登记）。
# 被推送的每个引用（含其它分支与任意标签）另由 pre-push 钩子逐个扫描。
AIDUMEI_SCAN_WORDLIST="$SCAN_WORDLIST" \
  with_live_git_config gate_step metadata-scan "$PY" scripts/commit_metadata_scan.py --base "$DELIVERY_SHA" --public-base refs/remotes/upstream/main --head HEAD \
  --tags-in-range --require-allowlist --allow-diverged-base \
  || fail "脱密关·面②作者/提交者/标签 tagger 元数据未过（私有日志已保留）"
echo "  ✅ 脱密关面②元数据：$(cat "$GATE_TMP/metadata-scan.log")"
if [[ -n "${GATE_SKIPPED:-}" ]]; then
  echo "  ── 四道关：$(echo "${GATE_SKIPPED}" | wc -w | tr -d ' ') 关 SKIP（${GATE_SKIPPED}），其余全过 ──"
else
  echo "  ── 四道关全过，可以推 ──"
fi

# 2026-11-30 维护方案：恢复 Tests workflow，远端必须为 active。
# 全量本地测试、静态、编译、完整词表扫描及生产实机验收仍是硬闸。
# 查询失败继续按失败处理，不把未知状态冒充已核对。
WF_STATE=$("$PY" - <<'EOF'
import json, os, time, urllib.request
for attempt in range(3):
    try:
        headers = {"Accept": "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(
        "https://api.github.com/repos/monkey2jack/aiduMEI/actions/workflows", headers=headers
        )
        with urllib.request.urlopen(
            request, timeout=15
        ) as r:
            data = json.load(r)
        for wf in data.get("workflows", []):
            if wf.get("path") == ".github/workflows/test.yml":
                print(wf.get("state", "unknown")); break
        else:
            print("missing")
        break
    except Exception:
        if attempt == 2:
            print("unreachable")  # f0.6：重试 3 次仍不通才判 unreachable
        else:
            time.sleep(5)  # GitHub API 间歇抖动不该作废跑满 6 分钟的前四关
EOF
)
# >>> workflow-verdict
echo "$WF_STATE" > "$GATE_TMP/workflow.log"
wf_exit=0
[[ "$WF_STATE" == "active" ]] || wf_exit=1
"$PY" scripts/gate_receipt.py record "$TOP" "$GATE_TMP" --name workflow --exit-code "$wf_exit" \
  || fail "第五道关状态或执行回执未过"
if [[ "${WF_STATE}" != "active" ]]; then
  fail "第五道关未过：Tests workflow 当前状态=${WF_STATE}（本次维护要求 active）；请核对远端状态。"
fi
echo "  ✅ 第五道关：Tests workflow active（本地与实机门禁仍必过）"
# <<< workflow-verdict
