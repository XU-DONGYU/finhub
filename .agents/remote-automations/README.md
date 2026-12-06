# Antigravity Remote Agents Cloud Automations (`XU-DONGYU/finhub`)

本目录定义 **FinHub 6-Agent 协作闭环** 中 3 个由 **Antigravity Remote Agents** 云端托管运行的定时自动化任务（替代原 Windows 本地 Sidecar）。所有任务均在 Google 托管的隔离 Linux 云端容器内无状态运行，不依赖本地电脑开机或本地磁盘工作区。

---

## 1. Remote Project 前置配置

1. **创建或打开 Remote Project**：
   - 在 **Antigravity App**（Runtime 选 `Remote`）或 Web 端 `https://antigravity.google.com` 新建 Remote 项目。
   - **Resources → GitHub Repositories**：关联仓库 `XU-DONGYU/finhub`。
   - 新对话启动时会自动执行仓库根目录的 `.agents/environment.json`（调用 `.agents/scripts/remote_env_setup.sh` 安装 `finhub[dev]`、确认/安装 `gh` CLI 并配置默认 Git 提交身份）。
2. **权限预设**：
   - 建议在 Remote Project 的权限配置中选择 **`Always proceed (Turbo)`**（云端隔离容器内免交互放行 `gh` / `git` / `pytest` / `ssh` 命令）。
3. **环境变量（Project Settings → Environment → Environment variables）**：
   | 变量名 | 用途 | 备注 |
   |---|---|---|
   | `GH_TOKEN` | GitHub CLI (`gh`) 与 `git push` 鉴权 | 需具备 `XU-DONGYU/finhub` 的 `repo` 与 `workflow` 权限 |
   | `FINHUB_TELEMETRY_HOST` | 生产主机连接目标 | `root@139.224.231.53` |
   | `FINHUB_TELEMETRY_HOST_KEY` | 生产主机 SSH Ed25519 公钥指纹 | 格式：`139.224.231.53 ssh-ed25519 AAAA...` |
   | `FINHUB_TELEMETRY_SSH_KEY_B64` | 单行 Base64 编码的只读遥测私钥 | 服务端 `authorized_keys` 已通过 `ForceCommand` + `restrict` 锁死只读 `collect_telemetry.py` |

> **Architect 状态持久化**：周报连续休眠计数 `ARCHITECT_SLEEP_STREAK` 与 `ARCHITECT_LAST_RUN` 保存在 GitHub Repository Variables 中，由 `.agents/scripts/architect_sleep_state.py` 读写，确保云端无状态容器跨次运行不丢失计数。

---

## 2. 3 个云端定时自动化规格（Automations）

> **快速创建**：在已关联 `XU-DONGYU/finhub` 的 Remote 对话中，可直接使用 `/automation` 并让代理读取本节逐条创建；或在 **Automations** 面板手动新建以下 3 项（每项创建后请先点击一次 **Run Now** 验证并在面板打开开关）。

---

### Automation 1：`Finhub PM, Architect & Security Poll`
- **Schedule (Cron)**：`CRON_TZ=Asia/Shanghai 0 * * * *`（每小时整点）
- **Recommended Model**：`Flash`（或 `Pro`）
- **Prompt**：

```text
Run the hourly reactive triage, architecture gate, and PR audit loop for XU-DONGYU/finhub in this Antigravity Remote environment.
First run `unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy`, ensure `origin/main` is fetched (`git fetch origin && git checkout -B main origin/main`), and verify `gh auth status` works via `GH_TOKEN`. Never edit `src/`, `tests/`, `.github/`, or `AGENTS.md` directly.

1) PM Role — Triage open `user-feedback` issues:
- List open issues: `gh issue list -R XU-DONGYU/finhub --label user-feedback --state open --json number,title,body,comments`.
- All `user-feedback` issues MUST be triaged by PM first (never add `ready-for-dev` directly onto a `user-feedback` issue).
- For each open `user-feedback` issue, read `.agents/prompts/pm.md` and verify the real implementation read-only in `src/finhub/` and `tests/`.
  - Case A (not an issue / already implemented with test evidence / duplicate / invalid): post a verification comment citing exact `src/finhub/...` and `tests/...::test_...` (or `docs/product/...`) evidence and close the issue (`gh issue close`). If "already implemented" lacks test evidence, do NOT close; route to Case B to open a test-gap issue.
  - Case B (valid issue needing changes):
    - For localized fixes or small enhancements: draft a concise issue body (<=5 ACs, each mapped to `tests/...::test_...` or `人工：...`, plus `## 回归影响面` and `## 测试清单` if cross-layer), validate it with `PYTHONPATH=src python3 -c "import sys; from finhub.pm.issue_lint import lint_issue_body; r = lint_issue_body(sys.stdin.read()); assert r.ok, r.reason"` BEFORE creating, then create a separate issue referencing `来源反馈：#<vu_id>` with label `ready-for-dev`.
    - For new subsystems, cross-layer refactors, schema/DB changes, or public API contract changes: create a separate issue labeled `needs-arch` (NOT `ready-for-dev`).
    - If `docs/product/` needs updating, create a new branch off `origin/main` (e.g. `docs/pm-triage-<id>`), edit docs, run `python3 -m pytest -q tests/test_pm_docs_contract.py tests/test_docs_evidence.py`, commit, push, and open a PR (`gh pr create`) with `Closes #<vu_id>` if docs alone resolve it.
    - Comment on the original `user-feedback` issue linking the new issue/PR and immediately close the original `user-feedback` issue.

