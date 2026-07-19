from pathlib import Path

from gomoku.domain import BoardSnapshot, CellObservation, CellState
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _config() -> TemporalFusionConfig:
    return TemporalFusionConfig.from_file(PROJECT_ROOT / "config/temporal_board_fusion.json")


def _snapshot(
    overrides: dict[tuple[int, int], CellState] | None = None,
    *,
    default: CellState = CellState.EMPTY,
    captured_at: float = 1.0,
    confidence: float = 0.90,
) -> BoardSnapshot:
    rows = [[default for _ in range(15)] for _ in range(15)]
    for (row, col), state in (overrides or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, captured_at=captured_at, confidence=confidence)


def _observations(
    snapshot: BoardSnapshot,
    *,
    default_confidence: float = 0.90,
    confidence_overrides: dict[tuple[int, int], float] | None = None,
) -> tuple[CellObservation, ...]:
    confidence_overrides = confidence_overrides or {}
    return tuple(
        CellObservation(
            (row, col),
            snapshot.at(row, col),
            confidence_overrides.get((row, col), default_confidence),
            {"test": 1.0},
        )
        for row in range(15)
        for col in range(15)
    )


def _update(
    fusion: TemporalBoardFusion,
    snapshot: BoardSnapshot,
    *,
    confidence: float = 0.90,
    board_valid: bool = True,
    occluded: bool = False,
):
    return fusion.update(
        snapshot,
        _observations(snapshot, default_confidence=confidence),
        board_valid=board_valid,
        occluded=occluded,
    )


def test_single_frame_never_changes_formal_board() -> None:
    fusion = TemporalBoardFusion(_config())
    raw = _snapshot({(7, 7): CellState.BLACK})
    first = _update(fusion, raw)
    second = _update(fusion, raw)
    third = _update(fusion, raw)

    assert first.stable_snapshot.at(7, 7) == CellState.UNKNOWN
    assert second.stable_snapshot.at(7, 7) == CellState.UNKNOWN
    assert third.stable_snapshot.at(7, 7) == CellState.BLACK
    assert third.cell(7, 7).raw_state == CellState.BLACK
    assert third.cell(7, 7).stable_count == 3
    assert (7, 7) in third.updated_coords


def test_unknown_and_one_frame_empty_do_not_delete_a_stone() -> None:
    black = _snapshot({(7, 7): CellState.BLACK})
    fusion = TemporalBoardFusion(_config())
    for _ in range(3):
        result = _update(fusion, black)
    assert result.stable_snapshot.at(7, 7) == CellState.BLACK

    unknown = _snapshot({(7, 7): CellState.UNKNOWN})
    for _ in range(3):
        result = _update(fusion, unknown, confidence=0.20)
    assert result.stable_snapshot.at(7, 7) == CellState.BLACK
    assert result.cell(7, 7).unknown_sample_count >= 1

    result = _update(fusion, _snapshot())
    assert result.stable_snapshot.at(7, 7) == CellState.BLACK


def test_removal_has_stronger_hysteresis_than_ordinary_change() -> None:
    black = _snapshot({(7, 7): CellState.BLACK})
    fusion = TemporalBoardFusion(_config())
    for _ in range(3):
        _update(fusion, black)
    empty = _snapshot()
    for _ in range(4):
        result = _update(fusion, empty)
        assert result.stable_snapshot.at(7, 7) == CellState.BLACK
    result = _update(fusion, empty)
    assert result.stable_snapshot.at(7, 7) == CellState.EMPTY


def test_low_average_confidence_cannot_commit() -> None:
    black = _snapshot({(7, 7): CellState.BLACK})
    fusion = TemporalBoardFusion(_config())
    for _ in range(3):
        result = _update(fusion, black, confidence=0.40)
    assert result.stable_snapshot.at(7, 7) == CellState.UNKNOWN
    for _ in range(3):
        result = _update(fusion, black, confidence=0.90)
    assert result.stable_snapshot.at(7, 7) == CellState.BLACK
    assert result.cell(7, 7).average_confidence >= 0.60


def test_arm_busy_freezes_history_and_requires_recovery_warmup() -> None:
    fusion = TemporalBoardFusion(_config(), initial_snapshot=_snapshot())
    black = _snapshot({(7, 7): CellState.BLACK})
    fusion.set_arm_busy(True)
    for _ in range(5):
        result = _update(fusion, black)
        assert result.held
        assert result.reason == "ARM_BUSY"
        assert result.stable_snapshot.at(7, 7) == CellState.EMPTY
    assert result.cell(7, 7).raw_state == CellState.BLACK

    fusion.set_arm_busy(False)
    for _ in range(2):
        result = _update(fusion, black)
        assert result.held
        assert result.reason == "ARM_RECOVERY_WARMUP"
    result = _update(fusion, black)
    assert not result.held
    assert not result.recovery_pending
    assert result.stable_snapshot.at(7, 7) == CellState.BLACK


def test_invalid_or_occluded_board_freezes_formal_state() -> None:
    fusion = TemporalBoardFusion(_config(), initial_snapshot=_snapshot())
    black = _snapshot({(7, 7): CellState.BLACK})
    for _ in range(5):
        invalid = _update(fusion, black, board_valid=False)
        occluded = _update(fusion, black, occluded=True)
    assert invalid.reason == "BOARD_INVALID"
    assert occluded.reason == "OCCLUDED"
    assert fusion.stable_snapshot.at(7, 7) == CellState.EMPTY


def test_transition_guard_rejects_an_otherwise_stable_change() -> None:
    fusion = TemporalBoardFusion(
        _config(),
        initial_snapshot=_snapshot(),
        transition_guard=lambda _before, _after: (False, "ILLEGAL_TEST_CHANGE"),
    )
    black = _snapshot({(7, 7): CellState.BLACK})
    for _ in range(3):
        result = _update(fusion, black)
    assert result.held
    assert result.reason == "ILLEGAL_TEST_CHANGE"
    assert "TEMPORAL_TRANSITION_REJECTED" in result.warnings
    assert result.stable_snapshot.at(7, 7) == CellState.EMPTY


def test_observations_must_cover_exactly_225_unique_cells() -> None:
    fusion = TemporalBoardFusion(_config())
    snapshot = _snapshot()
    observations = _observations(snapshot)[:-1]
    try:
        fusion.update(snapshot, observations)
    except ValueError as exc:
        assert str(exc) == "TEMPORAL_OBSERVATIONS_MUST_COVER_225_UNIQUE_CELLS"
    else:
        raise AssertionError("missing observation must be rejected")
