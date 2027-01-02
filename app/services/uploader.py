from __future__ import annotations

import os
import socket
import time
from pathlib import Path
from typing import Optional

import requests
import urllib3.util.connection as urllib3_cn

from app.config import BASE_DIR, settings

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]


def _force_ipv4_session() -> requests.Session:
    """Create a requests.Session pinned to IPv4 (avoids known Meta IPv6 2207085 errors)."""
    try:
        urllib3_cn.allowed_gai_family = lambda: socket.AF_INET
    except Exception:
        pass
    sess = requests.Session()
    return sess


def _resolve_cdn_url(url: str, sess: requests.Session) -> str:
    """Resolve GitHub Release 302 redirect to the final objects.githubusercontent.com URL."""
    try:
        r = sess.head(url, allow_redirects=True, timeout=20)
        if r.ok and r.url:
            return r.url
    except Exception:
        pass
    return url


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


def _preflight_ig_check(sess: requests.Session, base: str, ig_user_id: str, token: str, is_ig_login: bool) -> None:
    """Log helpful IG account, quota, and FB Page-link diagnostics (helps catch 2207085 root causes)."""
    try:
        prof = sess.get(f"{base}/{ig_user_id}", params={"fields": "id,username", "access_token": token}, timeout=20).json()
        print(f"[IG PreFlight] Account: {prof}")
        lim = sess.get(
            f"{base}/{ig_user_id}/content_publishing_limit",
            params={"fields": "quota_usage,config", "access_token": token},
            timeout=20,
        ).json()
        print(f"[IG PreFlight] Quota: {lim}")
        if not is_ig_login:
            perms = sess.get(f"{base}/me/permissions", params={"access_token": token}, timeout=20).json()
            granted = {p["permission"] for p in perms.get("data", []) if p.get("status") == "granted"}
            missing = [p for p in ("instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement") if p not in granted]
            if missing:
                print(f"[IG PreFlight] WARNING missing scopes: {missing} (common cause of Meta error 2207085!)")
            pages = sess.get(
                f"{base}/me/accounts",
                params={"fields": "id,name,is_published,instagram_business_account{id}", "access_token": token},
                timeout=20,
            ).json()
            if not pages.get("data"):
                print("[IG PreFlight] WARNING /me/accounts returned [] — verify IG account is linked to an active published Facebook Page & selected in token!")
            else:
                print(f"[IG PreFlight] Linked Pages: {pages.get('data')}")
    except Exception as exc:
        print(f"[IG PreFlight] Diagnostic skipped: {exc}")


def _upload_release_asset(
    upload_base_url: str,
    file_path: Path,
    content_type: str,
    gh_token: str,
    sess: requests.Session,
) -> Optional[str]:
    resp = sess.post(
        f"{upload_base_url}?name={file_path.name}",
        headers={"Authorization": f"Bearer {gh_token}", "Content-Type": content_type},
        data=file_path.read_bytes(),
        timeout=150,
    )
    if not resp.ok:
        print(f"[IG] Release asset upload failed ({resp.status_code}): {resp.text[:300]}")
        return None
    raw_url = resp.json().get("browser_download_url")
    return _resolve_cdn_url(raw_url, sess) if raw_url else None


