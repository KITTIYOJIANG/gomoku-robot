"""Generate Stage 11 mock lower-controller command/response evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.domain import ArmCommand, ArmCommandType
from gomoku.mock_arm import MockArmConfig, MockArmTransport


class Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    clock = Clock()
    config = MockArmConfig.from_file(PROJECT_ROOT / "config/mock_arm.json")
    transport = MockArmTransport(config, clock=clock)
    command = ArmCommand(ArmCommandType.PICK_PLACE, (7, 8), command_id="ai-0001")
    snapshots = [("SEND PICK_PLACE,7,8", transport.send(command), "WAIT_ARM_ACK")]
    clock.value = 0.060
    snapshots.append(("POLL +60 ms", transport.poll(command.sequence), "ARM_BUSY"))
    clock.value = 0.410
    snapshots.append(("POLL +410 ms", transport.poll(command.sequence), "VERIFY_AI_MOVE"))

    canvas = np.full((330, 1320, 3), 248, dtype=np.uint8)
    cv2.putText(canvas, "Stage 11 - same high-level contract for simulation now and real transport later", (28, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.82, (30, 30, 30), 2, cv2.LINE_AA)
    labels = [
        ("AI_MOVE_READY", "target row=7 col=8", (65, 165, 80)),
        *[
            (
                response.status.value,
                f"sequence={response.sequence}",
                (65, 165, 80) if response.ok else (150, 110, 55),
            )
            for _, response, _ in snapshots
        ],
        ("VISUAL VERIFY", "DONE is not trusted yet", (65, 165, 80)),
    ]
    positions = [35, 290, 545, 800, 1055]
    for index, (title, subtitle, color) in enumerate(labels):
        x, y = positions[index], 105
        cv2.rectangle(canvas, (x, y), (x + 220, y + 100), color, -1)
        cv2.rectangle(canvas, (x, y), (x + 220, y + 100), (45, 45, 45), 2)
        cv2.putText(canvas, title, (x + 10, y + 38), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(canvas, subtitle, (x + 10, y + 68), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (245, 245, 245), 1, cv2.LINE_AA)
        if index < len(labels) - 1:
            cv2.arrowedLine(canvas, (x + 220, y + 50), (positions[index + 1], y + 50), (70, 70, 70), 2, cv2.LINE_AA, tipLength=0.18)
    cv2.putText(canvas, "No serial port, joint angle, servo or PWM command is generated in the upper host", (195, 265), cv2.FONT_HERSHEY_SIMPLEX, 0.64, (50, 70, 140), 2, cv2.LINE_AA)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("responses=" + ",".join(response.status.value for _, response, _ in snapshots))


if __name__ == "__main__":
    main()
