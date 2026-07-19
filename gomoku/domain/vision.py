"""Vision result contracts without OpenCV or GUI dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from .board import BoardSnapshot, CellObservation


class LocalizationState(str, Enum):
    TAG_SEARCHING = "TAG_SEARCHING"
    TAG_FULL = "TAG_FULL"
    TAG_PARTIAL = "TAG_PARTIAL"
    TAG_INSUFFICIENT = "TAG_INSUFFICIENT"
    TAG_LOST = "TAG_LOST"
    BOARD_LOCALIZED = "BOARD_LOCALIZED"
    LOCALIZATION_REJECTED = "LOCALIZATION_REJECTED"


class VisionReadiness(str, Enum):
    SEARCHING = "SEARCHING"
    STABILIZING = "STABILIZING"
    READY = "READY"
    FROZEN_ARM_BUSY = "FROZEN_ARM_BUSY"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class VisionBoardResult:
    """One structured board observation emitted by the vision subsystem."""

    snapshot: BoardSnapshot
    observations: Tuple[CellObservation, ...]
    localization_state: LocalizationState
    readiness: VisionReadiness
    used_last_valid_localization: bool = False
    diagnostic_codes: Tuple[str, ...] = ()

    @property
    def may_update_formal_board(self) -> bool:
        return (
            self.readiness == VisionReadiness.READY
            and self.localization_state == LocalizationState.BOARD_LOCALIZED
            and self.snapshot.is_decision_safe
        )
