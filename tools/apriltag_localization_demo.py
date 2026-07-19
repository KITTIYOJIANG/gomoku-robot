from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from localization import AprilTagBoardLayout, AprilTagDetector, BoardLocalizer
from localization.camera_intrinsics import CameraIntrinsics
from localization.visualization import draw_localization


DEFAULT_LAYOUT = PROJECT_ROOT / "config" / "apriltag_board.json"


def run_demo(
    image_path: Path,
    layout_path: Path,
    output_dir: Path,
    intrinsics_path: Path | None = None,
) -> tuple[int, dict]:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(f"Cannot read input image: {image_path}")

    warnings: list[str] = []
    working_image = image
    if intrinsics_path is None:
        warnings.append("CAMERA_INTRINSICS_MISSING")
    else:
        try:
            working_image = CameraIntrinsics.from_file(intrinsics_path).undistort(image)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            warnings.append(str(exc) or "CAMERA_INTRINSICS_INVALID")

    layout = AprilTagBoardLayout.from_file(layout_path)
    detector = AprilTagDetector(layout)
    batch = detector.detect(working_image)
    localizer = BoardLocalizer(layout)
    result = localizer.localize(working_image, batch)
    for warning in warnings:
        if warning not in result.warnings:
            result.warnings.append(warning)

    output_dir.mkdir(parents=True, exist_ok=True)
    annotated_path = output_dir / "annotated_tags.jpg"
    result_path = output_dir / "localization_result.json"
    annotated = draw_localization(working_image, result)
    if not cv2.imwrite(str(annotated_path), annotated):
        raise OSError(f"Failed to write {annotated_path}")

    warped_path = None
    if result.valid:
        warped_path = output_dir / "warped_board.jpg"
        warped = localizer.warp(working_image, result)
        if not cv2.imwrite(str(warped_path), warped):
            raise OSError(f"Failed to write {warped_path}")

    payload = result.to_dict()
    payload.update(
        {
            "input_image": str(image_path.resolve()),
            "layout_file": str(layout_path.resolve()),
            "annotated_image": str(annotated_path.resolve()),
            "warped_image": None if warped_path is None else str(warped_path.resolve()),
        }
    )
    result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return (0 if result.valid else 2), payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Detect four AprilTags and generate a rectified board image."
    )
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--layout", type=Path, default=DEFAULT_LAYOUT)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--intrinsics", type=Path)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        code, result = run_demo(args.image, args.layout, args.output_dir, args.intrinsics)
    except Exception as exc:
        print(f"APRILTAG_DEMO_FAILED: {exc}", file=sys.stderr)
        return 3

    print(f"status: {result['status']}")
    print(f"accepted tags: {[item['tag_id'] for item in result['detections']]}")
    print(f"reprojection error: {result['reprojection_error']}")
    print(f"localization confidence: {result['localization_confidence']:.3f}")
    print(f"warnings: {result['warnings']}")
    print(f"annotated image: {result['annotated_image']}")
    print(f"warped image: {result['warped_image']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
