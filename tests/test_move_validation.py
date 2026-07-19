from pathlib import Path

from gomoku.domain import (
    BoardSnapshot,
    CellObservation,
    CellState,
    FormalBoardVerifier,
    MoveEvent,
    MoveValidationConfig,
)
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _config() -> MoveValidationConfig:
    return MoveValidationConfig.from_file(PROJECT_ROOT / "config/move_validation.json")


def _board(
    stones: dict[tuple[int, int], CellState] | None = None,
    *,
    default: CellState = CellState.EMPTY,
    captured_at: float = 10.0,
    confidence: float = 0.90,
) -> BoardSnapshot:
    rows = [[default for _ in range(15)] for _ in range(15)]
    for (row, col), state in (stones or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, captured_at=captured_at, confidence=confidence)


def test_no_change_does_not_commit_a_move() -> None:
    verifier = FormalBoardVerifier(_config())
    result = verifier.evaluate(
        _board(), human_color=CellState.BLACK, is_human_turn=True
    )
    assert result.event == MoveEvent.NO_CHANGE
    assert not result.accepted
    assert result.move is None


def test_one_legal_black_then_white_move_is_committed() -> None:
    verifier = FormalBoardVerifier(_config())
    black_board = _board({(7, 7): CellState.BLACK}, captured_at=11.0)
    black = verifier.evaluate(
        black_board, human_color=CellState.BLACK, is_human_turn=True
    )
    assert black.event == MoveEvent.ONE_LEGAL_MOVE
    assert black.accepted
    assert black.move is not None
    assert black.move.coord == (7, 7)
    assert black.move.color == CellState.BLACK
    assert black.move.timestamp == 11.0
    assert verifier.verified_board == black_board

    white_board = black_board.with_cell((7, 8), CellState.WHITE)
    white = verifier.evaluate(
        white_board, human_color=CellState.WHITE, is_human_turn=True
    )
    assert white.accepted
    assert white.move is not None and white.move.coord == (7, 8)
    assert verifier.previous_board == black_board
    assert verifier.verified_board == white_board


def test_multiple_changes_are_rejected_without_mutating_verified_board() -> None:
    verifier = FormalBoardVerifier(_config())
    candidate = _board({(7, 7): CellState.BLACK, (7, 8): CellState.BLACK})
    result = verifier.evaluate(
        candidate, human_color=CellState.BLACK, is_human_turn=True
    )
    assert result.event == MoveEvent.MULTIPLE_CHANGES
    assert not result.accepted
    assert verifier.verified_board.count_black() == 0
    assert verifier.candidate_board == candidate


def test_piece_disappearance_and_color_change_have_explicit_events() -> None:
    black = _board({(7, 7): CellState.BLACK})
    disappearance = FormalBoardVerifier(_config(), initial_board=black).evaluate(
        _board(), human_color=CellState.WHITE, is_human_turn=True
    )
    assert disappearance.event == MoveEvent.PIECE_DISAPPEARED

    changed = FormalBoardVerifier(_config(), initial_board=black).evaluate(
        _board({(7, 7): CellState.WHITE}),
        human_color=CellState.WHITE,
        is_human_turn=True,
    )
    assert changed.event == MoveEvent.COLOR_CHANGED


def test_turn_color_and_count_relationship_are_enforced() -> None:
    candidate = _board({(7, 7): CellState.BLACK})
    not_turn = FormalBoardVerifier(_config()).evaluate(
        candidate, human_color=CellState.BLACK, is_human_turn=False
    )
    wrong_color = FormalBoardVerifier(_config()).evaluate(
        candidate, human_color=CellState.WHITE, is_human_turn=True
    )
    assert not_turn.event == MoveEvent.TURN_INVALID
    assert "NOT_HUMAN_TURN" in not_turn.reasons
    assert wrong_color.event == MoveEvent.TURN_INVALID
    assert "UNEXPECTED_HUMAN_COLOR" in wrong_color.reasons

    already_black_turn = FormalBoardVerifier(
        _config(), initial_board=_board({(0, 0): CellState.BLACK})
    ).evaluate(
        _board({(0, 0): CellState.BLACK, (1, 1): CellState.BLACK}),
        human_color=CellState.BLACK,
        is_human_turn=True,
    )
    assert already_black_turn.event == MoveEvent.TURN_INVALID
    assert "COLOR_COUNT_OR_TURN_ORDER_INVALID" in already_black_turn.reasons


