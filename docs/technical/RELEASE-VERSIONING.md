# 自动 SemVer 版本递增（release-version workflow）

> 实现：`src/finhub/ci/release_version.py`
> CLI：`scripts/compute_next_version.py`（只做 `sys.path` 引导，逻辑全在模块里）
> 工作流：`.github/workflows/release-version.yml`（**维护者维护**）
> 测试：`tests/unit/test_release_version.py`、`tests/unit/test_release_workflow_yaml.py`

## 1. 接线状态（先读这一节）

**尚未接线。** 按 `AGENTS.md` §1 与 `.github/CODEOWNERS`，开发 Agent 不得修改
`.github/workflows/`；本轮返工只在 `src/`、`tests/`、`docs/technical/` 与 `scripts/compute_next_version.py`
落地了**可测的实现与回归测试**，生产 workflow 仍是旧的 YAML 内联脚本。因此：

* 本文件与模块测试**不代表生产已修复**；B1–B5 在生产路径仍然存在，直到维护者
  按 §8 接线；
* 旧内联脚本已在本仓库运行：`v1.0.0` 基线 tag 由维护者在合并前手工创建，因此
  首轮得到 `v1.0.1` 属于正常 patch；但在**没有历史 tag 的新仓库**中，旧逻辑仍会
  把首发变成 `v1.0.1`，这是 B2 的 off-by-one（修复见 §3）；
* `tests/unit/test_release_workflow_yaml.py` 中 B1/B3/B4/B5 与 dry-run 的断言
  以 `xfail`（非 strict）记录目标形态；维护者接线后会转为 `xpass`，提示把
  断言收紧为硬断言。

## 1.1 QA 问题对照

| 编号 | QA 问题 | 模块侧状态 | 生产 workflow |
|---|---|---|---|
| B1 | `gh pr list --search <sha>` 取不到 PR | `commit_pull_requests_api_path` + `parse_pull_requests` 已实现并有回归 | 未接线，仍用旧命令 |
| B2 | 无 tag 首发 `v1.0.1` | `compute_next_version(None)` → `1.0.0`，不 bump | 未接线，无 tag 的新仓库仍会首发 `v1.0.1` |
| B3 | push main 失败被 `\|\| echo` 吞 | CLI 失败退出 1；接线步骤要求 push 成功后才 tag | 未接线 |
| B4 | 重复 tag 直接冲突 | `ensure_tag_available` / `TagAlreadyExistsError` | 未接线，无 `rev-parse` 检查 |
| B5 | 依赖 `[skip ci]` | `release_commit_message` 不再拼接 | 未接线，仍保留 |

## 2. SemVer 判定规则

版本格式为 `MAJOR.MINOR.PATCH`，Git tag 加 `v` 前缀（`v1.2.3`）。信号按
**OR** 合并，再按 **major > minor > patch** 取最高级：

| 级别 | 标签（大小写不敏感） | 提交/PR 文本信号 |
|---|---|---|
| MAJOR | `major`、`breaking` | 任意位置 `BREAKING CHANGE` / `BREAKING-CHANGE`；行首 `type(scope)!:`（如 `feat!:`、`feat(api)!:`） |
| MINOR | `minor`、`enhancement` | 行首 `feat:` / `feat(scope):` |
| PATCH | 其余 | `fix:` / `docs:` / `ci:` / `ops:` / `refactor:` / `test:` / 无前缀 |

判定细节：

* **优先级**：任一 major 信号胜出，包括 `major` 标签 + `fix:` 提交（QA R2），
  以及 `minor` 标签 + `feat!:` 提交——破坏性变更不会被标签降级。
  标签与提交信息是 OR 关系，不存在“标签覆盖掉 breaking”的降级路径。
* **多行提交**：`^` 使用 `re.MULTILINE`，squash 提交 body 中单独一行
  `feat: xxx` 同样算 minor（保留旧实现语义，QA 要求回归覆盖）；行内出现的
  `docs: mention feat: inline` 不算。
* **PR 元数据**：`commits/<sha>/pulls` 返回多个关联 PR 时，标签取并集、
  标题拼接；单个 PR 的解析失败不会让发布失败，退化为只看 commit message。

## 3. 首次发布基线（B2 / R1）

`compute_next_version(None | "")` 直接返回 `1.0.0`，**不再 bump**：

```python
assert compute_next_version(None, head_message="feat!: x") == "1.0.0"
assert compute_next_version("", head_message="fix: x") == "1.0.0"
```

