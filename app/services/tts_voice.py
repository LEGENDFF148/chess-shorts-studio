from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from app.config import settings


async def _synthesize_async(text: str, out_path: Path, voice: str) -> Path:
    import edge_tts

    out_path.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+8%")
    await communicate.save(str(out_path))
    return out_path


def generate_voiceover(text: str, out_mp3_path: Path, voice: Optional[str] = None) -> Optional[Path]:
    """Generate a free neural voiceover MP3 using Microsoft Edge-TTS."""
    clean = (text or "").strip()
    if not clean:
        return None
    chosen_voice = (voice or settings.DEFAULT_TTS_VOICE or "en-US-AndrewNeural").strip()
    try:
        asyncio.run(_synthesize_async(clean, out_mp3_path, chosen_voice))
        return out_mp3_path if out_mp3_path.is_file() else None
    except Exception:
        return None