def test_unknown_unstable_occluded_and_arm_busy_boards_are_rejected() -> None:
    unknown = _board({(3, 3): CellState.UNKNOWN})
    verifier = FormalBoardVerifier(_config())
    assert verifier.evaluate(
        unknown, human_color=CellState.BLACK, is_human_turn=True
    ).event == MoveEvent.BOARD_UNSTABLE
    assert verifier.evaluate(
        _board({(7, 7): CellState.BLACK}),
        human_color=CellState.BLACK,
        is_human_turn=True,
        board_stable=False,
    ).event == MoveEvent.BOARD_UNSTABLE
    assert verifier.evaluate(
        _board({(7, 7): CellState.BLACK}),
        human_color=CellState.BLACK,
        is_human_turn=True,
        board_occluded=True,
    ).event == MoveEvent.BOARD_OCCLUDED
    assert verifier.evaluate(
        _board({(7, 7): CellState.BLACK}),
        human_color=CellState.BLACK,
        is_human_turn=True,
        arm_busy=True,
    ).event == MoveEvent.BOARD_OCCLUDED


def test_move_observation_confidence_must_pass_threshold() -> None:
    candidate = _board({(7, 7): CellState.BLACK})
    observation = CellObservation((7, 7), CellState.BLACK, 0.40, {})
    result = FormalBoardVerifier(_config()).evaluate(
        candidate,
        human_color=CellState.BLACK,
        is_human_turn=True,
        observations=(observation,),
    )
    assert result.event == MoveEvent.BOARD_UNSTABLE
    assert "MOVE_CONFIDENCE_TOO_LOW" in result.reasons


def test_transition_guard_is_non_mutating_and_reports_event() -> None:
    verifier = FormalBoardVerifier(_config())
    guard = verifier.transition_guard(
        human_color=CellState.BLACK,
        is_human_turn=True,
    )
    legal, reason = guard(_board(), _board({(7, 7): CellState.BLACK}))
    illegal, illegal_reason = guard(
        _board(), _board({(7, 7): CellState.BLACK, (7, 8): CellState.BLACK})
    )
    assert legal and reason == "ONE_LEGAL_MOVE"
    assert not illegal and illegal_reason == "MULTIPLE_CHANGES"
    assert verifier.verified_board.count_black() == 0


def test_verified_board_can_be_saved_loaded_and_reset(tmp_path: Path) -> None:
    verifier = FormalBoardVerifier(_config())
    committed = _board({(7, 7): CellState.BLACK})
    assert verifier.evaluate(
        committed, human_color=CellState.BLACK, is_human_turn=True
    ).accepted
    path = tmp_path / "verified.json"
    verifier.save_board(path)

    restored = FormalBoardVerifier(_config())
    restored.load_board(path)
    assert restored.get_cell(7, 7) == CellState.BLACK
    assert restored.count_black() == 1
    assert restored.count_white() == 0
    restored.reset_board()
    assert restored.get_board().count_black() == 0


def test_temporal_transition_guard_blocks_multi_move_commit() -> None:
    verifier = FormalBoardVerifier(_config())
    fusion_config = TemporalFusionConfig.from_file(
        PROJECT_ROOT / "config/temporal_board_fusion.json"
    )
    legal_fusion = TemporalBoardFusion(
        fusion_config,
        initial_snapshot=_board(),
        transition_guard=verifier.transition_guard(
            human_color=CellState.BLACK, is_human_turn=True
        ),
    )
    legal_board = _board({(7, 7): CellState.BLACK})
    for _ in range(3):
        legal = legal_fusion.update(legal_board)
    assert legal.stable_snapshot.at(7, 7) == CellState.BLACK

    illegal_fusion = TemporalBoardFusion(
        fusion_config,
        initial_snapshot=_board(),
        transition_guard=verifier.transition_guard(
            human_color=CellState.BLACK, is_human_turn=True
        ),
    )
    multi = _board({(7, 7): CellState.BLACK, (7, 8): CellState.BLACK})
    for _ in range(3):
        illegal = illegal_fusion.update(multi)
    assert illegal.held
    assert illegal.reason == "MULTIPLE_CHANGES"
    assert illegal.stable_snapshot.count_black() == 0
