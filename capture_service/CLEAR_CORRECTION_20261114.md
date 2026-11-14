# Clear-scene correction, November 14, 2026

The reported Open/Blocked warning was reproduced on eight recent original
images, including the two manual snapshots. The visible door opening was clear
and the vehicle hatch was shut. All eight are annotated Open/Clear in one
appearance event. Human review overlays were preserved. The original JPEGs,
annotations, hashes, frozen event assignments and detailed results remain local:
`data/nightly-learning/20261114T191752Z-clear-correction/`.

## Why the previous model warned

The previous hatch-veto model and its November 10 parent made identical
predictions on all eight. Their Clear probabilities ranged from 0.999079 to
0.999778, below the unchanged 0.9999 Clear gate. The hatch-prototype distances
were approximately 1.03–1.05, outside its 0.6857 radius. The independent hatch
check did not cause this false warning. The underlying scene model failed to
maintain its calibrated margin for this morning's appearance.

## Five compared recipes

Two fresh MobileNetV3-Large fine-tunes ran on the desktop RTX 5090 with frozen
event partitions, current reviews, Pi-compatible Pillow 10.2.0, exposure and
contrast augmentation. They used seeds 1661 and 20261114 and minimum fine-tune
epochs 14 and 20. Both corrected all eight current photos, but their calibrated
models scored 96/108 and 97/108 on the same historical held originals, against
102/108 for the active model. They added five and four obstacle misses and were
rejected immediately. Their calibrated thresholds differ; this comparison does
not establish that a larger encoder is intrinsically worse.

Three scoped residuals retained the exact current CNN, hatch veto and prior
corrections. `tools/fit_scoped_clear_scene.py` fits a centroid in the existing
23,040-dimensional spatial feature vector. Three current fitting originals and
24 exposure/contrast derivatives supply the centroid; originals carry 85% of
its weight. Fifty-seven Blocked fitting/calibration originals and 456 lighting
derivatives limit the radius. Held events do not fit the centroid or radius.
This is a closed-form feature fit, not a new CNN backpropagation run.

The compact, balanced and broad radii are 0.5083613, 0.6778151 and 0.8472689.
The minimum fitting/calibration obstacle distance is 1.1296918. Each residual
requires a confirmed Open base output, base Clear-versus-Blocked log odds at
least 6.75, proximity to the new centroid, and no accepted earlier correction.
It adds 4.25 to the local Open log odds while preserving Closed/Open probability
mass. Global thresholds and the minimum accepted correction shift stay fixed.
A forced Blocked output from the hatch veto cannot pass the margin requirement.

| Comparison | Previous | Balanced candidate |
| --- | --- | --- |
| Eight reported Clear originals, fitted event | 0/8 correct | 8/8 correct |
| 112 relit derivatives of the same event | 59/112 correct | 110/112 correct |
| Other reviewed originals | 391/396 correct | 391/396 correct |
| Four raised-hatch originals | 4/4 Blocked | 4/4 Blocked |
| Historical held originals | 102/108 correct | 102/108 correct |

The compact residual corrected 96/112 current lighting derivatives. Balanced
and broad corrected 110/112; balanced was selected for its smaller scope. The
remaining two current derivatives conservatively warn. All 2,730 combined
original, lighting, consumed-bank and quality comparisons were evaluated through
the actual exported graph. No previous correct decision was lost and no new
obstacle miss was added. Both historical closing sequences remained identical,
with no Clear permission during closing. The current Clear/hatch/Clear replay
warned throughout the hatch portion and confirmed Clear afterwards.

The selected identity is
`garage-clear-balanced-20261114T192719Z-d18d9f84921e`, trained at 11:27:19 PST.
Its JSON is 16,848,590 bytes. It reuses the same three 192×320 letterboxed
regions and MobileNetV3-Large encoder. The exact SHA-256 and selected path are
in the local `selection.json`.

## Runtime work and verification

The Pi replay matched all 25 selected sentinel cases, with three observations
per case. It covered eight current Clear views, four hatch obstacles, historical
states, prior rear-light Clear cases and four quality probes. Score drift stayed
within the explicitly declared FP32 tolerance of 1e-8; states must match exactly.

The first model activation rolled back correctly because readable-frame results
occasionally exceeded the existing three-second freshness limit. The Pi measured
about 82°C with frequency capping. The previous loop also waited a further half
second after every inference. The scheduling update counts inference time toward
the half-second cadence and retains a 50 ms minimum pause when inference is slow.
It does not change the freshness limit or Clear confirmation requirements.

