"""Visualize all 225 standard-board intersections and inspect a selected ROI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import cv2


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from vision.standard_grid import StandardGridConfig, StandardGridModel, draw_grid_rois


DEFAULT_CONFIG = PROJECT_ROOT / "config" / "vision_grid.json"


def run(image_path: Path, config_path: Path, output_path: Path, show: bool) -> dict:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(image_path)
    config = StandardGridConfig.from_file(config_path)
    model = StandardGridModel.for_image(image, config)
    selected = (7, 7)
    output = draw_grid_rois(image, model, selected=selected)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output_path), output):
        raise OSError(f"failed to write {output_path}")

    payload = {
        "image_size": [model.width, model.height],
        "grid_shape": list(model.points.shape),
        "intersection_count": len(model.rois),
        "selected": list(selected),
        "selected_roi": model.roi_statistics(image, *selected),
        "output": str(output_path.resolve()),
    }
    if show:
        state = {"selected": selected}

        def on_mouse(event, x, y, _flags, _userdata):
            if event != cv2.EVENT_LBUTTONDOWN:
                return
            coord = model.nearest_coord(x, y)
            state["selected"] = coord
            refreshed = draw_grid_rois(image, model, selected=coord)
            stats = model.roi_statistics(image, *coord)
            print(json.dumps({"coord": coord, "features": stats}, ensure_ascii=False))
            cv2.imshow("Standard board grid ROIs", refreshed)

        cv2.imshow("Standard board grid ROIs", output)
        cv2.setMouseCallback("Standard board grid ROIs", on_mouse)
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    try:
        payload = run(args.image, args.config, args.output, args.show)
    except Exception as exc:
        print(f"GRID_ROI_DEMO_FAILED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
