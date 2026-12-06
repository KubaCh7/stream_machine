@echo off
rem Wylacza stream deck dzialajacy w tle.
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name like 'python%%'\" | Where-Object { $_.CommandLine -like '*%~dp0server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; 'Wylaczono stream deck (PID ' + $_.ProcessId + ')' }"
timeout /t 3 >nul
