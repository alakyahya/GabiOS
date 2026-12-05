@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" "scripts\ollama_chat.py" %*
pause
