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
        "bg_top": (24, 24, 27),
        "bg_bot": (15, 15, 18),
        "light_sq": (237, 214, 176),
        "dark_sq": (184, 135, 98),
        "accent": (250, 204, 21),      # warm gold text glow
        "accent2": (56, 189, 248),     # cyan brilliant glow
        "highlight": (246, 200, 92),
    },
    "villain": {
        "bg_top": (22, 16, 19),
        "bg_bot": (12, 8, 10),
        "light_sq": (228, 210, 196),
        "dark_sq": (156, 98, 92),
        "accent": (251, 113, 133),
        "accent2": (250, 204, 21),
        "highlight": (244, 63, 94),
    },
    "cold": {
        "bg_top": (18, 24, 30),
        "bg_bot": (10, 14, 18),
        "light_sq": (226, 232, 236),
        "dark_sq": (118, 144, 164),
        "accent": (56, 189, 248),
        "accent2": (125, 211, 252),
        "highlight": (56, 189, 248),
    },
    "phonk": {
        "bg_top": (20, 17, 26),
        "bg_bot": (12, 10, 16),
        "light_sq": (237, 214, 176),
        "dark_sq": (184, 135, 98),
        "accent": (250, 204, 21),
        "accent2": (192, 132, 252),
        "highlight": (56, 189, 248),
    },
    "brilliant": {
        "bg_top": (16, 24, 24),
        "bg_bot": (10, 14, 14),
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

# Soft ChessMogg / Chess.com-style move classification glow & corner badge
TAG_COLORS = {
    "brilliant": (34, 211, 238),    # glowing cyan
    "sacrifice": (56, 189, 248),    # bright sky blue
    "checkmate": (250, 204, 21),    # gold
    "check": (59, 130, 246),        # electric blue
    "blunder": (239, 68, 68),       # red
    "capture": (134, 197, 94),      # best/capture green
    "opening": (238, 194, 102),     # warm amber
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
        r"C:\Windows\Fonts\DejaVuSans.ttf",
        r"C:\Windows\Fonts\arialuni.ttf",
    ], size)


def _build_piece_sprites(sq_size: int) -> dict[tuple[int, bool], Image.Image]:
    """Load PNG pieces from assets/pieces if present, else render crisp 2x supersampled glyphs."""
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

            # Clean studio drop shadow
            draw.text((tx + 3 * scale, ty + 5 * scale), glyph, font=font, fill=(0, 0, 0, 95))
            if color == chess.WHITE:
                draw.text(
                    (tx, ty), glyph, font=font,
                    fill=(255, 255, 255, 255),
                    stroke_width=3 * scale,
                    stroke_fill=(20, 20, 24, 245),
                )
            else:
                draw.text(
                    (tx, ty), glyph, font=font,
                    fill=(22, 22, 26, 255),
                    stroke_width=2 * scale,
                    stroke_fill=(242, 242, 246, 215),
                )
            img = img.resize((sq_size, sq_size), Image.Resampling.LANCZOS)
            sprites[(ptype, color)] = img
    return sprites


def _make_background(theme: dict) -> Image.Image:
    y = np.linspace(0, 1, HEIGHT, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, WIDTH, dtype=np.float32)[None, :]
    top = np.array(theme["bg_top"], dtype=np.float32)
    bot = np.array(theme["bg_bot"], dtype=np.float32)
    rgb = top[None, None, :] * (1 - y[:, :, None]) + bot[None, None, :] * y[:, :, None]

    # Soft studio radial vignette
    dist2 = (x * 0.85) ** 2 + ((y - 0.5) * 1.15) ** 2
    vig = np.clip(1.0 - dist2 * 0.28, 0.55, 1.0)
    rgb = np.clip(rgb * vig[:, :, None], 0, 255).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB").convert("RGBA")


