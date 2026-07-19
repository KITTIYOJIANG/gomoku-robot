"""Generate the Stage 10 upper-host happy-path state-machine diagram."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.host_state_machine import HostEvent, HostState, HostStateMachine, HostStateMachineConfig


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    machine = HostStateMachine(
        HostStateMachineConfig.from_file(PROJECT_ROOT / "config/host_state_machine.json")
    )
    events = [
        (HostEvent.START, {"calibration_ready": True}),
        (HostEvent.BOARD_READY_HUMAN_TURN, {}),
        (HostEvent.HUMAN_CHANGE_DETECTED, {}),
        (HostEvent.HUMAN_MOVE_VALID, {}),
        (HostEvent.AI_MOVE_COMPUTED, {}),
        (HostEvent.ARM_COMMAND_SENT, {}),
        (HostEvent.ARM_ACK, {}),
        (HostEvent.ARM_DONE, {}),
        (HostEvent.AI_MOVE_VERIFIED, {}),
    ]
    transitions = [machine.dispatch(event, payload).transition for event, payload in events]
    states = [HostState.INIT] + [item.to_state for item in transitions]

    canvas = np.full((560, 1500, 3), 248, dtype=np.uint8)
    cv2.putText(canvas, "Stage 10 - explicit upper-host orchestration; invalid event order is rejected", (30, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.88, (30, 30, 30), 2, cv2.LINE_AA)
    positions = []
    for index in range(6):
        positions.append((55 + index * 235, 125))
    for index in range(4):
        positions.append((1230 - index * 300, 340))
    for index, state in enumerate(states):
        x, y = positions[index]
        width, height = 190, 70
        fill = (65, 85, 225) if state == HostState.ARM_BUSY else (65, 165, 80)
        if state in (HostState.INIT, HostState.OBSERVE):
            fill = (150, 110, 55)
        cv2.rectangle(canvas, (x, y), (x + width, y + height), fill, -1)
        cv2.rectangle(canvas, (x, y), (x + width, y + height), (45, 45, 45), 2)
        label = state.value
        scale = 0.45 if len(label) > 18 else 0.53
        cv2.putText(canvas, label, (x + 8, y + 42), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)
        if state == HostState.ARM_BUSY:
            cv2.putText(canvas, "vision frozen", (x + 38, y + 62), cv2.FONT_HERSHEY_SIMPLEX, 0.34, (255, 245, 245), 1, cv2.LINE_AA)
    for index, transition in enumerate(transitions):
        x1, y1 = positions[index]
        x2, y2 = positions[index + 1]
        if y1 == y2 and x2 > x1:
            start, end = (x1 + 190, y1 + 35), (x2, y2 + 35)
            text_pos = (x1 + 193, y1 + 24)
        elif y1 == y2:
            start, end = (x1, y1 + 35), (x2 + 190, y2 + 35)
            text_pos = (x2 + 193, y1 + 24)
        elif index == 5:
            start, end = (x1 + 95, y1 + 70), (x2 + 95, y2)
            text_pos = (x1 + 105, y1 + 115)
        else:
            start, end = (x1, y1 + 35), (x2 + 190, y2 + 35)
            text_pos = (x2 + 195, y1 + 24)
        cv2.arrowedLine(canvas, start, end, (70, 70, 70), 2, cv2.LINE_AA, tipLength=0.16)
        short = transition.event.value.replace("_", " ")
        cv2.putText(canvas, short, text_pos, cv2.FONT_HERSHEY_SIMPLEX, 0.31, (65, 65, 65), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Side states: CALIBRATION_REQUIRED | BOARD_UNSTABLE | GAME_OVER | ERROR", (45, 515), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (65, 65, 65), 1, cv2.LINE_AA)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("final_state=" + machine.state.value)


if __name__ == "__main__":
    main()
