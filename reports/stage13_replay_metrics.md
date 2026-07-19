# Stage 13 Replay Metrics

- Frames: 10
- Board rectification success: 100.00%
- Black ROI recall: 86.36%
- White ROI recall: 73.33%
- Empty ROI accuracy: 88.34%
- Whole-board exact accuracy: 30.00%
- False black / white: 0 / 0
- New-move detection: 100.00%
- Average stabilization: 66.67 ms
- Occlusion wrong updates: 0
- AI illegal moves: 0
- Invalid-board AI decisions: 0
- Processing average / p95: 121.61 / 156.02 ms
- Crashes: 0
- Replay run duration: 1.64 s

## Measurement notes

- Board detection rate in this recorded set means successful load and rectification with recorded reference corners; it is not an AprilTag detection-rate claim.
- The low-light frame is intentionally degraded to UNKNOWN, so UNKNOWN counts as incorrect in ROI and whole-board accuracy.
- Move, temporal, occlusion, and AI safety counters use deterministic replay scenarios alongside the 10 labeled images.
