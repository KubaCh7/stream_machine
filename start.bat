@echo off
rem Odpala stream deck w tle (bez okna). Normalnie nie trzeba: startuje sam po zalogowaniu.
rem Wylaczenie: stop.bat
start "" pythonw "%~dp0server.py"
