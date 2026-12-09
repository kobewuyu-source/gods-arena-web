@echo off
rem Double-click to start the game server (Windows).
cd /d "%~dp0"
python -m pip install -q -r requirements-server.txt
python -m uvicorn server:app --host 0.0.0.0 --port 8000
pause
