# Person outside the closing plane, November 15, 2026

**Deployed and verified on November 15 at 15:57 PST**, after the user's reboot.
All 35 strict Pi replay cases match the desktop. Atomic model installation and
all live-health/preservation checks passed without restarting the camera service.
The first interrupted attempt remains recorded separately; it was not counted
as a successful deployment.

The selected model is
`garage-clear-broad-20261115T223408Z-150ffabeecf3-fp32`, trained at
14:34:08 Pacific. Its JSON SHA-256 is
`512b98e1942e4670891c3899963fd1d61eb2b533d89991f3bc9acc1d3f8b6b5c`.
Installation is established by `data/models/deployment.json` and the immutable
receipt under `data/nightly-learning/20261115T222719Z-outside-person-clear/`.

## Reported failure and reviewed data

The latest user snapshot shows a person standing outside, beyond the visible
garage threshold, with the vehicle hatch shut and the closing plane clear.
A second nearby photo shows a different pose in the same outside area. These
labels use the user's explicit position report and full-resolution visual
inspection. Three adjacent photos show the same clear path without the person.
All five are grouped into one event; they are not five independent tests.

Both person photos were false warnings. The upright pose had Clear probability
0.999299, below the unchanged 0.9999 acceptance gate. The other pose had Clear
probability 0.450459, so this was more than a small cutoff error. The paired
empty-path images were already Clear. Neither prior Clear correction fired on
the reported person images. Thirty-five new originals were synchronized with
hash verification; the other unreviewed captures were not silently labeled.

## Fitted correction

The existing MobileNetV3-Large encoder and its three portrait crops remain.
The correction fits an appearance centroid in its 23,040 spatial features, using
the two person originals and 16 exposure/contrast derivatives. Original means
carry 85% weight and the augmentation mean 15%. Sixty-two Blocked originals in
the preserved fitting/calibration events, plus 496 derivatives, constrain the
radius. Held events and the reserved future bank do not fit this component.
Human corrections and the frozen review export are preserved.

The centroid is compared by root-mean-square feature distance. Its nearest
Blocked fitting/calibration view is at distance 1.2114685. The selected radius
is 0.9086013, or 75% of that negative distance. The two original positive
distances are 0.3979248 and 0.3887979.

Within that region, a confirmed Open base output can receive a fitted local
Clear-versus-Blocked log-odds increase. The correction requires a base log-odds
floor, preserves Closed/Open probability mass, and leaves already accepted
earlier Clear corrections intact. It changes neither global thresholds nor the
minimum correction acceptance shift. The new local rule learns the observed
outside-person appearances; other positions still require reviewed evidence.

| Recipe | Radius | Base log-odds floor | Local shift | Person lighting views Clear |
| --- | ---: | ---: | ---: | ---: |
| Compact | 0.5451608 | -1 | 11.21024 | 10/28 |
| Balanced | 0.7268811 | -2 | 12.21024 | 18/28 |
| Broad, selected | 0.9086013 | -4 | 14.21024 | 25/28 |

All three correct both real person photos without prior test regressions. Broad
was selected for its useful additional lighting coverage. These are locally
fitted scores, not independently calibrated probabilities of physical safety.

The two existing hatch vetoes force the baseline Clear-versus-Blocked margin
to -16 when they recognize a raised hatch. Every new floor remains above -15,
so those forced Blocked outputs cannot pass this correction. The previously
fixed trunk cases remain protected. The exporter supports an unused tensor
namespace for safe composition with earlier corrections and explicit bounded
local shift parameters. The original defaults remain available.

## Required paired verification

| Comparison | Previous | Selected |
| --- | ---: | ---: |
| Two outside-person originals | 0/2 Clear | 2/2 Clear |
| Three paired empty-path originals | 3/3 Clear | 3/3 Clear |
| Person exposure/gamma/directional derivatives | 1/28 Clear | 25/28 Clear |
| Paired empty-path derivatives | 42/42 Clear | 42/42 Clear |
| All nine known raised-hatch originals | 9/9 Blocked | 9/9 Blocked |
| Their 126 lighting derivatives | 126/126 Blocked | 126/126 Blocked |
| Historical held originals | 102/108 correct | 102/108 correct |
| Consumed simulation bank | 99/190 correct | 99/190 correct |