def _poll_and_publish(
    sess: requests.Session,
    base: str,
    ig_user_id: str,
    creation_id: str,
    token: str,
    max_polls: int = 36,
) -> dict:
    """Poll container status until FINISHED, settle briefly, then publish with retries."""
    status_code = "IN_PROGRESS"
    for i in range(max_polls):
        time.sleep(5)
        st_resp = sess.get(
            f"{base}/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=30,
        )
        st_data = st_resp.json()
        status_code = st_data.get("status_code", "UNKNOWN")
        if i % 3 == 0 or status_code in ("FINISHED", "ERROR", "EXPIRED"):
            print(f"[IG] Container {creation_id} poll {i + 1}: {status_code} ({st_data.get('status', '')})")
        if status_code == "FINISHED":
            break
        if status_code in ("ERROR", "EXPIRED"):
            return {"ok": False, "error": f"processing_failed: {st_data}", "subcode": None}

    if status_code != "FINISHED":
        return {"ok": False, "error": f"processing_timeout: {status_code}", "subcode": None}

    # Short settle delay before publish
    time.sleep(4)
    pub_data: dict = {}
    subcode = None
    for attempt in range(3):
        pub_resp = sess.post(
            f"{base}/{ig_user_id}/media_publish",
            data={"creation_id": creation_id, "access_token": token},
            timeout=60,
        )
        pub_data = pub_resp.json()
        if "id" in pub_data:
            media_id = pub_data["id"]
            permalink = f"https://www.instagram.com/reel/{media_id}/"
            try:
                perm = sess.get(
                    f"{base}/{media_id}",
                    params={"fields": "permalink", "access_token": token},
                    timeout=20,
                ).json()
                if perm.get("permalink"):
                    permalink = perm["permalink"]
            except Exception:
                pass
            return {"ok": True, "platform": "instagram", "media_id": media_id, "url": permalink}

        err_obj = pub_data.get("error", {}) if isinstance(pub_data, dict) else {}
        subcode = err_obj.get("error_subcode")
        print(f"[IG] media_publish attempt {attempt + 1}/3 failed (subcode={subcode}): {pub_data}")
        time.sleep(6 * (attempt + 1))

    return {"ok": False, "error": f"publish_failed: {pub_data}", "subcode": subcode}


