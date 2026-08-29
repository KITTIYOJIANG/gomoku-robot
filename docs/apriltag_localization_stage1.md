# AprilTag Board Localization — Stage 1

## Scope

This stage is intentionally standalone. It reads one saved image, detects the
four installed AprilTags, validates their geometry, draws tag IDs/corners and
generates a fixed 600×600 rectified board image. It is not connected to the
live GUI, stone classifier or robotic arm.

## Installed layout

- Family: `tag16h5`
- ID 15: top-left
- ID 16: top-right
- ID 17: bottom-right
- ID 18: bottom-left
- Required camera capture resolution for the current small printed tags:
  `1920×1080`

The physical tag size and board dimensions have not yet been measured. The
current configuration therefore supports 2D homography only and reports
`PHYSICAL_LAYOUT_UNCALIBRATED`.

Camera intrinsics are also not available, so the demo reports
`CAMERA_INTRINSICS_MISSING` and skips undistortion.

## Run

```powershell
python tools/apriltag_localization_demo.py `
  --image outputs/apriltag_probe/camera_1920x1080.jpg `
  --layout config/apriltag_board.json `
  --output-dir outputs/apriltag_demo
```

Outputs:

```text
outputs/apriltag_demo/annotated_tags.jpg
outputs/apriltag_demo/warped_board.jpg
outputs/apriltag_demo/localization_result.json
```

## Verified result on the USB 2.0 Camera frame

```text
status: BOARD_LOCALIZED
accepted tags: [15, 16, 17, 18]
hamming: 0 for all accepted tags
reprojection error: 0.6347 px
localization confidence: 0.8363
warped image: 600×600
```

At 640×480 the tags are only roughly 15–18 pixels wide and detection is not
reliable. The same camera sees all four tags at 1920×1080.

## Tests

```powershell
python -m pytest tests/test_apriltag_localization.py -q
python -m pytest tests -q
python tools/benchmark_vision.py --image-dir calibration_tools `
  --labels calibration_tools/label.txt `
  --corners "72,18;513,28;508,461;74,468"
```

## Deliberately deferred until after the GitHub checkpoint

- Live-frame temporal stabilization
- Three-tag partial localization policy
- Arm-busy freeze/recovery
- Camera calibration and metric pose
- GUI integration
- 15×15 grid and stone-classifier integration
