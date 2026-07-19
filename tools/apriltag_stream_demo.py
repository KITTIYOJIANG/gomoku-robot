"""Run stable AprilTag localization on camera, image, video or frame directory."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Iterator

import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from localization import AprilTagBoardLayout, BoardLocalizationPipeline
from localization.camera_intrinsics import CameraIntrinsics
from localization.visualization import draw_localization_update


DEFAULT_LAYOUT = PROJECT_ROOT / "config" / "apriltag_board.json"
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stable AprilTag board localization for live and replay sources."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--camera", type=int, metavar="ID")
    source.add_argument("--image", type=Path)
    source.add_argument("--video", type=Path)
    source.add_argument("--frames-dir", type=Path)
    parser.add_argument("--layout", type=Path, default=DEFAULT_LAYOUT)
    parser.add_argument("--intrinsics", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--max-frames", type=int)
    parser.add_argument("--no-display", action="store_true")
    return parser


def iter_image_paths(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise NotADirectoryError(directory)
    paths = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if not paths:
        raise FileNotFoundError(f"No image frames found in {directory}")
    return paths


def iter_frames(args: argparse.Namespace) -> Iterator[tuple[str, object, float]]:
    if args.image is not None:
        image = cv2.imread(str(args.image))
        if image is None:
            raise FileNotFoundError(args.image)
        yield str(args.image), image, time.time()
        return

    if args.frames_dir is not None:
        for path in iter_image_paths(args.frames_dir):
            image = cv2.imread(str(path))
            if image is None:
                continue
            yield str(path), image, time.time()
        return

    source = args.camera if args.camera is not None else str(args.video)
    capture = cv2.VideoCapture(source, cv2.CAP_DSHOW if args.camera is not None else cv2.CAP_ANY)
    if args.camera is not None:
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not capture.isOpened():
        raise RuntimeError(f"CAMERA_OR_VIDEO_OPEN_FAILED: {source}")
    try:
        index = 0
        while True:
            ok, image = capture.read()
            if not ok:
                break
            timestamp = time.time() if args.camera is not None else float(
                capture.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            )
            yield f"frame-{index:06d}", image, timestamp
            index += 1
    finally:
        capture.release()


def load_intrinsics(path: Path | None) -> CameraIntrinsics | None:
    if path is None:
        return None
    return CameraIntrinsics.from_file(path)


def run(args: argparse.Namespace) -> tuple[int, dict]:
    layout = AprilTagBoardLayout.from_file(args.layout)
    pipeline = BoardLocalizationPipeline(
        layout,
        intrinsics=load_intrinsics(args.intrinsics),
    )
    processed = 0
    committed = 0
    reprojection_errors: list[float] = []
    last_frame = None
    last_annotated = None

    try:
        for source_name, image, timestamp in iter_frames(args):
            frame = pipeline.process_frame(image, timestamp=timestamp)
            last_frame = frame
            last_annotated = draw_localization_update(
                frame.working_image,
                frame.localization,
            )
            processed += 1
            committed += int(frame.localization.committed)
            if frame.localization.raw_result.reprojection_error is not None:
                reprojection_errors.append(frame.localization.raw_result.reprojection_error)

            print(
                f"{source_name}: tag={frame.localization.tag_status.value} "
                f"stable={frame.localization.stable_frame_count}/{layout.stable_frame_count} "
                f"recognition={frame.localization.recognition_allowed}"
            )

            if not args.no_display:
                cv2.imshow("AprilTag localization", last_annotated)
                if frame.standard_board_image is not None:
                    cv2.imshow("Standard board", frame.standard_board_image)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("b"):
                    pipeline.set_arm_busy(not pipeline.arm_busy)

            if args.max_frames is not None and processed >= args.max_frames:
                break
    finally:
        if not args.no_display:
            cv2.destroyAllWindows()

    if last_frame is None or last_annotated is None:
        raise RuntimeError("NO_FRAMES_PROCESSED")

    payload = {
        "processed_frames": processed,
        "localization_commit_count": committed,
        "average_reprojection_error": (
            None
            if not reprojection_errors
            else sum(reprojection_errors) / len(reprojection_errors)
        ),
        "final": last_frame.localization.to_dict(),
    }
    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(args.output_dir / "latest_annotated.jpg"), last_annotated)
        if last_frame.standard_board_image is not None:
            cv2.imwrite(
                str(args.output_dir / "latest_standard_board.jpg"),
                last_frame.standard_board_image,
            )
        (args.output_dir / "localization_summary.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return (0 if last_frame.localization.board_localized else 2), payload


def main() -> int:
    args = build_parser().parse_args()
    try:
        code, payload = run(args)
    except Exception as exc:
        print(f"APRILTAG_STREAM_FAILED: {exc}", file=sys.stderr)
        return 3
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
