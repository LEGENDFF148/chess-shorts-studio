from __future__ import annotations

import difflib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import soundfile as sf

from app.config import MUSIC_DIR, get_ffmpeg_exe
from app.services.pgn_analyzer import GameAnalysis

SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}
SAMPLE_RATE = 44100


@dataclass
class AudioPlan:
    song_path: Optional[Path]
    song_name: str
    bpm: float
    song_start_sec: float
    drop_time_in_song: float
    mixed_wav_path: Path
    used_music: bool


def list_local_songs() -> list[str]:
    if not MUSIC_DIR.exists():
        return []
    return sorted(
        p.name for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS
    )


def find_song_file(song_query: str) -> Optional[Path]:
    """Fuzzy-match a song name or filename inside music/."""
    if not song_query or not song_query.strip():
        return None
    q = song_query.strip().lower()
    songs = [
        p for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_EXTS
    ]
    if not songs:
        return None

    # Exact match or substring match first
    for p in songs:
        if p.name.lower() == q or p.stem.lower() == q:
            return p
    for p in songs:
        if q in p.stem.lower() or p.stem.lower() in q:
            return p

    # Fuzzy match
    stems = [p.stem.lower() for p in songs]
    matches = difflib.get_close_matches(q, stems, n=1, cutoff=0.35)
    if matches:
        return next(p for p in songs if p.stem.lower() == matches[0])
    return None


def detect_bpm_and_drop(audio_path: Path, video_duration: float, climax_time: float) -> tuple[float, float, float]:
    """Return (bpm, song_start_sec, drop_time_in_song)."""
    try:
        import librosa

        y, sr = librosa.load(str(audio_path), sr=22050, mono=True, duration=180.0)
        total_song_sec = len(y) / sr
        if total_song_sec < 1.0:
            return 120.0, 0.0, 0.0

        tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
        bpm = float(np.atleast_1d(tempo)[0])
        if bpm < 50 or bpm > 220:
            bpm = 120.0

        # Detect energy drop: biggest upward jump in RMS energy over a 1.5s window
        hop = 512
        rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
        win = max(1, int(1.5 * sr / hop))
        kernel = np.ones(win) / win
        smooth = np.convolve(rms, kernel, mode="same")
        diff = np.zeros_like(smooth)
        if len(smooth) > win * 2:
            diff[win:] = smooth[win:] - smooth[:-win]

        # Avoid picking the very first 2 seconds or last 3 seconds
        start_idx = int(2.0 * sr / hop)
        end_idx = max(start_idx + 1, len(diff) - int(3.0 * sr / hop))
        # Also prefer drops at least somewhat into the track so we have room before climax
        best_idx = start_idx + int(np.argmax(diff[start_idx:end_idx]))
        drop_sec = best_idx * hop / sr

        # Align drop_sec with climax_time in the video
        song_start = max(0.0, drop_sec - climax_time)
        if song_start + video_duration > total_song_sec:
            song_start = max(0.0, total_song_sec - video_duration)

        return round(bpm, 1), round(song_start, 2), round(drop_sec, 2)
    except Exception:
        return 120.0, 0.0, 0.0


def _decode_audio_segment(audio_path: Path, start_sec: float, duration_sec: float, out_wav: Path) -> None:
    ffmpeg = get_ffmpeg_exe()
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{max(0.0, start_sec):.3f}",
        "-t", f"{max(1.0, duration_sec):.3f}",
        "-i", str(audio_path),
        "-ar", str(SAMPLE_RATE),
        "-ac", "2",
        "-f", "wav",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _synth_move_click(sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, 0.06, int(sr * 0.06), endpoint=False)
    sig = 0.55 * np.sin(2 * np.pi * (420 * np.exp(-t * 40)) * t) * np.exp(-t * 65)
    sig += 0.25 * np.sin(2 * np.pi * 1250 * t) * np.exp(-t * 110)
    return sig.astype(np.float32)


def _synth_capture_slam(sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, 0.14, int(sr * 0.14), endpoint=False)
    body = 0.75 * np.sin(2 * np.pi * (190 * np.exp(-t * 18)) * t) * np.exp(-t * 28)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.35, len(t)) * np.exp(-t * 55)
    return np.clip(body + noise, -1.0, 1.0).astype(np.float32)


def _synth_check_chime(sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, 0.28, int(sr * 0.28), endpoint=False)
    sig = (
        0.45 * np.sin(2 * np.pi * 660 * t)
        + 0.32 * np.sin(2 * np.pi * 990 * t)
    ) * np.exp(-t * 12)
    return sig.astype(np.float32)