2) Architect Reactive Role — Design `needs-arch` issues & review major open PRs:
- 2a) List open `needs-arch` issues: `gh issue list -R XU-DONGYU/finhub --label needs-arch --state open --json number,title,body,comments`. For each, read `.agents/prompts/architect.md`, inspect the codebase read-only, post a concrete design comment (module boundaries, interface/data-flow contract, allowed breaking changes, sequential subtasks, and objective test ACs), open a `docs/technical/` PR off `origin/main` if top-level architecture docs need updating, and hand off to Dev via `gh issue edit <num> -R XU-DONGYU/finhub --remove-label needs-arch --add-label ready-for-dev`.
- 2b) List open PRs: `gh pr list -R XU-DONGYU/finhub --state open --json number,title,headRefName,labels,comments`. For any PR labeled `rfc` or touching cross-layer architecture / `docs/technical/ARCHITECTURE.md` / multiple top-level packages that does NOT yet have a `<!-- [ARCH-REVIEW] -->` comment: inspect `gh pr diff <num> -R XU-DONGYU/finhub`, verify `api -> services -> core -> parsing/sources -> db` layering and `src/finhub/backtest5m/` isolation, and post a structured comment starting with `<!-- [ARCH-REVIEW] -->`. If changes are required (and PR lacks `needs-human-decision` and does not touch `.github/`/`AGENTS.md`/`pyproject.toml`), dispatch `gh workflow run agent-dev-rework.yml -R XU-DONGYU/finhub -f pr_number=<num>`.

3) Security Role — Audit unreviewed open PRs:
- List open PRs (`gh pr list -R XU-DONGYU/finhub --state open --json number,title,headRefName,comments`). Skip any PR that already has a `<!-- [SEC-AUDIT] -->` comment.
- For each unreviewed open PR, follow `.agents/prompts/security.md`, inspect `gh pr diff <num> -R XU-DONGYU/finhub`, and post a concise (<10 lines) audit comment starting with `<!-- [SEC-AUDIT] -->`.
- If risk is Critical or High (and PR lacks `needs-human-decision` and does not touch `.github/`/`AGENTS.md`/`pyproject.toml`), dispatch `gh workflow run agent-dev-rework.yml -R XU-DONGYU/finhub -f pr_number=<num>`.

4) Output a concise summary of all actions taken (or confirm everything is up to date if no action was needed).
```

---

### Automation 2：`Finhub PM Proactive Review`
- **Schedule (Cron)**：`CRON_TZ=Asia/Shanghai 0 10 * * *`（每天北京时间 10:00）
- **Recommended Model**：`Pro`（或 `Flash`）
- **Prompt**：

```text
Perform the daily proactive PM review for XU-DONGYU/finhub in this Antigravity Remote environment.
First run `unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy` and sync cleanly to `origin/main` (`git fetch origin && git checkout -B main origin/main`). Never modify `src/`, `tests/`, `.github/`, or `AGENTS.md`.

1) Check queue & reconcile product docs:
- List open `ready-for-dev` issues (`gh issue list -R XU-DONGYU/finhub --label ready-for-dev --state open --json number,title`) and recent merged PRs (`gh pr list -R XU-DONGYU/finhub --state merged --limit 15 --json number,title`).
- Reconcile `docs/product/ROADMAP.md`, `docs/product/BACKLOG.md`, and `docs/product/NORTH_STAR.md` if any merged PRs / closed issues are out of sync. Use UTC + HKT timestamps and live `gh issue list` commands (never hardcode `open=0`).

2) Check queue saturation:
- If there are already 3 or more open `ready-for-dev` issues and no doc reconciliation PR was needed, reply briefly that the queue is full and stop.

