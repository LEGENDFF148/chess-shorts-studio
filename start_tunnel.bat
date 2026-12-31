@echo off
cd /d "%~dp0"
echo Starting Cloudflare Tunnel for Instagram Reels...
echo Copy the https://....trycloudflare.com URL shown below into PUBLIC_MEDIA_BASE_URL in .env
echo Keep this window open while publishing to Instagram.
echo.
where cloudflared >nul 2>nul
if %errorlevel% neq 0 (
    if exist "C:\Program Files (x86)\cloudflared\cloudflared.exe" (
        "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:8000
    ) else if exist "C:\Program Files\cloudflared\cloudflared.exe" (
        "C:\Program Files\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:8000
    ) else (
        echo cloudflared not found. Please install it via: winget install --id Cloudflare.cloudflared --source winget
    )
) else (
    cloudflared tunnel --url http://127.0.0.1:8000
)
pause
