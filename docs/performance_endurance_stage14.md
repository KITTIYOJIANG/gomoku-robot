# Stage 14: measured optimization and bounded endurance

## Goal

Stage 14 adds bounded performance instrumentation, removes repeated per-cell image
conversion work, and verifies that frame-level failures or camera disconnects do not
stop the host control loop.

This stage does not change any recognition threshold. It is also not a claim of a
24-hour live-camera endurance certification: all measurements below use the recorded
replay corpus and an explicitly bounded control-loop run.

## Implementation

- `PerformanceMonitor` records bounded samples for camera capture, localization,
  warp, ROI classification, temporal fusion, board validation, AI search, UI render,
  and the complete frame.
- `ResilientFrameExecutor` contains per-frame exceptions and throttles reconnect
  attempts without blocking sleeps.
- grayscale, HSV, Lab, Sobel, and background grayscale images are computed once per
  standard board frame and shared by all 225 ROIs.
- circular ROI masks are cached as read-only arrays by `StandardGridModel`.
- timing histories are bounded, so continuous operation cannot grow them without
  limit.

## Run

```bash
python tools/endurance_test.py --cycles 3 --control-iterations 5000
```

The command writes the machine-readable report, a Markdown summary, and the chart:

- `reports/stage14_endurance.json`
- `reports/stage14_endurance.md`
- `docs/assets/performance_endurance_stage14.jpg`

## Results

The paired ROI benchmark executes the former per-patch conversion path and the new
shared-frame/cached-mask path on the same inputs. The resulting 225x6 feature matrices
are numerically identical.

| Paired ROI feature extraction | Before | After | Improvement |
|---|---:|---:|---:|
| Average | 32.95 ms | 28.59 ms | 13.24% |
| P95 | 45.98 ms | 32.16 ms | 30.07% |

The separately executed end-to-end replay averaged 116.50 ms versus the stage-13
121.61 ms baseline. Its P95 was 151.93 ms versus 156.02 ms. These values are reported
as observed, load-sensitive runs; the paired benchmark is the controlled optimization
evidence.

The bounded endurance scenario processed 30 replay frames and 5,000 state-machine
iterations. It injected two camera disconnects, made two reconnect attempts, processed
all 30 available frames, and recorded zero frame errors. Timing history remained
bounded to 500 entries. Retained traced memory growth was 161,679 bytes (157.9 KiB).

Stage-13 replay accuracy and false-positive counts were reproduced unchanged.

![Stage 14 performance and endurance evidence](assets/performance_endurance_stage14.jpg)

## Remaining hardware validation

- repeat the endurance run with the USB 2.0 camera and physical AprilTags;
- run a multi-hour/24-hour soak test on the deployment computer;
- record real unplug/replug and blurred/occluded-board recovery latency;
- capture a true empty-board background before tuning recognition thresholds.
