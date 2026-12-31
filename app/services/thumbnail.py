from __future__ import annotations

import math
from pathlib import Path

import chess
from PIL import Image, ImageDraw

from app.services.pgn_analyzer import GameAnalysis
from app.services.renderer import (
    TAG_COLORS,
    _build_piece_sprites,
    _get_ui_font,
    _make_background,
    _square_to_xy,
    _wrap_text,
    pick_theme,
)


def _draw_arrow(
    draw: ImageDraw.ImageDraw,
    start: tuple[float, float],
    end: tuple[float, float],
    color: tuple[int, int, int, int],
    width: int = 20,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 10:
        return
    ux, uy = dx / length, dy / length
    # Stop slightly short for arrowhead
    shaft_end = (end[0] - ux * 36, end[1] - uy * 36)
    draw.line([start, shaft_end], fill=color, width=width)
    # Arrowhead triangle
    px, py = -uy, ux
    head = [
        end,
        (shaft_end[0] + px * 28, shaft_end[1] + py * 28),
        (shaft_end[0] - px * 28, shaft_end[1] - py * 28),
    ]
    draw.polygon(head, fill=color)


def generate_thumbnail(
    analysis: GameAnalysis,
    out_png_path: Path,
    hook_text: str = "",
    theme_name: str = "auto",
    song_name: str = "",
) -> Path:
    """Create a bold high-contrast 1080x1920 vertical thumbnail from the peak move."""
    width, height = 1080, 1920
    theme = pick_theme(theme_name, song_name, hook_text)
    flip = analysis.pov_side == "black"
    canvas = _make_background(theme)
    draw = ImageDraw.Draw(canvas, "RGBA")

    peak_move = next((m for m in analysis.moves if m.ply == analysis.peak_ply), analysis.moves[-1])
    board = chess.Board(peak_move.fen_after)

    board_size = 944
    sq_size = board_size // 8
    board_size = sq_size * 8
    bx = (width - board_size) // 2
    by = 560

    sprites = _build_piece_sprites(sq_size)

    # Outer dramatic glow border
    draw.rounded_rectangle(
        [24, 24, width - 24, height - 24],
        radius=42,
        outline=(*theme["accent"], 220),
        width=10,
    )

    # Top huge hook text
    font_huge = _get_ui_font(104, bold=True)
    font_sub = _get_ui_font(48, bold=True)
    if hook_text:
        default_text = hook_text
    elif peak_move.is_turning_point and not peak_move.is_checkmate:
        default_text = "GAME DECIDER!"
    elif peak_move.tag in ("brilliant", "sacrifice", "checkmate"):
        default_text = f"{peak_move.tag.upper()}!!"
    else:
        default_text = "TURNING POINT"
    text = default_text.upper()
    lines = _wrap_text(draw, text, font_huge, width - 110)
    ty = 150
    for line in lines[:2]:
        tw = draw.textlength(line, font=font_huge)
        tx = (width - tw) / 2
        draw.text((tx + 6, ty + 6), line, font=font_huge, fill=(0, 0, 0, 180))
        draw.text((tx, ty), line, font=font_huge, fill=(*theme["accent"], 255))
        ty += 112

    sub = f"{analysis.white} vs {analysis.black}"
    sw = draw.textlength(sub, font=font_sub)
    draw.text(((width - sw) / 2, ty + 20), sub, font=font_sub, fill=(248, 250, 252, 240))

    # Draw board
    draw.rounded_rectangle(
        [bx - 14, by - 14, bx + board_size + 14, by + board_size + 14],
        radius=22,
        fill=(0, 0, 0, 180),
        outline=(*theme["accent"], 255),
        width=6,
    )
    for r in range(8):
        for c in range(8):
            is_light = (r + c) % 2 == 0
            col = theme["light_sq"] if is_light else theme["dark_sq"]
            draw.rectangle(
                [bx + c * sq_size, by + r * sq_size, bx + (c + 1) * sq_size, by + (r + 1) * sq_size],
                fill=(*col, 255),
            )

    # Highlight peak move squares
    hi = TAG_COLORS.get(peak_move.tag, theme["accent"])
    for sq in (peak_move.from_sq, peak_move.to_sq):
        sx, sy = _square_to_xy(sq, bx, by, sq_size, flip)
        draw.rectangle([sx, sy, sx + sq_size, sy + sq_size], fill=(*hi, 125))

    # Pieces
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece is None:
            continue
        sx, sy = _square_to_xy(sq, bx, by, sq_size, flip)
        sp = sprites[(piece.piece_type, piece.color)]
        ox = (sq_size - sp.width) // 2
        oy = (sq_size - sp.height) // 2
        canvas.alpha_composite(sp, (sx + ox, sy + oy))

    # Dramatic winning arrow
    fx, fy = _square_to_xy(peak_move.from_sq, bx, by, sq_size, flip)
    tx, ty2 = _square_to_xy(peak_move.to_sq, bx, by, sq_size, flip)
    _draw_arrow(
        draw,
        (fx + sq_size / 2, fy + sq_size / 2),
        (tx + sq_size / 2, ty2 + sq_size / 2),
        (*theme["accent"], 230),
        width=22,
    )

    # Bottom move callout pill
    move_badge = f"MOVE {peak_move.move_number}: {peak_move.san}"
    font_pill = _get_ui_font(62, bold=True)
    pw = draw.textlength(move_badge, font=font_pill) + 84
    px = (width - pw) / 2
    py = by + board_size + 78
    draw.rounded_rectangle([px, py, px + pw, py + 114], radius=34, fill=(*theme["accent"], 245))
    draw.text((px + 42, py + 18), move_badge, font=font_pill, fill=(10, 12, 20, 255))

    out_png_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_png_path), format="PNG", optimize=True)
    return out_png_path
