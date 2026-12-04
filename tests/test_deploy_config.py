"""部署配置静态断言：防止自动部署脚本与运维文档漂移。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUTO_DEPLOY = ROOT / "deploy" / "auto-deploy.sh"
DEPLOYMENT_DOC = ROOT / "docs" / "technical" / "DEPLOYMENT.md"


def test_autodeploy_keep_backups_matches_doc():
    script = AUTO_DEPLOY.read_text(encoding="utf-8")
    doc = DEPLOYMENT_DOC.read_text(encoding="utf-8")

    assert "KEEP_BACKUPS=5" in script
    assert "保留最近 5 份" in doc


def test_code_snapshot_retention_documented_as_independent_from_db_backup():
    doc = DEPLOYMENT_DOC.read_text(encoding="utf-8")

    # 代码快照（KEEP_BACKUPS）与 SQLite 备份（FINHUB_BACKUP_KEEP）是两套配置。
    assert "FINHUB_BACKUP_KEEP" in doc
    assert "与 `FINHUB_BACKUP_KEEP`（数据库备份）独立" in doc