def _synth_brilliant_shimmer(sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, 0.45, int(sr * 0.45), endpoint=False)
    sig = (
        0.30 * np.sin(2 * np.pi * 523.25 * t)
        + 0.28 * np.sin(2 * np.pi * 783.99 * t)
        + 0.26 * np.sin(2 * np.pi * 1046.50 * t)
    ) * np.exp(-t * 7)
    return sig.astype(np.float32)


def _synth_checkmate_boom(sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, 1.15, int(sr * 1.15), endpoint=False)
    freq = 120 * np.exp(-t * 3.8) + 38
    sub = 0.85 * np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * 3.0)
    chord = (
        0.18 * np.sin(2 * np.pi * 220 * t)
        + 0.16 * np.sin(2 * np.pi * 330 * t)
    ) * np.exp(-t * 2.5)
    return np.clip(sub + chord, -1.0, 1.0).astype(np.float32)


def _overlay(track: np.ndarray, sfx: np.ndarray, start_sec: float, gain: float) -> None:
    idx = int(start_sec * SAMPLE_RATE)
    if idx < 0 or idx >= track.shape[0]:
        return
    end = min(track.shape[0], idx + len(sfx))
    seg_len = end - idx
    if seg_len <= 0:
        return
    scaled = sfx[:seg_len] * gain
    track[idx:end, 0] += scaled
    track[idx:end, 1] += scaled


