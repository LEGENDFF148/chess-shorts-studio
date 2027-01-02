"""Studio-Quality 1080x1920 (9:16) Chess Shorts & Reels Renderer.

Broadcast-grade vertical composition (ChessMogg / GothamChess quality):
- Entire 8x8 board ALWAYS 100% visible (zero cropped pieces on a/h files!)
- Beveled wooden/slate frame with inner gold hairline, subtle square grain & a-h / 1-8 coords
- Grounded soft drop shadows beneath every piece + flying captures + particle shockwaves
- Top Arena Zone: opening pill, White vs Black glass player cards, live captured-pieces tray,
  material advantage (+3), and glowing live Stockfish eval bar
- Bottom Broadcast Zone: 4-move ticker strip, dedicated commentary card (NEVER covers pieces!),
  beat-synced equalizer bars, and sleek progress bar
- Upgrade output: 1080x1920 H.264 High CRF 20, 48kHz stereo 192k AAC, +faststart
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Callable, Optional

import chess
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.config import PIECES_DIR, get_ffmpeg_exe
from app.services.pgn_analyzer import AnalyzedMove, GameAnalysis

WIDTH = 1080
HEIGHT = 1920
FPS = 30

THEMES: dict[str, dict] = {
    "epic": {
        "bg_top": (18, 19, 26),
        "bg_bot": (9, 10, 14),
        "frame_outer": (42, 34, 28),
        "frame_inner": (92, 68, 48),
        "light_sq": (238, 218, 184),
        "dark_sq": (176, 128, 88),
        "accent": (250, 204, 21),
        "accent2": (56, 189, 248),
        "highlight": (246, 200, 92),
    },
    "villain": {
        "bg_top": (26, 12, 18),
        "bg_bot": (10, 6, 9),
        "frame_outer": (44, 22, 26),
        "frame_inner": (104, 46, 52),
        "light_sq": (230, 210, 198),
        "dark_sq": (146, 86, 82),
        "accent": (251, 113, 133),
        "accent2": (250, 204, 21),
        "highlight": (244, 63, 94),
    },
    "cold": {
        "bg_top": (12, 22, 34),
        "bg_bot": (6, 11, 18),
        "frame_outer": (24, 38, 52),
        "frame_inner": (56, 88, 112),
        "light_sq": (228, 236, 242),
        "dark_sq": (104, 136, 162),
        "accent": (56, 189, 248),
        "accent2": (167, 139, 250),
        "highlight": (56, 189, 248),
    },
    "phonk": {
        "bg_top": (22, 14, 34),
        "bg_bot": (9, 7, 16),
        "frame_outer": (38, 24, 56),
        "frame_inner": (92, 54, 128),
        "light_sq": (236, 216, 184),
        "dark_sq": (164, 118, 86),
        "accent": (250, 204, 21),
        "accent2": (192, 132, 252),
        "highlight": (192, 132, 252),
    },
    "brilliant": {
        "bg_top": (10, 26, 24),
        "bg_bot": (6, 13, 13),
        "frame_outer": (20, 46, 40),
        "frame_inner": (46, 102, 86),
        "light_sq": (236, 226, 202),
        "dark_sq": (110, 146, 114),
        "accent": (52, 211, 153),
        "accent2": (56, 189, 248),
        "highlight": (45, 212, 191),
    },
}

UNICODE_PIECES = {
    (chess.PAWN, chess.WHITE): "♟",
    (chess.KNIGHT, chess.WHITE): "♞",
    (chess.BISHOP, chess.WHITE): "♝",
    (chess.ROOK, chess.WHITE): "♜",
    (chess.QUEEN, chess.WHITE): "♛",
    (chess.KING, chess.WHITE): "♚",
    (chess.PAWN, chess.BLACK): "♟",
    (chess.KNIGHT, chess.BLACK): "♞",
    (chess.BISHOP, chess.BLACK): "♝",
    (chess.ROOK, chess.BLACK): "♜",
    (chess.QUEEN, chess.BLACK): "♛",
    (chess.KING, chess.BLACK): "♚",
}

PIECE_LETTER = {
    chess.PAWN: "P",
    chess.KNIGHT: "N",
    chess.BISHOP: "B",
    chess.ROOK: "R",
    chess.QUEEN: "Q",
    chess.KING: "K",
}

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}

TAG_COLORS = {
    "brilliant": (34, 211, 238),
    "sacrifice": (56, 189, 248),
    "checkmate": (250, 204, 21),
    "check": (244, 63, 94),
    "blunder": (239, 68, 68),
    "capture": (74, 222, 128),
    "opening": (238, 194, 102),
}

TAG_LABELS = {
    "brilliant": "!!",
    "sacrifice": "!!",
    "checkmate": "#",
    "check": "!",
    "blunder": "??",
    "capture": "",
}


def pick_theme(theme_name: str, song_name: str = "", story: str = "") -> dict:
    key = (theme_name or "").strip().lower()
    if key in THEMES:
        return THEMES[key]
    blob = f"{theme_name} {song_name} {story}".lower()
    if any(w in blob for w in ("villain", "dark", "evil", "revenge", "rage", "blood", "death", "war", "killer", "destroy")):
        return THEMES["villain"]
    if any(w in blob for w in ("phonk", "drift", "sigma", "metamorphosis", "neon", "night", "hype", "bass", "trap", "volatile")):
        return THEMES["phonk"]
    if any(w in blob for w in ("cold", "calm", "ice", "silent", "iceberg", "snow", "frozen", "sad", "piano", "focus")):
        return THEMES["cold"]
    if any(w in blob for w in ("genius", "brilliant", "magic", "queen", "iq", "master", "clean")):
        return THEMES["brilliant"]
    return THEMES["epic"]


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _get_ui_font(size: int, bold: bool = True):
    if bold:
        return _load_font([
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\impact.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "DejaVuSans-Bold.ttf",
        ], size)
    return _load_font([
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    ], size)


def _get_piece_font(size: int):
    return _load_font([
        r"C:\Windows\Fonts\seguisym.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    ], size)


def _build_piece_sprites(sq_size: int) -> tuple[dict[tuple[int, bool], Image.Image], dict[tuple[int, bool], Image.Image], dict[tuple[int, bool], Image.Image]]:
    """Return (piece_sprites, shadow_sprites, mini_sprites) for crisp grounded rendering."""
    sprites: dict[tuple[int, bool], Image.Image] = {}
    shadows: dict[tuple[int, bool], Image.Image] = {}
    minis: dict[tuple[int, bool], Image.Image] = {}

    for ptype in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING):
        for color in (chess.WHITE, chess.BLACK):
            code = f"{'w' if color else 'b'}{PIECE_LETTER[ptype]}"
            png_path = PIECES_DIR / f"{code}.png"
            if png_path.is_file():
                img = Image.open(png_path).convert("RGBA")
                img = img.resize((int(sq_size * 0.90), int(sq_size * 0.90)), Image.Resampling.LANCZOS)
            else:
                scale = 2
                canvas_sz = sq_size * scale
                img = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
                draw = ImageDraw.Draw(img, "RGBA")
                font = _get_piece_font(int(sq_size * 0.78 * scale))
                glyph = UNICODE_PIECES[(ptype, color)]
                bbox = draw.textbbox((0, 0), glyph, font=font)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                tx = (canvas_sz - tw) / 2 - bbox[0]
                ty = (canvas_sz - th) / 2 - bbox[1]
                if color == chess.WHITE:
                    draw.text((tx, ty), glyph, font=font, fill=(255, 255, 255, 255), stroke_width=3 * scale, stroke_fill=(20, 20, 24, 245))
                else:
                    draw.text((tx, ty), glyph, font=font, fill=(22, 22, 26, 255), stroke_width=2 * scale, stroke_fill=(242, 242, 246, 215))
                img = img.resize((int(sq_size * 0.90), int(sq_size * 0.90)), Image.Resampling.LANCZOS)

            sprites[(ptype, color)] = img

            alpha = img.split()[3]
            sh = Image.new("RGBA", (img.width + 16, img.height + 16), (0, 0, 0, 0))
            sil = Image.new("RGBA", img.size, (0, 0, 0, 125))
            sh.paste(sil, (8, 10), alpha)
            shadows[(ptype, color)] = sh.filter(ImageFilter.GaussianBlur(radius=4.5))

            minis[(ptype, color)] = img.resize((30, 30), Image.Resampling.LANCZOS)

    return sprites, shadows, minis


def _make_background(theme: dict) -> Image.Image:
    y = np.linspace(0, 1, HEIGHT, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, WIDTH, dtype=np.float32)[None, :]
    top = np.array(theme["bg_top"], dtype=np.float32)
    bot = np.array(theme["bg_bot"], dtype=np.float32)
    acc = np.array(theme["accent"], dtype=np.float32)
    acc2 = np.array(theme["accent2"], dtype=np.float32)

    rgb = top[None, None, :] * (1 - y[:, :, None]) + bot[None, None, :] * y[:, :, None]

    spot_center = np.exp(-((x * 1.1) ** 2 + ((y - 0.48) * 2.2) ** 2) * 1.9)
    spot_top = np.exp(-(((x + 0.55) * 1.2) ** 2 + ((y - 0.12) * 2.8) ** 2) * 2.6)
    spot_bot = np.exp(-(((x - 0.55) * 1.2) ** 2 + ((y - 0.88) * 2.8) ** 2) * 2.8)
    rgb = rgb + spot_center[:, :, None] * acc[None, None, :] * 0.10
    rgb = rgb + spot_top[:, :, None] * acc[None, None, :] * 0.08
    rgb = rgb + spot_bot[:, :, None] * acc2[None, None, :] * 0.09

    dist2 = (x * 0.90) ** 2 + ((y - 0.48) * 1.12) ** 2
    vig = np.clip(1.0 - dist2 * 0.36, 0.42, 1.0)
    rgb = np.clip(rgb * vig[:, :, None], 0, 255).astype(np.uint8)

    base = Image.fromarray(rgb, mode="RGB").convert("RGBA")

    grid = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid, "RGBA")
    for gx in range(0, WIDTH, 90):
        gd.line([(gx, 0), (gx, HEIGHT)], fill=(255, 255, 255, 10), width=1)
    for gy in range(0, HEIGHT, 90):
        gd.line([(0, gy), (WIDTH, gy)], fill=(255, 255, 255, 10), width=1)
    return Image.alpha_composite(base, grid)


def _square_to_xy(sq: int, board_x: int, board_y: int, sq_size: int, flip: bool) -> tuple[int, int]:
    file_idx = chess.square_file(sq)
    rank_idx = chess.square_rank(sq)
    col = (7 - file_idx) if flip else file_idx
    row = rank_idx if flip else (7 - rank_idx)
    return board_x + col * sq_size, board_y + row * sq_size


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        if draw.textlength(test, font=font) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines[:max_lines]


def _draw_glow_square(layer: Image.Image, sx: int, sy: int, sq_size: int, color: tuple[int, int, int], alpha: int = 185) -> None:
    pad = 18
    glow = Image.new("RGBA", (sq_size + pad * 2, sq_size + pad * 2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow, "RGBA")
    gd.rectangle([pad, pad, pad + sq_size, pad + sq_size], fill=(*color, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=11))
    layer.alpha_composite(glow, (sx - pad, sy - pad))
    ov = Image.new("RGBA", (sq_size, sq_size), (*color, int(alpha * 0.52)))
    layer.alpha_composite(ov, (sx, sy))


def _draw_tactical_arrow(
    layer: Image.Image,
    start: tuple[float, float],
    end: tuple[float, float],
    color: tuple[int, int, int],
    alpha: int = 215,
    width: int = 16,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 14:
        return
    ux, uy = dx / length, dy / length
    shaft_end = (end[0] - ux * 28, end[1] - uy * 28)
    px, py = -uy, ux
    head = [
        end,
        (shaft_end[0] + px * 22, shaft_end[1] + py * 22),
        (shaft_end[0] - px * 22, shaft_end[1] - py * 22),
    ]
    d = ImageDraw.Draw(layer, "RGBA")
    d.line([start, shaft_end], fill=(0, 0, 0, int(alpha * 0.45)), width=width + 6)
    d.line([start, shaft_end], fill=(*color, alpha), width=width)
    d.polygon(head, fill=(*color, alpha))


def _draw_corner_badge(
    frame: Image.Image,
    sx: int,
    sy: int,
    sq_size: int,
    symbol: str,
    color: tuple[int, int, int],
    scale: float,
    font_badge_sm,
) -> None:
    if scale <= 0.05:
        return
    r = int(26 * scale)
    cx = sx + sq_size - 4
    cy = sy + 4
    halo = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo, "RGBA")
    hd.ellipse([r, r, r * 3, r * 3], fill=(*color, 175))
    halo = halo.filter(ImageFilter.GaussianBlur(radius=8))
    frame.alpha_composite(halo, (cx - r * 2, cy - r * 2))

    draw = ImageDraw.Draw(frame, "RGBA")
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, 255), outline=(255, 255, 255, 250), width=max(2, int(4 * scale)))
    bbox = draw.textbbox((0, 0), symbol, font=font_badge_sm)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1] - 1), symbol, font=font_badge_sm, fill=(255, 255, 255, 255))


def _draw_particle_burst(
    layer: Image.Image,
    cx: float,
    cy: float,
    local_t: float,
    dur: float,
    color: tuple[int, int, int],
    count: int = 16,
    seed: int = 1,
) -> None:
    if local_t < 0 or local_t > dur:
        return
    p = local_t / dur
    alpha = int((1.0 - p) ** 1.4 * 245)
    if alpha < 10:
        return
    d = ImageDraw.Draw(layer, "RGBA")
    ring_r = 24 + p * 118
    d.ellipse([cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r], outline=(*color, int(alpha * 0.78)), width=max(2, int((1.0 - p) * 9)))
    for i in range(count):
        ang = (2 * math.pi * i / count) + (seed * 0.37)
        spd = 86 + (i % 3) * 42
        dist = 14 + p * spd
        r = max(2.0, (1.0 - p) * (8 if i % 2 == 0 else 5))
        px = cx + math.cos(ang) * dist
        py = cy + math.sin(ang) * dist
        col = color if i % 3 != 0 else (255, 255, 255)
        d.ellipse([px - r, py - r, px + r, py + r], fill=(*col, alpha))


def _compute_material_and_captures(board: chess.Board) -> tuple[int, list[int], list[int]]:
    start_counts = {chess.PAWN: 8, chess.KNIGHT: 2, chess.BISHOP: 2, chess.ROOK: 2, chess.QUEEN: 1}
    w_mat = b_mat = 0
    w_have = {p: 0 for p in start_counts}
    b_have = {p: 0 for p in start_counts}
    for sq in chess.SQUARES:
        pc = board.piece_at(sq)
        if not pc or pc.piece_type == chess.KING:
            continue
        if pc.color == chess.WHITE:
            w_mat += PIECE_VALUES[pc.piece_type]
            w_have[pc.piece_type] += 1
        else:
            b_mat += PIECE_VALUES[pc.piece_type]
            b_have[pc.piece_type] += 1

    order = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)
    w_cap = [p for p in order for _ in range(max(0, start_counts[p] - b_have[p]))][:8]
    b_cap = [p for p in order for _ in range(max(0, start_counts[p] - w_have[p]))][:8]
    return w_mat - b_mat, w_cap, b_cap


def _format_eval(cp: Optional[int], mate_in: Optional[int]) -> str:
    if mate_in is not None:
        return "MATE" if mate_in == 0 else f"M{abs(mate_in)}"
    if cp is None:
        return "0.0"
    val = cp / 100.0
    return f"+{val:.1f}" if val >= 0 else f"{val:.1f}"


def _short_name(name: str, limit: int = 16) -> str:
    clean = (name or "Player").split(",")[0].strip()
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def _draw_top_arena_hud(
    frame: Image.Image,
    analysis: GameAnalysis,
    cur_board: chess.Board,
    cur_eval_cp: int,
    cur_mate: Optional[int],
    theme: dict,
    minis: dict[tuple[int, bool], Image.Image],
    font_opening,
    font_name,
    font_badge,
    font_eval,
) -> None:
    d = ImageDraw.Draw(frame, "RGBA")
    accent = theme["accent"]

    opening_txt = (analysis.opening or "BRILLIANT GAME").upper()[:30]
    ow = min(WIDTH - 120, d.textlength(opening_txt, font=font_opening) + 64)
    ox = (WIDTH - ow) / 2
    d.rounded_rectangle([ox, 70, ox + ow, 122], radius=26, fill=(14, 18, 28, 225), outline=(*accent, 210), width=2)
    d.text(((WIDTH - d.textlength(opening_txt, font=font_opening)) / 2, 81), opening_txt, font=font_opening, fill=(*accent, 255))

    mat_diff, w_cap, b_cap = _compute_material_and_captures(cur_board)
    card_w = 472
    card_h = 132
    y0 = 148
    gap = 28
    left_x = (WIDTH - (card_w * 2 + gap)) // 2
    right_x = left_x + card_w + gap

    players = [
        (left_x, _short_name(analysis.white), True, w_cap, mat_diff if mat_diff > 0 else 0),
        (right_x, _short_name(analysis.black), False, b_cap, -mat_diff if mat_diff < 0 else 0),
    ]
    for cx0, pname, is_white, caps, adv in players:
        is_pov = (analysis.pov_side == ("white" if is_white else "black"))
        border_col = (*accent, 225) if is_pov else (255, 255, 255, 55)
        d.rounded_rectangle([cx0, y0, cx0 + card_w, y0 + card_h], radius=24, fill=(18, 22, 34, 215), outline=border_col, width=3 if is_pov else 2)
        d.rounded_rectangle([cx0 + 18, y0 + 8, cx0 + card_w - 18, y0 + 18], radius=5, fill=(255, 255, 255, 20))
        chip_fill = (248, 250, 252, 255) if is_white else (22, 24, 30, 255)
        d.rounded_rectangle([cx0 + 22, y0 + 24, cx0 + 58, y0 + 60], radius=10, fill=chip_fill, outline=(255, 255, 255, 160), width=2)
        d.text((cx0 + 74, y0 + 21), pname, font=font_name, fill=(248, 250, 252, 255))
        if adv > 0:
            adv_txt = f"+{adv}"
            aw = d.textlength(adv_txt, font=font_badge) + 28
            ax = cx0 + card_w - aw - 18
            d.rounded_rectangle([ax, y0 + 24, ax + aw, y0 + 60], radius=14, fill=(*accent, 235))
            d.text((ax + 14, y0 + 27), adv_txt, font=font_badge, fill=(12, 14, 22, 255))

        px_cap = cx0 + 22
        cap_color = chess.BLACK if is_white else chess.WHITE
        for ptype in caps:
            sp = minis[(ptype, cap_color)]
            frame.alpha_composite(sp, (px_cap, y0 + 80))
            px_cap += 28
            if px_cap > cx0 + card_w - 40:
                break

    bar_w = 820
    bar_h = 26
    bx = (WIDTH - bar_w - 110) // 2
    by = 310
    d.rounded_rectangle([bx, by, bx + bar_w, by + bar_h], radius=13, fill=(22, 26, 36, 245), outline=(255, 255, 255, 65), width=2)
    norm = max(-1000, min(1000, cur_eval_cp)) / 1000.0
    ratio = 0.5 + 0.46 * math.tanh(norm * 2.0)
    white_w = int(bar_w * ratio)
    if white_w > 8:
        d.rounded_rectangle([bx + 2, by + 2, bx + white_w, by + bar_h - 2], radius=11, fill=(244, 246, 252, 250))
    mid_x = bx + bar_w // 2
    d.line([(mid_x, by - 4), (mid_x, by + bar_h + 4)], fill=(*accent, 220), width=3)

    ev_lbl = _format_eval(cur_eval_cp, cur_mate)
    d.rounded_rectangle([bx + bar_w + 16, by - 8, bx + bar_w + 114, by + bar_h + 8], radius=14, fill=(*accent, 235))
    ew = d.textlength(ev_lbl, font=font_eval)
    d.text((bx + bar_w + 16 + (98 - ew) / 2, by - 4), ev_lbl, font=font_eval, fill=(10, 12, 20, 255))


def _draw_bottom_broadcast_hud(
    frame: Image.Image,
    analysis: GameAnalysis,
    move_idx: int,
    active_move: Optional[AnalyzedMove],
    hook_title: str,
    in_hook: bool,
    in_puzzle: bool,
    puzzle_frac: float,
    theme: dict,
    t: float,
    pulse: float,
    font_ticker,
    font_card_title,
    font_card_sub,
) -> None:
    d = ImageDraw.Draw(frame, "RGBA")
    accent = theme["accent"]
    accent2 = theme["accent2"]

    # 1. Story Milestone / Chapter Progress Dots (like Pranix Chess's Hooked progress row!)
    tp_indices = [i for i, mv in enumerate(analysis.moves) if mv.is_turning_point or mv.tag in ("brilliant", "sacrifice", "checkmate")]
    if not tp_indices:
        tp_indices = [len(analysis.moves) - 1]
    tp_indices = tp_indices[:6]
    n_milestones = len(tp_indices)
    badge_r = 21
    m_gap = 20
    m_total = n_milestones * (badge_r * 2) + max(0, n_milestones - 1) * m_gap
    tick_y = 1420
    in_outro = (not in_hook) and (not in_puzzle) and (t >= max(0.0, analysis.target_duration - 2.6))

    if n_milestones >= 2 and not in_outro:
        label_txt = "KEY MOMENTS"
        lb_w = d.textlength(label_txt, font=font_ticker)
        row_total = lb_w + 28 + m_total
        rx0 = (WIDTH - row_total) / 2
        d.text((rx0, tick_y + 13), label_txt, font=font_ticker, fill=(*accent, 230))
        mx = rx0 + lb_w + 28
        for mi, tp_i in enumerate(tp_indices):
            unlocked = (not in_hook) and (move_idx >= tp_i)
            cx_m = mx + mi * (badge_r * 2 + m_gap) + badge_r
            cy_m = tick_y + 28
            fill_m = (*accent, 240) if unlocked else (22, 28, 42, 215)
            out_m = (255, 255, 255, 245) if unlocked else (255, 255, 255, 65)
            d.ellipse([cx_m - badge_r, cy_m - badge_r, cx_m + badge_r, cy_m + badge_r], fill=fill_m, outline=out_m, width=3)
            num_s = str(mi + 1)
            nw = d.textlength(num_s, font=font_ticker)
            d.text((cx_m - nw / 2, cy_m - 15), num_s, font=font_ticker, fill=(10, 12, 20, 255) if unlocked else (160, 174, 196, 220))
    elif move_idx >= 0 and not in_hook:
        start_i = max(0, move_idx - 3)
        recent = analysis.moves[start_i : move_idx + 1]
        chip_w = 216
        gap = 16
        total_w = len(recent) * chip_w + (len(recent) - 1) * gap
        tx0 = (WIDTH - total_w) // 2
        for i, mv in enumerate(recent):
            is_cur = (start_i + i) == move_idx
            dots = "..." if mv.side == "black" else ""
            sym = TAG_LABELS.get(mv.tag, "")
            lbl = f"{mv.move_number}.{dots}{mv.san}{sym}"
            cx = tx0 + i * (chip_w + gap)
            fill = (*accent, 235) if is_cur else (20, 26, 38, 210)
            outline = (255, 255, 255, 220) if is_cur else (255, 255, 255, 45)
            txt_c = (10, 12, 20, 255) if is_cur else (220, 228, 240, 235)
            d.rounded_rectangle([cx, tick_y, cx + chip_w, tick_y + 58], radius=18, fill=fill, outline=outline, width=2)
            lw = d.textlength(lbl, font=font_ticker)
            d.text((cx + (chip_w - lw) / 2, tick_y + 12), lbl, font=font_ticker, fill=txt_c)

    card_x0, card_x1 = 56, WIDTH - 56
    card_y0, card_y1 = 1502, 1748
    card_border = (*accent, 235) if (in_outro or in_hook or in_puzzle or (active_move and (active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate")))) else (255, 255, 255, 65)
    d.rounded_rectangle([card_x0, card_y0, card_x1, card_y1], radius=34, fill=(14, 18, 28, 236), outline=card_border, width=3)
    d.rounded_rectangle([card_x0 + 28, card_y0 + 10, card_x1 - 28, card_y0 + 20], radius=5, fill=(255, 255, 255, 18))

    if in_hook:
        title_txt = (hook_title or "99% MISS THIS MOVE").upper()
        sub_txt = "WATCH THE TURNING POINTS UNLOCK"
        t_col = accent
    elif in_outro:
        title_txt = "FOLLOW FOR DAILY TRAPS!"
        sub_txt = "Which move hooked you? Comment below — never blunder again!"
        t_col = accent
    elif in_puzzle:
        title_txt = "PAUSE & FIND THE MOVE!"
        sub_txt = "Comment your answer before the timer hits 0"
        t_col = (255, 255, 255)
    elif active_move:
        if active_move.tag == "checkmate":
            title_txt = "CHECKMATE!!"
            sub_txt = active_move.caption or analysis.termination_note
            t_col = (250, 204, 21)
        elif active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice"):
            title_txt = (active_move.caption or active_move.turning_point_reason or f"BRILLIANT {active_move.san}!!").upper()
            ev_s = _format_eval(active_move.eval_cp, active_move.mate_in)
            default_sub = f"Move {active_move.move_number}: {active_move.san}  •  Eval {ev_s}"
            sub_txt = active_move.turning_point_reason if (active_move.turning_point_reason and active_move.turning_point_reason.upper() != title_txt) else default_sub
            t_col = accent
        elif active_move.tag == "blunder":
            title_txt = (active_move.caption or f"FATAL BLUNDER: {active_move.san}").upper()
            sub_txt = "Everything collapses from here"
            t_col = (248, 113, 113)
        else:
            title_txt = (active_move.caption or f"{active_move.move_number}. {active_move.san}").upper()
            sub_txt = analysis.termination_note if active_move.ply == len(analysis.moves) else f"{analysis.opening}"
            t_col = (248, 250, 252)
    else:
        title_txt = (hook_title or "WATCH THIS GAME").upper()
        sub_txt = f"{analysis.white} vs {analysis.black}"
        t_col = accent

    lines = _wrap_text(d, title_txt, font_card_title, card_x1 - card_x0 - 80, max_lines=2)
    ty = card_y0 + (46 if len(lines) == 1 else 28)
    for ln in lines:
        lw = d.textlength(ln, font=font_card_title)
        d.text(((WIDTH - lw) / 2 + 2, ty + 3), ln, font=font_card_title, fill=(0, 0, 0, 180))
        d.text(((WIDTH - lw) / 2, ty), ln, font=font_card_title, fill=(*t_col, 255))
        ty += 62

    if in_puzzle:
        cw = card_x1 - card_x0 - 120
        cx0 = (WIDTH - cw) // 2
        by = card_y1 - 54
        d.rounded_rectangle([cx0, by, cx0 + cw, by + 18], radius=9, fill=(255, 255, 255, 45))
        d.rounded_rectangle([cx0, by, cx0 + max(12, int(cw * puzzle_frac)), by + 18], radius=9, fill=(*accent, 255))
    else:
        sub_lines = _wrap_text(d, sub_txt, font_card_sub, card_x1 - card_x0 - 90, max_lines=1)
        if sub_lines:
            sw = d.textlength(sub_lines[0], font=font_card_sub)
            d.text(((WIDTH - sw) / 2, card_y1 - 68), sub_lines[0], font=font_card_sub, fill=(186, 198, 218, 235))

    num_bars = 28
    bar_w = 14
    bgap = 12
    eq_w = num_bars * bar_w + (num_bars - 1) * bgap
    sx0 = (WIDTH - eq_w) // 2
    eq_base = 1862
    for i in range(num_bars):
        dist = abs(i - num_bars / 2) / (num_bars / 2)
        wave_v = 0.35 + 0.65 * abs(math.sin(t * 7.5 + i * 0.58))
        h = int(12 + (1.0 - dist * 0.55) * (26 + pulse * 58) * wave_v)
        bx = sx0 + i * (bar_w + bgap)
        col = accent if i % 2 == 0 else accent2
        d.rounded_rectangle([bx, eq_base - h, bx + bar_w, eq_base], radius=7, fill=(*col, 210))

    bar_prog = t / max(0.01, analysis.target_duration)
    d.rectangle([0, HEIGHT - 12, WIDTH, HEIGHT], fill=(255, 255, 255, 24))
    d.rectangle([0, HEIGHT - 12, int(WIDTH * min(1.0, bar_prog)), HEIGHT], fill=(*accent, 255))


def _build_static_board_stage(theme: dict, board_size: int, sq_size: int, pad: int, flip: bool) -> Image.Image:
    stage_w = board_size + pad * 2
    stage_h = board_size + pad * 2
    stage = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))

    frame_pad = 30
    outer = [pad - frame_pad, pad - frame_pad, pad + board_size + frame_pad, pad + board_size + frame_pad]

    sh = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh, "RGBA")
    sd.rounded_rectangle([outer[0] - 4, outer[1] + 8, outer[2] + 4, outer[3] + 22], radius=26, fill=(0, 0, 0, 210))
    stage.alpha_composite(sh.filter(ImageFilter.GaussianBlur(radius=24)))

    d = ImageDraw.Draw(stage, "RGBA")
    d.rounded_rectangle(outer, radius=24, fill=(*theme["frame_outer"], 255), outline=(*theme["accent"], 175), width=3)
    d.rounded_rectangle(
        [pad - 12, pad - 12, pad + board_size + 12, pad + board_size + 12],
        radius=12,
        fill=(*theme["frame_inner"], 255),
        outline=(0, 0, 0, 120),
        width=2,
    )

    rng = np.random.default_rng(2027)
    noise = rng.normal(0, 3.8, (board_size, board_size, 1)).astype(np.float32)
    sq_img = np.zeros((board_size, board_size, 4), dtype=np.uint8)
    for r in range(8):
        for c in range(8):
            is_light = (r + c) % 2 == 0
            col = np.array(theme["light_sq"] if is_light else theme["dark_sq"], dtype=np.float32)
            y0, y1 = r * sq_size, (r + 1) * sq_size
            x0, x1 = c * sq_size, (c + 1) * sq_size
            patch = np.clip(col[None, None, :] + noise[y0:y1, x0:x1], 0, 255).astype(np.uint8)
            sq_img[y0:y1, x0:x1, :3] = patch
            sq_img[y0:y1, x0:x1, 3] = 255
    stage.alpha_composite(Image.fromarray(sq_img, mode="RGBA"), (pad, pad))

    f_coord = _get_ui_font(19, bold=True)
    cd = ImageDraw.Draw(stage, "RGBA")
    files = "abcdefgh"
    ranks = "87654321"
    for i in range(8):
        f_lbl = files[7 - i] if flip else files[i]
        r_lbl = ranks[7 - i] if flip else ranks[i]
        is_light_b = (7 + i) % 2 == 0
        c_b = theme["dark_sq"] if is_light_b else theme["light_sq"]
        cd.text((pad + (i + 1) * sq_size - 16, pad + board_size - 24), f_lbl, font=f_coord, fill=(*c_b, 220))
        is_light_l = (i + 0) % 2 == 0
        c_l = theme["dark_sq"] if is_light_l else theme["light_sq"]
        cd.text((pad + 6, pad + i * sq_size + 4), r_lbl, font=f_coord, fill=(*c_l, 220))

    return stage


def render_chess_video(
    analysis: GameAnalysis,
    audio_wav_path: Path,
    out_mp4_path: Path,
    hook_title: str = "",
    song_label: str = "",
    theme_name: str = "auto",
    bpm: float = 120.0,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Path:
    theme = pick_theme(theme_name, song_label, hook_title)
    flip = analysis.pov_side == "black"
    bg_base = _make_background(theme)

    board_size = 912
    sq_size = board_size // 8
    board_size = sq_size * 8
    pad_canvas = 96
    stage_w = board_size + pad_canvas * 2
    stage_h = board_size + pad_canvas * 2
    board_center_y = 885

    sprites, shadows, minis = _build_piece_sprites(sq_size)
    board_static = _build_static_board_stage(theme, board_size, sq_size, pad_canvas, flip)

    font_opening = _get_ui_font(24, bold=True)
    font_name = _get_ui_font(30, bold=True)
    font_badge = _get_ui_font(24, bold=True)
    font_eval = _get_ui_font(24, bold=True)
    font_badge_sm = _get_ui_font(26, bold=True)
    font_ticker = _get_ui_font(25, bold=True)
    font_card_title = _get_ui_font(46, bold=True)
    font_card_sub = _get_ui_font(27, bold=False)

    total_frames = max(1, int(math.ceil(analysis.target_duration * FPS)))
    ffmpeg = get_ffmpeg_exe()
    out_mp4_path.parent.mkdir(parents=True, exist_ok=True)
    stderr_log = out_mp4_path.with_suffix(".ffmpeg.log")

    cmd = [
        ffmpeg, "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}",
        "-pix_fmt", "rgb24",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(audio_wav_path),
        "-c:v", "libx264",
        "-profile:v", "high",
        "-level", "4.0",
        "-preset", "veryfast",
        "-crf", "20",
        "-g", "60",
        "-keyint_min", "60",
        "-sc_threshold", "0",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-shortest",
        "-movflags", "+faststart",
        str(out_mp4_path),
    ]

    err_fh = open(stderr_log, "wb")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_fh)
    assert proc.stdin is not None

    initial_board = chess.Board(analysis.moves[0].fen_before)
    boards_after = [chess.Board(m.fen_after) for m in analysis.moves]
    boards_before = [chess.Board(m.fen_before) for m in analysis.moves]

    peak_idx = max(0, min(len(analysis.moves) - 1, analysis.peak_ply - 1))
    peak_move = analysis.moves[peak_idx]
    beat_period = 60.0 / max(75.0, bpm)

    rng_bg = np.random.default_rng(42)
    n_sparks = 28
    sp_x = rng_bg.uniform(30, WIDTH - 30, n_sparks)
    sp_y0 = rng_bg.uniform(0, HEIGHT, n_sparks)
    sp_spd = rng_bg.uniform(30, 88, n_sparks)
    sp_rad = rng_bg.uniform(2.5, 6.5, n_sparks)

    cam_zoom = 1.00
    cam_angle = 0.0
    display_eval_cp = 0.0

    hook_end_t = min(1.05, analysis.moves[0].start_time + 0.25)
    puzzle_start_t = max(hook_end_t + 0.4, peak_move.start_time - 1.30)
    puzzle_end_t = peak_move.start_time

    try:
        move_idx = -1
        for f_idx in range(total_frames):
            t = f_idx / FPS

            in_hook = (t < hook_end_t) and (len(analysis.moves) > 4)
            in_puzzle = (not in_hook) and (puzzle_start_t <= t < puzzle_end_t) and (peak_move.ply > 4)

            if in_hook:
                active_move = peak_move
                local_t = t
                prog = 1.0
                prog_eased = 1.0
                cur_board = boards_after[peak_idx]
                eff_idx = peak_idx
                target_eval = float(peak_move.eval_cp or 0)
                cur_mate = peak_move.mate_in
            else:
                while move_idx + 1 < len(analysis.moves) and t >= analysis.moves[move_idx + 1].start_time:
                    move_idx += 1
                active_move = analysis.moves[move_idx] if move_idx >= 0 else None
                eff_idx = move_idx
                if active_move is None:
                    local_t = 0.0
                    prog = 1.0
                    prog_eased = 1.0
                    cur_board = initial_board
                    target_eval = 0.0
                    cur_mate = None
                else:
                    local_t = max(0.0, t - active_move.start_time)
                    slide_dur = min(0.18, active_move.duration * 0.50)
                    prog = min(1.0, local_t / max(0.001, slide_dur))
                    prog_eased = 1.0 - (1.0 - prog) ** 3
                    cur_board = boards_after[move_idx]
                    target_eval = float(active_move.eval_cp or 0)
                    cur_mate = active_move.mate_in

            display_eval_cp += (target_eval - display_eval_cp) * 0.16

            beat_phase = (t % beat_period) / beat_period
            pulse = max(0.0, 1.0 - beat_phase * 2.8) ** 2

            if in_hook:
                target_zoom = 1.05
                target_angle = -1.3
            elif in_puzzle:
                target_zoom = 1.04
                target_angle = 1.0
            elif active_move and (active_move.tag == "checkmate"):
                target_zoom = 1.07
                target_angle = 0.0
            elif active_move and (active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice")):
                target_zoom = 1.05
                target_angle = 1.2 if (eff_idx % 2 == 0) else -1.2
            else:
                target_zoom = 0.99
                target_angle = math.sin(t * 0.85) * 0.9

            target_zoom += pulse * 0.015
            cam_zoom += (target_zoom - cam_zoom) * 0.16
            cam_angle += (target_angle - cam_angle) * 0.12

            shake_x = shake_y = 0.0
            flash_alpha = 0
            if (not in_hook) and (not in_puzzle) and active_move and local_t < 0.28:
                intensity = 0.0
                if active_move.tag == "checkmate":
                    intensity = 18.0
                    flash_alpha = int((1.0 - local_t / 0.28) * 110)
                elif active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice"):
                    intensity = 12.0
                    flash_alpha = int((1.0 - local_t / 0.24) * 72)
                elif active_move.is_check:
                    intensity = 7.0
                elif active_move.is_capture and active_move.captured_value >= 3:
                    intensity = 5.0
                decay = 1.0 - local_t / 0.28
                shake_x = math.sin(t * 105.0) * intensity * decay
                shake_y = math.cos(t * 92.0) * intensity * decay

            stage = board_static.copy()

            if active_move is not None:
                hi_col = TAG_COLORS.get(active_move.tag, theme["highlight"])
                if active_move.is_turning_point and active_move.tag != "checkmate":
                    hi_col = (34, 211, 238)
                fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                _draw_glow_square(stage, fx, fy, sq_size, hi_col, alpha=130)
                _draw_glow_square(stage, tx, ty, sq_size, hi_col, alpha=205)

                if active_move.is_check or active_move.is_checkmate:
                    ksq = cur_board.king(cur_board.turn)
                    if ksq is not None:
                        kx, ky = _square_to_xy(ksq, pad_canvas, pad_canvas, sq_size, flip)
                        _draw_glow_square(stage, kx, ky, sq_size, (239, 68, 68), alpha=215)

                if in_hook or active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "check", "checkmate"):
                    arrow_alpha = 215 if (in_hook or local_t < 1.2) else max(0, int((1.0 - (local_t - 1.2) / 0.8) * 215))
                    if arrow_alpha > 15:
                        _draw_tactical_arrow(
                            stage,
                            (fx + sq_size / 2, fy + sq_size / 2),
                            (tx + sq_size / 2, ty + sq_size / 2),
                            hi_col,
                            alpha=arrow_alpha,
                            width=17,
                        )

            moving_from = active_move.from_sq if (active_move and prog < 1.0 and not in_hook) else None
            draw_board = boards_before[eff_idx] if (active_move and prog < 1.0 and not in_hook) else cur_board
            for sq in chess.SQUARES:
                if moving_from is not None and sq == moving_from:
                    continue
                piece = draw_board.piece_at(sq)
                if piece is None:
                    continue
                sx, sy = _square_to_xy(sq, pad_canvas, pad_canvas, sq_size, flip)
                sp = sprites[(piece.piece_type, piece.color)]
                sh = shadows[(piece.piece_type, piece.color)]
                ox = sx + (sq_size - sp.width) // 2
                oy = sy + (sq_size - sp.height) // 2
                stage.alpha_composite(sh, (ox - 8, oy - 6))
                stage.alpha_composite(sp, (ox, oy))

            if active_move is not None and (not in_hook):
                tx_c, ty_c = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                if prog < 1.0:
                    piece = boards_before[eff_idx].piece_at(active_move.from_sq)
                    if active_move.is_capture:
                        cap_piece = boards_before[eff_idx].piece_at(active_move.to_sq)
                        if cap_piece is not None:
                            csp = sprites[(cap_piece.piece_type, cap_piece.color)]
                            fly_x = int(tx_c + prog * 95 * (1 if eff_idx % 2 == 0 else -1))
                            fly_y = int(ty_c - prog * 110)
                            rot_sp = csp.rotate(prog * 65 * (1 if eff_idx % 2 == 0 else -1), expand=True, resample=Image.Resampling.BILINEAR)
                            stage.alpha_composite(rot_sp, (fly_x, fly_y))
                    if piece is not None:
                        fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                        ix = int(fx + (tx_c - fx) * prog_eased)
                        iy = int(fy + (ty_c - fy) * prog_eased)
                        sp = sprites[(piece.piece_type, piece.color)]
                        sh = shadows[(piece.piece_type, piece.color)]
                        ox = ix + (sq_size - sp.width) // 2
                        oy = iy + (sq_size - sp.height) // 2
                        stage.alpha_composite(sh, (ox - 8, oy - 6))
                        stage.alpha_composite(sp, (ox, oy))

                if active_move.is_capture or active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate"):
                    b_col = (250, 204, 21) if active_move.tag == "checkmate" else TAG_COLORS.get(active_move.tag, theme["accent"])
                    b_dur = 0.72 if active_move.tag == "checkmate" else 0.50
                    _draw_particle_burst(stage, tx_c + sq_size / 2, ty_c + sq_size / 2, local_t, b_dur, b_col, count=18 if active_move.tag == "checkmate" else 12, seed=eff_idx)

            if active_move is not None and (in_hook or prog >= 0.45):
                badge_sym = "!!" if active_move.is_turning_point and active_move.tag != "checkmate" else TAG_LABELS.get(active_move.tag, "")
                if badge_sym:
                    bcol = (34, 211, 238) if (active_move.is_turning_point and active_move.tag != "checkmate") else TAG_COLORS.get(active_move.tag, theme["accent"])
                    pop_t = min(1.0, local_t / 0.22)
                    b_scale = 1.0 + 0.28 * math.sin(pop_t * math.pi) if pop_t < 1.0 else 1.0
                    tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                    _draw_corner_badge(stage, tx, ty, sq_size, badge_sym, bcol, b_scale, font_badge_sm)

            frame = bg_base.copy()
            bg_draw = ImageDraw.Draw(frame, "RGBA")
            for i in range(n_sparks):
                sy = (sp_y0[i] - t * sp_spd[i]) % HEIGHT
                sx = sp_x[i] + math.sin(t * 1.2 + i) * 16.0
                r = sp_rad[i] * (0.9 + pulse * 0.25)
                col_s = theme["accent"] if i % 2 == 0 else theme["accent2"]
                bg_draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(*col_s, 72))

            rotated = stage.rotate(cam_angle, resample=Image.Resampling.BILINEAR, expand=False)
            pw_s = int(stage_w * cam_zoom)
            ph_s = int(stage_h * cam_zoom)
            zoomed = rotated.resize((pw_s, ph_s), Image.Resampling.BILINEAR)
            frame.alpha_composite(zoomed, (int(WIDTH / 2 - pw_s / 2 + shake_x), int(board_center_y - ph_s / 2 + shake_y)))

            _draw_top_arena_hud(frame, analysis, cur_board, int(display_eval_cp), cur_mate, theme, minis, font_opening, font_name, font_badge, font_eval)

            p_frac = max(0.0, 1.0 - (t - puzzle_start_t) / max(0.01, puzzle_end_t - puzzle_start_t)) if in_puzzle else 0.0
            _draw_bottom_broadcast_hud(
                frame,
                analysis,
                -1 if in_hook else move_idx,
                active_move,
                hook_title,
                in_hook,
                in_puzzle,
                p_frac,
                theme,
                t,
                pulse,
                font_ticker,
                font_card_title,
                font_card_sub,
            )

            if flash_alpha > 0:
                flash = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, flash_alpha))
                frame = Image.alpha_composite(frame, flash)

            proc.stdin.write(frame.convert("RGB").tobytes())

            if progress_cb and (f_idx % 20 == 0 or f_idx == total_frames - 1):
                pct = 0.15 + 0.80 * ((f_idx + 1) / total_frames)
                progress_cb(pct, f"Rendering frame {f_idx + 1}/{total_frames}")

        proc.stdin.close()
        ret = proc.wait()
        err_fh.close()
        if ret != 0:
            err_txt = stderr_log.read_text(encoding="utf-8", errors="replace") if stderr_log.exists() else ""
            raise RuntimeError(f"FFmpeg exited with status {ret}: {err_txt[-600:]}")
    finally:
        if proc.poll() is None:
            proc.kill()
        if not err_fh.closed:
            err_fh.close()
        stderr_log.unlink(missing_ok=True)

    return out_mp4_path
