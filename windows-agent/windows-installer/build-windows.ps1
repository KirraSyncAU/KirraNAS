# KirraNAS Agent Windows build — winget auto-installs dependencies.
# WiX pinned 5.0.2 (avoid v7 maintenance-fee EULA). Unsigned: SmartScreen
# More info -> Run anyway, only for builds you trust.
$ErrorActionPreference = "Stop"
function Need($cmd, $wingetId) {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
    Write-Host "Installing $wingetId ..."
    winget install --id $wingetId -e --accept-source-agreements --accept-package-agreements
  }
}
Need python Python.Python.3.12
function Find-Iscc {
  $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  foreach ($dir in @("${env:ProgramFiles(x86)}\Inno Setup 6",
                     "$env:ProgramFiles\Inno Setup 6",
                     "$env:LOCALAPPDATA\Programs\Inno Setup 6")) {
    $exe = Join-Path $dir "ISCC.exe"
    if (Test-Path $exe) { return $exe }
  }
  return $null
}
$iscc = Find-Iscc
if (-not $iscc) {
  Write-Host "Installing JRSoftware.InnoSetup ..."
  winget install --id JRSoftware.InnoSetup -e --accept-source-agreements --accept-package-agreements
  $iscc = Find-Iscc
}
if (-not $iscc) { throw "Inno Setup ISCC.exe not found after winget install. Install manually: winget install JRSoftware.InnoSetup" }
Write-Host "Inno Setup: $iscc"
Need dotnet Microsoft.DotNet.SDK.8
python -m pip install --upgrade pyinstaller pystray pillow
if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
  dotnet tool install --global wix --version 5.0.2
  wix extension add -g WixToolset.UI.wixext/5.0.2
}
New-Item -ItemType Directory -Force dist | Out-Null
python -m PyInstaller --onefile --windowed --name KirraNASAgent `
  --distpath dist --workpath build --specpath build ..\app\kirranas_agent.py
if (-not (Test-Path dist\KirraNASAgent.exe)) { throw "PyInstaller output missing" }
& $iscc KirraNASAgent.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compile failed (exit $LASTEXITCODE)" }
wix build KirraNASAgent.wxs -ext WixToolset.UI.wixext -o dist\KirraNASAgent-0.1.1.msi
if ($LASTEXITCODE -ne 0) { throw "WiX MSI build failed (exit $LASTEXITCODE)" }
foreach ($f in @("dist\KirraNASAgent-Setup-0.1.1.exe","dist\KirraNASAgent-0.1.1.msi")) {
  if (-not (Test-Path $f)) { throw "Missing installer: $f" }
}
Get-ChildItem dist\*.exe, dist\*.msi | ForEach-Object {
  "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash, $_.Name
} | Set-Content dist\SHA256SUMS.txt
Get-Content dist\SHA256SUMS.txt