`normalized_letterboxed_regions` retains Pillow's same crop, bilinear thumbnail,
centering and padding. A float32 byte lookup table replaces repeated full-array
normalization and produces contiguous NCHW directly. All 2,707 supported-size
comparison inputs were bit-identical to the previous implementation; the other
23 had unsupported dimensions and both implementations rejected them. Two
actual-Pi samples also matched exactly using Pillow 10.2.0. Sampled preprocessing
fell from roughly 170 ms to 100 ms under the existing live load. This is not a
claim of 100 ms complete inference. All 272 capture tests and 11 deployment-helper
tests passed.

The optimized ONNX retry still failed the live freshness checks and rolled back.
Inference reached roughly 1.6–2 seconds under the actual load. The same selected
weights and complete correction graph were therefore converted to FP32 LiteRT
with onnx2tf 2.6.0. The runtime bundle is
`garage-clear-balanced-20261114T192719Z-d18d9f84921e-fp32`. It uses LiteRT 2.1.2,
two CPU threads, and the ARM XNNPACK delegate. There is no INT8 or FP16 inference.
The adapter verifies float32 inputs/outputs and rejects quantized or half tensor
types, unsupported shapes and output names. The original ONNX format remains
supported for rollback. Missing runtime dependencies fail model loading.

All 2,730 converted decisions and processing stages matched the selected ONNX
model. An independent production-adapter replay additionally matched correction
flags, clearance evaluation, door state, quality rejection and both closing
sequences. Floating-point probabilities are not bit-identical across backends:
the maximum desktop probability difference was 0.000011367. No threshold changed
and none of those differences changed a tested decision. The first bounded Pi
probe took 1,069 ms while the existing ONNX detector was running concurrently;
the extra probe stopped near 85°C. That one frame is not a latency percentile.

The pinned ARM package's 72 files were checked against the downloaded 2.1.2 wheel
and copied into a new release's vendor directory. No global Python packages or
service tuning changed. That source-compatibility phase retains the existing
ONNX model; it does not claim to cure its previously observed freshness failures.
The final model activation separately requires every strict deployment check.
The FP32 runtime replay uses an explicit score tolerance of 1e-6, the installer's
existing maximum, with exact states and unchanged thresholds still required.
The measured maximum Pi score difference was only 4.37e-9, and the same immutable
replay also passed a separately recorded tighter 1e-8 check. All 25 states matched.

`tools/export_scene_litert.py --model MODEL.json --output NEW_DIRECTORY` records
an immutable reference ONNX and gives the converter a working copy. The converter
can rewrite that working copy even when simplification is disabled. Its report
records both hashes and the pinned converter version. Only the float32 export is
placed in the runtime JSON. A smoke export through this checked-in helper matched
all prediction fields on the same 25 sentinels. Conversion never grants deployment
approval; paired current-data comparisons and actual Pi replay are separate.

Installation status is established by the immutable deployment receipts and
`data/models/deployment.json`, not by the existence of this candidate document.
Initial rolled-back attempts remain in the run folder. The final FP32 receipt is
`deployment-litert/report.json`; validation does not authorize ignoring stale frames.
That final activation passed every model, settings, audio, original-image,
service-PID and live-freshness preservation check without a model-install restart.
Five live readable Closed observations took 849–1,006 ms. The current physical
door was Closed for those checks; the saved Clear/hatch scenes were covered by
strict Pi replay. This is separate from claiming a new live Open-door test.
The subsequent 30-sample check also stayed fresh and healthy throughout, and
the dashboard, `/simple` and preview answered successfully. Both snapshot timers
and seven-day retention remained enabled. LAN checks passed through the numeric
address and `pi3-robot.local`. The Pi still measured about 84°C with a frequency
capping flag; Wi-Fi power saving was already off. These changes do not establish
that the separate earlier mesh/carrier interruptions cannot recur.

## Remaining limits

The new eight originals belong to one fitted event, not eight independent tests.
Future morning lighting remains unverified. Six pre-existing held obstruction
misses (three false Clear and three false Closed) and 91 errors in the 190-case
consumed simulation bank remain. The reserved future bank was not opened. This
is an advisory correction with retained regression behavior, not a zero-miss
safety release. No physical controls or GPIO are connected by this work.
