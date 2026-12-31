from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import MUSIC_DIR, OUTPUTS_DIR, STATIC_DIR, settings
from app.services.ai_writer import generate_creative_pack
from app.services.audio_sync import SUPPORTED_AUDIO_EXTS, build_audio_mix, list_local_songs
from app.services.pgn_analyzer import analyze_pgn
from app.services.renderer import render_chess_video
from app.services.thumbnail import generate_thumbnail
from app.services.tts_voice import generate_voiceover
from app.services.uploader import upload_to_instagram_reel, upload_to_youtube

app = FastAPI(title="Chess Shorts Studio")
app.mount("/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def _set_job(job_id: str, **updates) -> None:
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(updates)


class PublishRequest(BaseModel):
    job_id: Optional[str] = None
    video_file: str
    thumbnail_file: Optional[str] = None
    yt_title: str = ""
    yt_description: str = ""
    yt_tags: list[str] = []
    ig_caption: str = ""
    publish_youtube: bool = True
    publish_instagram: bool = True


def _run_pipeline(
    job_id: str,
    pgn: str,
    song_name: str,
    story: str,
    theme: str,
    pov_override: str,
    use_voiceover: bool,
    use_stockfish: bool,
    auto_publish_yt: bool,
    auto_publish_ig: bool,
    uploaded_song_path: Optional[Path],
) -> None:
    try:
        _set_job(job_id, status="running", progress=0.05, step="Analyzing PGN with Stockfish...")
        pov_arg = pov_override if pov_override in ("white", "black") else None
        analysis = analyze_pgn(pgn, use_stockfish=use_stockfish, pov_override=pov_arg)

        _set_job(job_id, progress=0.18, step="Generating POV storyline, captions & SEO...")
        pack = generate_creative_pack(
            analysis,
            song_name=song_name,
            user_story=story,
            include_narration=use_voiceover,
        )
        # Apply AI move captions back to analyzed moves
        for m in analysis.moves:
            cap = pack.move_captions.get(str(m.ply))
            if cap:
                m.caption = cap

        chosen_theme = pack.theme_key if theme == "auto" else theme

        job_stem = f"chess_{time.strftime('%Y%m%d_%H%M%S')}_{job_id[:6]}"
        vo_path: Optional[Path] = None
        if use_voiceover and pack.narration_script:
            _set_job(job_id, progress=0.25, step="Synthesizing free Edge-TTS voiceover...")
            vo_path = generate_voiceover(pack.narration_script, OUTPUTS_DIR / f"{job_stem}_vo.mp3")

        _set_job(job_id, progress=0.32, step="Detecting song beat drop & mixing chess SFX...")
        wav_path = OUTPUTS_DIR / f"{job_stem}_mix.wav"
        audio_plan = build_audio_mix(
            analysis=analysis,
            song_name=song_name,
            out_wav_path=wav_path,
            song_path_override=uploaded_song_path,
            voiceover_path=vo_path,
        )

        # Render 9:16 high-energy MP4
        mp4_path = OUTPUTS_DIR / f"{job_stem}.mp4"
        def on_progress(pct: float, msg: str) -> None:
            mapped = 0.35 + (pct * 0.50)
            _set_job(job_id, progress=round(mapped, 3), step=msg)

        render_chess_video(
            analysis=analysis,
            audio_wav_path=wav_path,
            out_mp4_path=mp4_path,
            hook_title=pack.hook_title,
            song_label=Path(audio_plan.song_name).stem,
            theme_name=chosen_theme,
            bpm=audio_plan.bpm,
            progress_cb=on_progress,
        )

        # Clean up large temp wav/vo files
        wav_path.unlink(missing_ok=True)
        if vo_path and vo_path.exists():
            vo_path.unlink(missing_ok=True)

        _set_job(job_id, progress=0.88, step="Creating high-contrast thumbnail...")
        thumb_path = OUTPUTS_DIR / f"{job_stem}_thumb.png"
        generate_thumbnail(
            analysis=analysis,
            out_png_path=thumb_path,
            hook_text=pack.thumbnail_text,
            theme_name=chosen_theme,
            song_name=song_name,
        )

        # Save metadata bundle alongside outputs
        meta = {
            "job_id": job_id,
            "video_file": mp4_path.name,
            "thumbnail_file": thumb_path.name,
            "video_url": f"/outputs/{mp4_path.name}",
            "thumbnail_url": f"/outputs/{thumb_path.name}",
            "analysis": {
                "white": analysis.white,
                "black": analysis.black,
                "winner": analysis.winner,
                "pov_side": analysis.pov_side,
                "opening": analysis.opening,
                "total_plies": analysis.total_plies,
                "used_stockfish": analysis.used_stockfish,
                "termination_note": analysis.termination_note,
                "duration_sec": analysis.target_duration,
                "peak_ply": analysis.peak_ply,
            },
            "audio": {
                "song_name": audio_plan.song_name,
                "used_music": audio_plan.used_music,
                "bpm": audio_plan.bpm,
                "song_start_sec": audio_plan.song_start_sec,
                "drop_time_in_song": audio_plan.drop_time_in_song,
            },
            "seo": pack.to_dict(),
            "uploads": {},
        }
        meta_path = OUTPUTS_DIR / f"{job_stem}.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        uploads: dict = {}
        if auto_publish_yt:
            _set_job(job_id, progress=0.92, step="Uploading Public Short to YouTube...")
            uploads["youtube"] = upload_to_youtube(
                video_path=mp4_path,
                title=pack.yt_title,
                description=pack.yt_description,
                tags=pack.yt_tags,
                thumbnail_path=thumb_path,
                privacy_status="public",
            )
        if auto_publish_ig:
            _set_job(job_id, progress=0.96, step="Publishing Public Reel to Instagram...")
            uploads["instagram"] = upload_to_instagram_reel(
                video_filename=mp4_path.name,
                caption=pack.ig_caption,
            )

        meta["uploads"] = uploads
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        _set_job(job_id, status="done", progress=1.0, step="Complete!", result=meta)
    except Exception as exc:
        _set_job(job_id, status="error", progress=1.0, step="Failed", error=str(exc))


@app.get("/", response_class=HTMLResponse)
def index():
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/api/status")
def api_status():
    return {
        "stockfish_available": settings.stockfish_available(),
        "stockfish_path": settings.STOCKFISH_PATH,
        "gemini_available": settings.gemini_available(),
        "gemini_model": settings.GEMINI_MODEL,
        "youtube_configured": settings.youtube_available(),
        "instagram_configured": settings.instagram_available(),
        "local_songs": list_local_songs(),
    }


@app.post("/api/upload-song")
async def api_upload_song(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in SUPPORTED_AUDIO_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format: {ext}")
    safe_name = Path(file.filename or f"song{ext}").name
    dest = MUSIC_DIR / safe_name
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"ok": True, "filename": safe_name, "local_songs": list_local_songs()}


@app.post("/api/generate")
async def api_generate(
    pgn: str = Form(...),
    song_name: str = Form(""),
    story: str = Form(""),
    theme: str = Form("auto"),
    pov_override: str = Form("auto"),
    use_voiceover: bool = Form(False),
    use_stockfish: bool = Form(True),
    auto_publish_yt: bool = Form(False),
    auto_publish_ig: bool = Form(False),
    song_file: Optional[UploadFile] = File(None),
):
    uploaded_path: Optional[Path] = None
    if song_file and song_file.filename:
        ext = Path(song_file.filename).suffix.lower()
        if ext in SUPPORTED_AUDIO_EXTS:
            safe_name = Path(song_file.filename).name
            uploaded_path = MUSIC_DIR / safe_name
            with uploaded_path.open("wb") as f:
                shutil.copyfileobj(song_file.file, f)
            if not song_name:
                song_name = safe_name

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0.0,
            "step": "Queued...",
            "result": None,
            "error": None,
        }

    t = threading.Thread(
        target=_run_pipeline,
        args=(
            job_id, pgn, song_name, story, theme, pov_override,
            use_voiceover, use_stockfish, auto_publish_yt, auto_publish_ig, uploaded_path,
        ),
        daemon=True,
    )
    t.start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def api_job_status(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/api/publish")
def api_publish(req: PublishRequest):
    video_path = OUTPUTS_DIR / Path(req.video_file).name
    if not video_path.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")
    thumb_path = OUTPUTS_DIR / Path(req.thumbnail_file).name if req.thumbnail_file else None
    out: dict = {}
    if req.publish_youtube:
        out["youtube"] = upload_to_youtube(
            video_path=video_path,
            title=req.yt_title,
            description=req.yt_description,
            tags=req.yt_tags,
            thumbnail_path=thumb_path if (thumb_path and thumb_path.is_file()) else None,
            privacy_status="public",
        )
    if req.publish_instagram:
        out["instagram"] = upload_to_instagram_reel(
            video_filename=video_path.name,
            caption=req.ig_caption,
        )
    return out


@app.get("/api/history")
def api_history():
    items = []
    for p in sorted(OUTPUTS_DIR.glob("chess_*.json"), reverse=True)[:15]:
        try:
            items.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return {"items": items}
