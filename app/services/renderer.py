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

# Classic viral edit studio palettes (default = warm wood on dark charcoal like ChessMogg)
THEMES: dict[str, dict] = {
    "epic": {
        "bg_top": (24, 24, 28),
        "bg_bot": (13, 13, 17),
        "light_sq": (237, 214, 176),
        "dark_sq": (184, 135, 98),
        "accent": (250, 204, 21),      # warm gold text glow
        "accent2": (56, 189, 248),     # cyan brilliant glow
        "highlight": (246, 200, 92),
    },
    "villain": {
        "bg_top": (24, 15, 19),
        "bg_bot": (11, 7, 10),
        "light_sq": (228, 210, 196),
        "dark_sq": (156, 98, 92),
        "accent": (251, 113, 133),
        "accent2": (250, 204, 21),
        "highlight": (244, 63, 94),
    },
    "cold": {
        "bg_top": (17, 24, 32),
        "bg_bot": (9, 13, 18),
        "light_sq": (226, 232, 236),
        "dark_sq": (118, 144, 164),
        "accent": (56, 189, 248),
        "accent2": (125, 211, 252),
        "highlight": (56, 189, 248),
    },
    "phonk": {
        "bg_top": (21, 16, 28),
        "bg_bot": (11, 9, 16),
        "light_sq": (237, 214, 176),
        "dark_sq": (184, 135, 98),
        "accent": (250, 204, 21),
        "accent2": (192, 132, 252),
        "highlight": (56, 189, 248),
    },
    "brilliant": {
        "bg_top": (15, 24, 24),
        "bg_bot": (9, 14, 14),
        "light_sq": (235, 224, 198),
        "dark_sq": (118, 150, 118),
        "accent": (52, 211, 153),
        "accent2": (45, 212, 191),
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

TAG_COLORS = {
    "brilliant": (34, 211, 238),
    "sacrifice": (56, 189, 248),
    "checkmate": (250, 204, 21),
    "check": (59, 130, 246),
    "blunder": (239, 68, 68),
    "capture": (134, 197, 94),
    "opening": (238, 194, 102),
}

TAG_LABELS = {
    "brilliant": "!!",
    "sacrifice": "!!",
    "checkmate": "#",
    "check": "!",
    "blunder": "??",
    "capture": "★",
}


def pick_theme(theme_name: str, song_name: str = "", story: str = "") -> dict:
    key = (theme_name or "").strip().lower()
    if key in THEMES:
        return THEMES[key]
    blob = f"{theme_name} {song_name} {story}".lower()
    if any(w in blob for w in ("villain", "dark", "evil", "revenge", "rage", "blood", "death", "war", "killer", "destroy")):
        return THEMES["villain"]
    if any(w in blob for w in ("phonk", "drift", "sigma", "metamorphosis", "neon", "night", "hype", "bass", "trap")):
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


def _build_piece_sprites(sq_size: int) -> dict[tuple[int, bool], Image.Image]:
    """Load crisp PNG pieces from assets/pieces if present, else render 2x supersampled glyphs."""
    sprites: dict[tuple[int, bool], Image.Image] = {}
    for ptype in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING):
        for color in (chess.WHITE, chess.BLACK):
            code = f"{'w' if color else 'b'}{PIECE_LETTER[ptype]}"
            png_path = PIECES_DIR / f"{code}.png"
            if png_path.is_file():
                img = Image.open(png_path).convert("RGBA")
                img = img.resize((int(sq_size * 0.92), int(sq_size * 0.92)), Image.Resampling.LANCZOS)
                sprites[(ptype, color)] = img
                continue

            scale = 2
            canvas_sz = sq_size * scale
            img = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            font = _get_piece_font(int(sq_size * 0.80 * scale))
            glyph = UNICODE_PIECES[(ptype, color)]
            bbox = draw.textbbox((0, 0), glyph, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            tx = (canvas_sz - tw) / 2 - bbox[0]
            ty = (canvas_sz - th) / 2 - bbox[1]
            draw.text((tx + 3 * scale, ty + 5 * scale), glyph, font=font, fill=(0, 0, 0, 95))
            if color == chess.WHITE:
                draw.text((tx, ty), glyph, font=font, fill=(255, 255, 255, 255), stroke_width=3 * scale, stroke_fill=(20, 20, 24, 245))
            else:
                draw.text((tx, ty), glyph, font=font, fill=(22, 22, 26, 255), stroke_width=2 * scale, stroke_fill=(242, 242, 246, 215))
            img = img.resize((sq_size, sq_size), Image.Resampling.LANCZOS)
            sprites[(ptype, color)] = img
    return sprites


def _make_background(theme: dict) -> Image.Image:
    y = np.linspace(0, 1, HEIGHT, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, WIDTH, dtype=np.float32)[None, :]
    top = np.array(theme["bg_top"], dtype=np.float32)
    bot = np.array(theme["bg_bot"], dtype=np.float32)
    rgb = top[None, None, :] * (1 - y[:, :, None]) + bot[None, None, :] * y[:, :, None]
    dist2 = (x * 0.85) ** 2 + ((y - 0.5) * 1.15) ** 2
    vig = np.clip(1.0 - dist2 * 0.30, 0.52, 1.0)
    rgb = np.clip(rgb * vig[:, :, None], 0, 255).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB").convert("RGBA")


def _square_to_xy(sq: int, board_x: int, board_y: int, sq_size: int, flip: bool) -> tuple[int, int]:
    file_idx = chess.square_file(sq)
    rank_idx = chess.square_rank(sq)
    col = (7 - file_idx) if flip else file_idx
    row = rank_idx if flip else (7 - rank_idx)
    return board_x + col * sq_size, board_y + row * sq_size


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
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
    return lines[:2]


def _draw_glow_square(layer: Image.Image, sx: int, sy: int, sq_size: int, color: tuple[int, int, int], alpha: int = 195) -> None:
    pad = 22
    glow = Image.new("RGBA", (sq_size + pad * 2, sq_size + pad * 2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([pad, pad, pad + sq_size, pad + sq_size], fill=(*color, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=14))
    layer.alpha_composite(glow, (sx - pad, sy - pad))
    cd = ImageDraw.Draw(layer, "RGBA")
    cd.rectangle([sx, sy, sx + sq_size, sy + sq_size], fill=(*color, int(alpha * 0.62)))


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
    r = int(28 * scale)
    cx = sx + sq_size - 6
    cy = sy + 6
    halo = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.ellipse([r, r, r * 3, r * 3], fill=(*color, 160))
    halo = halo.filter(ImageFilter.GaussianBlur(radius=8))
    frame.alpha_composite(halo, (cx - r * 2, cy - r * 2))

    draw = ImageDraw.Draw(frame, "RGBA")
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, 255), outline=(255, 255, 255, 245), width=max(2, int(4 * scale)))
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
    # Expanding shockwave ring
    ring_r = 28 + p * 125
    d.ellipse([cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r], outline=(*color, int(alpha * 0.75)), width=max(2, int((1.0 - p) * 9)))
    # Spark burst rays
    for i in range(count):
        ang = (2 * math.pi * i / count) + (seed * 0.37)
        spd = 95 + (i % 3) * 45
        dist = 16 + p * spd
        r = max(2.0, (1.0 - p) * (8 if i % 2 == 0 else 5))
        px = cx + math.cos(ang) * dist
        py = cy + math.sin(ang) * dist
        col = color if i % 3 != 0 else (255, 255, 255)
        d.ellipse([px - r, py - r, px + r, py + r], fill=(*col, alpha))


def _draw_glowing_center_text(frame: Image.Image, text: str, y: int, font, color: tuple[int, int, int], alpha: float = 1.0) -> None:
    if not text or alpha <= 0.02:
        return
    tmp_draw = ImageDraw.Draw(frame, "RGBA")
    lines = _wrap_text(tmp_draw, text, font, WIDTH - 120)
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)

    cy = y
    for line in lines:
        tw = tmp_draw.textlength(line, font=font)
        tx = (WIDTH - tw) / 2
        gd.text((tx, cy), line, font=font, fill=(*color, int(235 * alpha)))
        od.text((tx + 3, cy + 5), line, font=font, fill=(0, 0, 0, int(210 * alpha)))
        od.text((tx, cy), line, font=font, fill=(*color, int(255 * alpha)))
        cy += 80

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=14))
    frame.alpha_composite(glow_layer)
    frame.alpha_composite(overlay)


