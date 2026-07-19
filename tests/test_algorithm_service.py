from pathlib import Path

from gomoku.algorithm_service import AlgorithmConfig, GomokuAlgorithmService
from gomoku.domain import BoardSnapshot, CellState


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _service() -> GomokuAlgorithmService:
    return GomokuAlgorithmService(
        AlgorithmConfig.from_file(PROJECT_ROOT / "config/gomoku_algorithm.json")
    )


def _board(stones: dict[tuple[int, int], CellState] | None = None) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for (row, col), state in (stones or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, confidence=1.0)


def test_empty_board_returns_checked_center_move_and_structured_fields() -> None:
    result = _service().decide(
        _board(), ai_color=CellState.BLACK, human_color=CellState.WHITE
    )
    assert result.valid and result.ok
    assert result.move == (7, 7)
    assert result.row == 7 and result.col == 7
    assert result.score is not None
    assert result.reason
    assert result.elapsed_ms >= 0.0


def test_direct_win_has_highest_priority() -> None:
    stones = {
        **{(7, col): CellState.BLACK for col in range(3, 7)},
        (0, 0): CellState.WHITE,
        (0, 2): CellState.WHITE,
        (0, 4): CellState.WHITE,
        (1, 0): CellState.WHITE,
    }
    result = _service().decide(
        _board(stones), ai_color=CellState.BLACK, human_color=CellState.WHITE
    )
    assert result.valid
    assert result.move in {(7, 2), (7, 7)}
    assert result.reason == "DIRECT_WIN"


def test_opponent_immediate_win_is_blocked() -> None:
    stones = {
        **{(7, col): CellState.BLACK for col in range(3, 7)},
        (6, 4): CellState.WHITE,
        (6, 5): CellState.WHITE,
        (8, 5): CellState.WHITE,
    }
    result = _service().decide(
        _board(stones), ai_color=CellState.WHITE, human_color=CellState.BLACK
    )
    assert result.valid
    assert result.move in {(7, 2), (7, 7)}
    assert result.reason == "BLOCK_IMMEDIATE_WIN"


def test_same_input_and_seed_are_deterministic() -> None:
    stones = {(7, 7): CellState.BLACK}
    board = _board(stones)
    moves = [
        _service().decide(
            board, ai_color=CellState.WHITE, human_color=CellState.BLACK
        ).move
        for _ in range(4)
    ]
    assert len(set(moves)) == 1


def test_unknown_counts_turn_and_finished_game_are_rejected() -> None:
    unknown = _board({(7, 7): CellState.UNKNOWN})
    assert _service().decide(
        unknown, ai_color=CellState.BLACK, human_color=CellState.WHITE
    ).reason == "BOARD_CONTAINS_UNKNOWN"

    invalid_counts = _board({(7, 7): CellState.WHITE})
    assert _service().decide(
        invalid_counts, ai_color=CellState.BLACK, human_color=CellState.WHITE
    ).reason == "COLOR_COUNTS_INVALID"

    not_turn = _board({(7, 7): CellState.BLACK})
    assert _service().decide(
        not_turn, ai_color=CellState.BLACK, human_color=CellState.WHITE
    ).reason == "NOT_AI_TURN"

    winner_stones = {(7, col): CellState.BLACK for col in range(5)}
    winner_stones.update(
        {
            (0, 0): CellState.WHITE,
            (0, 2): CellState.WHITE,
            (0, 4): CellState.WHITE,
            (1, 0): CellState.WHITE,
        }
    )
    assert _service().decide(
        _board(winner_stones),
        ai_color=CellState.WHITE,
        human_color=CellState.BLACK,
    ).reason == "GAME_ALREADY_OVER"


def test_output_is_always_in_bounds_and_empty() -> None:
    board = _board({(7, 7): CellState.BLACK})
    result = _service().decide(
        board, ai_color=CellState.WHITE, human_color=CellState.BLACK
    )
    assert result.valid and result.move is not None
    assert 0 <= result.row < 15 and 0 <= result.col < 15
    assert board.at(result.row, result.col) == CellState.EMPTY


def test_tiny_time_limit_returns_safe_fallback_instead_of_illegal_coordinate() -> None:
    board = _board({(7, 7): CellState.BLACK})
    service = _service()
    result = service.decide(
        board,
        ai_color=CellState.WHITE,
        human_color=CellState.BLACK,
        time_limit_ms=0.001,
    )
    assert result.valid and result.move is not None
    assert board.at(*result.move) == CellState.EMPTY
    assert "TIME_LIMIT" in result.reason
    assert service.last_trace


def test_colors_must_be_distinct_and_trace_explains_rejection() -> None:
    service = _service()
    result = service.decide(
        _board(), ai_color=CellState.BLACK, human_color=CellState.BLACK
    )
    assert not result.valid and result.move is None
    assert result.reason == "HUMAN_COLOR_INVALID"
    assert service.last_trace == ("HUMAN_COLOR_INVALID",)
