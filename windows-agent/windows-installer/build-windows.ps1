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
Need iscc   JRSoftware.InnoSetup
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
iscc KirraNASAgent.iss
wix build KirraNASAgent.wxs -ext WixToolset.UI.wixext -o dist\KirraNASAgent-0.1.0.msi
Get-ChildItem dist\*.exe, dist\*.msi | ForEach-Object {
  "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash, $_.Name
} | Set-Content dist\SHA256SUMS.txt
Get-Content dist\SHA256SUMS.txt