旧实现把 `LATEST_TAG` 设成 `v1.0.0` 再 `patch += 1`，首发永远跳过 `v1.0.0`；
新实现把 `1.0.0` 作为基线本身。当前仓库已有 `v1.0.0` tag，下一次合并从
`v1.0.0` 正常递增。

## 4. 取 PR 标签（B1 / R2）

`gh pr list --search <sha>` 走 GitHub 搜索语法，裸 SHA 不是合法的 PR 检索
条件，实际返回空列表，导致 `major` / `breaking` / `minor` / `enhancement`
标签恒失效。正确接口是 **commit → associated pull requests**：

```bash
PR_JSON="$(gh api "repos/${GITHUB_REPOSITORY}/commits/${HEAD_SHA}/pulls" \
  -H "Accept: application/vnd.github+json" \
  --jq '[.[] | {number, title, labels: [.labels[] | .name]}]' || echo '[]')"
```

模块侧的回归锚点：

```python
commit_pull_requests_api_path("XU-DONGYU/finhub", "72ba7f0")
# -> "repos/XU-DONGYU/finhub/commits/72ba7f0/pulls"
```

仓库名必须是严格的 `owner/repo`（拒绝 `.`/`..` 组件与前后空白），SHA 必须是
7–40 位十六进制，避免把模板错误拼进 API 路径。

## 5. 版本文件改写

`set_project_version` 先定位 `[project]` 段，再只替换段内的
`version = "..."`；不会误改 `[tool.poetry]` 等其它段的同名字段（QA 建议 3）。
`set_package_version` 替换 `src/finhub/__init__.py` 的 `__version__`。

`update_version_files(version, root)` 先算好两份新文本再落盘：任一文件缺少
`[project]` / `version` / `__version__` 都会抛 `ValueError`，CLI 退出 1，且
**两份文件都不被改写**，避免半更新状态。

## 6. Tag 与推送顺序（B3 / B4）

**顺序必须是：改文件 → commit → push main 成功 → 打 tag → push tag → 建
Release。** push main 失败时绝不能继续打 tag：

```bash
if ! git push origin HEAD:main; then
  echo "[ERROR] 无法推送 bump commit 到 main；拒绝继续打 tag。" >&2
  exit 1
fi
```

原因：分支保护禁止 bot 直推 main 时，旧实现用 `|| echo` 吞掉失败，但 tag
仍指向旧 commit，`__version__` 与 tag 永久不一致，下一轮还会基于旧版本再次
bump（版本漂移）。

打 tag 前做存在性检查，避免连续 push / 上一轮半失败导致的重复 tag：

```bash
if git rev-parse -q --verify "refs/tags/${NEW_TAG}" >/dev/null; then
  echo "[ERROR] tag ${NEW_TAG} 已存在；拒绝重复发布。" >&2
  exit 1
fi
git tag -a "${NEW_TAG}" -m "Release ${NEW_TAG}"
```

`gh release create` 失败也不要 `|| true` 静默吞掉：至少打印 `[WARN]` 并保留
非零退出，便于发现“tag 已推、Release 未建”的半失败状态。

模块提供 `ensure_tag_available(tag, existing_tags)`，冲突抛
`TagAlreadyExistsError`（`ValueError` 子类）；CLI 用 `--existing-tag` 重复参数
传入已存在 tag，冲突时退出 1。

## 7. 防递归与 `[skip ci]`（B5）

GitHub Actions **不识别** `[skip ci]`（那是 GitLab / CircleCI 的约定），真正
生效的是 job 级 `if`：

```yaml
if: "!startsWith(github.event.head_commit.message, 'chore(release):')"
```

因此发布提交标题不再拼 `[skip ci]`：

```python
assert release_commit_message("1.2.3") == "chore(release): bump version to v1.2.3"
assert is_release_commit("chore(release): bump version to v1.2.3")
```

若希望更彻底，可改用 `paths-ignore` 或给 bump 提交加
`[skip actions]`（GitHub 支持的写法），但不要再依赖 `[skip ci]`。

## 8. CLI 与维护者接线

### 8.1 CLI

