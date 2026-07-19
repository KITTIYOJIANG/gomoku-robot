from pathlib import Path

from gomoku.host_state_machine import (
    HostEvent,
    HostState,
    HostStateMachine,
    HostStateMachineConfig,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _machine(**kwargs) -> HostStateMachine:
    return HostStateMachine(
        HostStateMachineConfig.from_file(
            PROJECT_ROOT / "config/host_state_machine.json"
        ),
        **kwargs,
    )


def test_complete_human_ai_arm_verification_path() -> None:
    busy_calls = []
    machine = _machine(arm_busy_setters=(busy_calls.append,))
    path = [
        (HostEvent.START, {"calibration_ready": True}, HostState.OBSERVE),
        (HostEvent.BOARD_READY_HUMAN_TURN, {}, HostState.WAIT_HUMAN),
        (HostEvent.HUMAN_CHANGE_DETECTED, {}, HostState.VALIDATE_HUMAN_MOVE),
        (HostEvent.HUMAN_MOVE_VALID, {"move": [7, 7]}, HostState.AI_THINKING),
        (HostEvent.AI_MOVE_COMPUTED, {"move": [7, 8]}, HostState.AI_MOVE_READY),
        (HostEvent.ARM_COMMAND_SENT, {"command_id": "cmd-1"}, HostState.WAIT_ARM_ACK),
        (HostEvent.ARM_ACK, {"command_id": "cmd-1"}, HostState.ARM_BUSY),
        (HostEvent.ARM_DONE, {"command_id": "cmd-1"}, HostState.VERIFY_AI_MOVE),
        (HostEvent.AI_MOVE_VERIFIED, {"move": [7, 8]}, HostState.WAIT_HUMAN),
    ]
    for event, payload, expected in path:
        result = machine.dispatch(event, payload)
        assert result.accepted
        assert result.state == expected
    assert busy_calls == [True, False]
    assert not machine.arm_busy
    assert [item.sequence for item in machine.history] == list(range(1, 10))


def test_missing_calibration_requires_explicit_ready_event() -> None:
    machine = _machine()
    assert machine.dispatch(HostEvent.START).state == HostState.CALIBRATION_REQUIRED
    invalid = machine.dispatch(HostEvent.BOARD_READY_HUMAN_TURN)
    assert not invalid.accepted
    assert invalid.state == HostState.CALIBRATION_REQUIRED
    assert machine.dispatch(HostEvent.CALIBRATION_READY).state == HostState.OBSERVE


def test_unstable_board_recovers_to_correct_turn() -> None:
    machine = _machine()
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    assert machine.dispatch(HostEvent.BOARD_UNSTABLE).state == HostState.BOARD_UNSTABLE
    assert (
        machine.dispatch(HostEvent.BOARD_READY_AI_TURN).state
        == HostState.AI_THINKING
    )


def test_invalid_event_order_is_rejected_without_state_change() -> None:
    machine = _machine()
    result = machine.dispatch(HostEvent.ARM_DONE)
    assert not result.accepted
    assert result.state == HostState.INIT
    assert result.transition.from_state == result.transition.to_state
    assert result.transition.reason == "INVALID_EVENT_FOR_STATE"


def test_global_game_error_calibration_and_reset_events() -> None:
    machine = _machine()
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    assert machine.dispatch(HostEvent.GAME_FINISHED).state == HostState.GAME_OVER
    assert machine.dispatch(HostEvent.RESET).state == HostState.INIT
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    assert machine.dispatch(HostEvent.CALIBRATION_LOST).state == HostState.CALIBRATION_REQUIRED
    assert machine.dispatch(HostEvent.FATAL_ERROR, {"reason": "TEST"}).state == HostState.ERROR
    assert machine.dispatch(HostEvent.RESET).state == HostState.INIT


def test_arm_failure_releases_busy_freeze_and_enters_error() -> None:
    busy_calls = []
    machine = _machine(arm_busy_setters=(busy_calls.append,))
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    machine.dispatch(HostEvent.BOARD_READY_AI_TURN)
    machine.dispatch(HostEvent.AI_MOVE_COMPUTED)
    machine.dispatch(HostEvent.ARM_COMMAND_SENT)
    machine.dispatch(HostEvent.ARM_ACK)
    result = machine.dispatch(HostEvent.ARM_FAILED)
    assert result.state == HostState.ERROR
    assert busy_calls == [True, False]
    assert not machine.arm_busy


def test_arm_busy_propagation_failure_is_fail_safe() -> None:
    calls = []

    def first(value: bool) -> None:
        calls.append(("first", value))

    def broken(value: bool) -> None:
        calls.append(("broken", value))
        if value:
            raise RuntimeError("test")

    machine = _machine(arm_busy_setters=(first, broken))
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    machine.dispatch(HostEvent.BOARD_READY_AI_TURN)
    machine.dispatch(HostEvent.AI_MOVE_COMPUTED)
    machine.dispatch(HostEvent.ARM_COMMAND_SENT)
    result = machine.dispatch(HostEvent.ARM_ACK)
    assert not result.accepted
    assert result.state == HostState.ERROR
    assert result.transition.reason == "ARM_BUSY_PROPAGATION_FAILED"
    assert calls == [("first", True), ("broken", True), ("first", False)]


def test_transition_history_is_bounded() -> None:
    machine = HostStateMachine(HostStateMachineConfig(maximum_history=3))
    for _ in range(5):
        machine.dispatch(HostEvent.ARM_DONE)
    assert len(machine.history) == 3
    assert [item.sequence for item in machine.history] == [3, 4, 5]
