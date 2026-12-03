param(
  [string]$PhoneSerial,
  [string]$WatchSerial,
  [switch]$SkipBuild,
  [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$mobile = Join-Path $repo "mobile"
$androidSdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$adb = Join-Path $androidSdk "platform-tools\adb.exe"
if (-not (Test-Path $adb)) { throw "ADB not found: $adb" }

$localProperties = Join-Path $repo "mobile\android\local.properties"
Set-Content -Encoding ascii $localProperties "sdk.dir=$($androidSdk.Replace('\', '/'))"

$debugKeystore = Join-Path $repo "mobile\android\app\debug.keystore"
if (-not (Test-Path $debugKeystore)) {
  throw "Expected shared keystore at $debugKeystore. Refusing to generate a new key that could mismatch the installed APK."
}

$apksigner = Get-ChildItem (Join-Path $androidSdk "build-tools") -Filter "apksigner.bat" -Recurse -ErrorAction SilentlyContinue |
  Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName

function Invoke-Adb([string[]]$Arguments) {
  & $adb @Arguments
  if ($LASTEXITCODE -ne 0) { throw "adb $($Arguments -join ' ') failed" }
}

function Grant-Perm([string]$Serial, [string]$Pkg, [string]$Perm) {
  & $adb -s $Serial shell pm grant $Pkg $Perm 2>$null | Out-Null
}

function Get-CertSha256([string]$ApkPath) {
  if (-not $apksigner) { return $null }
  $out = & $apksigner verify --print-certs $ApkPath 2>&1
  if ($LASTEXITCODE -ne 0) { throw "apksigner failed for ${ApkPath}: $out" }
  $line = $out | Where-Object { $_ -match "SHA-256 digest:\s*([0-9a-fA-F]+)" } | Select-Object -First 1
  if ($line -match "SHA-256 digest:\s*([0-9a-fA-F]+)") {
    return $Matches[1].ToLowerInvariant()
  }
  return $null
}

function Connect-MdnsWatchesIfNeeded {
  for ($attempt = 0; $attempt -lt 8; $attempt++) {
    $mdnsLines = @(& $adb mdns services 2>$null)
    $found = $false
    foreach ($line in $mdnsLines) {
      if ($line -match "_adb-tls-connect\._tcp\s+(\d+\.\d+\.\d+\.\d+:\d+)") {
        $endpoint = $Matches[1]
        & $adb connect $endpoint 2>$null | Out-Null
        $found = $true
      }
    }
    if ($found) {
      Start-Sleep -Milliseconds 300
      break
    }
    Start-Sleep -Milliseconds 500
  }
}

function Resolve-ConnectedDevices {
  $lines = @(& $adb devices -l | Where-Object { $_ -match "^(.+?)\s+device\b" })
  $candidates = @()
  foreach ($line in $lines) {
    if ($line -notmatch "^(.+?)\s+device\b") { continue }
    $serial = $Matches[1].Trim()
    if (-not $serial) { continue }
    $hwSerial = (& $adb -s $serial shell getprop ro.serialno 2>$null | Out-String).Trim()
    if (-not $hwSerial) { continue }
    $model = (& $adb -s $serial shell getprop ro.product.model 2>$null | Out-String).Trim()
    $chars = (& $adb -s $serial shell getprop ro.build.characteristics 2>$null | Out-String).Trim()
    $isWatch = ("$model $chars" -match "watch|Galaxy Watch|SM-R|wear")
    $isMdns = ($serial -match "^adb-|_adb-tls-connect|_tcp")
    $isIpPort = ($serial -match "^\d+\.\d+\.\d+\.\d+:\d+$")
    $candidates += [pscustomobject]@{
      Serial = $serial
      HwSerial = $hwSerial
      Model = $model
      IsWatch = $isWatch
      IsMdns = $isMdns
      IsIpPort = $isIpPort
    }
  }

  $deduped = $candidates |
    Group-Object HwSerial |
    ForEach-Object {
      $_.Group | Sort-Object `
        @{Expression = { if (-not $_.IsMdns -and -not $_.IsIpPort) { 0 } elseif ($_.IsIpPort) { 1 } else { 2 } }; Ascending = $true}, `
        @{Expression = { $_.Serial -match '\(\d+\)' }; Ascending = $true}, `
        Serial |
      Select-Object -First 1
    }
  return $deduped
}

& $adb start-server | Out-Host
Connect-MdnsWatchesIfNeeded
$allDevices = @(Resolve-ConnectedDevices)
Write-Host "Live ADB devices (deduped):"
$allDevices | ForEach-Object { Write-Host "  $($_.Serial) | hw=$($_.HwSerial) | model=$($_.Model) | watch=$($_.IsWatch)" }

if (-not $PhoneSerial) {
  $phone = $allDevices | Where-Object { -not $_.IsWatch } | Select-Object -First 1
  if ($phone) { $PhoneSerial = $phone.Serial }
}
if (-not $WatchSerial) {
  $watch = $allDevices | Where-Object { $_.IsWatch } | Select-Object -First 1
  if ($watch) { $WatchSerial = $watch.Serial }
}

Write-Host "Resolved phone serial: $(if ($PhoneSerial) { $PhoneSerial } else { '<none>' })"
Write-Host "Resolved watch serial: $(if ($WatchSerial) { $WatchSerial } else { '<none>' })"

if (-not $SkipBuild) {
  $reanimatedCmake = Join-Path $mobile "node_modules\react-native-reanimated\android\CMakeLists.txt"
  $originalCmake = $null
  $restoreCmake = $false
  try {
    if (Test-Path $reanimatedCmake) {
      $originalCmake = [System.IO.File]::ReadAllBytes($reanimatedCmake)
      $cmakeText = [System.Text.Encoding]::UTF8.GetString($originalCmake)
      if ($cmakeText -notmatch '(?m)^set\(CMAKE_OBJECT_PATH_MAX\b') {
        $anchor = [regex]::Match($cmakeText, '(?m)^set\(CMAKE_EXPORT_COMPILE_COMMANDS ON\)\r?$')
        if (-not $anchor.Success) { throw "Could not apply Windows CMake path-length workaround." }
        $lineEnding = if ($cmakeText.Contains("`r`n")) { "`r`n" } else { "`n" }
        $patchedCmake = $cmakeText.Insert(
          $anchor.Index + $anchor.Length,
          $lineEnding + "set(CMAKE_OBJECT_PATH_MAX 200)"
        )
        $restoreCmake = $true
        [System.IO.File]::WriteAllText($reanimatedCmake, $patchedCmake, (New-Object System.Text.UTF8Encoding($false)))
      }
    }

    Push-Location (Join-Path $mobile "android")
    try {
      $gradlew = Join-Path $mobile "android\gradlew.bat"
      # Always build standalone release APKs so :app never depends on Metro
      & $gradlew ":app:assembleRelease" ":wear:assembleRelease"
      if ($LASTEXITCODE -ne 0) { throw "Android release build failed" }
    } finally {
      Pop-Location
    }
  } finally {
    if ($restoreCmake) {
      [System.IO.File]::WriteAllBytes($reanimatedCmake, $originalCmake)
    }
  }
}

