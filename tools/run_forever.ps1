# 守护脚本：Python 进程退出（含看门狗强制退出）后 10 秒自动重启
$ErrorActionPreference = 'Continue'
$root = 'D:\DSH\消灭都市挂机脚本'
Set-Location $root
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'

while ($true) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    "[$stamp] supervisor: start python" | Out-File -Append -Encoding utf8 "$root\runs\forever.log"
    & python -m shoumetsu.run --runs 0 *>> "$root\runs\forever.log"
    $code = $LASTEXITCODE
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    "[$stamp] supervisor: python exited code=$code, restart in 10s" | Out-File -Append -Encoding utf8 "$root\runs\forever.log"
    Start-Sleep -Seconds 10
}