def _square_to_xy(sq: int, board_x: int, board_y: int, sq_size: int, flip: bool) -> tuple[int, int]:
    file_idx = chess.square_file(sq)
    rank_idx = chess.square_rank(sq)
    if flip:
        col = 7 - file_idx
        row = rank_idx
    else:
        col = file_idx
        row = 7 - rank_idx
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
    """Paint a soft glowing blurred square highlight (ChessMogg style)."""
    pad = 22
    glow = Image.new("RGBA", (sq_size + pad * 2, sq_size + pad * 2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([pad, pad, pad + sq_size, pad + sq_size], fill=(*color, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=14))
    layer.alpha_composite(glow, (sx - pad, sy - pad))
    # Crisp inner core tint
    cd = ImageDraw.Draw(layer, "RGBA")
    cd.rectangle([sx, sy, sx + sq_size, sy + sq_size], fill=(*color, int(alpha * 0.62)))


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
    """Draw a crisp round Chess.com / ChessMogg classification badge at top-right of the square."""
    if scale <= 0.05:
        return
    r = int(28 * scale)
    cx = sx + sq_size - 6
    cy = sy + 6
    # Outer soft halo
    halo = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.ellipse([r, r, r * 3, r * 3], fill=(*color, 155))
    halo = halo.filter(ImageFilter.GaussianBlur(radius=8))
    frame.alpha_composite(halo, (cx - r * 2, cy - r * 2))

    draw = ImageDraw.Draw(frame, "RGBA")
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, 255), outline=(255, 255, 255, 245), width=max(2, int(4 * scale)))
    bbox = draw.textbbox((0, 0), symbol, font=font_badge_sm)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1] - 1), symbol, font=font_badge_sm, fill=(255, 255, 255, 255))