$phoneApk = Join-Path $mobile "android\app\build\outputs\apk\release\app-release.apk"
$watchApk = Join-Path $mobile "android\wear\build\outputs\apk\release\wear-release.apk"

if (-not (Test-Path $phoneApk)) { throw "Phone APK not found: $phoneApk" }
if (-not (Test-Path $watchApk)) { throw "Watch APK not found: $watchApk" }

$appSig = Get-CertSha256 $phoneApk
$wearSig = Get-CertSha256 $watchApk
Write-Host "Signatures SHA-256:"
Write-Host "  :app  = $appSig"
Write-Host "  :wear = $wearSig"
if ($appSig -and $wearSig -and $appSig -ne $wearSig) {
  throw "Signing certificate mismatch between :app ($appSig) and :wear ($wearSig)"
}

if ($SkipInstall) {
  Write-Host "Build and signature verification complete (-SkipInstall)."
  exit 0
}

if (-not $PhoneSerial -and -not $WatchSerial) {
  throw "No ADB devices are connected."
}

if ($PhoneSerial) {
  $backupDir = Join-Path $repo "backups"
  $backupFile = Join-Path $backupDir "a34_working_backup.apk"
  if (-not (Test-Path $backupFile)) {
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $pmOut = (& $adb -s $PhoneSerial shell pm path ru.sakura.mobile 2>$null | Out-String).Trim()
    if ($pmOut -match "package:([^\s]+)") {
      Invoke-Adb @("-s", $PhoneSerial, "pull", $Matches[1], $backupFile)
      $backupSig = Get-CertSha256 $backupFile
      Write-Host "Backed up A34 APK to $backupFile (SHA-256: $backupSig)"
      if ($backupSig -and $appSig -and $backupSig -ne $appSig) {
        throw "Refusing to overwrite A34 APK: installed signature ($backupSig) != built signature ($appSig)"
      }
    }
  }
  Invoke-Adb @("-s", $PhoneSerial, "install", "-r", $phoneApk)
  Grant-Perm $PhoneSerial "ru.sakura.mobile" "android.permission.BLUETOOTH_CONNECT"
  Grant-Perm $PhoneSerial "ru.sakura.mobile" "android.permission.BLUETOOTH_SCAN"
  Grant-Perm $PhoneSerial "ru.sakura.mobile" "android.permission.RECORD_AUDIO"
  Grant-Perm $PhoneSerial "ru.sakura.mobile" "android.permission.POST_NOTIFICATIONS"
  & $adb -s $PhoneSerial shell am start -n ru.sakura.mobile/.MainActivity 2>&1 | Out-Null
  Write-Host "A34 :app installed and launched."
}

