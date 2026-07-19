"""Deterministic simulated lower-controller using the real arm contract."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable, Mapping

from .domain import (
    ArmCommand,
    ArmCommandType,
    ArmResponse,
    ArmResponseStatus,
)


@dataclass(frozen=True)
class MockArmConfig:
    simulation_mode: bool = True
    ack_delay_ms: float = 50.0
    execution_delay_ms: float = 350.0
    failure_rate: float = 0.0
    random_seed: int = 20260719
    simulate_board_update: bool = False

    @classmethod
    def from_file(cls, path: str | Path) -> "MockArmConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        config = cls(
            simulation_mode=bool(data.get("simulation_mode", True)),
            ack_delay_ms=float(data.get("ack_delay_ms", 50.0)),
            execution_delay_ms=float(data.get("execution_delay_ms", 350.0)),
            failure_rate=float(data.get("failure_rate", 0.0)),
            random_seed=int(data.get("random_seed", 20260719)),
            simulate_board_update=bool(data.get("simulate_board_update", False)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if not self.simulation_mode:
            raise ValueError("MockArmTransport requires simulation_mode=true")
        if min(self.ack_delay_ms, self.execution_delay_ms) < 0.0:
            raise ValueError("mock arm delays must not be negative")
        if not 0.0 <= self.failure_rate <= 1.0:
            raise ValueError("failure_rate must be in [0,1]")


@dataclass
class _MockTask:
    command: ArmCommand
    submitted_at: float
    will_fail: bool
    forced_error: str | None = None
    board_update_applied: bool = False
    terminal_response: ArmResponse | None = None


class MockArmTransport:
    """Return ACCEPTED/RUNNING/DONE-equivalent responses without real PWM."""

    def __init__(
        self,
        config: MockArmConfig,
        *,
        clock: Callable[[], float] = time.monotonic,
        board_update: Callable[[int, int], bool] | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self._clock = clock
        self._board_update = board_update
        self._tasks: dict[str, _MockTask] = {}

    def send(self, command: ArmCommand) -> ArmResponse:
        now = self._clock()
        if command.command_id in self._tasks:
            return self._response(
                command.command_id,
                ArmResponseStatus.FAILED,
                "duplicate command sequence",
                "DUPLICATE_SEQUENCE",
                now,
            )
        if command.command_type == ArmCommandType.STOP:
            for task in self._tasks.values():
                if task.terminal_response is None:
                    task.forced_error = "STOPPED"
            response = self._response(
                command.command_id,
                ArmResponseStatus.SUCCEEDED,
                "simulation stopped",
                None,
                now,
            )
            self._tasks[command.command_id] = _MockTask(
                command, now, False, terminal_response=response
            )
            return response
        if command.command_type == ArmCommandType.STATUS:
            active = sum(task.terminal_response is None for task in self._tasks.values())
            response = self._response(
                command.command_id,
                ArmResponseStatus.SUCCEEDED,
                f"simulation active_tasks={active}",
                None,
                now,
            )
            self._tasks[command.command_id] = _MockTask(
                command, now, False, terminal_response=response
            )
            return response

        task = _MockTask(command, now, self._will_fail(command))
        self._tasks[command.command_id] = task
        return self._response(
            command.command_id,
            ArmResponseStatus.ACCEPTED,
            "simulation accepted",
            None,
            now,
        )

    def poll(self, command_id: str) -> ArmResponse:
        now = self._clock()
        task = self._tasks.get(command_id)
        if task is None:
            return self._response(
                command_id,
                ArmResponseStatus.FAILED,
                "unknown command sequence",
                "UNKNOWN_SEQUENCE",
                now,
            )
        if task.terminal_response is not None:
            return task.terminal_response
        if task.forced_error is not None:
            task.terminal_response = self._response(
                command_id,
                ArmResponseStatus.FAILED,
                "simulation command stopped",
                task.forced_error,
                now,
            )
            return task.terminal_response

        elapsed_ms = (now - task.submitted_at) * 1000.0
        if elapsed_ms < self.config.ack_delay_ms:
            return self._response(
                command_id,
                ArmResponseStatus.ACCEPTED,
                "simulation waiting for ACK",
                None,
                now,
            )
        if elapsed_ms < self.config.ack_delay_ms + self.config.execution_delay_ms:
            return self._response(
                command_id,
                ArmResponseStatus.RUNNING,
                "simulation arm busy",
                None,
                now,
            )
        if task.will_fail:
            task.terminal_response = self._response(
                command_id,
                ArmResponseStatus.FAILED,
                "simulated lower-controller failure",
                "SIMULATED_FAILURE",
                now,
            )
            return task.terminal_response

        if (
            self.config.simulate_board_update
            and task.command.target is not None
            and not task.board_update_applied
        ):
            task.board_update_applied = True
            try:
                updated = self._board_update is not None and self._board_update(
                    task.command.row, task.command.col
                )
            except Exception:
                updated = False
            if not updated:
                task.terminal_response = self._response(
                    command_id,
                    ArmResponseStatus.FAILED,
                    "simulated board update failed",
                    "SIMULATED_BOARD_UPDATE_FAILED",
                    now,
                )
                return task.terminal_response

        task.terminal_response = self._response(
            command_id,
            ArmResponseStatus.SUCCEEDED,
            "DONE",
            None,
            now,
        )
        return task.terminal_response

    def _will_fail(self, command: ArmCommand) -> bool:
        digest = hashlib.sha256(
            f"{self.config.random_seed}:{command.command_id}".encode("utf-8")
        ).digest()
        sample = int.from_bytes(digest[:8], "big") / float(2**64 - 1)
        return sample < self.config.failure_rate

    @staticmethod
    def _response(
        command_id: str,
        status: ArmResponseStatus,
        message: str,
        error_code: str | None,
        now: float,
    ) -> ArmResponse:
        return ArmResponse(
            command_id=command_id,
            status=status,
            message=message,
            error_code=error_code,
            received_at=now,
        )