def _draw_glowing_center_text(frame: Image.Image, text: str, y: int, font, color: tuple[int, int, int], alpha: float = 1.0) -> None:
    """Bold glowing yellow/white caption floating cleanly over the board."""
    if not text or alpha <= 0.02:
        return
    tmp_draw = ImageDraw.Draw(frame, "RGBA")
    lines = _wrap_text(tmp_draw, text, font, WIDTH - 140)
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)

    cy = y
    for line in lines:
        tw = tmp_draw.textlength(line, font=font)
        tx = (WIDTH - tw) / 2
        gd.text((tx, cy), line, font=font, fill=(*color, int(230 * alpha)))
        od.text((tx + 2, cy + 4), line, font=font, fill=(0, 0, 0, int(190 * alpha)))
        od.text((tx, cy), line, font=font, fill=(*color, int(255 * alpha)))
        cy += 78

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=14))
    frame.alpha_composite(glow_layer)
    frame.alpha_composite(overlay)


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

    # Slightly oversized board canvas so dynamic zoom & tilt never show ugly edges
    board_size = 1040
    sq_size = board_size // 8
    board_size = sq_size * 8
    pad_canvas = 180
    stage_w = board_size + pad_canvas * 2
    stage_h = board_size + pad_canvas * 2

    sprites = _build_piece_sprites(sq_size)

    font_caption_glow = _get_ui_font(68, bold=True)
    font_small_lbl = _get_ui_font(30, bold=True)
    font_badge_sm = _get_ui_font(28, bold=True)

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

    beat_period = 60.0 / max(75.0, bpm)

    # Smooth camera state (pan + zoom + tilt)
    cam_cx = stage_w / 2.0
    cam_cy = stage_h / 2.0
    cam_zoom = 1.04
    cam_angle = -3.2

    try:
        move_idx = -1
        for f_idx in range(total_frames):
            t = f_idx / FPS

            while move_idx + 1 < len(analysis.moves) and t >= analysis.moves[move_idx + 1].start_time:
                move_idx += 1

            active_move: Optional[AnalyzedMove] = analysis.moves[move_idx] if move_idx >= 0 else None
            if active_move is None:
                local_t = 0.0
                prog = 1.0
                prog_eased = 1.0
                cur_board = initial_board
                target_cx, target_cy = stage_w / 2.0, stage_h / 2.0
                target_zoom = 1.02
                target_angle = -3.0 + math.sin(t * 1.1) * 1.5
            else:
                local_t = max(0.0, t - active_move.start_time)
                slide_dur = min(0.16, active_move.duration * 0.50)
                prog = min(1.0, local_t / max(0.001, slide_dur))
                prog_eased = 1.0 - (1.0 - prog) ** 3
                cur_board = boards_after[move_idx]

                tx_sq, ty_sq = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                dest_x = tx_sq + sq_size / 2.0
                dest_y = ty_sq + sq_size / 2.0

                # Subtle focus pull toward the active piece on dramatic moves
                if active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate"):
                    focus_mix = 0.52
                    target_zoom = 1.34 if active_move.tag == "checkmate" else 1.24
                    target_angle = 5.2 if (move_idx % 2 == 0) else -5.2
                elif active_move.tag in ("check", "blunder"):
                    focus_mix = 0.42
                    target_zoom = 1.18
                    target_angle = 4.2 if (move_idx % 2 == 0) else -4.2
                elif active_move.is_capture:
                    focus_mix = 0.30
                    target_zoom = 1.12
                    target_angle = 3.0 if (move_idx % 2 == 0) else -3.0
                else:
                    focus_mix = 0.16
                    target_zoom = 1.03
                    target_angle = math.sin(t * 0.9) * 3.2

                target_cx = (stage_w / 2.0) * (1 - focus_mix) + dest_x * focus_mix
                target_cy = (stage_h / 2.0) * (1 - focus_mix) + dest_y * focus_mix

            # Beat pulse (subtle energy punch)
            beat_phase = (t % beat_period) / beat_period
            pulse = max(0.0, 1.0 - beat_phase * 2.8) ** 2
            target_zoom += pulse * 0.022

            # Smooth spring camera interpolation
            lerp = 0.12
            cam_cx += (target_cx - cam_cx) * lerp
            cam_cy += (target_cy - cam_cy) * lerp
            cam_zoom += (target_zoom - cam_zoom) * lerp
            cam_angle += (target_angle - cam_angle) * 0.085

            # Compose board stage
            stage = board_static.copy()

            if active_move is not None:
                hi_col = TAG_COLORS.get(active_move.tag, theme["highlight"])
                if active_move.is_turning_point and active_move.tag != "checkmate":
                    hi_col = (34, 211, 238)  # glowing cyan turning point
                fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                _draw_glow_square(stage, fx, fy, sq_size, hi_col, alpha=140)
                _draw_glow_square(stage, tx, ty, sq_size, hi_col, alpha=215)

                # Red danger glow on checked King
                if active_move.is_check or active_move.is_checkmate:
                    ksq = cur_board.king(cur_board.turn)
                    if ksq is not None:
                        kx, ky = _square_to_xy(ksq, pad_canvas, pad_canvas, sq_size, flip)
                        _draw_glow_square(stage, kx, ky, sq_size, (239, 68, 68), alpha=210)

            # Draw pieces
            moving_from = active_move.from_sq if (active_move and prog < 1.0) else None
            draw_board = boards_before[move_idx] if (active_move and prog < 1.0) else cur_board
            for sq in chess.SQUARES:
                if moving_from is not None and sq == moving_from:
                    continue
                piece = draw_board.piece_at(sq)
                if piece is None:
                    continue
                sx, sy = _square_to_xy(sq, pad_canvas, pad_canvas, sq_size, flip)
                sp = sprites[(piece.piece_type, piece.color)]
                stage.alpha_composite(sp, (sx + (sq_size - sp.width) // 2, sy + (sq_size - sp.height) // 2))

            # Animated sliding piece + flying captured piece!
            if active_move is not None and prog < 1.0:
                piece = boards_before[move_idx].piece_at(active_move.from_sq)
                if active_move.is_capture:
                    cap_piece = boards_before[move_idx].piece_at(active_move.to_sq)
                    if cap_piece is not None:
                        cx_sq, cy_sq = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                        csp = sprites[(cap_piece.piece_type, cap_piece.color)]
                        fly_x = int(cx_sq + prog * 95 * (1 if move_idx % 2 == 0 else -1))
                        fly_y = int(cy_sq - prog * 110)
                        rot_sp = csp.rotate(prog * 55 * (1 if move_idx % 2 == 0 else -1), expand=True, resample=Image.Resampling.BILINEAR)
                        stage.alpha_composite(rot_sp, (fly_x, fly_y))

                if piece is not None:
                    fx, fy = _square_to_xy(active_move.from_sq, pad_canvas, pad_canvas, sq_size, flip)
                    tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                    ix = int(fx + (tx - fx) * prog_eased)
                    iy = int(fy + (ty - fy) * prog_eased)
                    sp = sprites[(piece.piece_type, piece.color)]
                    stage.alpha_composite(sp, (ix + (sq_size - sp.width) // 2, iy + (sq_size - sp.height) // 2))

            # Round classification badge pinned at top-right corner of destination square
            if active_move is not None and prog >= 0.45:
                badge_sym = "!!" if active_move.is_turning_point and active_move.tag != "checkmate" else TAG_LABELS.get(active_move.tag, "")
                if badge_sym:
                    bcol = (34, 211, 238) if (active_move.is_turning_point and active_move.tag != "checkmate") else TAG_COLORS.get(active_move.tag, theme["accent"])
                    pop_t = min(1.0, (local_t) / 0.22)
                    # Bouncy pop-in overshoot
                    b_scale = 1.0 + 0.28 * math.sin(pop_t * math.pi) if pop_t < 1.0 else 1.0
                    tx, ty = _square_to_xy(active_move.to_sq, pad_canvas, pad_canvas, sq_size, flip)
                    _draw_corner_badge(stage, tx, ty, sq_size, badge_sym, bcol, b_scale, font_badge_sm)

            # Rotate the entire board stage smoothly (ChessMogg dynamic camera tilt!)
            rotated = stage.rotate(cam_angle, resample=Image.Resampling.BILINEAR, expand=False)

            # Scale stage around camera target point
            scaled_w = int(board_size * cam_zoom)
            scale_factor = cam_zoom
            paste_size_w = int(stage_w * scale_factor)
            paste_size_h = int(stage_h * scale_factor)
            zoomed = rotated.resize((paste_size_w, paste_size_h), Image.Resampling.BILINEAR)

            frame = bg_base.copy()
            # Center the camera target point in the 1080x1920 frame
            px_out = int(WIDTH / 2 - cam_cx * scale_factor)
            py_out = int(HEIGHT / 2 - cam_cy * scale_factor)
            frame.alpha_composite(zoomed, (px_out, py_out))

            # Subtle clean watermark/player tag at top
            top_draw = ImageDraw.Draw(frame, "RGBA")
            hdr = f"{analysis.white} vs {analysis.black}"
            hw = top_draw.textlength(hdr, font=font_small_lbl)
            top_draw.text(((WIDTH - hw) / 2, 110), hdr, font=font_small_lbl, fill=(245, 245, 248, 215))

            # Bold glowing centered yellow/white caption floating over the board on intro & key moments
            cap_text = ""
            cap_alpha = 1.0
            if move_idx < 0:
                cap_text = (hook_title or f"{analysis.white} vs {analysis.black}").lower()
            elif active_move and (active_move.is_turning_point or active_move.tag in ("brilliant", "sacrifice", "checkmate")):
                if local_t < min(2.2, active_move.duration + 0.5):
                    cap_text = (active_move.caption or active_move.turning_point_reason or "").lower()
                    cap_alpha = max(0.0, 1.0 - max(0.0, local_t - 1.5) / 0.7)

            if cap_text:
                _draw_glowing_center_text(
                    frame,
                    cap_text[:34],
                    HEIGHT // 2 - 40,
                    font_caption_glow,
                    theme["accent"],
                    alpha=cap_alpha,
                )

            # Subtle bottom progress hairline
            bar_prog = t / max(0.01, analysis.target_duration)
            top_draw.rectangle([0, HEIGHT - 8, int(WIDTH * bar_prog), HEIGHT], fill=(*theme["accent"], 220))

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