if ($WatchSerial) {
  Write-Host "Removing legacy ru.sakura.mobile.watchface package (if present)..."
  & $adb -s $WatchSerial uninstall ru.sakura.mobile.watchface 2>&1 | Out-Null

  Invoke-Adb @("-s", $WatchSerial, "install", "-r", $watchApk)
  Grant-Perm $WatchSerial "ru.sakura.mobile" "android.permission.BLUETOOTH_CONNECT"
  Grant-Perm $WatchSerial "ru.sakura.mobile" "android.permission.BLUETOOTH_SCAN"
  Grant-Perm $WatchSerial "ru.sakura.mobile" "android.permission.RECORD_AUDIO"
  Grant-Perm $WatchSerial "ru.sakura.mobile" "android.permission.BODY_SENSORS"
  Grant-Perm $WatchSerial "ru.sakura.mobile" "android.permission.ACTIVITY_RECOGNITION"

  Invoke-Adb @("-s", $WatchSerial, "shell", "settings", "put", "system", "accelerometer_rotation", "0")
  & $adb -s $WatchSerial shell cmd role add-role-holder android.app.role.HOME ru.sakura.mobile 2>&1 | Out-Null
  & $adb -s $WatchSerial shell cmd package set-home-activity ru.sakura.mobile/ru.sakura.mobile.wear.SakuraHomeActivity 2>&1 | Out-Null
  & $adb -s $WatchSerial shell am start -a android.intent.action.MAIN -c android.intent.category.HOME -n ru.sakura.mobile/ru.sakura.mobile.wear.SakuraHomeActivity 2>&1 | Out-Null
  Write-Host "SakuraOS (:wear) installed, set as HOME launcher, and accelerometer_rotation=0 applied."
}

Write-Host "Build and install complete."
