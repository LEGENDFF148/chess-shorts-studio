from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests

from app.config import BASE_DIR

DATA_DIR = BASE_DIR / "data"
GAME_BANK_PATH = DATA_DIR / "game_bank.json"
HISTORY_PATH = DATA_DIR / "history.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class SelectedGame:
    game_id: str
    category: str
    title: str
    song_vibe: str
    story: str
    theme: str
    pgn: str
    source: str  # "bank" | "lichess"


def load_history() -> list[str]:
    if not HISTORY_PATH.is_file():
        return []
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return [str(x) for x in data.get("posted_ids", [])]
    except Exception:
        return []


def mark_game_posted(game_id: str) -> None:
    ids = load_history()
    if game_id not in ids:
        ids.append(game_id)
    HISTORY_PATH.write_text(json.dumps({"posted_ids": ids}, indent=2), encoding="utf-8")


def _try_fetch_lichess_daily_puzzle() -> Optional[SelectedGame]:
    """Fetch a live tactical game snippet from Lichess free public API (no key needed)."""
    try:
        r = requests.get("https://lichess.org/api/puzzle/daily", timeout=15)
        if r.status_code != 200:
            return None
        data = r.json()
        game = data.get("game", {})
        pgn = (game.get("pgn") or "").strip()
        pid = data.get("puzzle", {}).get("id", "")
        if not pgn or not pid:
            return None
        themes = data.get("puzzle", {}).get("themes", [])
        players = game.get("players", [])
        w_name = players[0].get("name", "White") if len(players) > 0 else "White"
        b_name = players[1].get("name", "Black") if len(players) > 1 else "Black"

        # Wrap raw moves in minimal PGN headers if missing
        if "[Event" not in pgn:
            header = (
                f'[Event "Lichess Daily Tactical Game"]\n'
                f'[White "{w_name}"]\n'
                f'[Black "{b_name}"]\n'
                f'[Result "*"]\n\n'
            )
            pgn = header + pgn

        theme_tag = themes[0] if themes else "tactic"
        return SelectedGame(
            game_id=f"lichess_{pid}",
            category="sacrifice" if "sacrifice" in themes else ("endgame" if "endgame" in themes else "opening_trap"),
            title=f"{w_name} vs {b_name} — {theme_tag.replace('_', ' ').title()}",
            song_vibe="Phonk Tactical Edit",
            story=f"Spot the insane {theme_tag.replace('_', ' ')} that decided the game!",
            theme="auto",
            pgn=pgn,
            source="lichess",
        )
    except Exception:
        return None


def pick_next_game(
    slot: str = "morning",
    category_override: Optional[str] = None,
    prefer_live: bool = False,
) -> SelectedGame:
    """Pick an unposted game from the curated bank (rotating categories) or live Lichess API."""
    posted = set(load_history())

    if prefer_live:
        live = _try_fetch_lichess_daily_puzzle()
        if live and live.game_id not in posted:
            return live

    bank: list[dict] = []
    if GAME_BANK_PATH.is_file():
        bank = json.loads(GAME_BANK_PATH.read_text(encoding="utf-8"))

    # Slot-based category rotation for variety across the day
    if category_override and category_override != "any":
        preferred_cats = {category_override}
    elif slot == "evening":
        preferred_cats = {"opening_trap", "gambit"}
    else:
        preferred_cats = {"sacrifice", "endgame"}

    unposted = [g for g in bank if g["id"] not in posted]
    if not unposted:
        # Try live Lichess before recycling the bank
        live = _try_fetch_lichess_daily_puzzle()
        if live and live.game_id not in posted:
            return live
        # Reset bank cycle if every game has been posted
        unposted = bank[:]

    slot_matches = [g for g in unposted if g.get("category") in preferred_cats]
    pool = slot_matches if slot_matches else unposted
    choice = random.choice(pool)

    return SelectedGame(
        game_id=choice["id"],
        category=choice.get("category", "sacrifice"),
        title=choice.get("title", "Chess Masterpiece"),
        song_vibe=choice.get("song_vibe", "Epic Chess Beat"),
        story=choice.get("story", ""),
        theme=choice.get("theme", "auto"),
        pgn=choice["pgn"],
        source="bank",
    )