def build_audio_mix(
    analysis: GameAnalysis,
    song_name: str,
    out_wav_path: Path,
    song_path_override: Optional[Path] = None,
    voiceover_path: Optional[Path] = None,
    sfx_volume: float = 0.65,
    music_volume: float = 0.58,
) -> AudioPlan:
    total_samples = int(np.ceil(analysis.target_duration * SAMPLE_RATE))
    mix = np.zeros((total_samples, 2), dtype=np.float32)

    song_path = song_path_override if (song_path_override and song_path_override.is_file()) else find_song_file(song_name)
    peak_move = next((m for m in analysis.moves if m.ply == analysis.peak_ply), analysis.moves[-1])
    climax_time = peak_move.start_time

    bpm = 120.0
    song_start_sec = 0.0
    drop_sec = 0.0
    used_music = False

    temp_music_wav = out_wav_path.with_suffix(".music_tmp.wav")
    if song_path is not None:
        bpm, song_start_sec, drop_sec = detect_bpm_and_drop(song_path, analysis.target_duration, climax_time)
        try:
            _decode_audio_segment(song_path, song_start_sec, analysis.target_duration, temp_music_wav)
            data, sr = sf.read(str(temp_music_wav), dtype="float32", always_2d=True)
            n = min(total_samples, data.shape[0])
            music_gain = music_volume * (0.55 if voiceover_path else 1.0)
            mix[:n, :] += data[:n, :2] * music_gain
            # Smooth fade-out on final 1.4s
            fade_len = min(int(1.4 * SAMPLE_RATE), n)
            if fade_len > 0:
                fade = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)[:, None]
                mix[n - fade_len:n, :] *= fade
            used_music = True
        except Exception:
            used_music = False
        finally:
            if temp_music_wav.exists():
                temp_music_wav.unlink(missing_ok=True)

    # Synthesize crisp chess SFX synced to every move
    s_move = _synth_move_click()
    s_cap = _synth_capture_slam()
    s_chk = _synth_check_chime()
    s_bril = _synth_brilliant_shimmer()
    s_mate = _synth_checkmate_boom()

    for m in analysis.moves:
        if m.tag == "checkmate":
            _overlay(mix, s_mate, m.start_time, sfx_volume * 0.95)
        elif m.tag in ("brilliant", "sacrifice"):
            _overlay(mix, s_bril, m.start_time, sfx_volume * 0.72)
            _overlay(mix, s_cap if m.is_capture else s_move, m.start_time, sfx_volume * 0.55)
        elif m.tag == "check":
            _overlay(mix, s_chk, m.start_time, sfx_volume * 0.65)
            _overlay(mix, s_move, m.start_time, sfx_volume * 0.45)
        elif m.is_capture:
            _overlay(mix, s_cap, m.start_time, sfx_volume * 0.68)
        else:
            _overlay(mix, s_move, m.start_time, sfx_volume * 0.42)

    # Built-in cinematic dark synth beat bed if no MP3 file was provided
    if not used_music:
        dur = analysis.target_duration
        beat_interval = 60.0 / max(80.0, bpm)
        n_total = mix.shape[0]
        t_all = np.linspace(0, dur, n_total, endpoint=False, dtype=np.float32)

        # Dark moody minor chord pad (A minor / F / C / G progression every 4 beats)
        bar_len = beat_interval * 4.0
        chords = [
            (110.0, 130.81, 164.81),  # Am
            (87.31, 110.00, 130.81),  # F
            (130.81, 164.81, 196.00), # C
            (98.00, 123.47, 146.83),  # G
        ]
        pad_gain = 0.085 if not voiceover_path else 0.04
        for b_idx in range(int(np.ceil(dur / bar_len))):
            s0 = int(b_idx * bar_len * SAMPLE_RATE)
            s1 = min(n_total, int((b_idx + 1) * bar_len * SAMPLE_RATE))
            if s1 <= s0:
                continue
            seg_t = t_all[s0:s1] - t_all[s0]
            f1, f2, f3 = chords[b_idx % len(chords)]
            # Soft warm detuned pad envelope
            env = np.minimum(1.0, seg_t / 0.25) * np.minimum(1.0, ((s1 - s0) / SAMPLE_RATE - seg_t) / 0.25)
            pad = (
                0.42 * np.sin(2 * np.pi * f1 * seg_t)
                + 0.30 * np.sin(2 * np.pi * f2 * seg_t)
                + 0.28 * np.sin(2 * np.pi * f3 * seg_t)
                + 0.18 * np.sin(2 * np.pi * (f1 * 0.5) * seg_t)
            ) * env * pad_gain
            mix[s0:s1, 0] += pad
            mix[s0:s1, 1] += pad

        # Punchy kick + snare + hi-hat groove (intensifies after climax!)
        rng = np.random.default_rng(7)
        beat_idx = 0
        t_cur = 0.0
        while t_cur < dur - 0.3:
            is_drop = t_cur >= (climax_time - 0.05)
            # Kick on every beat (stronger after drop)
            t_beat = np.linspace(0, 0.19, int(SAMPLE_RATE * 0.19), endpoint=False)
            kick = (0.42 if is_drop else 0.28) * np.sin(2 * np.pi * np.cumsum(115 * np.exp(-t_beat * 22) + 38) / SAMPLE_RATE) * np.exp(-t_beat * 15)
            _overlay(mix, kick.astype(np.float32), t_cur, 0.72)

            # Snare/clap on beats 2 & 4
            if beat_idx % 2 == 1:
                t_sn = np.linspace(0, 0.12, int(SAMPLE_RATE * 0.12), endpoint=False)
                snare = rng.normal(0, 0.22, len(t_sn)) * np.exp(-t_sn * 38)
                _overlay(mix, snare.astype(np.float32), t_cur, 0.60 if is_drop else 0.36)

            # Eighth-note crisp hi-hat tick
            for sub in (0.0, 0.5):
                ht = t_cur + sub * beat_interval
                t_hh = np.linspace(0, 0.04, int(SAMPLE_RATE * 0.04), endpoint=False)
                hh = rng.normal(0, 0.12, len(t_hh)) * np.exp(-t_hh * 120)
                _overlay(mix, hh.astype(np.float32), ht, 0.40 if is_drop else 0.22)

            t_cur += beat_interval
            beat_idx += 1

        # Smooth fade-out on final 1.2s
        fade_len = min(int(1.2 * SAMPLE_RATE), n_total)
        if fade_len > 0:
            fade = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)[:, None]
            mix[n_total - fade_len:n_total, :] *= fade

    # Mix optional Edge-TTS voiceover on top
    temp_vo_wav = out_wav_path.with_suffix(".vo_tmp.wav")
    if voiceover_path and voiceover_path.is_file():
        try:
            _decode_audio_segment(voiceover_path, 0.0, analysis.target_duration, temp_vo_wav)
            vo, _ = sf.read(str(temp_vo_wav), dtype="float32", always_2d=True)
            n = min(total_samples, vo.shape[0])
            mix[:n, :] += vo[:n, :2] * 0.95
        except Exception:
            pass
        finally:
            if temp_vo_wav.exists():
                temp_vo_wav.unlink(missing_ok=True)

    # Soft limiter to prevent clipping
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.96:
        mix = mix * (0.96 / peak)

    out_wav_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav_path), mix, SAMPLE_RATE, subtype="PCM_16")

    return AudioPlan(
        song_path=song_path,
        song_name=song_path.name if song_path else (song_name or "Chess SFX Pulse"),
        bpm=bpm,
        song_start_sec=song_start_sec,
        drop_time_in_song=drop_sec,
        mixed_wav_path=out_wav_path,
        used_music=used_music,
    )
