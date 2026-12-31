from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
TUNNEL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


def find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in (
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
        r"C:\Program Files\cloudflared\cloudflared.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def update_env_public_url(url: str) -> None:
    os.environ["PUBLIC_MEDIA_BASE_URL"] = url
    if ENV_PATH.is_file():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    else:
        lines = []
    updated = False
    new_lines = []
    for line in lines:
        if line.strip().startswith("PUBLIC_MEDIA_BASE_URL="):
            new_lines.append(f"PUBLIC_MEDIA_BASE_URL={url}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"PUBLIC_MEDIA_BASE_URL={url}")
    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def start_tunnel(cf_exe: str, ready_event: threading.Event) -> subprocess.Popen:
    proc = subprocess.Popen(
        [cf_exe, "tunnel", "--url", "http://127.0.0.1:8000"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    def _watch() -> None:
        assert proc.stdout is not None
        found_url = False
        for line in proc.stdout:
            if not found_url:
                m = TUNNEL_RE.search(line)
                if m:
                    url = m.group(0)
                    update_env_public_url(url)
                    print(f"[Tunnel] Ready! Auto-updated .env -> PUBLIC_MEDIA_BASE_URL={url}", flush=True)
                    found_url = True
                    ready_event.set()

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    return proc


def main() -> None:
    cf_exe = find_cloudflared()
    tunnel_proc = None
    if cf_exe:
        print("[Tunnel] Starting Cloudflare Tunnel automatically...", flush=True)
        ready = threading.Event()
        tunnel_proc = start_tunnel(cf_exe, ready)
        ready.wait(timeout=15)
        if not ready.is_set():
            print("[Tunnel] Still connecting in background (will update .env once ready).", flush=True)
    else:
        print("[Tunnel] cloudflared not found; Instagram Reels upload requires a public URL.", flush=True)

    print("[Server] Starting Chess Shorts Studio at http://127.0.0.1:8000 ...", flush=True)
    try:
        subprocess.run(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload"],
            cwd=str(BASE_DIR),
        )
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel_proc and tunnel_proc.poll() is None:
            tunnel_proc.terminate()
            try:
                tunnel_proc.wait(timeout=5)
            except Exception:
                tunnel_proc.kill()


if __name__ == "__main__":
    main()
