param(
  [string]$Ip,
  [int]$PairPort,
  [string]$PairCode
)

$ErrorActionPreference = "Stop"
$adb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
if (-not (Test-Path $adb)) {
  throw "ADB not found: $adb"
}

& $adb start-server | Out-Host

if ($PairPort -and $PairCode -and $Ip) {
  Write-Host "Pairing with ${Ip}:${PairPort}..."
  $pairInput = $PairCode
  & $adb pair "${Ip}:${PairPort}" $pairInput
  if ($LASTEXITCODE -ne 0) { throw "ADB pairing failed" }
}

if (-not $Ip) {
  Write-Host "Connected devices:"
  & $adb devices -l
  Write-Host "ADB Wi-Fi debugging: open Watch settings > Developer options > Wi-Fi debugging"
  exit 0
}

$ConnectPort = Read-Host "Watch connect port (shown in Wi-Fi debugging)"
if ([string]::IsNullOrWhiteSpace($ConnectPort)) {
  throw "Connect port is required"
}

& $adb connect "${Ip}:${ConnectPort}"
& $adb devices -l