All 2,880 inputs were checked through the actual selected ONNX graph and the
actual FP32 production adapter. The only state changes are 26 corrected target
original/lighting warnings. Earlier test decisions remain unchanged. Source
hashes, images and review labels are frozen. Existing baseline FP32 predictions
were reused only for identical hash-verified earlier inputs and checked against
fresh ONNX reference predictions; they were never training labels. New candidate
predictions were computed afresh for every input.

The ONNX and FP32 states, processing stages and correction flags match on every
case. Maximum cross-backend probability difference is about 0.000011367 and
changes no tested decision. Both historical closing replays stay identical,
with no Clear permission during closing. The new outside-person Clear / raised-
hatch lights-toggle / outside-person Clear sequence confirms Clear on the person
views and remains Blocked throughout the raised-hatch section.

The deployment replay contains 35 sentinels with three fresh policy observations
each: both person poses, paired Clear views, all previous trunk sentinels,
historical correct states and quality probes. It uses the existing thermal guard,
atomic model installation, preservation checks and automatic rollback. The
current FP32 runtime, camera settings, mode, audio and service tuning are retained.
No runtime source installation or physical garage operation is part of this fit.

## Device recovery and installation

The Pi became unreachable during the first replay, before activation was verified.
After reboot, the previous model's exact checksum was still active and the camera
was healthy. The persistent previous-boot kernel journal recorded undervoltage
at 22:47:11 UTC, voltage normalization at 22:47:17 and undervoltage again at
22:47:19, in the outage window. This is evidence of a power-delivery problem;
the precise supply, cable or peripheral contribution is not established. A reboot
alone does not prove that cause is fixed.

The interrupted controller and remote replay were checked before resuming.
All 526 reviews remained unchanged. The saved candidate was reused, with a fresh
deployment receipt directory. The deployment helper's `--replay-cpu 3` pins only
the extra replay and its inference threads to one CPU. The live detector, camera,
UI and collection intent remain untouched. This limits concurrent validation
load; it does not change ordinary inference affinity or repair a weak power path.
A mode-pause prototype refused the saved resume-collection configuration before
making changes and was not used or installed.

The complete device replay matched 35/35 decisions, three fresh observations per
case, with maximum Blocked-score drift 4.37e-9 under the explicit 1e-8 FP32 bound.
Its 18 Clear, 11 Blocked, two Closed and four Unknown cases all matched. Median
replay observation time was about 1.02 seconds with the one-CPU restriction and
concurrent live service; it is not an unrestricted latency benchmark. The thermal
guard recorded 73.06 C initially and a maximum of 82.206 C, with no cooling pauses.
An in-replay kernel check found no new voltage warning at that point.

Activation retained service PID/release, full settings, Detection mode, collection
session, stored originals, audio and motion behavior. The five installation
polls were healthy Closed assessments; current live follow-up does not constitute
a new outside-person field test. Receipts are in `deployment-after-reboot/`, with
the short follow-up in `final-live-check.json`. The earlier failed attempt remains
under `deployment/`. No speaker test or opener control was performed.

## Evidence and limitations

The local run folder is
`data/nightly-learning/20261115T222719Z-outside-person-clear/`. It contains the
review export, annotations, plans, all three fits, input hashes, comparison,
actual-graph results, FP32 parity, sequence checks and rollout receipts. The
measured selection rationale is in `selection-reason.json`; it corrects a
carried-over introductory template phrase in the earlier ONNX selection record.

The person images are fitting evidence from one event. Three synthetic person
lighting variants still conservatively warn. Six pre-existing held-photo
obstruction misses and 91 consumed-bank errors remain. The model stays an
advisory trial. Training remains on demand, with no opener/GPIO changes or
speaker tests. Routine verification for this update focuses on the changed
exporter, required model comparisons, device replay and a short live/UI smoke
check; the unchanged service regression suite is not rerun.
