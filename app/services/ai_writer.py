from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Optional

from app.config import settings
from app.services.pgn_analyzer import GameAnalysis


@dataclass
class CreativePack:
    theme_key: str
    hook_title: str
    thumbnail_text: str
    yt_title: str
    yt_description: str
    yt_tags: list[str]
    ig_caption: str
    narration_script: str
    move_captions: dict[str, str] = field(default_factory=dict)  # str(ply) -> caption
    used_gemini: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _infer_theme_local(song_name: str, user_story: str) -> str:
    blob = f"{song_name} {user_story}".lower()
    if any(w in blob for w in ("villain", "dark", "revenge", "rage", "blood", "destroy", "evil", "war", "killer")):
        return "villain"
    if any(w in blob for w in ("phonk", "drift", "sigma", "metamorphosis", "neon", "trap", "bass", "hype")):
        return "phonk"
    if any(w in blob for w in ("cold", "calm", "ice", "silent", "sad", "piano", "frozen", "focus")):
        return "cold"
    if any(w in blob for w in ("genius", "brilliant", "magic", "master", "iq", "clean")):
        return "brilliant"
    return "epic"


def _build_local_fallback(
    analysis: GameAnalysis,
    song_name: str,
    user_story: str,
    include_narration: bool,
) -> CreativePack:
    theme_key = _infer_theme_local(song_name, user_story)
    winner_name = analysis.white if analysis.winner == "white" else (analysis.black if analysis.winner == "black" else analysis.white)
    loser_name = analysis.black if analysis.winner == "white" else analysis.white
    peak_move = next((m for m in analysis.moves if m.ply == analysis.peak_ply), analysis.moves[-1])

    story_hint = user_story.strip()
    if peak_move.is_turning_point and not peak_move.is_checkmate:
        hook = f"THE MOVE THAT DECIDED IT: {peak_move.san}"
        thumb = "GAME DECIDER!"
    elif peak_move.tag == "checkmate":
        hook = f"HE ENDED IT IN {peak_move.move_number} MOVES"
        thumb = f"MATE IN {peak_move.move_number}!"
    elif peak_move.tag in ("brilliant", "sacrifice"):
        hook = f"THE {peak_move.san} SACRIFICE"
        thumb = "PURE GENIUS!"
    else:
        hook = f"{winner_name.upper()} DOMINATES"
        thumb = "COLD WIN"

    if story_hint:
        hook = story_hint.upper()[:42]

    move_captions: dict[str, str] = {}
    for m in analysis.moves:
        if m.is_turning_point and not m.is_checkmate:
            move_captions[str(m.ply)] = m.turning_point_reason or f"The move that decided the game: {m.san}!"
        elif m.tag == "checkmate":
            move_captions[str(m.ply)] = f"{winner_name.upper()} DELIVERS CHECKMATE!"
        elif m.tag == "brilliant":
            move_captions[str(m.ply)] = f"Brilliant {m.san} — didn't see THAT coming!"
        elif m.tag == "sacrifice":
            move_captions[str(m.ply)] = f"Sacrificed it all on {m.san}!"
        elif m.tag == "blunder":
            move_captions[str(m.ply)] = f"Fatal blunder: {m.san}..."
        elif m.tag == "check":
            move_captions[str(m.ply)] = f"Check! {m.san} closes the net."

    song_credit = f" | Audio: {song_name}" if song_name else ""
    yt_title = f"{winner_name} vs {loser_name} — {hook.title()} #shorts #chess"
    yt_title = yt_title[:98]

    yt_description = (
        f"{story_hint + chr(10) + chr(10) if story_hint else ''}"
        f"{analysis.termination_note}. Played in {analysis.event} ({analysis.opening}).\n"
        f"Peak moment: Move {peak_move.move_number} ({peak_move.san}){song_credit}\n\n"
        f"Engine analysis: {'Stockfish' if analysis.used_stockfish else 'Material heuristic'}.\n"
        f"#chess #chessshorts #checkmate #chessedit #brilliantmove #stockfish"
    )
    yt_tags = [
        "chess", "chess shorts", "checkmate", "chess edit", "brilliant move",
        "chess sacrifice", "stockfish", analysis.opening.lower()[:30],
        winner_name.lower()[:30], "chess game",
    ]
    ig_caption = (
        f"{hook.title()} ♟️🔥\n"
        f"{winner_name} vs {loser_name} — {analysis.termination_note}.\n"
        f"{story_hint + chr(10) if story_hint else ''}"
        f"#chess #chessreels #checkmate #chessedit #brilliantmove #chesslife #grandmaster"
    )

    narration_script = ""
    if include_narration:
        intro = f"{story_hint}. " if story_hint else f"{winner_name} stepped into this game with one goal. "
        narration_script = (
            f"{intro}"
            f"Against {loser_name} in the {analysis.opening}, tension built fast. "
            f"Then came move {peak_move.move_number}, {peak_move.san} — the turning point that shattered the defense. "
            f"{analysis.termination_note}."
        )

    return CreativePack(
        theme_key=theme_key,
        hook_title=hook,
        thumbnail_text=thumb,
        yt_title=yt_title,
        yt_description=yt_description,
        yt_tags=yt_tags,
        ig_caption=ig_caption,
        narration_script=narration_script,
        move_captions=move_captions,
        used_gemini=False,
    )


