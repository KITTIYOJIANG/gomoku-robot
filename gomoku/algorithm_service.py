"""Validated, deterministic and timed Gomoku algorithm boundary."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import time
from typing import Any, Mapping, Sequence

from .ai import HeuristicAI
from .core import GomokuBoard, Stone
from .domain import BOARD_SIZE, BoardSnapshot, CellState, MoveResult


@dataclass(frozen=True)
class AlgorithmConfig:
    time_limit_ms: float = 250.0
    random_seed: int = 20260719
    search_radius: int = 2
    maximum_search_candidates: int = 12

    @classmethod
    def from_file(cls, path: str | Path) -> "AlgorithmConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "AlgorithmConfig":
        config = cls(
            time_limit_ms=float(data.get("time_limit_ms", 250.0)),
            random_seed=int(data.get("random_seed", 20260719)),
            search_radius=int(data.get("search_radius", 2)),
            maximum_search_candidates=int(data.get("maximum_search_candidates", 12)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.time_limit_ms <= 0.0:
            raise ValueError("time_limit_ms must be positive")
        if self.search_radius < 1 or self.maximum_search_candidates < 1:
            raise ValueError("algorithm search limits must be positive")


class GomokuAlgorithmService:
    """Accept only canonical snapshots and return a checked MoveResult."""

    def __init__(self, config: AlgorithmConfig) -> None:
        config.validate()
        self.config = config
        self.last_trace: tuple[str, ...] = ()

    def decide(
        self,
        board: BoardSnapshot,
        *,
        ai_color: CellState,
        human_color: CellState,
        time_limit_ms: float | None = None,
    ) -> MoveResult:
        started = time.perf_counter()
        trace: list[str] = []
        try:
            ai_color = CellState(ai_color)
            human_color = CellState(human_color)
            invalid = self._validate_input(board, ai_color, human_color)
            if invalid is not None:
                trace.append(invalid)
                return self._finish(None, False, invalid, None, started, trace)

            limit_ms = self.config.time_limit_ms if time_limit_ms is None else float(time_limit_ms)
            if limit_ms <= 0.0:
                trace.append("INVALID_TIME_LIMIT")
                return self._finish(None, False, "INVALID_TIME_LIMIT", None, started, trace)
            deadline = started + limit_ms / 1000.0
            legacy = _to_legacy_board(board, ai_color)
            ai = HeuristicAI(
                Stone(int(ai_color)),
                search_radius=self.config.search_radius,
                max_search_candidates=self.config.maximum_search_candidates,
            )
            candidates = sorted(ai._get_candidate_moves(legacy))
            trace.append(f"CANDIDATES:{len(candidates)}")
            if not candidates:
                return self._finish(None, False, "NO_LEGAL_MOVE", None, started, trace)

            winning = self._find_tactical_moves(ai, legacy, candidates, Stone(int(ai_color)), deadline)
            if winning:
                move = self._choose(board, winning, "DIRECT_WIN")
                trace.append(f"DIRECT_WIN:{move[0]},{move[1]}")
                return self._checked_finish(board, move, "DIRECT_WIN", 1_000_000_000.0, started, trace)

            opponent = Stone(int(human_color))
            blocking = self._find_tactical_moves(ai, legacy, candidates, opponent, deadline)
            if blocking:
                move = self._choose(board, blocking, "BLOCK_IMMEDIATE_WIN")
                trace.append(f"BLOCK_IMMEDIATE_WIN:{move[0]},{move[1]}")
                return self._checked_finish(board, move, "BLOCK_IMMEDIATE_WIN", 500_000_000.0, started, trace)

            danger = sorted(set(candidates) & ai._find_open_three_block_moves(legacy, opponent))
            if danger and time.perf_counter() < deadline:
                scored = [(ai._evaluate_move(legacy, move, Stone(int(ai_color))), move) for move in danger]
                score = max(item[0] for item in scored)
                move = self._choose(board, [item[1] for item in scored if item[0] == score], "BLOCK_OPEN_THREE")
                trace.append(f"BLOCK_OPEN_THREE:{move[0]},{move[1]}")
                return self._checked_finish(board, move, "BLOCK_OPEN_THREE", float(score), started, trace)

            heuristic_scores: list[tuple[int, tuple[int, int]]] = []
            timed_out = False
            for move in candidates:
                if time.perf_counter() >= deadline:
                    timed_out = True
                    break
                heuristic_scores.append((ai._evaluate_move(legacy, move, Stone(int(ai_color))), move))
            if not heuristic_scores:
                move = self._fallback(board, candidates)
                trace.append("TIME_LIMIT_BEFORE_SCORING")
                return self._checked_finish(board, move, "TIME_LIMIT_FALLBACK", 0.0, started, trace)

            heuristic_scores.sort(key=lambda item: (-item[0], item[1]))
            search_pool = [
                move
                for _, move in heuristic_scores[: self.config.maximum_search_candidates]
            ]
            best_score = -10**18
            best_moves: list[tuple[int, int]] = []
            for move in search_pool:
                if time.perf_counter() >= deadline:
                    timed_out = True
                    break
                score = ai._minimax_after_first_move(legacy, move, Stone(int(ai_color)))
                if score > best_score:
                    best_score, best_moves = score, [move]
                elif score == best_score:
                    best_moves.append(move)
            if best_moves:
                move = self._choose(board, best_moves, "SEARCH")
                reason = "TIME_LIMIT_BEST_SO_FAR" if timed_out else "HEURISTIC_SEARCH"
                trace.append(f"{reason}:{move[0]},{move[1]} score={best_score}")
                return self._checked_finish(board, move, reason, float(best_score), started, trace)

            top_score = heuristic_scores[0][0]
            move = self._choose(
                board,
                [item[1] for item in heuristic_scores if item[0] == top_score],
                "HEURISTIC_FALLBACK",
            )
            trace.append(f"TIME_LIMIT_FALLBACK:{move[0]},{move[1]}")
            return self._checked_finish(board, move, "TIME_LIMIT_FALLBACK", float(top_score), started, trace)
        except Exception as exc:
            trace.append(f"ALGORITHM_EXCEPTION:{type(exc).__name__}")
            return self._finish(None, False, "ALGORITHM_EXCEPTION", None, started, trace)

    def _validate_input(
        self,
        board: BoardSnapshot,
        ai_color: CellState,
        human_color: CellState,
    ) -> str | None:
        if ai_color not in (CellState.BLACK, CellState.WHITE):
            return "AI_COLOR_INVALID"
        if human_color not in (CellState.BLACK, CellState.WHITE) or human_color == ai_color:
            return "HUMAN_COLOR_INVALID"
        if board.has_unknown:
            return "BOARD_CONTAINS_UNKNOWN"
        black, white = board.count_black(), board.count_white()
        if not (black == white or black == white + 1):
            return "COLOR_COUNTS_INVALID"
        ai_turn = black == white if ai_color == CellState.BLACK else black == white + 1
        if not ai_turn:
            return "NOT_AI_TURN"
        if _winner(board) is not None:
            return "GAME_ALREADY_OVER"
        if black + white >= BOARD_SIZE * BOARD_SIZE:
            return "BOARD_FULL"
        return None

    @staticmethod
    def _find_tactical_moves(
        ai: HeuristicAI,
        board: GomokuBoard,
        candidates: Sequence[tuple[int, int]],
        stone: Stone,
        deadline: float,
    ) -> list[tuple[int, int]]:
        result = []
        for move in candidates:
            if time.perf_counter() >= deadline:
                break
            if ai._is_winning_move(board, move, stone):
                result.append(move)
        return result

    def _choose(
        self,
        board: BoardSnapshot,
        moves: Sequence[tuple[int, int]],
        purpose: str,
    ) -> tuple[int, int]:
        ordered = sorted(moves)
        digest = hashlib.sha256(
            bytes(int(cell) for row in board.cells for cell in row) + purpose.encode("ascii")
        ).digest()
        seed = self.config.random_seed ^ int.from_bytes(digest[:8], "big")
        return random.Random(seed).choice(ordered)

    @staticmethod
    def _fallback(
        board: BoardSnapshot,
        candidates: Sequence[tuple[int, int]],
    ) -> tuple[int, int]:
        center = BOARD_SIZE // 2
        return min(
            candidates,
            key=lambda move: (
                abs(move[0] - center) + abs(move[1] - center),
                move,
            ),
        )

    def _checked_finish(
        self,
        board: BoardSnapshot,
        move: tuple[int, int],
        reason: str,
        score: float,
        started: float,
        trace: list[str],
    ) -> MoveResult:
        row, col = move
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            return self._finish(None, False, "OUTPUT_COORDINATE_INVALID", None, started, trace)
        if board.at(row, col) != CellState.EMPTY:
            return self._finish(None, False, "OUTPUT_CELL_OCCUPIED", None, started, trace)
        return self._finish(move, True, reason, score, started, trace)

    def _finish(
        self,
        move: tuple[int, int] | None,
        ok: bool,
        reason: str,
        score: float | None,
        started: float,
        trace: list[str],
    ) -> MoveResult:
        self.last_trace = tuple(trace)
        return MoveResult(
            move=move,
            ok=ok,
            reason=reason,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            score=score,
        )


def _to_legacy_board(snapshot: BoardSnapshot, ai_color: CellState) -> GomokuBoard:
    board = GomokuBoard()
    board.grid = [[Stone(int(cell)) for cell in row] for row in snapshot.cells]
    board.move_count = snapshot.count_black() + snapshot.count_white()
    board.current_player = Stone(int(ai_color))
    board.last_move = None
    return board


def _winner(board: BoardSnapshot) -> CellState | None:
    directions = ((1, 0), (0, 1), (1, 1), (1, -1))
    for row in range(BOARD_SIZE):
        for col in range(BOARD_SIZE):
            state = board.at(row, col)
            if state not in (CellState.BLACK, CellState.WHITE):
                continue
            for dr, dc in directions:
                end_row, end_col = row + 4 * dr, col + 4 * dc
                if not (0 <= end_row < BOARD_SIZE and 0 <= end_col < BOARD_SIZE):
                    continue
                if all(board.at(row + step * dr, col + step * dc) == state for step in range(5)):
                    return state
    return None
