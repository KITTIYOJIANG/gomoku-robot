# Stage 14 Performance and Endurance

- Replay frames: 30
- Control-loop iterations: 5000
- Duration: 4.51 s
- Processed frames: 30
- Simulated disconnects / reconnect attempts: 2 / 2
- Frame errors: 0
- Memory current / peak / retained growth: 161679 / 162511 / 161679 bytes

## Paired before / after ROI feature extraction

- Average: 32.95 -> 28.59 ms (13.2% improvement)
- P95: 45.98 -> 32.16 ms (30.1% improvement)
- The 225x6 numeric feature matrix is bit-identical.

## End-to-end observed replay (separate runs; load-sensitive)

- Average: 121.61 -> 116.50 ms (4.2% faster; positive means improvement)
- P95: 156.02 -> 151.93 ms (2.6% faster; may regress under load)
- Accuracy and false-positive counts remained identical.

## Stage timing

- camera_capture_ms: avg 1.89 ms, p95 2.86 ms, max 3.77 ms, errors 0
- board_detection_ms: avg 0.02 ms, p95 0.03 ms, max 0.10 ms, errors 0
- warp_ms: avg 1.33 ms, p95 1.73 ms, max 2.00 ms, errors 0
- roi_classification_ms: avg 137.12 ms, p95 195.68 ms, max 234.80 ms, errors 0
- temporal_fusion_ms: avg 3.35 ms, p95 5.41 ms, max 6.03 ms, errors 0
- board_validation_ms: avg 0.12 ms, p95 0.16 ms, max 0.19 ms, errors 0
- ai_search_ms: avg 12.96 ms, p95 15.23 ms, max 15.61 ms, errors 0
- ui_render_ms: avg 1.32 ms, p95 1.96 ms, max 4.21 ms, errors 0
- total_frame_ms: avg 137.69 ms, p95 201.50 ms, max 265.00 ms, errors 0

## Scope

- This is a bounded recorded-frame endurance run, not a 24-hour live-camera certification.
- Two camera disconnects are deliberately injected to verify non-blocking reconnect throttling.
- Timing samples and state-machine history are bounded; files are written only after the frame loop.
