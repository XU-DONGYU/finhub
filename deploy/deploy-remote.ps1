# finhub 远程部署（Windows PowerShell → 云服务器）
#
# 用法（在仓库根目录 D:\dsh_project\finacial\finhub 下）：
#   pwsh -File deploy/deploy-remote.ps1
#   pwsh -File deploy/deploy-remote.ps1 -HostName root@139.224.231.53 -SkipSmoke
#
# 流程：本地打包（排除 data/.venv/缓存）→ scp → 服务器备份现有代码 →
#       解包覆盖 → pip install --no-deps -e . →
#       systemctl restart finhub → 运行 deploy/smoke-deploy.sh。
# 数据目录 /srv/finhub/data 不会被打包或覆盖；回滚用备份 tar.gz（脚本会打印路径）。
param(
    [string]$HostName = "root@139.224.231.53",
    [string]$RemoteDir = "/srv/finhub",
    [switch]$SkipSmoke
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Tgz = Join-Path $env:TEMP "finhub-deploy-$Stamp.tgz"
$WebIndex = Join-Path $Root "src\finhub\web\index.html"
if (-not (Test-Path $WebIndex)) {
    throw "缺少前端构建产物 $WebIndex，请先运行 cd frontend && npm run build"
}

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
fi
for unit in deploy/*.service deploy/*.timer; do
  [ -f "$unit" ] || continue
  install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
done
systemctl daemon-reload
systemctl restart finhub
sleep 4
systemctl is-active finhub
journalctl -u finhub -n 20 --no-pager | tail -n 5 || true
'@
$remote = $remoteTemplate.Replace('__REMOTE__', $RemoteDir).Replace('__STAMP__', $Stamp)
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
