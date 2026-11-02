# Morning lighting and clear-path update — November 2, 2026

This candidate bundle combines a refitted door-position head with the morning
clearance refit. Five recent user snapshots were copied: three Closed and two
Open/clear. Two additional read-only diagnostic previews show the empty Closed
garage in bright and dark lighting. Full JPEGs were visually reviewed by the
assistant; existing user corrections were preserved. The desktop catalog has
385 images: 377 reviewed, including assistant reviews, and eight moving-door
frames still needing review. These additions are not new user confirmations.

## Problem and final implementation

The [v15 update](RETRAINING_MORNING_V15.md) corrected rejection of bright Closed
views. The [v16 clearance refit](RETRAINING_MORNING_V16.md) corrected false
warnings on the two bright Open/clear snapshots. Both v16 and the later
[distance-only v17 guard](RETRAINING_MORNING_V17.md) passed recorded replay but
rolled back on live dark-image rejection. The current view was visibly Closed;
the classifier favored Closed, but its reference-distance gate rejected it.

Blank-image rejection and lighting tolerance were coupled: one later Closed
view had reference RMS about 0.452, while uniform blank probes were nearer at
about 0.325. A single distance cutoff could not support the dark view and reject
the blanks. Adding only a narrow radius therefore left a live coverage gap.

V18 adds the model option `quality.reject_uniform_roi=true`. It rejects a
uniform 10 x 15 grayscale door ROI before classification. Nonuniform images
produce the same learned feature vectors as before. Older bundles without the
option retain their behavior. The existing minimum confidence stays **0.95**.

With uniform inputs rejected explicitly, the Closed reference radius is
calibrated to **0.720777990722852**, between the furthest supported photometric
positive (0.4889354249916727) and nearest nonuniform consumed negative
(0.9526205564540312). The Open radius remains 0.8683986796164493. All 472
door-head brightness/contrast/blur derivatives match their source labels; all
four blank/noise probes and all 35 reviewed rejection examples remain Unknown.

The door head fits 326 actual Open/Closed images: 214 Closed and 112 Open.
The clearance component is unchanged from the verified v16 refit: 112 Open
sources, 52 Clear and 60 Blocked, 80 ExtraTrees, depth 18, and a
**0.0625 / 0.062501** boundary. Its 0.03 automatic cutoff warned on four reused
night-clear sequence images; the calibrated version retains the old sequence
behavior. See the v16 report for fitting, weighting and augmentation details.

## Recorded verification and limits

| Check | V15 baseline | V18 |
| --- | --- | --- |
| Reviewed Closed recognized | 213/214 | 214/214 |
| Reviewed Open/clear accepted | 66/68 | 68/68 |
| Reviewed obstacles warned | 60/60 | 60/60 |
| Reviewed unknown/transition rejected | 35/35 | 35/35 |
| Blank/noise probes rejected | 4/4 | 4/4 |
| Night clear frames after confirmation | 14/14 | 14/14 |
| Repeated state changes after confirmation | 0 | 0 |
| Clear permission during eight closing frames | 0 | 0 |
| Consumed 100-obstacle bank warned | 100/100 | 100/100 |
| Consumed 90-case bank obstacles warned | 58/58 | 58/58 |
| Consumed 90-case bank clear views accepted | 11/16 | 10/16 |

All 46 user-reviewed cases still match. The 377 snapshot cases plus four quality
probes form the 381-case Pi replay. These checks include fitting and calibration
images. The additional simulated clear warning is retained in the report.

Generalization remains limited. The unchanged clearance head's consumed event
folds have 5/540 false clears among photometric obstacle variants and accept
only 7/52 original clear examples. The raw door-head held-event class argmax
has one Open-to-Closed error among 112 Open images, before final confidence/view
gates; all 214 Closed examples match. This is not an independent physical
validation session. No reserved future 120-case bank was read. No physical
garage opener is connected.

## Artifacts and reproduction

Deployment outcome: the 381-case Pi replay passed with matching scores, but the
installer rolled back on a later live Unknown result. That image was visibly
Closed, with classifier confidence 0.9995 and reference RMS 0.8639, beyond the
0.7208 gate. V18 was not left active. The [v19 update](RETRAINING_MORNING_V19.md)
adds reviewed dark references and corrects the installer's treatment of valid
Unknown abstention; it does not grant closing permission for Unknown.

Bundle: `data/models/door-first-recent-v18/active.json`.
Model ID: `garage-door-first-20261102T155631`.
SHA-256: `910e9f1f1d576b1f2fbecadb53fbe85049c4595d7347e9ccec966663b126dcd9`.

Door: `data/models/door-recent-v18-quality/door-model.json`, SHA-256
`72a01516c098f5c273e7106d7421123c58a469512654ebedacda6f658aa68dc3`.
Clearance: `data/models/clearance-recent-v16-calibrated/refit-all-model.json`,
SHA-256 `4189509b8f383dee9f61e109a72f923ea4e57cf0d6cee20f2b377f3870ea7264`.

Frozen door labels: `data/training-recent-v17-20261102T154312Z/`.
Clearance labels: `data/training-recent-v16-20261102T153228Z/`.
Private audits and installation evidence: `data/audit/recent-v18/` and
`review/recent-v18/`. Private images, labels and weights remain ignored by Git.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$fit = 'data/training-recent-v17-20261102T154312Z/fit-manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --manifest $fit --output data/models/NEW-DOOR-FIT --regularization-C 1 --min-confidence 0.95 --expected-pillow 10.2.0 --calibrate-view-gates --quality-rejection-probes
# The initial fit fails its blank-probe check; preserve it and do not deploy it.
.\.venv\Scripts\python.exe tools/calibrate_door_quality_guard.py --source-model data/models/NEW-DOOR-FIT/door-model.json --source-report data/models/NEW-DOOR-FIT/report.json --output data/models/NEW-QUALITY-DOOR --reject-uniform-roi
```

The calibration command checks source/probe hashes and does not approve
deployment. Bundle with the v16 clearance component, then require full snapshot,
quality, ordered-sequence, consumed-obstacle and strict Pi replay checks.

Separately, Unknown now speaks its warning once and stays quiet without beeps
or music while that status persists. Blocked still repeats danger beeps;
confirmed Clear speaks and plays its happy chime. Closed speaks once, then rests.
