from __future__ import annotations

import io
import math
from dataclasses import dataclass, field, asdict
from typing import Optional

import chess
import chess.engine
import chess.pgn

from app.config import settings

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,
}


@dataclass
class AnalyzedMove:
    ply: int
    move_number: int
    side: str  # "white" or "black"
    san: str
    uci: str
    from_sq: int
    to_sq: int
    fen_before: str
    fen_after: str
    is_capture: bool
    is_check: bool
    is_checkmate: bool
    is_castling: bool
    is_promotion: bool
    captured_value: int
    moved_value: int
    eval_cp: Optional[int]  # From White's perspective, clamped [-1500, 1500]
    mate_in: Optional[int]  # Positive = White mates, negative = Black mates
    eval_swing: float  # Positive = good for the moving side
    tag: str  # opening | normal | capture | check | sacrifice | brilliant | blunder | checkmate
    drama_score: float  # 0..10
    is_turning_point: bool = False
    turning_point_reason: str = ""
    eval_before_cp: Optional[int] = None
    duration: float = 0.5  # Allocated seconds in final video
    start_time: float = 0.0
    caption: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GameAnalysis:
    white: str
    black: str
    event: str
    date: str
    result: str
    winner: str  # "white" | "black" | "draw"
    pov_side: str  # "white" | "black"
    opening: str
    total_plies: int
    used_stockfish: bool
    termination_note: str
    peak_ply: int
    turning_point_plies: list[int] = field(default_factory=list)
    target_duration: float = 30.0
    moves: list[AnalyzedMove] = field(default_factory=list)
    summary_text: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["moves"] = [m.to_dict() for m in self.moves]
        return d


def _material_score_cp(board: chess.Board) -> int:
    """Heuristic eval from White's perspective in centipawns."""
    if board.is_checkmate():
        return -1500 if board.turn == chess.WHITE else 1500
    if board.is_stalemate() or board.is_insufficient_material():
        return 0
    score = 0
    for piece_type, val in PIECE_VALUES.items():
        score += len(board.pieces(piece_type, chess.WHITE)) * val * 100
        score -= len(board.pieces(piece_type, chess.BLACK)) * val * 100
    # Slight bonus for check
    if board.is_check():
        score += -40 if board.turn == chess.WHITE else 40
    return max(-1500, min(1500, score))


def _score_to_cp_and_mate(score_obj: chess.engine.PovScore) -> tuple[int, Optional[int]]:
    ws = score_obj.white()
    if ws.is_mate():
        m = ws.mate()
        cp = 1500 if (m is not None and m > 0) else -1500
        return cp, m
    cp = ws.score(mate_score=1500)
    if cp is None:
        cp = 0
    return max(-1500, min(1500, int(cp))), None


