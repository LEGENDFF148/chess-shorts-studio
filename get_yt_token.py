"""Helper to extract YT_CLIENT_ID, YT_CLIENT_SECRET, and YT_REFRESH_TOKEN
from your existing youtube_token.json so you can paste them into GitHub Secrets.
"""
from __future__ import annotations

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TOKEN_PATH = BASE_DIR / "youtube_token.json"
SECRET_PATH = BASE_DIR / "client_secret.json"


def main() -> None:
    if not TOKEN_PATH.is_file():
        print("youtube_token.json not found yet. Run one local YouTube upload first.")
        return
    tok = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    cid = tok.get("client_id", "")
    sec = tok.get("client_secret", "")
    ref = tok.get("refresh_token", "")
    if (not cid or not sec) and SECRET_PATH.is_file():
        cs = json.loads(SECRET_PATH.read_text(encoding="utf-8"))
        info = cs.get("installed") or cs.get("web") or {}
        cid = cid or info.get("client_id", "")
        sec = sec or info.get("client_secret", "")
    print("\nCopy these 3 secrets into GitHub Repo -> Settings -> Secrets -> Actions:\n")
    print(f"YT_CLIENT_ID={cid}")
    print(f"YT_CLIENT_SECRET={sec}")
    print(f"YT_REFRESH_TOKEN={ref}")


if __name__ == "__main__":
    main()
