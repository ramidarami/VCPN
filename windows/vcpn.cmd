@echo off
setlocal DisableDelayedExpansion
for %%I in ("%~dp0..") do set "VCPN_HOME=%%~fI\data-@VERSION@"
set "NoDefaultCurrentDirectoryInExePath=1"
"%~dp0runtime\python.exe" -I -B -X utf8 -m vcpn %*
exit /b %errorlevel%