def analyze_pgn(
    pgn_text: str,
    target_min_sec: float = 25.0,
    target_max_sec: float = 55.0,
    use_stockfish: bool = True,
    pov_override: Optional[str] = None,
) -> GameAnalysis:
    pgn_clean = (pgn_text or "").strip()
    if not pgn_clean:
        raise ValueError("PGN text is empty.")

    game = chess.pgn.read_game(io.StringIO(pgn_clean))
    if game is None:
        raise ValueError("Could not parse PGN. Please paste a valid PGN game.")

    headers = game.headers
    white = headers.get("White", "White")
    black = headers.get("Black", "Black")
    event = headers.get("Event", "Chess Battle")
    date = headers.get("Date", "")
    result = headers.get("Result", "*")
    opening = headers.get("Opening", headers.get("ECO", "Unknown Opening"))

    board = game.board()
    mainline_moves = list(game.mainline_moves())
    if not mainline_moves:
        raise ValueError("PGN contains no moves.")

    engine: Optional[chess.engine.SimpleEngine] = None
    used_stockfish = False
    if use_stockfish and settings.stockfish_available():
        try:
            engine = chess.engine.SimpleEngine.popen_uci(settings.STOCKFISH_PATH)
            used_stockfish = True
        except Exception:
            engine = None
            used_stockfish = False

    analyzed_moves: list[AnalyzedMove] = []
    limit = chess.engine.Limit(
        depth=settings.STOCKFISH_DEPTH,
        time=settings.STOCKFISH_TIME_LIMIT,
    )

    try:
        prev_cp = 0
        if engine:
            info = engine.analyse(board, limit)
            prev_cp, _ = _score_to_cp_and_mate(info["score"])
        else:
            prev_cp = _material_score_cp(board)

        for idx, move in enumerate(mainline_moves, start=1):
            side = "white" if board.turn == chess.WHITE else "black"
            move_num = board.fullmove_number
            fen_before = board.fen()
            san = board.san(move)

            is_capture = board.is_capture(move)
            is_castling = board.is_castling(move)
            is_promotion = move.promotion is not None

            moved_piece = board.piece_at(move.from_square)
            moved_val = PIECE_VALUES.get(moved_piece.piece_type, 0) if moved_piece else 0

            captured_val = 0
            if is_capture:
                if board.is_en_passant(move):
                    captured_val = 1
                else:
                    cap_piece = board.piece_at(move.to_square)
                    captured_val = PIECE_VALUES.get(cap_piece.piece_type, 0) if cap_piece else 0

            board.push(move)
            fen_after = board.fen()
            is_check = board.is_check()
            is_checkmate = board.is_checkmate()

            if engine:
                if is_checkmate:
                    cur_cp = 1500 if side == "white" else -1500
                    mate_in = 0
                else:
                    info = engine.analyse(board, limit)
                    cur_cp, mate_in = _score_to_cp_and_mate(info["score"])
            else:
                cur_cp = _material_score_cp(board)
                mate_in = 0 if is_checkmate else None

            # Eval delta from the moving side's perspective
            delta_white = cur_cp - prev_cp
            delta_mover = delta_white if side == "white" else -delta_white
            eval_swing = round(delta_mover / 100.0, 2)

            # Classify move
            tag = "normal"
            drama = 2.0
            if is_checkmate:
                tag = "checkmate"
                drama = 10.0
            elif moved_val >= 3 and captured_val < moved_val and eval_swing >= -0.8 and (
                is_check or (board.is_attacked_by(not (side == "white"), move.to_square))
            ):
                # True sacrifice (kept advantage or gave check)
                tag = "brilliant" if eval_swing >= 0.4 else "sacrifice"
                drama = 9.0 if tag == "brilliant" else 8.2
            elif delta_mover <= -220 and not is_checkmate:
                tag = "blunder"
                drama = 7.4
            elif is_check:
                tag = "check"
                drama = 7.0 + min(1.5, abs(eval_swing) * 0.3)
            elif is_promotion:
                tag = "brilliant"
                drama = 8.4
            elif is_capture and captured_val >= 3:
                tag = "capture"
                drama = 5.5 + min(2.0, captured_val * 0.2)
            elif is_capture:
                tag = "capture"
                drama = 4.2
            elif idx <= 10 and abs(eval_swing) < 0.8:
                tag = "opening"
                drama = 1.4
            elif abs(eval_swing) >= 2.0:
                tag = "brilliant" if eval_swing > 0 else "blunder"
                drama = 7.8

            analyzed_moves.append(
                AnalyzedMove(
                    ply=idx,
                    move_number=move_num,
                    side=side,
                    san=san,
                    uci=move.uci(),
                    from_sq=move.from_square,
                    to_sq=move.to_square,
                    fen_before=fen_before,
                    fen_after=fen_after,
                    is_capture=is_capture,
                    is_check=is_check,
                    is_checkmate=is_checkmate,
                    is_castling=is_castling,
                    is_promotion=is_promotion,
                    captured_value=captured_val,
                    moved_value=moved_val,
                    eval_cp=cur_cp,
                    mate_in=mate_in,
                    eval_swing=eval_swing,
                    tag=tag,
                    drama_score=round(min(10.0, drama), 2),
                    eval_before_cp=prev_cp,
                )
            )
            prev_cp = cur_cp
    finally:
        if engine:
            try:
                engine.quit()
            except Exception:
                pass

    # Determine winner & termination note
    last_move = analyzed_moves[-1]
    if last_move.is_checkmate:
        winner = last_move.side
        termination_note = f"Checkmate on move {last_move.move_number} ({last_move.san})"
    elif result == "1-0":
        winner = "white"
        termination_note = f"White wins ({result})"
    elif result == "0-1":
        winner = "black"
        termination_note = f"Black wins ({result})"
    elif result == "1/2-1/2":
        winner = "draw"
        termination_note = "Draw (1/2-1/2)"
    else:
        # Infer from final eval
        final_eval = last_move.eval_cp or 0
        if final_eval > 150:
            winner = "white"
            termination_note = "White dominates the final position"
        elif final_eval < -150:
            winner = "black"
            termination_note = "Black dominates the final position"
        else:
            winner = "draw"
            termination_note = "Game ends in a tense balance"

    if pov_override in ("white", "black"):
        pov_side = pov_override
    else:
        pov_side = winner if winner in ("white", "black") else "white"

    # Detect the top 1-3 decisive TURNING POINTS that actually decided the game
    def _decisive_score(m: AnalyzedMove) -> float:
        before_cp = m.eval_before_cp or 0
        after_cp = m.eval_cp or 0
        # From pov_side perspective
        b_pov = before_cp if pov_side == "white" else -before_cp
        a_pov = after_cp if pov_side == "white" else -after_cp
        gain = a_pov - b_pov  # positive = shifted toward winner/pov_side

        score = 0.0
        if gain > 120:
            score += min(6.0, gain / 90.0)
        # Huge bonus if the game flipped from losing/equal to winning!
        if b_pov <= 80 and a_pov >= 220:
            score += 4.5
        elif b_pov < 0 and a_pov >= 100:
            score += 3.5
        # Extra credit for tactical brilliance/sacrifices
        if m.tag == "brilliant":
            score += 3.0
        elif m.tag == "sacrifice":
            score += 2.2
        elif m.tag == "blunder" and gain >= 180:
            score += 2.5
        # Slight penalty for the literal final checkmate if an earlier move already sealed it
        if m.is_checkmate and abs(b_pov) >= 400:
            score -= 3.5
        elif m.is_checkmate:
            score += 1.5
        # Prefer swings in the middlegame/endgame over trivial early book moves
        if m.ply <= 6:
            score -= 2.0
        return score

    scored_candidates = sorted(
        [(m, _decisive_score(m)) for m in analyzed_moves],
        key=lambda x: x[1],
        reverse=True,
    )
    turning_point_plies: list[int] = []
    for m, sc in scored_candidates:
        if sc < 2.2 and turning_point_plies:
            break
        # Keep turning points spaced apart by at least 3 plies
        if any(abs(m.ply - existing) < 3 for existing in turning_point_plies):
            continue
        b_pov = (m.eval_before_cp or 0) if pov_side == "white" else -(m.eval_before_cp or 0)
        a_pov = (m.eval_cp or 0) if pov_side == "white" else -(m.eval_cp or 0)
        swing_pawns = (a_pov - b_pov) / 100.0
        m.is_turning_point = True
        if b_pov <= -50 and a_pov >= 100:
            m.turning_point_reason = f"LEAD FLIP ({b_pov/100:+.1f} → {a_pov/100:+.1f})"
        elif m.tag in ("brilliant", "sacrifice"):
            m.turning_point_reason = f"GAME-DECIDING {m.tag.upper()}"
        elif m.tag == "blunder":
            m.turning_point_reason = f"FATAL SWING ({swing_pawns:+.1f})"
        elif m.is_checkmate:
            m.turning_point_reason = "CHECKMATE FINISHER"
        else:
            m.turning_point_reason = f"TURNING POINT ({b_pov/100:+.1f} → {a_pov/100:+.1f})"
        m.drama_score = round(max(m.drama_score, 8.8), 2)
        turning_point_plies.append(m.ply)
        if len(turning_point_plies) >= 3:
            break

    turning_point_plies.sort()

    # Peak ply (for the song beat drop & thumbnail) = the #1 most decisive turning point!
    if scored_candidates and scored_candidates[0][1] >= 1.5:
        peak_ply = scored_candidates[0][0].ply
    else:
        winner_moves = [m for m in analyzed_moves if m.side == pov_side]
        best = max(winner_moves or analyzed_moves, key=lambda m: (m.drama_score, m.ply))
        peak_ply = best.ply

    # Smart pacing: fast-forward quiet opening, linger on turning points & climax
    raw_weights: list[float] = []
    for m in analyzed_moves:
        if m.ply == peak_ply:
            w = 2.65
        elif m.is_turning_point:
            w = 2.05
        elif m.tag == "opening":
            w = 0.24
        elif m.tag == "normal":
            w = 0.42
        elif m.tag == "capture":
            w = 0.72 if m.captured_value >= 3 else 0.52
        elif m.tag == "check":
            w = 1.05
        elif m.tag == "blunder":
            w = 1.15
        elif m.tag in ("sacrifice", "brilliant"):
            w = 1.45
        elif m.tag == "checkmate":
            w = 2.20
        else:
            w = 0.50
        raw_weights.append(w)

    raw_total = sum(raw_weights)
    # Clamp target duration nicely into Shorts range [25s, 55s]
    desired_total = max(target_min_sec, min(target_max_sec, raw_total))
    # For very short games (< 16 plies), don't drag it past ~28s
    if len(analyzed_moves) < 16:
        desired_total = max(20.0, min(28.0, desired_total))
    scale = desired_total / max(raw_total, 0.001)

    t_cursor = 0.8  # brief 0.8s intro beat
    for m, w in zip(analyzed_moves, raw_weights):
        dur = max(0.16, min(3.2, w * scale))
        if m.tag == "checkmate":
            dur = max(2.2, dur)
        m.start_time = round(t_cursor, 3)
        m.duration = round(dur, 3)
        t_cursor += dur

    total_video_duration = round(t_cursor + 1.8, 3)  # outro hold on final board

    tp_desc = [
        f"Move {m.move_number} ({m.side} {m.san}): {m.turning_point_reason}"
        for m in analyzed_moves
        if m.is_turning_point
    ]
    key_moments = [
        f"Move {m.move_number} ({m.side} {m.san}) [{m.tag.upper()}]"
        for m in analyzed_moves
        if m.tag in ("brilliant", "sacrifice", "blunder", "checkmate")
    ]
    summary = (
        f"{white} (White) vs {black} (Black). Event: {event}. Opening: {opening}. "
        f"Winner: {winner.upper()}. {termination_note}. Total moves: {len(analyzed_moves)} plies. "
        f"Engine: {'Stockfish' if used_stockfish else 'Material heuristic'}. "
        f"Decisive turning points: {', '.join(tp_desc) if tp_desc else 'Gradual positional squeeze'}. "
        f"Key moments: {', '.join(key_moments[:8]) if key_moments else 'Clean positional grind.'}"
    )

    return GameAnalysis(
        white=white,
        black=black,
        event=event,
        date=date,
        result=result,
        winner=winner,
        pov_side=pov_side,
        opening=opening,
        total_plies=len(analyzed_moves),
        used_stockfish=used_stockfish,
        termination_note=termination_note,
        peak_ply=peak_ply,
        turning_point_plies=turning_point_plies,
        target_duration=total_video_duration,
        moves=analyzed_moves,
        summary_text=summary,
    )
