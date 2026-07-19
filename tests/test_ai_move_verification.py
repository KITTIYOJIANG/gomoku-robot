from pathlib import Path

import pytest

from gomoku.domain import (
    AiMoveVerificationConfig,
    AiMoveVerificationStatus,
    AiMoveVerifier,
    BoardSnapshot,
    CellObservation,
    CellState,
    ExpectedAiMove,
)
from gomoku.host_state_machine import HostEvent, HostState, HostStateMachine, HostStateMachineConfig


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _board(
    stones: dict[tuple[int, int], CellState] | None = None,
    *,
    captured_at: float = 1.0,
    confidence: float = 0.90,
) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for (row, col), state in (stones or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, captured_at=captured_at, confidence=confidence)


def _verifier() -> AiMoveVerifier:
    return AiMoveVerifier(
        AiMoveVerificationConfig.from_file(
            PROJECT_ROOT / "config/ai_move_verification.json"
        )
    )


def _started() -> tuple[AiMoveVerifier, BoardSnapshot, ExpectedAiMove]:
    before = _board({(7, 7): CellState.BLACK}, captured_at=0.0)
    expected = ExpectedAiMove(7, 8, CellState.WHITE, issued_at=0.0)
    verifier = _verifier()
    verifier.start(expected, before)
    return verifier, before, expected


def test_done_is_not_trusted_until_three_consistent_visual_frames() -> None:
    verifier, before, _ = _started()
    placed = before.with_cell((7, 8), CellState.WHITE)
    for index in range(1, 3):
        result = verifier.observe(placed, observed_at=index * 0.1)
        assert result.status == AiMoveVerificationStatus.VERIFYING
        assert not result.terminal
        assert result.evidence_count == index
        assert result.committed_board == before
    result = verifier.observe(placed, observed_at=0.3)
    assert result.status == AiMoveVerificationStatus.VERIFIED
    assert result.terminal and result.verified
    assert result.evidence_count == 3
    assert result.committed_board == placed


@pytest.mark.parametrize(
    ("candidate", "status"),
    [
        (_board({(7, 7): CellState.BLACK}), AiMoveVerificationStatus.TARGET_EMPTY),
        (
            _board({(7, 7): CellState.BLACK, (7, 8): CellState.BLACK}),
            AiMoveVerificationStatus.WRONG_COLOR,
        ),
        (
            _board({(7, 7): CellState.BLACK, (7, 8): CellState.WHITE, (6, 6): CellState.BLACK}),
            AiMoveVerificationStatus.UNEXPECTED_BOARD_CHANGE,
        ),
    ],
)
def test_stable_failure_requires_three_frames_and_never_commits(candidate, status) -> None:
    verifier, before, _ = _started()
    for index in range(1, 4):
        result = verifier.observe(candidate, observed_at=index * 0.1)
    assert result.status == status
    assert result.terminal and not result.verified
    assert result.evidence_count == 3
    assert result.committed_board == before


def test_occlusion_and_unstable_frames_pause_and_reset_evidence() -> None:
    verifier, before, _ = _started()
    placed = before.with_cell((7, 8), CellState.WHITE)
    assert verifier.observe(placed, observed_at=0.1).evidence_count == 1
    occluded = verifier.observe(placed, board_occluded=True, observed_at=0.2)
    assert occluded.status == AiMoveVerificationStatus.BOARD_OCCLUDED
    assert not occluded.terminal and occluded.evidence_count == 0
    unstable = verifier.observe(placed, board_stable=False, observed_at=0.3)
    assert unstable.status == AiMoveVerificationStatus.WAITING_FOR_STABLE
    for index in range(3):
        result = verifier.observe(placed, observed_at=0.4 + index * 0.1)
    assert result.status == AiMoveVerificationStatus.VERIFIED


def test_timeout_is_terminal_and_preserves_before_board() -> None:
    verifier, before, _ = _started()
    result = verifier.observe(before, observed_at=5.0)
    assert result.status == AiMoveVerificationStatus.VERIFY_TIMEOUT
    assert result.terminal and not result.verified
    assert result.committed_board == before


def test_low_confidence_target_observation_does_not_accumulate() -> None:
    verifier, before, _ = _started()
    placed = before.with_cell((7, 8), CellState.WHITE)
    observation = CellObservation((7, 8), CellState.WHITE, 0.40, {})
    result = verifier.observe(placed, (observation,), observed_at=0.1)
    assert result.status == AiMoveVerificationStatus.WAITING_FOR_STABLE
    assert result.evidence_count == 0


def test_session_rejects_nonempty_target_before_command() -> None:
    verifier = _verifier()
    before = _board({(7, 8): CellState.BLACK})
    with pytest.raises(ValueError, match="TARGET_NOT_EMPTY"):
        verifier.start(ExpectedAiMove(7, 8, CellState.WHITE, 0.0), before)


def test_verified_result_drives_state_machine_back_to_human_turn() -> None:
    machine = HostStateMachine(
        HostStateMachineConfig.from_file(
            PROJECT_ROOT / "config/host_state_machine.json"
        )
    )
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    machine.dispatch(HostEvent.BOARD_READY_AI_TURN)
    machine.dispatch(HostEvent.AI_MOVE_COMPUTED)
    machine.dispatch(HostEvent.ARM_COMMAND_SENT)
    machine.dispatch(HostEvent.ARM_ACK)
    machine.dispatch(HostEvent.ARM_DONE)
    assert machine.state == HostState.VERIFY_AI_MOVE

    verifier, before, _ = _started()
    placed = before.with_cell((7, 8), CellState.WHITE)
    for index in range(3):
        result = verifier.observe(placed, observed_at=0.1 + index * 0.1)
    assert result.verified
    machine.dispatch(HostEvent.AI_MOVE_VERIFIED)
    assert machine.state == HostState.WAIT_HUMAN
