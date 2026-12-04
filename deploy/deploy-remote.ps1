# finhub 远程部署（Windows PowerShell → 云服务器）
#
# 用法（在仓库根目录 D:\dsh_project\finacial\finhub 下）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\deploy-remote.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\deploy-remote.ps1 -HostName root@139.224.231.53 -SkipSmoke
#   （PowerShell 7+ 也可用 pwsh -File deploy/deploy-remote.ps1）
#
# 文件编码：UTF-8 with BOM，兼容 Windows PowerShell 5.1 与 PowerShell 7+。
# 流程：本地打包（排除 data/.venv/缓存）→ scp → 服务器备份现有代码 →
#       解包覆盖 → pip install --no-deps -e . → 安装 optuna（可选 TPE）→
#       同步 systemd 单元 → systemctl restart finhub → 运行 deploy/smoke-deploy.sh。
# 数据目录 /srv/finhub/data 不会被打包或覆盖；回滚用备份 tar.gz（脚本会打印路径）。
# 单元在重启失败时会自动恢复旧版本并 daemon-reload，避免"新单元 + 旧代码"。
param(
    [string]$HostName = "root@139.224.231.53",
    [string]$RemoteDir = "/srv/finhub",
    [switch]$SkipSmoke
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Tgz = Join-Path $env:TEMP "finhub-deploy-$Stamp.tgz"

Write-Host "== 1. 本地打包 ==" -ForegroundColor Cyan
Write-Host "   root=$Root"
& tar -czf $Tgz `
    --exclude=.venv --exclude=data --exclude=backup --exclude=.git --exclude=.pytest_cache `
    --exclude=.tmpdata --exclude=__pycache__ --exclude="*.pyc" --exclude="*.egg-info" `
    -C $Root .
if ($LASTEXITCODE -ne 0) { throw "tar 打包失败" }
$size = [math]::Round((Get-Item $Tgz).Length / 1MB, 2)
Write-Host "   包：$Tgz ($size MB)"

Write-Host "== 2. 上传 ==" -ForegroundColor Cyan
& scp -q $Tgz "${HostName}:/tmp/finhub-deploy.tgz"
if ($LASTEXITCODE -ne 0) { throw "scp 上传失败" }

Write-Host "== 3. 服务器备份 + 解包 + 重启 ==" -ForegroundColor Cyan
$remoteTemplate = @'
set -euo pipefail
cd __REMOTE__
SYSD="${FINHUB_SYSTEMD_DIR:-/etc/systemd/system}"
mkdir -p backup
BK="backup/code-__STAMP__.tgz"
tar czf "__REMOTE__/$BK" \
  --exclude='./.git' --exclude='./.venv' --exclude='./data' --exclude='./backup' \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  --exclude='./.pytest_cache' --exclude='./.tmpdata' --exclude='*.egg-info' \
  -C __REMOTE__ .
echo "backup=$BK size=$(du -h "$BK" | cut -f1)"
tar xzf /tmp/finhub-deploy.tgz -C __REMOTE__ --no-same-owner
echo "extract=ok"
if [ -x .venv/bin/python ]; then
  .venv/bin/pip install -q --no-deps -e . || echo "warn: editable install 失败（仅影响元数据，可继续）"
  .venv/bin/pip install -q optuna || echo "warn: optuna 安装失败（/optimize 将退化为网格穷举）"
fi

# 覆盖前先备份旧单元；重启失败时恢复，避免线上停留在"新单元 + 旧代码"。
UNIT_BACKUP_DIR="$(mktemp -d)"
UNIT_NAMES=()
restore_units() {
  local name
  for name in "${UNIT_NAMES[@]}"; do
    if [ -f "$UNIT_BACKUP_DIR/$name" ]; then
      install -m 0644 "$UNIT_BACKUP_DIR/$name" "$SYSD/$name" \
        || echo "ERROR: 恢复 systemd 单元 $name 失败" >&2
    else
      rm -f "$SYSD/$name" || true
    fi
  done
  systemctl daemon-reload || echo "warn: 恢复旧单元后 daemon-reload 失败" >&2
  rm -rf "$UNIT_BACKUP_DIR"
}
sync_units() {
  local unit name failed=0
  for unit in deploy/*.service deploy/*.timer; do
    [ -f "$unit" ] || continue
    name="$(basename "$unit")"
    if [ -f "$SYSD/$name" ]; then
      cp -p "$SYSD/$name" "$UNIT_BACKUP_DIR/$name" || failed=1
    fi
    UNIT_NAMES+=("$name")
    if ! install -m 0644 "$unit" "$SYSD/$name"; then
      echo "ERROR: 安装 systemd 单元 $name 失败" >&2
      failed=1
    fi
  done
  if ! systemctl daemon-reload; then
    echo "ERROR: systemctl daemon-reload 失败" >&2
    failed=1
  fi
  return "$failed"
}
if ! sync_units; then
  echo "ERROR: 同步 systemd 单元失败，恢复旧单元" >&2
  restore_units
  exit 1
fi
if ! systemctl restart finhub; then
  echo "ERROR: systemctl restart finhub 失败，恢复旧单元并重启旧代码" >&2
  restore_units
  systemctl restart finhub || echo "ERROR: 恢复旧单元后重启仍失败，需要人工介入" >&2
  exit 1
fi
sleep 4
if ! systemctl is-active --quiet finhub; then
  echo "ERROR: finhub 重启后未处于 active，恢复旧单元并重启旧代码" >&2
  restore_units
  systemctl restart finhub || echo "ERROR: 恢复旧单元后重启仍失败，需要人工介入" >&2
  exit 1
fi
journalctl -u finhub -n 20 --no-pager | tail -n 5 || true
rm -rf "$UNIT_BACKUP_DIR"
'@
$remote = $remoteTemplate.Replace('__REMOTE__', $RemoteDir).Replace('__STAMP__', $Stamp)
# 远端 bash 必须是 LF；CRLF 会让 set -e / 反斜杠续行在 Linux 上解析失败。
$remote = $remote.Replace("`r`n", "`n")
$remote | & ssh -o BatchMode=yes $HostName "bash -s"
if ($LASTEXITCODE -ne 0) { throw "远程部署失败，回滚：ssh $HostName 'cd $RemoteDir && tar xzf backup/code-$Stamp.tgz && systemctl restart finhub'" }

if (-not $SkipSmoke) {
    Write-Host "== 4. 冒烟 ==" -ForegroundColor Cyan
    & ssh -o BatchMode=yes $HostName "bash $RemoteDir/deploy/smoke-deploy.sh"
    if ($LASTEXITCODE -ne 0) { throw "冒烟失败，回滚：ssh $HostName 'cd $RemoteDir && tar xzf backup/code-$Stamp.tgz && systemctl restart finhub'" }
}

Write-Host "== 完成 ==" -ForegroundColor Green
Write-Host "   服务器：$HostName $RemoteDir"
Write-Host "   回滚包：$RemoteDir/backup/code-$Stamp.tgz"
exit 0
