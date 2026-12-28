@echo off
REM KirraNAS Agent — build EXE + MSI on Rasel's desktop (normal window, not admin)
REM Concept, idea and project management — Rasel Mahmud. MIT (c) Rasel Mahmud.
setlocal
cd /d %~dp0
powershell -ExecutionPolicy Bypass -File build-windows.ps1
if errorlevel 1 ( echo BUILD FAILED & pause & exit /b 1 )
echo.
echo Done. Installers in dist\ — check SHA256SUMS.txt
pause
