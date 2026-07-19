from __future__ import annotations

import pytest

from gomoku.core import GomokuBoard, Stone
from gomoku.domain import (
    ArmCommand,
    ArmCommandType,
    ArmResponse,
    ArmResponseStatus,
    BoardDelta,
    BoardSnapshot,
    CellObservation,
    CellState,
    LocalizationState,
    MoveResult,
    VisionBoardResult,
    VisionReadiness,
    snapshot_from_legacy_board,
    snapshot_to_legacy_board,
)


def test_snapshot_is_fixed_15_by_15_and_immutable() -> None:
    snapshot = BoardSnapshot.empty(captured_at=123.0, frame_id="frame-1")

    assert len(snapshot.cells) == 15
    assert all(len(row) == 15 for row in snapshot.cells)
    assert snapshot.at(7, 7) == CellState.EMPTY

    with pytest.raises(TypeError):
        snapshot.cells[7][7] = CellState.BLACK  # type: ignore[index]

    with pytest.raises(ValueError, match="15x15"):
        BoardSnapshot.from_rows([[CellState.EMPTY]], captured_at=123.0)


def test_unknown_blocks_formal_board_update_and_legacy_conversion() -> None:
    snapshot = BoardSnapshot.empty(captured_at=123.0).with_cell(
        (3, 4), CellState.UNKNOWN
    )
    observation = CellObservation(
        coord=(3, 4),
        state=CellState.UNKNOWN,
        confidence=0.2,
        features={"gray_mean": 117.5},
    )
    result = VisionBoardResult(
        snapshot=snapshot,
        observations=(observation,),
        localization_state=LocalizationState.BOARD_LOCALIZED,
        readiness=VisionReadiness.READY,
    )

    assert snapshot.has_unknown
    assert not snapshot.is_decision_safe
    assert not result.may_update_formal_board
    with pytest.raises(ValueError, match="UNKNOWN"):
        snapshot_to_legacy_board(snapshot)


def test_board_delta_reports_addition_without_mutating_source() -> None:
    before = BoardSnapshot.empty(captured_at=1.0)
    after = before.with_cell((7, 7), CellState.BLACK)

    delta = BoardDelta.between(before, after)

    assert before.at(7, 7) == CellState.EMPTY
    assert len(delta.changes) == 1
    assert delta.additions()[0].coord == (7, 7)
    assert delta.additions()[0].after == CellState.BLACK
    assert before.get_diff(after) == delta


def test_snapshot_counts_and_json_round_trip(tmp_path) -> None:
    snapshot = (
        BoardSnapshot.empty(captured_at=55.5, frame_id="saved-frame")
        .with_cell((0, 0), CellState.BLACK)
        .with_cell((14, 14), CellState.WHITE)
    )
    destination = tmp_path / "nested" / "board.json"

    snapshot.save_board(destination)
    loaded = BoardSnapshot.load_board(destination)

    assert loaded == snapshot
    assert loaded.get_cell(0, 0) == CellState.BLACK
    assert loaded.count_black() == 1
    assert loaded.count_white() == 1
    assert BoardSnapshot.reset_board(captured_at=1.0).count(CellState.EMPTY) == 225


def test_legacy_board_round_trip_recomputes_move_count() -> None:
    legacy = GomokuBoard()
    legacy.grid[1][2] = Stone.BLACK
    legacy.grid[3][4] = Stone.WHITE
    legacy.move_count = 0

    snapshot = snapshot_from_legacy_board(legacy, captured_at=10.0)
    restored = snapshot_to_legacy_board(snapshot)

    assert restored.grid[1][2] == Stone.BLACK
    assert restored.grid[3][4] == Stone.WHITE
    assert restored.move_count == 2


def test_ai_result_and_arm_messages_are_structured() -> None:
    result = MoveResult(
        move=(8, 9),
        ok=True,
        reason="heuristic_best_move",
        elapsed_ms=12.5,
        score=42.0,
    )
    command = ArmCommand(ArmCommandType.PLACE_STONE, result.move, command_id="cmd-1")
    response = ArmResponse("cmd-1", ArmResponseStatus.SUCCEEDED, "mock complete")

    assert result.move == command.target
    assert response.ok
    assert response.terminal


@pytest.mark.parametrize(
    "factory",
    [
        lambda: MoveResult(None, True, "bad", 1.0),
        lambda: MoveResult((15, 0), True, "bad", 1.0),
        lambda: ArmCommand(ArmCommandType.PLACE_STONE, (-1, 0)),
        lambda: CellObservation((0, 0), CellState.EMPTY, 1.1, {}),
    ],
)
def test_contracts_reject_invalid_boundary_values(factory) -> None:
    with pytest.raises(ValueError):
        factory()
