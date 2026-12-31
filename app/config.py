from pathlib import Path
import os
import shutil
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

MUSIC_DIR = BASE_DIR / "music"
OUTPUTS_DIR = BASE_DIR / "outputs"
ASSETS_DIR = BASE_DIR / "assets"
PIECES_DIR = ASSETS_DIR / "pieces"
STATIC_DIR = Path(__file__).resolve().parent / "static"

for d in (MUSIC_DIR, OUTPUTS_DIR, ASSETS_DIR, PIECES_DIR, STATIC_DIR):
    d.mkdir(parents=True, exist_ok=True)


def get_ffmpeg_exe() -> str:
    """Return system ffmpeg if available, else imageio-ffmpeg bundled binary."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "FFmpeg not found. Install imageio-ffmpeg or add ffmpeg to PATH."
        ) from exc


def _default_stockfish_path() -> str:
    env_path = os.getenv("STOCKFISH_PATH", "").strip()
    if env_path and Path(env_path).is_file():
        return env_path
    found = shutil.which("stockfish")
    if found:
        return found
    for candidate in (
        r"C:\Users\khan\Desktop\stockfish\stockfish-windows-x86-64-universal.exe",
        "/usr/games/stockfish",
        "/usr/bin/stockfish",
    ):
        if Path(candidate).is_file():
            return candidate
    return env_path or r"C:\Users\khan\Desktop\stockfish\stockfish-windows-x86-64-universal.exe"


class Settings:
    STOCKFISH_PATH: str = _default_stockfish_path()
    STOCKFISH_DEPTH: int = int(os.getenv("STOCKFISH_DEPTH", "12"))
    STOCKFISH_TIME_LIMIT: float = float(os.getenv("STOCKFISH_TIME_LIMIT", "0.08"))

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    DEFAULT_TTS_VOICE: str = os.getenv("DEFAULT_TTS_VOICE", "en-US-AndrewNeural").strip()

    YOUTUBE_CLIENT_SECRETS_FILE: str = os.getenv(
        "YOUTUBE_CLIENT_SECRETS_FILE", "client_secret.json"
    ).strip()
    YOUTUBE_TOKEN_FILE: str = os.getenv("YOUTUBE_TOKEN_FILE", "youtube_token.json").strip()
    YOUTUBE_DEFAULT_PRIVACY: str = os.getenv("YOUTUBE_DEFAULT_PRIVACY", "public").strip()

    IG_USER_ID: str = os.getenv("IG_USER_ID", "").strip()
    IG_ACCESS_TOKEN: str = os.getenv("IG_ACCESS_TOKEN", "").strip()
    PUBLIC_MEDIA_BASE_URL: str = os.getenv("PUBLIC_MEDIA_BASE_URL", "").strip().rstrip("/")

    def stockfish_available(self) -> bool:
        return bool(self.STOCKFISH_PATH) and Path(self.STOCKFISH_PATH).is_file()

    def gemini_available(self) -> bool:
        return bool(self.GEMINI_API_KEY)

    def youtube_available(self) -> bool:
        p = Path(self.YOUTUBE_CLIENT_SECRETS_FILE)
        if not p.is_absolute():
            p = BASE_DIR / p
        return p.is_file()

    def instagram_available(self) -> bool:
        return bool(self.IG_USER_ID and self.IG_ACCESS_TOKEN)


settings = Settings()