def generate_creative_pack(
    analysis: GameAnalysis,
    song_name: str = "",
    user_story: str = "",
    include_narration: bool = False,
) -> CreativePack:
    fallback = _build_local_fallback(analysis, song_name, user_story, include_narration)
    if not settings.gemini_available():
        return fallback

    try:
        from google import genai

        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        key_plies = [
            {
                "ply": m.ply,
                "move": f"{m.move_number}.{m.san}",
                "side": m.side,
                "tag": m.tag,
                "swing": m.eval_swing,
                "is_turning_point": m.is_turning_point,
                "reason": m.turning_point_reason,
            }
            for m in analysis.moves
            if m.is_turning_point or m.tag in ("brilliant", "sacrifice", "blunder", "check", "checkmate")
        ][:12]

        prompt = f"""You are a viral chess YouTube Shorts & Instagram Reels director and SEO strategist.
Focus the storytelling on the DECISIVE TURNING POINTS that actually decided who won the game — not just the final checkmate.
Given this chess game, song mood, and optional user story/theme, return ONLY valid JSON (no markdown fences).

GAME SUMMARY:
{analysis.summary_text}
POV Side: {analysis.pov_side}
Key Moments JSON: {json.dumps(key_plies)}

SONG NAME / VIBE: {song_name or "Dramatic chess beat"}
USER STORY / THEME (optional): {user_story or "Winner's dramatic POV"}
INCLUDE VOICEOVER SCRIPT: {include_narration}

Return JSON with exactly these keys:
{{
  "theme_key": "epic" | "villain" | "cold" | "phonk" | "brilliant",
  "hook_title": "MAX 5 WORDS uppercase hook shown above board",
  "thumbnail_text": "MAX 3 WORDS uppercase bold CTR text",
  "yt_title": "SEO optimized YouTube Shorts title under 95 chars with #shorts #chess",
  "yt_description": "Engaging SEO description with hashtags",
  "yt_tags": ["8 to 12 short lowercase tags"],
  "ig_caption": "Punchy Instagram Reels caption with 6-10 hashtags",
  "narration_script": "Dramatic 35-65 word spoken script if INCLUDE VOICEOVER SCRIPT is true, else empty string",
  "move_captions": {{"<ply_number_as_string>": "Short 3-7 word dramatic caption"}}
}}"""

        resp = client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=prompt,
        )
        raw = (resp.text or "").strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)

        theme_key = data.get("theme_key", fallback.theme_key)
        if theme_key not in ("epic", "villain", "cold", "phonk", "brilliant"):
            theme_key = fallback.theme_key

        raw_caps = data.get("move_captions") or {}
        clean_caps = {str(k): str(v)[:72] for k, v in raw_caps.items()} if isinstance(raw_caps, dict) else fallback.move_captions

        return CreativePack(
            theme_key=theme_key,
            hook_title=str(data.get("hook_title") or fallback.hook_title)[:48],
            thumbnail_text=str(data.get("thumbnail_text") or fallback.thumbnail_text)[:28],
            yt_title=str(data.get("yt_title") or fallback.yt_title)[:98],
            yt_description=str(data.get("yt_description") or fallback.yt_description),
            yt_tags=[str(t) for t in (data.get("yt_tags") or fallback.yt_tags)][:15],
            ig_caption=str(data.get("ig_caption") or fallback.ig_caption),
            narration_script=str(data.get("narration_script") or fallback.narration_script) if include_narration else "",
            move_captions=clean_caps or fallback.move_captions,
            used_gemini=True,
        )
    except Exception:
        return fallback