def upload_to_instagram_reel(
    video_filename: str,
    caption: str,
    video_public_url: Optional[str] = None,
    video_path: Optional[Path] = None,
    thumbnail_path: Optional[Path] = None,
) -> dict:
    """Publish a Reel directly as Public via Instagram Graph API.

    Hardened against Meta error_subcode 2207085:
    - Pins requests to IPv4
    - Runs pre-flight account / quota / FB Page-link diagnostic
    - Prefers temp GitHub Release with resolved final CDN URL (+ optional cover_url)
    - Automatically falls back to direct resumable rupload if URL container publish fails
    - Retries media_publish cleanly & fetches live permalink
    """
    from dotenv import dotenv_values

    vals = dotenv_values(BASE_DIR / ".env")
    ig_user_id = (os.getenv("IG_USER_ID") or vals.get("IG_USER_ID") or settings.IG_USER_ID).strip()
    token = (os.getenv("IG_ACCESS_TOKEN") or vals.get("IG_ACCESS_TOKEN") or settings.IG_ACCESS_TOKEN).strip()
    if not (ig_user_id and token):
        return {
            "ok": False,
            "platform": "instagram",
            "error": "Missing IG_USER_ID or IG_ACCESS_TOKEN.",
        }

    is_ig_login = token.startswith("IG")
    base = "https://graph.instagram.com/v21.0" if is_ig_login else "https://graph.facebook.com/v21.0"
    sess = _force_ipv4_session()

    local_mp4 = video_path
    if local_mp4 is None:
        candidate = BASE_DIR / "outputs" / Path(video_filename).name
        if candidate.is_file():
            local_mp4 = candidate

    _preflight_ig_check(sess, base, ig_user_id, token, is_ig_login)

    temp_release_id = None
    gh_repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    gh_token = os.getenv("GITHUB_TOKEN", "").strip()
    errors: list[str] = []

    try:
        # Strategy 1: Temp GitHub Release with resolved CDN URL + optional cover_url
        if local_mp4 is not None and local_mp4.is_file() and gh_repo and gh_token:
            gh_headers = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"}
            tag = f"tmp-chess-{int(time.time())}"
            rel_resp = sess.post(
                f"https://api.github.com/repos/{gh_repo}/releases",
                headers=gh_headers,
                json={"tag_name": tag, "name": tag, "draft": False, "prerelease": True},
                timeout=30,
            )
            if rel_resp.ok:
                rel_data = rel_resp.json()
                temp_release_id = rel_data["id"]
                up_url = rel_data["upload_url"].split("{")[0]
                media_url = _upload_release_asset(up_url, local_mp4, "video/mp4", gh_token, sess)
                cover_url = None
                if thumbnail_path and thumbnail_path.is_file():
                    cover_url = _upload_release_asset(up_url, thumbnail_path, "image/png", gh_token, sess)
                if media_url:
                    payload = {
                        "media_type": "REELS",
                        "video_url": media_url,
                        "caption": caption[:2100],
                        "share_to_feed": "true",
                        "access_token": token,
                    }
                    if cover_url:
                        payload["cover_url"] = cover_url
                    print(f"[IG] Creating container via resolved CDN URL (cover={'yes' if cover_url else 'no'})...")
                    create_data = sess.post(f"{base}/{ig_user_id}/media", data=payload, timeout=60).json()
                    if "id" in create_data:
                        res = _poll_and_publish(sess, base, ig_user_id, create_data["id"], token)
                        if res.get("ok"):
                            return res
                        errors.append(f"gh_url={res.get('error')}")
                    else:
                        errors.append(f"gh_url_create={create_data}")
                else:
                    errors.append("gh_url=asset_upload_failed")
            else:
                errors.append(f"gh_release_create={rel_resp.status_code}:{rel_resp.text[:200]}")

        # Strategy 2: Direct resumable binary upload to Meta (local / fallback if Strategy 1 hit 2207085)
        if local_mp4 is not None and local_mp4.is_file() and not is_ig_login:
            print("[IG] Trying Strategy 2: direct resumable binary upload (rupload)...")
            init_data = sess.post(
                f"{base}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": caption[:2100],
                    "share_to_feed": "true",
                    "access_token": token,
                },
                timeout=60,
            ).json()
            if "id" in init_data and "uri" in init_data:
                cid = init_data["id"]
                file_bytes = local_mp4.read_bytes()
                up_resp = sess.post(
                    init_data["uri"],
                    headers={
                        "Authorization": f"OAuth {token}",
                        "offset": "0",
                        "file_size": str(len(file_bytes)),
                        "Content-Type": "application/octet-stream",
                    },
                    data=file_bytes,
                    timeout=180,
                )
                if up_resp.status_code in (200, 201):
                    res = _poll_and_publish(sess, base, ig_user_id, cid, token)
                    if res.get("ok"):
                        return res
                    errors.append(f"rupload={res.get('error')}")
                else:
                    errors.append(f"rupload_post={up_resp.status_code}:{up_resp.text[:200]}")
            else:
                errors.append(f"rupload_init={init_data}")

        # Strategy 3: Explicit public media URL fallback (e.g. Cloudflare Tunnel)
        live_base = (os.getenv("PUBLIC_MEDIA_BASE_URL") or vals.get("PUBLIC_MEDIA_BASE_URL") or settings.PUBLIC_MEDIA_BASE_URL).strip().rstrip("/")
        media_url = video_public_url or (f"{live_base}/outputs/{video_filename}" if live_base else "")
        if media_url:
            print("[IG] Trying Strategy 3: PUBLIC_MEDIA_BASE_URL...")
            create_data = sess.post(
                f"{base}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "video_url": media_url,
                    "caption": caption[:2100],
                    "share_to_feed": "true",
                    "access_token": token,
                },
                timeout=60,
            ).json()
            if "id" in create_data:
                res = _poll_and_publish(sess, base, ig_user_id, create_data["id"], token)
                if res.get("ok"):
                    return res
                errors.append(f"public_url={res.get('error')}")
            else:
                errors.append(f"public_url_create={create_data}")

        return {
            "ok": False,
            "platform": "instagram",
            "error": " | ".join(errors) or "No upload strategy succeeded.",
        }
    except Exception as exc:
        return {"ok": False, "platform": "instagram", "error": str(exc)}
    finally:
        if temp_release_id is not None and gh_repo and gh_token:
            try:
                sess.delete(
                    f"https://api.github.com/repos/{gh_repo}/releases/{temp_release_id}",
                    headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
                    timeout=20,
                )
            except Exception:
                pass
