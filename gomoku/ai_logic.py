from __future__ import annotations

import random
import traceback

from .core import GomokuBoard, Stone

try:
    from .ai import HeuristicAI
except ImportError:
    HeuristicAI = None


# 难度档位 → HeuristicAI 搜索参数（越难搜索越深、候选越多）
DIFFICULTY_CONFIG = {
    "easy":     {"search_radius": 1, "max_search_candidates": 8},
    "standard": {"search_radius": 2, "max_search_candidates": 20},
    "hard":     {"search_radius": 3, "max_search_candidates": 40},
}


def get_best_move(board: GomokuBoard, ai_color: Stone, difficulty: str = "standard"):
    """Return the next AI move as `(row, col)`.

    This is the GUI-facing adapter. It keeps the PyQt layer simple while the
    concrete AI implementation can be changed in `gomoku.ai`.
    `difficulty` ∈ {"easy", "standard", "hard"}。
    """

    ai_color = Stone(ai_color)
    print(f"[AI] analyzing board... (difficulty={difficulty})")

    if HeuristicAI is not None:
        try:
            cfg = DIFFICULTY_CONFIG.get(difficulty, DIFFICULTY_CONFIG["standard"])
            ai = HeuristicAI(ai_color, search_radius=cfg["search_radius"],
                             max_search_candidates=cfg["max_search_candidates"])
            best_move = ai.select_move(board)
            if best_move is not None:
                print(f"[AI] selected move: row={best_move[0]}, col={best_move[1]}")
                return best_move
        except Exception:
            print("[AI] heuristic AI failed; falling back to random move.")
            print(traceback.format_exc())

    empty_spots = [
        (r, c)
        for r in range(board.size)
        for c in range(board.size)
        if board.grid[r][c] == Stone.EMPTY
    ]
    if empty_spots:
        return random.choice(empty_spots)

    return None, None
