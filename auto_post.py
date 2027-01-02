"""Headless scheduled auto-poster for Chess Shorts Studio.

Picks an unposted chess game (sacrifice, opening trap, gambit, endgame) or live Lichess game,
analyzes decisive turning points with Stockfish, generates viral POV/SEO with Gemini,
renders the 9:16 animated Short + thumbnail, and publishes Public to YouTube & Instagram.

Usage:
  python auto_post.py --slot morning --dry-run
  python auto_post.py --slot evening --category gambit
  python auto_post.py --slot morning --live
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time
from pathlib import Path

import requests

from app.config import MUSIC_DIR, OUTPUTS_DIR, settings
from app.services.ai_writer import generate_creative_pack
from app.services.audio_sync import SUPPORTED_AUDIO_EXTS, build_audio_mix
from app.services.pgn_analyzer import analyze_pgn
from app.services.pgn_fetcher import mark_game_posted, pick_next_game
from app.services.renderer import render_chess_video
from app.services.thumbnail import generate_thumbnail
from app.services.tts_voice import generate_voiceover
from app.services.uploader import upload_to_instagram_reel, upload_to_youtube


def send_telegram(text: str) -> None:
    tok = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not (tok and chat_id):
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{tok}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000]},
            timeout=20,
        )
    except Exception as exc:
        print(f"[Telegram] Warning: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated Chess Shorts & Reels Poster")
    parser.add_argument("--slot", choices=["morning", "evening"], default="morning")
    parser.add_argument("--category", default="any", help="any|sacrifice|opening_trap|gambit|endgame")
    parser.add_argument("--live", action="store_true", help="Prefer fetching live game from Lichess API")
    parser.add_argument("--dry-run", action="store_true", help="Render video & thumbnail without uploading")
    parser.add_argument("--skip-yt", action="store_true")
    parser.add_argument("--skip-ig", action="store_true")
    args = parser.parse_args()

    print(f"[AutoPost] Slot={args.slot} | Category={args.category} | DryRun={args.dry_run}")
    game = pick_next_game(slot=args.slot, category_override=args.category, prefer_live=args.live)
    print(f"[Game] {game.title} ({game.category}, source={game.source}, id={game.game_id})")

    analysis = analyze_pgn(game.pgn, use_stockfish=settings.stockfish_available())
    print(f"[Stockfish] used={analysis.used_stockfish} | winner={analysis.winner} | dur={analysis.target_duration}s")
    tp_list = [(m.move_number, m.san, m.turning_point_reason) for m in analysis.moves if m.is_turning_point]
    print(f"[TurningPoints] {tp_list}")

    pack = generate_creative_pack(
        analysis,
        song_name=game.song_vibe,
        user_story=game.story,
        include_narration=True,
    )
    for m in analysis.moves:
        if str(m.ply) in pack.move_captions:
            m.caption = pack.move_captions[str(m.ply)]
    print(f"[Gemini] used={pack.used_gemini} | theme={pack.theme_key} | title={pack.yt_title}")

    # Prefer copyright-free bundled tracks (*_KevinMacLeod.mp3) so YT/IG never strike audio!
    all_songs = [p for p in MUSIC_DIR.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS] if MUSIC_DIR.exists() else []
    safe_songs = [p for p in all_songs if "kevinmacleod" in p.name.lower() or "cc0" in p.name.lower() or "royaltyfree" in p.name.lower()]
    chosen_song = random.choice(safe_songs) if safe_songs else None
    track_label = chosen_song.stem.replace("_KevinMacLeod", "").replace("_", " ") if chosen_song else game.song_vibe
    print(f"[Music] chosen={chosen_song.name if chosen_song else 'built-in cinematic synth'} (safe={bool(chosen_song)})")

    stem = f"auto_{time.strftime('%Y%m%d_%H%M%S')}_{args.slot}"
    wav_path = OUTPUTS_DIR / f"{stem}_mix.wav"
    mp4_path = OUTPUTS_DIR / f"{stem}.mp4"
    thumb_path = OUTPUTS_DIR / f"{stem}_thumb.png"
    meta_path = OUTPUTS_DIR / f"{stem}.json"
    vo_path = None
    if pack.narration_script:
        vo_path = generate_voiceover(pack.narration_script, OUTPUTS_DIR / f"{stem}_vo.mp3")
        print(f"[TTS] generated={bool(vo_path)}")

    audio_plan = build_audio_mix(
        analysis=analysis,
        song_name=track_label,
        out_wav_path=wav_path,
        song_path_override=chosen_song,
        voiceover_path=vo_path,
    )
    chosen_theme = pack.theme_key if game.theme == "auto" else game.theme
    render_chess_video(
        analysis=analysis,
        audio_wav_path=wav_path,
        out_mp4_path=mp4_path,
        hook_title=pack.hook_title,
        song_label=track_label,
        theme_name=chosen_theme,
        bpm=audio_plan.bpm,
    )
    wav_path.unlink(missing_ok=True)
    if vo_path and vo_path.exists():
        vo_path.unlink(missing_ok=True)
    generate_thumbnail(
        analysis=analysis,
        out_png_path=thumb_path,
        hook_text=pack.thumbnail_text,
        theme_name=chosen_theme,
        song_name=track_label,
    )
    print(f"[Render] Saved {mp4_path.name} ({mp4_path.stat().st_size:,} bytes) & {thumb_path.name}")

    # Automatic CC-BY 4.0 attribution for YouTube-safe Kevin MacLeod tracks
    yt_desc = pack.yt_description
    ig_cap = pack.ig_caption
    if chosen_song and "kevinmacleod" in chosen_song.name.lower():
        credit = (
            f"\n\nMusic: \"{track_label}\" by Kevin MacLeod (incompetech.com) — "
            "Licensed under Creative Commons: By Attribution 4.0 License."
        )
        yt_desc = (yt_desc + credit)[:4900]
        ig_cap = (ig_cap + f"\n\n🎵 Music: {track_label} — Kevin MacLeod (CC BY 4.0)")[:2100]

    uploads: dict = {}
    if not args.dry_run:
        if not args.skip_yt:
            uploads["youtube"] = upload_to_youtube(
                video_path=mp4_path,
                title=pack.yt_title,
                description=yt_desc,
                tags=pack.yt_tags,
                thumbnail_path=thumb_path,
                privacy_status="public",
            )
            print(f"[YT] {uploads['youtube']}")

        if not args.skip_ig:
            uploads["instagram"] = upload_to_instagram_reel(
                video_filename=mp4_path.name,
                caption=ig_cap,
                video_path=mp4_path,
                thumbnail_path=thumb_path,
            )
            print(f"[IG] {uploads['instagram']}")

        yt_ok = bool(uploads.get("youtube", {}).get("ok"))
        ig_ok = bool(uploads.get("instagram", {}).get("ok"))
        if yt_ok or ig_ok:
            mark_game_posted(game.game_id)

        yt_line = uploads.get("youtube", {}).get("url") or uploads.get("youtube", {}).get("error", "skipped")
        ig_line = uploads.get("instagram", {}).get("url") or uploads.get("instagram", {}).get("media_id") or uploads.get("instagram", {}).get("error", "skipped")
        send_telegram(
            f"♟️ Chess Auto-Post ({args.slot})\n"
            f"Game: {game.title}\n"
            f"YT: {yt_line}\n"
            f"IG: {ig_line}"
        )
        if not (yt_ok or ig_ok):
            raise RuntimeError(f"All uploads failed! YT={yt_line} | IG={ig_line}")
    else:
        print("[DryRun] Skipping uploads and history update.")

    meta_path.write_text(json.dumps({
        "game": {"id": game.game_id, "title": game.title, "category": game.category, "source": game.source},
        "video_file": mp4_path.name,
        "thumbnail_file": thumb_path.name,
        "seo": pack.to_dict(),
        "uploads": uploads,
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