```bash
# 只计算并打印，不写文件（默认行为，等价 --dry-run）
python3 scripts/compute_next_version.py \
  --current "${LATEST_TAG}" \
  --head-message "${HEAD_MSG}" \
  --pr-json "${PR_JSON}"

# 写入 pyproject.toml 与 src/finhub/__init__.py
python3 scripts/compute_next_version.py \
  --current "${LATEST_TAG}" \
  --head-message "${HEAD_MSG}" \
  --pr-json "${PR_JSON}" \
  --existing-tag "${EXISTING_TAG}" \
  --write

# workflow_dispatch 人工验证：只打印 NEXT_VER，不落盘、不打 tag
python3 scripts/compute_next_version.py ... --dry-run
```

未显式传参时读取 `LATEST_TAG`、`HEAD_MSG`、`PR_JSON` 环境变量。退出码：

* `0`：成功（stdout 只有 `X.Y.Z`，可直接
  `NEXT_VER="$(...)"`）；
* `1`：非法版本/tag、tag 已存在、版本文件格式不符、IO 失败；错误写 stderr。

### 8.2 接线步骤（维护者）

1. 在 `release-version.yml` 增加 `workflow_dispatch` 输入
   `dry_run`（boolean，默认 `false`）；`push` 触发保持不变。
2. 用 §4 的 `PR_JSON` 替换 `gh pr list --search "${HEAD_SHA}"`。
3. 用 `NEXT_VER="$(python3 scripts/compute_next_version.py ... --write)"`
   替换 YAML 内联的两段 Python（版本计算与文件改写）。脚本只打印版本号，
   日志写 stderr 不污染 `NEXT_VER`。
4. 按 §6 调整 push / tag 顺序，加入 `exit 1` 与 `git rev-parse -q --verify`
   护栏；删除 `[skip ci]`。
5. `dry_run == true` 时只执行计算并 `exit 0`，不 commit、不 tag、不建 Release。
6. 若继续使用 `secrets.GH_PAT || secrets.GITHUB_TOKEN`，在 workflow 注释注明：
   用 `GITHUB_TOKEN` 推送不会触发下游 workflow（GitHub 防递归限制），且受
   分支保护约束；`GH_PAT` 必须是仅限本仓库的 fine-grained token，最小
   `contents: write` / `pull-requests: read`。
7. 接线后跑一次 `workflow_dispatch` dry-run，再用一个 `fix:` 合并验证 patch
   递增；`major` 标签验证需要真实标签 PR，建议在测试仓库演练。

## 9. 测试覆盖（只证明模块自身行为）

`tests/unit/test_release_version.py` 共 70+ 用例，QA 场景逐条对应：

| 场景 | 用例 | 断言 |
|---|---|---|
| R1 / B2 | `test_no_history_baseline_is_1_0_0` | 无 tag 时 `fix`/`feat`/`feat!`/`major` 全部输出 `1.0.0` |
| R2 / B1 | `test_compute_next_version_from_json_uses_major_label`、`test_label_wins_over_commit_message` | `major` 标签 + `fix:` → MAJOR；JSON 来自 `commits/<sha>/pulls` 形态 |
| R3 / B3 | `test_cli_existing_tag_returns_1_without_writing`、`test_cli_write_failure_leaves_both_files_untouched` | 失败退出 1，不落盘；生产 push 失败语义由接线步骤保证 |
| R4 / B4 | `test_ensure_tag_available_rejects_existing_tag` | 重复 tag 抛 `TagAlreadyExistsError` |
| R5 | `test_compute_next_version_table` | `feat(scope):` → MINOR；`fix:`/无前缀 → PATCH |
| B5 | `test_release_commit_message_has_no_skip_ci` | 发布提交不含 `[skip ci]` |
| 边界 | `test_invalid_tag_raises_explicit_error`、`test_classify_bump_multiline_headers`、`test_set_project_version_only_touches_project_table` | 非法 tag 明确报错；多行 body 的 `feat:`；只改 `[project]` |

`tests/unit/test_release_workflow_yaml.py` 做两层静态断言：现有触发/权限/
并发/防递归门禁为硬断言；B1/B3/B4/B5/dry-run 的目标形态在接线前为
`xfail`，并强制文档写明“尚未接线、不代表生产已修复”。

## 10. 回滚

发布是错误的版本号时：

1. 删除 GitHub Release 与远端 tag：`gh release delete <tag> --yes`、
   `git push origin :refs/tags/<tag>`；
2. 用普通 PR revert bump 提交（不要 force-push main）；
3. 修复判定规则后重新合并；`ensure_tag_available` 会阻止重复 tag。