def _format_eval(cp: Optional[int], mate_in: Optional[int]) -> str:
    if mate_in is not None:
        return "MATE" if mate_in == 0 else f"M{abs(mate_in)}"
    if cp is None:
        return "0.0"
    val = cp / 100.0
    return f"+{val:.1f}" if val >= 0 else f"{val:.1f}"


def _draw_top_hud(
    frame: Image.Image,
    analysis: GameAnalysis,
    cur_eval_cp: int,
    cur_mate: Optional[int],
    active_move: Optional[AnalyzedMove],
    theme: dict,
    font_small,
    font_eval,
) -> None:
    d = ImageDraw.Draw(frame, "RGBA")
    # Minimal sleek match pill
    hdr = f"{analysis.white} vs {analysis.black}"
    if active_move:
        dots = "..." if active_move.side == "black" else ""
        hdr += f"  •  {active_move.move_number}.{dots}{active_move.san}"
    pw = min(WIDTH - 80, d.textlength(hdr, font=font_small) + 52)
    px = (WIDTH - pw) / 2
    d.rounded_rectangle([px, 92, px + pw, 146], radius=27, fill=(18, 20, 26, 220), outline=(255, 255, 255, 42), width=2)
    tw = d.textlength(hdr, font=font_small)
    d.text(((WIDTH - tw) / 2, 102), hdr, font=font_small, fill=(248, 250, 252, 240))

    # Smooth live Stockfish eval bar right under the pill
    bar_w = 680
    bar_h = 16
    bx = (WIDTH - bar_w) // 2
    by = 162
    d.rounded_rectangle([bx, by, bx + bar_w, by + bar_h], radius=8, fill=(28, 32, 42, 235), outline=(255, 255, 255, 40), width=1)
    norm = max(-1000, min(1000, cur_eval_cp)) / 1000.0
    ratio = 0.5 + 0.46 * math.tanh(norm * 2.1)
    white_w = int(bar_w * ratio)
    if white_w > 6:
        d.rounded_rectangle([bx + 2, by + 2, bx + white_w, by + bar_h - 2], radius=6, fill=(245, 247, 252, 245))
    ev_lbl = _format_eval(cur_eval_cp, cur_mate)
    d.text((bx + bar_w + 14, by - 6), ev_lbl, font=font_eval, fill=(*theme["accent"], 255))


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

    board_size = 1040
    sq_size = board_size // 8
    board_size = sq_size * 8
    pad_canvas = 180
    stage_w = board_size + pad_canvas * 2
    stage_h = board_size + pad_canvas * 2

    sprites = _build_piece_sprites(sq_size)

    font_caption_glow = _get_ui_font(66, bold=True)
    font_small_lbl = _get_ui_font(26, bold=True)
    font_eval = _get_ui_font(24, bold=True)
    font_badge_sm = _get_ui_font(28, bold=True)
    font_pill_lg = _get_ui_font(36, bold=True)

    # Pre-render static wooden board layer with soft studio shadow
    board_static = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rectangle([pad_canvas - 8, pad_canvas - 4, pad_canvas + board_size + 8, pad_canvas + board_size + 16], fill=(0, 0, 0, 175))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    board_static.alpha_composite(shadow)

    bd = ImageDraw.Draw(board_static)
    for r in range(8):
        for c in range(8):
            is_light = (r + c) % 2 == 0
            color = theme["light_sq"] if is_light else theme["dark_sq"]
            bd.rectangle(
                [pad_canvas + c * sq_size, pad_canvas + r * sq_size, pad_canvas + (c + 1) * sq_size, pad_canvas + (r + 1) * sq_size],
                fill=(*color, 255),
            )

    total_frames = max(1, int(math.ceil(analysis.target_duration * FPS)))
    ffmpeg = get_ffmpeg_exe()
    out_mp4_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg, "-y",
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
        "-crf", "21",
        "-g", "60",
        "-keyint_min", "60",
        "-sc_threshold", "0",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "48000",
        "-ac", "2",
        "-shortest",
        "-movflags", "+faststart",
        str(out_mp4_path),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    initial_board = chess.Board(analysis.moves[0].fen_before)
    boards_after = [chess.Board(m.fen_after) for m in analysis.moves]
    boards_before = [chess.Board(m.fen_before) for m in analysis.moves]

    peak_idx = max(0, min(len(analysis.moves) - 1, analysis.peak_ply - 1))
    peak_move = analysis.moves[peak_idx]
    beat_period = 60.0 / max(75.0, bpm)

    # Ambient drifting background sparks
    rng_bg = np.random.default_rng(42)
    n_sparks = 22
    sp_x = rng_bg.uniform(30, WIDTH - 30, n_sparks)
    sp_y0 = rng_bg.uniform(0, HEIGHT, n_sparks)
    sp_spd = rng_bg.uniform(35, 95, n_sparks)
    sp_rad = rng_bg.uniform(2.5, 6.0, n_sparks)

    # Smooth camera state
    cam_cx = stage_w / 2.0
    cam_cy = stage_h / 2.0
    cam_zoom = 1.05
    cam_angle = -2.8
    display_eval_cp = 0.0

    # Engagement timings
    hook_end_t = min(1.05, analysis.moves[0].start_time + 0.25)
    puzzle_start_t = max(hook_end_t + 0.4, peak_move.start_time - 1.15)
    puzzle_end_t = peak_move.start_time

    try:
        move_idx = -1
        for f_idx in range(total_frames):
            t = f_idx / FPS

            in_hook = (t < hook_end_t) and (len(analysis.moves) > 4)
            in_puzzle = (not in_hook) and (puzzle_start_t <= t < puzzle_end_t) and (peak_move.ply > 4)

            if in_hook:
                # 1-second flash-forward hook showing the peak sacrifice / turning point!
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
                    slide_dur = min(0.16, active_move.duration * 0.50)
                    prog = min(1.0, local_t / max(0.001, slide_dur))
                    prog_eased = 1.0 - (1.0 - prog) ** 3
                    cur_board = boards_after[move_idx]
                    target_eval = float(active_move.eval_cp or 0)
                    cur_mate = active_move.mate_in

            # Smooth animated eval bar interpolation
            display_eval_cp += (target_eval - display_eval_cp) * 0.16

            # Camera targets
            if active_move is None:
                target_cx, target_cy = stage_w / 2.0, stage_h / 2.0
                target_zoom = 1.02
                target_angle = -2.6 + math.sin(t * 1.1) * 1.4
            elif in_hook:
                tx_sq, ty_sq = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                target_cx = (stage_w / 2.0) * 0.45 + (tx_sq + sq_size / 2.0) * 0.55
                target_cy = (stage_h / 2.0) * 0.45 + (ty_sq + sq_size / 2.0) * 0.55
                target_zoom = 1.28
                target_angle = -4.5 + math.sin(t * 6.0) * 1.2
            elif in_puzzle:
                # Slight tense zoom-in during the "PAUSE & FIND IT" freeze beat
                tx_sq, ty_sq = _square_to_xy(peak_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                target_cx = (stage_w / 2.0) * 0.62 + (tx_sq + sq_size / 2.0) * 0.38
                target_cy = (stage_h / 2.0) * 0.62 + (ty_sq + sq_size / 2.0) * 0.38
                target_zoom = 1.16 + ((t - puzzle_start_t) / max(0.01, puzzle_end_t - puzzle_start_t)) * 0.08
                target_angle = 2.0
            else:
                tx_sq, ty_sq = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                dest_x = tx_sq + sq_size / 2.0
                dest_y = ty_sq + sq_size / 2.0
                if active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate"):
                    focus_mix = 0.52
                    target_zoom = 1.36 if active_move.tag == "checkmate" else 1.25
                    target_angle = 5.0 if (eff_idx % 2 == 0) else -5.0
                elif active_move.tag in ("check", "blunder"):
                    focus_mix = 0.42
                    target_zoom = 1.19
                    target_angle = 4.0 if (eff_idx % 2 == 0) else -4.0
                elif active_move.is_capture:
                    focus_mix = 0.30
                    target_zoom = 1.12
                    target_angle = 2.8 if (eff_idx % 2 == 0) else -2.8
                else:
                    focus_mix = 0.16
                    target_zoom = 1.03
                    target_angle = math.sin(t * 0.9) * 3.0
                target_cx = (stage_w / 2.0) * (1 - focus_mix) + dest_x * focus_mix
                target_cy = (stage_h / 2.0) * (1 - focus_mix) + dest_y * focus_mix

            # Beat pulse + impact shake
            beat_phase = (t % beat_period) / beat_period
            pulse = max(0.0, 1.0 - beat_phase * 2.8) ** 2
            target_zoom += pulse * 0.022

            shake_x = 0.0
            shake_y = 0.0
            flash_alpha = 0
            if (not in_hook) and (not in_puzzle) and active_move and local_t < 0.28:
                intensity = 0.0
                if active_move.tag == "checkmate":
                    intensity = 22.0
                    flash_alpha = int((1.0 - local_t / 0.28) * 115)
                elif active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice"):
                    intensity = 16.0
                    flash_alpha = int((1.0 - local_t / 0.25) * 80)
                elif active_move.is_check:
                    intensity = 9.0
                elif active_move.is_capture and active_move.captured_value >= 3:
                    intensity = 7.0
                decay = 1.0 - local_t / 0.28
                shake_x = math.sin(t * 105.0) * intensity * decay
                shake_y = math.cos(t * 92.0) * intensity * decay

            # Smooth camera interpolation
            cam_cx += (target_cx - cam_cx) * (0.28 if in_hook else 0.13)
            cam_cy += (target_cy - cam_cy) * (0.28 if in_hook else 0.13)
            cam_zoom += (target_zoom - cam_zoom) * (0.25 if in_hook else 0.13)
            cam_angle += (target_angle - cam_angle) * 0.09

            # Compose board stage
            stage = board_static.copy()

            if active_move is not None:
                hi_col = TAG_COLORS.get(active_move.tag, theme["highlight"])
                if active_move.is_turning_point and active_move.tag != "checkmate":
                    hi_col = (34, 211, 238)
                fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                _draw_glow_square(stage, fx, fy, sq_size, hi_col, alpha=140)
                _draw_glow_square(stage, tx, ty, sq_size, hi_col, alpha=215)

                # Red danger glow on checked King
                if active_move.is_check or active_move.is_checkmate:
                    ksq = cur_board.king(cur_board.turn)
                    if ksq is not None:
                        kx, ky = _square_to_xy(ksq, pad_canvas, pad_canvas, sq_size, flip)
                        _draw_glow_square(stage, kx, ky, sq_size, (239, 68, 68), alpha=215)

                # Glowing tactical arrow on turning points, sacrifices, checks & hook
                if in_hook or active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "check", "checkmate"):
                    arrow_alpha = 210 if (in_hook or local_t < 1.2) else max(0, int((1.0 - (local_t - 1.2) / 0.8) * 210))
                    if arrow_alpha > 15:
                        _draw_tactical_arrow(
                            stage,
                            (fx + sq_size / 2, fy + sq_size / 2),
                            (tx + sq_size / 2, ty + sq_size / 2),
                            hi_col,
                            alpha=arrow_alpha,
                            width=18,
                        )

            # Pieces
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
                stage.alpha_composite(sp, (sx + (sq_size - sp.width) // 2, sy + (sq_size - sp.height) // 2))

            # Animated sliding piece + flying captured piece + particle burst
            if active_move is not None and (not in_hook):
                tx_c, ty_c = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                if prog < 1.0:
                    piece = boards_before[eff_idx].piece_at(active_move.from_sq)
                    if active_move.is_capture:
                        cap_piece = boards_before[eff_idx].piece_at(active_move.to_sq)
                        if cap_piece is not None:
                            csp = sprites[(cap_piece.piece_type, cap_piece.color)]
                            fly_x = int(tx_c + prog * 105 * (1 if eff_idx % 2 == 0 else -1))
                            fly_y = int(ty_c - prog * 120)
                            rot_sp = csp.rotate(prog * 65 * (1 if eff_idx % 2 == 0 else -1), expand=True, resample=Image.Resampling.BILINEAR)
                            stage.alpha_composite(rot_sp, (fly_x, fly_y))
                    if piece is not None:
                        fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                        ix = int(fx + (tx_c - fx) * prog_eased)
                        iy = int(fy + (ty_c - fy) * prog_eased)
                        sp = sprites[(piece.piece_type, piece.color)]
                        stage.alpha_composite(sp, (ix + (sq_size - sp.width) // 2, iy + (sq_size - sp.height) // 2))

                # Impact particle burst on captures, sacrifices, turning points & checkmate
                if active_move.is_capture or active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate"):
                    b_col = (250, 204, 21) if active_move.tag == "checkmate" else TAG_COLORS.get(active_move.tag, theme["accent"])
                    b_dur = 0.72 if active_move.tag == "checkmate" else 0.50
                    _draw_particle_burst(stage, tx_c + sq_size / 2, ty_c + sq_size / 2, local_t, b_dur, b_col, count=18 if active_move.tag == "checkmate" else 12, seed=eff_idx)

            # Corner badge pinned top-right of destination square
            if active_move is not None and (in_hook or prog >= 0.45):
                badge_sym = "!!" if active_move.is_turning_point and active_move.tag != "checkmate" else TAG_LABELS.get(active_move.tag, "")
                if badge_sym:
                    bcol = (34, 211, 238) if (active_move.is_turning_point and active_move.tag != "checkmate") else TAG_COLORS.get(active_move.tag, theme["accent"])
                    pop_t = min(1.0, local_t / 0.22)
                    b_scale = 1.0 + 0.30 * math.sin(pop_t * math.pi) if pop_t < 1.0 else 1.0
                    tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                    _draw_corner_badge(stage, tx, ty, sq_size, badge_sym, bcol, b_scale, font_badge_sm)

            # Rotate & zoom board stage
            rotated = stage.rotate(cam_angle, resample=Image.Resampling.BILINEAR, expand=False)
            paste_size_w = int(stage_w * cam_zoom)
            paste_size_h = int(stage_h * cam_zoom)
            zoomed = rotated.resize((paste_size_w, paste_size_h), Image.Resampling.BILINEAR)

            frame = bg_base.copy()
            bg_draw = ImageDraw.Draw(frame, "RGBA")
            # Subtle floating bokeh sparks
            for i in range(n_sparks):
                sy = (sp_y0[i] - t * sp_spd[i]) % HEIGHT
                sx = sp_x[i] + math.sin(t * 1.2 + i) * 14.0
                r = sp_rad[i] * (0.9 + pulse * 0.25)
                col_s = theme["accent"] if i % 2 == 0 else theme["accent2"]
                bg_draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=(*col_s, 68))

            px_out = int(WIDTH / 2 - cam_cx * cam_zoom + shake_x)
            py_out = int(HEIGHT / 2 - cam_cy * cam_zoom + shake_y)
            frame.alpha_composite(zoomed, (px_out, py_out))

            # Minimal top HUD (player pill + animated Stockfish eval bar)
            _draw_top_hud(frame, analysis, int(display_eval_cp), cur_mate, active_move, theme, font_small_lbl, font_eval)

            # Overlays: Hook flash-forward / Freeze-frame puzzle / Turning-point captions
            if in_hook:
                _draw_glowing_center_text(
                    frame,
                    (hook_title or "99% MISS THIS!").upper()[:28],
                    HEIGHT // 2 - 48,
                    font_caption_glow,
                    theme["accent"],
                    alpha=1.0,
                )
            elif in_puzzle:
                _draw_glowing_center_text(
                    frame,
                    "PAUSE & FIND IT!",
                    HEIGHT // 2 - 48,
                    font_pill_lg,
                    (255, 255, 255),
                    alpha=0.95,
                )
                # Subtle countdown bar
                p_frac = max(0.0, 1.0 - (t - puzzle_start_t) / max(0.01, puzzle_end_t - puzzle_start_t))
                pd = ImageDraw.Draw(frame, "RGBA")
                cw = 460
                cx0 = (WIDTH - cw) // 2
                pd.rounded_rectangle([cx0, HEIGHT // 2 + 26, cx0 + cw, HEIGHT // 2 + 40], radius=7, fill=(255, 255, 255, 55))
                pd.rounded_rectangle([cx0, HEIGHT // 2 + 26, cx0 + int(cw * p_frac), HEIGHT // 2 + 40], radius=7, fill=(*theme["accent"], 240))
            elif active_move and (active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate")):
                if local_t < min(2.2, active_move.duration + 0.5):
                    cap_text = (active_move.caption or active_move.turning_point_reason or "").lower()
                    cap_alpha = max(0.0, 1.0 - max(0.0, local_t - 1.5) / 0.7)
                    _draw_glowing_center_text(
                        frame,
                        cap_text[:34],
                        HEIGHT // 2 - 42,
                        font_caption_glow,
                        theme["accent"],
                        alpha=cap_alpha,
                    )

            # Impact white/accent flash
            if flash_alpha > 0:
                flash = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, flash_alpha))
                frame = Image.alpha_composite(frame, flash)

            # Bottom progress hairline
            top_draw = ImageDraw.Draw(frame, "RGBA")
            bar_prog = t / max(0.01, analysis.target_duration)
            top_draw.rectangle([0, HEIGHT - 8, int(WIDTH * bar_prog), HEIGHT], fill=(*theme["accent"], 225))

            proc.stdin.write(frame.convert("RGB").tobytes())

            if progress_cb and (f_idx % 20 == 0 or f_idx == total_frames - 1):
                pct = 0.15 + 0.80 * ((f_idx + 1) / total_frames)
                progress_cb(pct, f"Rendering frame {f_idx + 1}/{total_frames}")

        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg exited with status {ret}")
    finally:
        if proc.poll() is None:
            proc.kill()

    return out_mp4_path
