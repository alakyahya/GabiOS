@echo off
cd /d "%~dp0"
echo GabiOS yerel hafiza servisi: http://127.0.0.1:8790
echo Bu pencere servis durumunu izlemek ve durdurmak icin acik kalir.
".venv\Scripts\python.exe" "scripts\launch.py"
pause
