@echo off
rem Wylacza stream deck dzialajacy w tle.
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name like 'python%%'\" | Where-Object { $_.CommandLine -like '*%~dp0server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; 'Wylaczono stream deck (PID ' + $_.ProcessId + ')' }"
taskkill /F /IM Deck.exe >nul 2>&1 && echo Wylaczono Deck.exe
timeout /t 3 >nul