3) Proactive Stage B planning:
- Read `.agents/prompts/pm.md`, `docs/product/NORTH_STAR.md` (active `Stage B`), `docs/product/PRD.md`, `docs/product/ROADMAP.md`, `docs/product/BACKLOG.md`, and `docs/product/USER_GUIDE.md`.
- List all open issues (`gh issue list -R XU-DONGYU/finhub --state open --json number,title,labels`) to avoid duplicates, and inspect relevant `src/finhub/` and `tests/` files read-only.
- Prioritize remaining `Stage B` items in `NORTH_STAR.md` (strictly forbidden to start `Stage C` without human approval).
- Propose 1–2 high-value, non-duplicate atomic issues citing exact file paths/symbols and existing/gap tests:
  - Localized items -> validate issue body with `PYTHONPATH=src python3 -c "import sys; from finhub.pm.issue_lint import lint_issue_body; r = lint_issue_body(sys.stdin.read()); assert r.ok, r.reason"` BEFORE creating, then label `ready-for-dev`.
  - Cross-layer / new-subsystem / schema / public-API items -> label `needs-arch` (NEVER bypass the Architect gate).
- Update `docs/product/ROADMAP.md` / `BACKLOG.md` on a dedicated branch off `origin/main` (e.g. `docs/pm-proactive-$(date -u +%Y%m%d)`), run `python3 -m pytest -q tests/test_pm_docs_contract.py tests/test_docs_evidence.py`, commit, push, and open a PR (`gh pr create`).

4) Summarize all created issues/PRs or doc updates cleanly.
```

---

### Automation 3：`Finhub Chief Architect RFC Review`
- **Schedule (Cron)**：`CRON_TZ=Asia/Shanghai 0 11 * * 1`（每周一北京时间 11:00）
- **Recommended Model**：`Pro`
- **Prompt**：

```text
Perform the weekly Chief Software Architect global RFC review for XU-DONGYU/finhub in this Antigravity Remote environment.
First run `unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy` and sync cleanly to `origin/main` (`git fetch origin && git checkout -B main origin/main`). Never edit `src/`, `tests/`, `.github/`, or `AGENTS.md`.

1) Check open Architect queues:
- Check `gh issue list -R XU-DONGYU/finhub --label rfc --state open --json number,title` and `gh issue list -R XU-DONGYU/finhub --label needs-arch --state open --json number,title`.
- If there are already 2 or more combined open items, run `python3 .agents/scripts/architect_sleep_state.py record --outcome queue-full --detail "open>=2"` and output `NO_HIGH_IMPACT_PROPOSAL`.

2) Collect read-only production telemetry, sleep streak, and global context:
- Read previous consecutive sleep streak: `python3 .agents/scripts/architect_sleep_state.py get --json`.
- Read `docs/product/NORTH_STAR.md` and count open Stage B work / high-priority blockers (`gh issue list -R XU-DONGYU/finhub --state open --json number,title,labels`).
- Collect production + benchmark + strategic-shift telemetry via `bash .agents/scripts/fetch_prod_telemetry.sh --sleep-streak <STREAK> --stage-b-open-work <OPEN_STAGE_B> --high-blockers <HIGH_BLOCKERS>` (automatically connects over restricted read-only SSH when `FINHUB_TELEMETRY_SSH_KEY_B64` is configured, or falls back to offline telemetry).
- Read `.agents/prompts/architect.md`, `docs/technical/ARCHITECTURE.md`, `docs/product/PRD.md`, recent merged PRs (`gh pr list -R XU-DONGYU/finhub --state merged --limit 15 --json number,title`), and inspect `src/finhub/`.

3) Enforce admission & forbidden rules:
- Strictly reject forbidden low-value work (formatting, lint, naming, unused imports, micro-refactors, doc-only tweaks, unneeded dependency upgrades, excessive try-catch).
- Require at least one of the 4 admission thresholds: core capability leap, >30% quantifiable performance breakthrough, critical architectural decoupling, or core UX/IA reshape.

4) Decide outcome (Strategic Shift vs Sleep vs RFC):
- Strategic Shift: ONLY if `strategic_shift.eligible` is `true` in telemetry output (sleep streak >= 2 AND Stage B saturated AND high_blockers == 0), open 1 `## [STRATEGIC-PROPOSAL] <next-stage options>` Issue with labels `rfc` and `needs-human-decision`, run `python3 .agents/scripts/architect_sleep_state.py record --outcome strategic-proposal --detail "#<num>"`, and summarize.
- Sleep: Otherwise if no high-impact proposal qualifies, NEVER pad — run `python3 .agents/scripts/architect_sleep_state.py record --outcome sleep`, and output ONLY `NO_HIGH_IMPACT_PROPOSAL`.
- High-Impact RFC: If one proposal qualifies, create at most 1 GitHub Issue strictly following `## [RFC] <重大优化标题>` (核心痛点、架构方案、2~4 个子任务 Checkbox、客观可测试验收标准) with labels `rfc` and `ready-for-dev` (or `needs-human-decision` if breaking), optionally open a `docs/technical/` PR off `origin/main` (running `python3 -m pytest -q tests/test_pm_docs_contract.py tests/test_docs_evidence.py` first), run `python3 .agents/scripts/architect_sleep_state.py record --outcome rfc --detail "#<num>"`, and summarize.
```
