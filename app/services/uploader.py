from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import requests

from app.config import BASE_DIR, settings

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]


def _resolve_path(path_str: str) -> Path:
    p = Path(path_str)
    return p if p.is_absolute() else (BASE_DIR / p)


def upload_to_youtube(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    thumbnail_path: Optional[Path] = None,
    privacy_status: Optional[str] = None,
) -> dict:
    """Upload a video directly to YouTube via Data API v3.
    Supports headless refresh-token env vars (YT_CLIENT_ID/YT_CLIENT_SECRET/YT_REFRESH_TOKEN)
    for GitHub Actions, OR local client_secret.json + youtube_token.json OAuth flow.
    """
    import os
    from dotenv import dotenv_values
    vals = dotenv_values(BASE_DIR / ".env")
    yt_cid = (os.getenv("YT_CLIENT_ID") or vals.get("YT_CLIENT_ID") or "").strip()
    yt_sec = (os.getenv("YT_CLIENT_SECRET") or vals.get("YT_CLIENT_SECRET") or "").strip()
    yt_ref = (os.getenv("YT_REFRESH_TOKEN") or vals.get("YT_REFRESH_TOKEN") or "").strip()
    use_env_refresh = bool(yt_cid and yt_sec and yt_ref)

    secrets_path = _resolve_path(settings.YOUTUBE_CLIENT_SECRETS_FILE)
    token_path = _resolve_path(settings.YOUTUBE_TOKEN_FILE)
    if not use_env_refresh and not secrets_path.is_file():
        return {
            "ok": False,
            "platform": "youtube",
            "error": f"Missing YouTube credentials. Set YT_CLIENT_ID/YT_CLIENT_SECRET/YT_REFRESH_TOKEN or place {secrets_path}.",
        }

    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload

        if use_env_refresh:
            creds = Credentials(
                token=None,
                refresh_token=yt_ref,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=yt_cid,
                client_secret=yt_sec,
                scopes=YOUTUBE_SCOPES,
            )
        else:
            creds = None
            if token_path.is_file():
                creds = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPES)
            if not creds or not creds.valid:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                else:
                    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), YOUTUBE_SCOPES)
                    creds = flow.run_local_server(port=0)
                token_path.write_text(creds.to_json(), encoding="utf-8")

        youtube = build("youtube", "v3", credentials=creds)
        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:4900],
                "tags": tags[:15],
                "categoryId": "20",  # Gaming
            },
            "status": {
                "privacyStatus": privacy_status or settings.YOUTUBE_DEFAULT_PRIVACY or "public",
                "selfDeclaredMadeForKids": False,
            },
        }
        media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            _, response = req.next_chunk()

        video_id = response["id"]
        thumb_status = "skipped"
        if thumbnail_path and thumbnail_path.is_file():
            try:
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/png"),
                ).execute()
                thumb_status = "uploaded"
            except Exception as exc:
                thumb_status = f"failed: {exc}"

        return {
            "ok": True,
            "platform": "youtube",
            "video_id": video_id,
            "url": f"https://youtube.com/shorts/{video_id}",
            "privacy": body["status"]["privacyStatus"],
            "thumbnail": thumb_status,
        }
    except Exception as exc:
        return {"ok": False, "platform": "youtube", "error": str(exc)}


