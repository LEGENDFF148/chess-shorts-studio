from __future__ import annotations

import math
from pathlib import Path

import chess
from PIL import Image, ImageDraw

from app.services.pgn_analyzer import GameAnalysis
from app.services.renderer import (
    TAG_COLORS,
    _build_piece_sprites,
    _build_static_board_stage,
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
    shaft_end = (end[0] - ux * 34, end[1] - uy * 34)
    draw.line([start, shaft_end], fill=(0, 0, 0, 150), width=width + 8)
    draw.line([start, shaft_end], fill=color, width=width)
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
    """Create a bold broadcast-quality 1080x1920 vertical thumbnail from the peak move."""
    width, height = 1080, 1920
    theme = pick_theme(theme_name, song_name, hook_text)
    flip = analysis.pov_side == "black"
    canvas = _make_background(theme)
    draw = ImageDraw.Draw(canvas, "RGBA")

    peak_move = next((m for m in analysis.moves if m.ply == analysis.peak_ply), analysis.moves[-1])
    board = chess.Board(peak_move.fen_after)

    board_size = 880
    sq_size = board_size // 8
    board_size = sq_size * 8
    pad = 50
    stage = _build_static_board_stage(theme, board_size, sq_size, pad, flip)
    sprites, shadows, _ = _build_piece_sprites(sq_size)

    draw.rounded_rectangle(
        [24, 24, width - 24, height - 24],
        radius=42,
        outline=(*theme["accent"], 225),
        width=8,
    )

    font_sm = _get_ui_font(30, bold=True)
    op = (analysis.opening or "MASTER GAME").upper()[:26]
    ow = draw.textlength(op, font=font_sm) + 56
    draw.rounded_rectangle([(width - ow) / 2, 86, (width + ow) / 2, 140], radius=27, fill=(14, 18, 28, 225), outline=(*theme["accent"], 220), width=3)
    draw.text(((width - draw.textlength(op, font=font_sm)) / 2, 96), op, font=font_sm, fill=(*theme["accent"], 255))

    font_huge = _get_ui_font(102, bold=True)
    font_sub = _get_ui_font(44, bold=True)
    default_text = hook_text or (
        "GAME DECIDER!" if (peak_move.is_turning_point and not peak_move.is_checkmate)
        else f"{peak_move.tag.upper()}!!" if peak_move.tag in ("brilliant", "sacrifice", "checkmate")
        else "TURNING POINT"
    )
    lines = _wrap_text(draw, default_text.upper(), font_huge, width - 110, max_lines=2)
    ty = 180
    for line in lines:
        tw = draw.textlength(line, font=font_huge)
        tx = (width - tw) / 2
        draw.text((tx + 6, ty + 7), line, font=font_huge, fill=(0, 0, 0, 200))
        draw.text((tx, ty), line, font=font_huge, fill=(*theme["accent"], 255))
        ty += 110

    sub = f"{analysis.white.split(',')[0]} vs {analysis.black.split(',')[0]}"
    sw = draw.textlength(sub, font=font_sub)
    draw.text(((width - sw) / 2, ty + 18), sub, font=font_sub, fill=(248, 250, 252, 245))

    sd = ImageDraw.Draw(stage, "RGBA")
    hi = TAG_COLORS.get(peak_move.tag, theme["accent"])
    for sq in (peak_move.from_sq, peak_move.to_sq):
        sx, sy = _square_to_xy(sq, pad, pad, sq_size, flip)
        ov = Image.new("RGBA", (sq_size, sq_size), (*hi, 125))
        stage.alpha_composite(ov, (sx, sy))

    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece is None:
            continue
        sx, sy = _square_to_xy(sq, pad, pad, sq_size, flip)
        sp = sprites[(piece.piece_type, piece.color)]
        sh = shadows[(piece.piece_type, piece.color)]
        ox = sx + (sq_size - sp.width) // 2
        oy = sy + (sq_size - sp.height) // 2
        stage.alpha_composite(sh, (ox - 8, oy - 6))
        stage.alpha_composite(sp, (ox, oy))

    fx, fy = _square_to_xy(peak_move.from_sq, pad, pad, sq_size, flip)
    tx2, ty2 = _square_to_xy(peak_move.to_sq, pad, pad, sq_size, flip)
    _draw_arrow(
        sd,
        (fx + sq_size / 2, fy + sq_size / 2),
        (tx2 + sq_size / 2, ty2 + sq_size / 2),
        (*theme["accent"], 235),
        width=22,
    )

    stage_x = (width - stage.width) // 2
    stage_y = 540
    canvas.alpha_composite(stage, (stage_x, stage_y))

    move_badge = f"MOVE {peak_move.move_number}: {peak_move.san}!!"
    font_pill = _get_ui_font(60, bold=True)
    pw = draw.textlength(move_badge, font=font_pill) + 92
    px = (width - pw) / 2
    py = stage_y + stage.height + 58
    draw.rounded_rectangle([px, py, px + pw, py + 114], radius=36, fill=(*theme["accent"], 250))
    draw.text((px + 46, py + 19), move_badge, font=font_pill, fill=(10, 12, 20, 255))

    out_png_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(str(out_png_path), format="PNG", optimize=True)
    return out_png_path
