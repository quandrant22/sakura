param(
  [string]$Serial,
  [switch]$Apply
)

$ErrorActionPreference = "Stop"
$adb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
if (-not (Test-Path $adb)) { throw "ADB not found: $adb" }

& $adb start-server | Out-Null

if (-not $Serial) {
  for ($attempt = 0; $attempt -lt 8; $attempt++) {
    $mdnsLines = @(& $adb mdns services 2>$null)
    $found = $false
    foreach ($line in $mdnsLines) {
      if ($line -match "_adb-tls-connect\._tcp\s+(\d+\.\d+\.\d+\.\d+:\d+)") {
        & $adb connect $Matches[1] 2>$null | Out-Null
        $found = $true
      }
    }
    if ($found) {
      Start-Sleep -Milliseconds 300
      break
    }
    Start-Sleep -Milliseconds 500
  }
  $lines = @(& $adb devices -l | Where-Object { $_ -match "^(.+?)\s+device\b" })
  $watches = @()
  foreach ($line in $lines) {
    if ($line -notmatch "^(.+?)\s+device\b") { continue }
    $cand = $Matches[1].Trim()
    if (-not $cand) { continue }
    $model = (& $adb -s $cand shell getprop ro.product.model 2>$null | Out-String).Trim()
    $chars = (& $adb -s $cand shell getprop ro.build.characteristics 2>$null | Out-String).Trim()
    if ("$model $chars" -match "watch|Galaxy Watch|SM-R|wear") {
      $hw = (& $adb -s $cand shell getprop ro.serialno 2>$null | Out-String).Trim()
      if (-not $hw) { continue }
      $isMdns = ($cand -match "^adb-|_adb-tls-connect|_tcp")
      $isIpPort = ($cand -match "^\d+\.\d+\.\d+\.\d+:\d+$")
      $watches += [pscustomobject]@{ Serial = $cand; Hw = $hw; Model = $model; IsMdns = $isMdns; IsIpPort = $isIpPort }
    }
  }
  $picked = $watches |
    Sort-Object `
      @{Expression = { if (-not $_.IsMdns -and -not $_.IsIpPort) { 0 } elseif ($_.IsIpPort) { 1 } else { 2 } }; Ascending = $true}, `
      @{Expression = { $_.Serial -match '\(\d+\)' }; Ascending = $true}, `
      Serial |
    Select-Object -First 1
  if (-not $picked) {
    throw "No Galaxy Watch / Wear OS device found via ADB. Connect watch or pass -Serial."
  }
  $Serial = $picked.Serial
  Write-Host "Selected watch serial: $Serial ($($picked.Model))"
}

# Protected packages that MUST NEVER be touched
$protected = @(
  "com.android.nfc",
  "ru.nspk.mirpay",
  "ru.nspk.mirpay.wear",
  "com.google.android.gms",
  "com.samsung.android.wear.shealth",
  "com.sec.android.app.shealth",
  "ru.sakura.mobile",
  "ru.sakura.mobile.watchface"
)

function Invoke-WatchAdb([string[]]$Arguments) {
  & $adb "-s" $Serial @Arguments
  if ($LASTEXITCODE -ne 0) { throw "adb -s $Serial $($Arguments -join ' ') failed" }
}

$packages = @(
  "com.samsung.android.bixby.agent",
  "com.samsung.android.bixby.wakeup",
  "com.samsung.android.wearable.bixby",
  "com.samsung.android.samsungpay.gear",
  "com.microsoft.office.outlook",
  "com.samsung.android.wearable.cameracontroller",
  "com.samsung.android.app.tips",
  "com.samsung.android.app.ad",
  "com.samsung.android.app.sreminder",
  "com.samsung.android.wearable.weather",
  "com.samsung.android.wearable.weather.widget",
  "com.samsung.android.app.remoteservicecontrol"
)

$installedPkgs = (& $adb -s $Serial shell pm list packages) -replace "^package:", ""
$targets = @()
foreach ($pkg in $packages) {
  if ($protected -contains $pkg) { continue }
  if ($installedPkgs -contains $pkg) {
    $targets += $pkg
  }
}

Write-Host "Wear OS safe debloat preview on ${Serial}:"
if ($targets.Count -eq 0) {
  Write-Host "  (no target bloatware packages currently active/installed)"
} else {
  $targets | ForEach-Object { Write-Host "  $_" }
}
Write-Host "System tweaks queued: window/transition/animator scale = 0.5, accelerometer_rotation = 0"

if (-not $Apply) {
  Write-Host ""
  Write-Host "Dry-run only. Re-run with -Apply to disable listed packages and apply watch tweaks."
  Write-Host "Restore any package later with: adb -s $Serial shell pm enable --user 0 <package>"
  exit 0
}

$backup = Join-Path $PSScriptRoot "watch_debloat_backup.txt"
$deactivated = @()
foreach ($pkg in $targets) {
  Invoke-WatchAdb @("shell", "pm", "disable-user", "--user", "0", $pkg)
  $deactivated += $pkg
}
$deactivated | Set-Content -Encoding utf8 $backup

Invoke-WatchAdb @("shell", "settings", "put", "global", "window_animation_scale", "0.5")
Invoke-WatchAdb @("shell", "settings", "put", "global", "transition_animation_scale", "0.5")
Invoke-WatchAdb @("shell", "settings", "put", "global", "animator_duration_scale", "0.5")
Invoke-WatchAdb @("shell", "settings", "put", "system", "accelerometer_rotation", "0")

Write-Host "Applied: animation scales = 0.5, accelerometer_rotation = 0."
Write-Host "Deactivated package list saved to $backup"