def upload_to_instagram_reel(
    video_filename: str,
    caption: str,
    video_public_url: Optional[str] = None,
    video_path: Optional[Path] = None,
) -> dict:
    """Publish a Reel directly as Public via Instagram Graph API.
    Prefers Meta's direct resumable binary upload (no tunnel needed) when video_path exists.
    Falls back to PUBLIC_MEDIA_BASE_URL if needed.
    """
    from dotenv import dotenv_values
    import os
    vals = dotenv_values(BASE_DIR / ".env")
    ig_user_id = (os.getenv("IG_USER_ID") or vals.get("IG_USER_ID") or settings.IG_USER_ID).strip()
    token = (os.getenv("IG_ACCESS_TOKEN") or vals.get("IG_ACCESS_TOKEN") or settings.IG_ACCESS_TOKEN).strip()
    if not (ig_user_id and token):
        return {
            "ok": False,
            "platform": "instagram",
            "error": "Missing IG_USER_ID or IG_ACCESS_TOKEN in .env.",
        }

    is_ig_login = token.startswith("IG")
    base = "https://graph.instagram.com/v21.0" if is_ig_login else "https://graph.facebook.com/v21.0"

    local_mp4 = video_path
    if local_mp4 is None:
        candidate = BASE_DIR / "outputs" / Path(video_filename).name
        if candidate.is_file():
            local_mp4 = candidate

    temp_release_id = None
    gh_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    gh_token = os.getenv("GITHUB_TOKEN", "").strip()
    try:
        creation_id: Optional[str] = None
        direct_err = ""

        # Strategy 1 (preferred on GitHub Actions): Temp GitHub Release public HTTPS URL
        if local_mp4 is not None and local_mp4.is_file() and gh_repo and gh_token:
            gh_headers = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"}
            tag = f"tmp-chess-{int(time.time())}"
            rel_resp = requests.post(
                f"https://api.github.com/repos/{gh_repo}/releases",
                headers=gh_headers,
                json={"tag_name": tag, "name": tag, "draft": False, "prerelease": True},
                timeout=30,
            )
            if rel_resp.ok:
                rel_data = rel_resp.json()
                temp_release_id = rel_data["id"]
                up_url = rel_data["upload_url"].split("{")[0]
                asset_resp = requests.post(
                    f"{up_url}?name={local_mp4.name}",
                    headers={"Authorization": f"Bearer {gh_token}", "Content-Type": "video/mp4"},
                    data=local_mp4.read_bytes(),
                    timeout=120,
                )
                if asset_resp.ok:
                    media_url = asset_resp.json().get("browser_download_url")
                    if media_url:
                        create_resp = requests.post(
                            f"{base}/{ig_user_id}/media",
                            data={
                                "media_type": "REELS",
                                "video_url": media_url,
                                "caption": caption[:2200],
                                "share_to_feed": "true",
                                "access_token": token,
                            },
                            timeout=60,
                        )
                        create_data = create_resp.json()
                        if "id" in create_data:
                            creation_id = create_data["id"]
                            print(f"[IG] Container created via GitHub Release URL: {creation_id}")
                        else:
                            direct_err = f"gh_release_url create failed: {create_data}"
                            print(f"[IG] {direct_err}")

        # Strategy 2: Direct resumable upload straight from disk to Meta (local / fallback)
        if creation_id is None and local_mp4 is not None and local_mp4.is_file() and not is_ig_login:
            init_resp = requests.post(
                f"{base}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": caption[:2200],
                    "share_to_feed": "true",
                    "access_token": token,
                },
                timeout=60,
            )
            init_data = init_resp.json()
            if "id" in init_data and "uri" in init_data:
                creation_id = init_data["id"]
                upload_uri = init_data["uri"]
                file_bytes = local_mp4.read_bytes()
                up_resp = requests.post(
                    upload_uri,
                    headers={
                        "Authorization": f"OAuth {token}",
                        "offset": "0",
                        "file_size": str(len(file_bytes)),
                        "Content-Type": "application/octet-stream",
                    },
                    data=file_bytes,
                    timeout=180,
                )
                up_data = up_resp.json() if up_resp.content else {}
                if up_resp.status_code not in (200, 201) or (isinstance(up_data, dict) and up_data.get("success") is False):
                    direct_err = f"rupload failed ({up_resp.status_code}): {up_data}"
                    creation_id = None  # fall back to URL method
            else:
                direct_err = f"init failed: {init_data}"

        # Strategy 3: Public URL upload fallback (Cloudflare Tunnel)
        if creation_id is None:
            media_url = video_public_url
            live_base = (vals.get("PUBLIC_MEDIA_BASE_URL") or settings.PUBLIC_MEDIA_BASE_URL).strip().rstrip("/")
            if not media_url and live_base:
                media_url = f"{live_base}/outputs/{video_filename}"
            if not media_url:
                return {
                    "ok": False,
                    "platform": "instagram",
                    "error": f"Instagram upload failed ({direct_err or 'no local file'}) and no public URL fallback.",
                }
            create_resp = requests.post(
                f"{base}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "video_url": media_url,
                    "caption": caption[:2200],
                    "share_to_feed": "true",
                    "access_token": token,
                },
                timeout=60,
            )
            create_data = create_resp.json()
            if "id" not in create_data:
                return {"ok": False, "platform": "instagram", "error": str(create_data)}
            creation_id = create_data["id"]

        # Poll container status until FINISHED (up to 90s)
        status_code = "IN_PROGRESS"
        for _ in range(30):
            time.sleep(3)
            st_resp = requests.get(
                f"{base}/{creation_id}",
                params={"fields": "status_code,status", "access_token": token},
                timeout=30,
            )
            st_data = st_resp.json()
            status_code = st_data.get("status_code", "UNKNOWN")
            if status_code == "FINISHED":
                break
            if status_code in ("ERROR", "EXPIRED"):
                return {"ok": False, "platform": "instagram", "error": f"Reel processing failed: {st_data}"}

        if status_code != "FINISHED":
            return {"ok": False, "platform": "instagram", "error": f"Timed out waiting for Reel processing ({status_code})."}

        # Brief settle pause + 1 retry on Meta's transient 2207085 publish error
        time.sleep(3)
        pub_data: dict = {}
        for attempt in range(3):
            pub_resp = requests.post(
                f"{base}/{ig_user_id}/media_publish",
                data={
                    "creation_id": creation_id,
                    "access_token": token,
                },
                timeout=60,
            )
            pub_data = pub_resp.json()
            if "id" in pub_data:
                break
            print(f"[IG] media_publish attempt {attempt + 1}/3 failed: {pub_data}")
            time.sleep(6)
        if "id" not in pub_data:
            return {"ok": False, "platform": "instagram", "error": f"publish_failed: {pub_data}"}

        return {
            "ok": True,
            "platform": "instagram",
            "media_id": pub_data["id"],
        }
    except Exception as exc:
        return {"ok": False, "platform": "instagram", "error": str(exc)}
    finally:
        if temp_release_id is not None and gh_repo and gh_token:
            try:
                requests.delete(
                    f"https://api.github.com/repos/{gh_repo}/releases/{temp_release_id}",
                    headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
                    timeout=20,
                )
            except Exception:
                pass
