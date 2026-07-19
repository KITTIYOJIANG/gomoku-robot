from pathlib import Path

import pytest

from gomoku.domain import (
    ArmCommand,
    ArmCommandType,
    ArmResponseStatus,
)
from gomoku.host_state_machine import HostEvent, HostState, HostStateMachine, HostStateMachineConfig
from gomoku.mock_arm import MockArmConfig, MockArmTransport


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance_ms(self, value: float) -> None:
        self.now += value / 1000.0


def _config(**overrides) -> MockArmConfig:
    base = MockArmConfig.from_file(PROJECT_ROOT / "config/mock_arm.json")
    values = {
        "simulation_mode": base.simulation_mode,
        "ack_delay_ms": base.ack_delay_ms,
        "execution_delay_ms": base.execution_delay_ms,
        "failure_rate": base.failure_rate,
        "random_seed": base.random_seed,
        "simulate_board_update": base.simulate_board_update,
    }
    values.update(overrides)
    return MockArmConfig(**values)


def test_high_level_command_contract_has_sequence_row_and_col() -> None:
    place = ArmCommand(ArmCommandType.PICK_PLACE, (7, 8), command_id="seq-1")
    assert place.sequence == "seq-1"
    assert place.row == 7 and place.col == 8
    assert ArmCommand(ArmCommandType.HOME, command_id="home").target is None
    assert ArmCommand(ArmCommandType.OBSERVE, command_id="observe").target is None
    assert ArmCommand(ArmCommandType.STATUS, command_id="status").target is None
    with pytest.raises(ValueError):
        ArmCommand(ArmCommandType.PICK_PLACE, command_id="missing")


def test_mock_place_lifecycle_is_accepted_running_done() -> None:
    clock = FakeClock()
    transport = MockArmTransport(_config(), clock=clock)
    command = ArmCommand(ArmCommandType.PICK_PLACE, (7, 8), command_id="seq-1")
    accepted = transport.send(command)
    assert accepted.status == ArmResponseStatus.ACCEPTED
    assert accepted.sequence == command.sequence
    clock.advance_ms(60)
    assert transport.poll(command.sequence).status == ArmResponseStatus.RUNNING
    clock.advance_ms(350)
    done = transport.poll(command.sequence)
    assert done.status == ArmResponseStatus.SUCCEEDED
    assert done.message == "DONE"
    assert done.terminal and done.ok


def test_optional_simulated_board_update_is_applied_once() -> None:
    clock = FakeClock()
    updates = []
    transport = MockArmTransport(
        _config(ack_delay_ms=0, execution_delay_ms=10, simulate_board_update=True),
        clock=clock,
        board_update=lambda row, col: not updates.append((row, col)),
    )
    command = ArmCommand(ArmCommandType.PLACE_STONE, (3, 4), command_id="seq-board")
    transport.send(command)
    clock.advance_ms(11)
    assert transport.poll(command.sequence).ok
    assert transport.poll(command.sequence).ok
    assert updates == [(3, 4)]


def test_deterministic_failure_and_unknown_sequence_have_error_codes() -> None:
    clock = FakeClock()
    transport = MockArmTransport(
        _config(ack_delay_ms=0, execution_delay_ms=0, failure_rate=1.0),
        clock=clock,
    )
    command = ArmCommand(ArmCommandType.HOME, command_id="fail")
    transport.send(command)
    failed = transport.poll(command.sequence)
    assert failed.status == ArmResponseStatus.FAILED
    assert failed.error_code == "SIMULATED_FAILURE"
    unknown = transport.poll("not-found")
    assert unknown.error_code == "UNKNOWN_SEQUENCE"


def test_stop_cancels_active_tasks_and_status_is_immediate() -> None:
    transport = MockArmTransport(_config(), clock=FakeClock())
    command = ArmCommand(ArmCommandType.PICK_PLACE, (7, 7), command_id="active")
    transport.send(command)
    stop = transport.send(ArmCommand(ArmCommandType.STOP, command_id="stop"))
    assert stop.ok
    cancelled = transport.poll(command.sequence)
    assert cancelled.status == ArmResponseStatus.FAILED
    assert cancelled.error_code == "STOPPED"
    status = transport.send(ArmCommand(ArmCommandType.STATUS, command_id="status"))
    assert status.ok


def test_duplicate_sequence_is_rejected() -> None:
    transport = MockArmTransport(_config(), clock=FakeClock())
    command = ArmCommand(ArmCommandType.HOME, command_id="same")
    transport.send(command)
    duplicate = transport.send(command)
    assert duplicate.status == ArmResponseStatus.FAILED
    assert duplicate.error_code == "DUPLICATE_SEQUENCE"


def test_mock_transport_drives_state_machine_to_visual_verification() -> None:
    clock = FakeClock()
    transport = MockArmTransport(_config(), clock=clock)
    machine = HostStateMachine(
        HostStateMachineConfig.from_file(
            PROJECT_ROOT / "config/host_state_machine.json"
        )
    )
    machine.dispatch(HostEvent.START, {"calibration_ready": True})
    machine.dispatch(HostEvent.BOARD_READY_AI_TURN)
    machine.dispatch(HostEvent.AI_MOVE_COMPUTED, {"move": [7, 8]})
    command = ArmCommand(ArmCommandType.PICK_PLACE, (7, 8), command_id="seq-flow")
    accepted = transport.send(command)
    machine.dispatch(HostEvent.ARM_COMMAND_SENT, {"sequence": command.sequence})
    assert accepted.status == ArmResponseStatus.ACCEPTED
    machine.dispatch(HostEvent.ARM_ACK, {"sequence": command.sequence})
    assert machine.state == HostState.ARM_BUSY
    clock.advance_ms(500)
    done = transport.poll(command.sequence)
    assert done.ok
    machine.dispatch(HostEvent.ARM_DONE, {"sequence": done.sequence})
    assert machine.state == HostState.VERIFY_AI_MOVE
