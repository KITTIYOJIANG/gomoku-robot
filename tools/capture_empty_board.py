"""Capture a robust empty-board background model from rectified frame images."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from vision.background_model import EmptyBoardModel
from vision.standard_grid import StandardGridConfig, StandardGridModel


IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff"}


def load_frames(directory: Path) -> list:
    paths = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    frames = []
    for path in paths:
        frame = cv2.imread(str(path))
        if frame is None:
            raise ValueError(f"EMPTY_BACKGROUND_FRAME_UNREADABLE: {path}")
        frames.append(frame)
    return frames


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build an empty-board model from rectified 600x600 frames."
    )
    parser.add_argument("--frames-dir", type=Path, required=True)
    parser.add_argument(
        "--grid-config",
        type=Path,
        default=PROJECT_ROOT / "config" / "vision_grid.json",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--minimum-frames", type=int, default=7)
    args = parser.parse_args()
    try:
        frames = load_frames(args.frames_dir)
        if not frames:
            raise ValueError("EMPTY_BACKGROUND_NO_FRAMES")
        grid = StandardGridModel.for_image(
            frames[0],
            StandardGridConfig.from_file(args.grid_config),
        )
        model = EmptyBoardModel.capture(
            frames,
            grid,
            minimum_frames=args.minimum_frames,
        )
        model.save(args.output)
    except Exception as exc:
        print(f"EMPTY_BACKGROUND_CAPTURE_FAILED: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "EMPTY_BACKGROUND_SAVED",
                "frame_count": model.frame_count,
                "feature_shape": list(model.roi_features.shape),
                "output": str(args.output.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
