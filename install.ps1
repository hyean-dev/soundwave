# soundwave 설치 (처음 한 번). 이후 업데이트는 앱이 알아서 한다.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$dst = Join-Path $env:LOCALAPPDATA "Programs\soundwave"
$zip = Join-Path $env:TEMP "soundwave-win64.zip"
$url = "https://github.com/hyean-dev/soundwave/releases/latest/download/soundwave-win64.zip"
Write-Host "Downloading soundwave..."
Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
Get-Process soundwave, soundbox -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
Write-Host "Installing to $dst ..."
Expand-Archive -Path $zip -DestinationPath $dst -Force
Remove-Item $zip -Force
$exe = Join-Path $dst "soundwave.exe"
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")
$startmenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
foreach ($dir in @($desktop, $startmenu)) {
  $old = Join-Path $dir "soundbox.lnk"
  if (Test-Path $old) { Remove-Item $old -Force }
  $lnk = $ws.CreateShortcut((Join-Path $dir "soundwave.lnk"))
  $lnk.TargetPath = $exe
  $lnk.WorkingDirectory = $dst
  $lnk.IconLocation = "$exe,0"
  $lnk.Description = "soundwave music player"
  $lnk.Save()
}
# 예전 이름(soundbox) 설치본 정리 - 설정은 앱이 처음 켤 때 이어받음
$oldApp = Join-Path $env:LOCALAPPDATA "Programs\soundbox"
if (Test-Path $oldApp) { Remove-Item $oldApp -Recurse -Force -ErrorAction SilentlyContinue }
Write-Host "Done."
Start-Process $exe
