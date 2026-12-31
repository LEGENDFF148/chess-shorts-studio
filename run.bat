@echo off
cd /d "%~dp0"
echo Starting Chess Shorts Studio (with auto Cloudflare Tunnel)...
call .venv\Scripts\activate.bat
python start_with_tunnel.py
pause
