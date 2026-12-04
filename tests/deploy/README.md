# Deploy script tests

部署脚本（`deploy/*.sh`、`deploy/deploy-remote.ps1` 的远端 bash 模板）的离线回归测试。
不需要 root、网络或真实 `/etc/systemd/system`：每个用例在 `tmp_path` 建临时 git 仓库，
用 `PATH` 前置的 fake `systemctl` / `curl` / `sleep` / `git` 记录调用，再把
`FINHUB_REPO`、`FINHUB_SYSTEMD_DIR`、`FINHUB_ENV_FILE`、`FINHUB_AUTODEPLOY_LOCK`
指向临时路径。

| 文件 | 覆盖的 QA 用例 |
|---|---|
| `test_sync_units.py` | P1-4：目标缺失/相同/不同、无单元、`daemon-reload` 失败 |
| `test_backup_excludes.py` | P1-5：整仓备份排除 `.git/.venv/data/backup/__pycache__/*.pyc/*.egg-info` |
| `test_web_root_precheck.py` | P0-2：旧路径、env 语法错误、Python 执行失败、Python 缺失 |
| `test_auto_deploy_rollback.py` | P0-1：`git reset` 回滚失败时不同步单元、不重启 |
| `test_remote_deploy_unit_rollback.py` | P0-3：`pull-deploy.sh` 与 `deploy-remote.ps1` 远端模板的单元回滚 |
| `test_unit_manifest_consistency.py` | P1-6：安装清单与 `deploy/*.service|*.timer` glob 一致 |
| `test_ps1_encoding.py` | P2-7：UTF-8 BOM + Windows PowerShell 5.1 用法 |

运行：

```bash
bash tests/deploy/run-all.sh
# 等价于
python -m pytest -q tests/deploy
```

新增 systemd 单元时不需要改测试：安装与同步都使用 `deploy/*.service|*.timer` glob，
`test_unit_manifest_consistency.py` 会自动断言 "仓库里的单元 == 已安装的单元"。
