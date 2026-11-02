# Morning closed and clear views — November 2, 2026

This update includes five recent manual snapshots, through 7:29:57 a.m. Pacific:
three Closed images used for the [v15 door-position refit](RETRAINING_MORNING_V15.md),
plus two Open/clear images received during verification. Full JPEGs were visually
reviewed by the assistant; these are not additional user confirmations. Existing
user corrections were preserved. The desktop catalog contains 383 images:
375 reviewed and eight moving-door frames still needing review.

The two new open views show a shut vehicle hatch, an unoccupied threshold, and
strong morning reflections on the parked car. V15 correctly recognized the
open door but reported Blocked. This was a clearance-model appearance failure,
separate from the unfamiliar Closed views corrected by the v15 door head.

## Final model and fitting

The v15 door head is retained. Clearance is refitted with the existing local
grayscale/HOG features and an 80-tree ExtraTrees classifier, depth 18 and minimum
leaf size 1. Its 112 reviewed open fit sources comprise 52 Clear and 60 Blocked
images, including the two new morning views and five earlier manual night-clear
images. Fitting augmentation produces 2,256 examples; all derivatives stay in
their original appearance event for cross-validation. Weights balance events
and classes. JPEG preprocessing remains pinned to Pillow 10.2.0.

The automatic 0.03 cutoff passed fitting checks but warned on four of the
16 previously used night clear-sequence images. The final calibrated boundary
is **0.0625 / 0.062501**. Its largest reviewed clear score is about 0.05475;
the smallest recorded blocked score is about 0.16001. The earlier 0.10 cutoff
is not transferred to these different weights: it fails the transformed-fitting
obstacle guard. The auto-cutoff artifact is retained separately for comparison.

The final boundary accepts all 468 fitting-derived clear photometric examples
and warns on all 540 blocked photometric examples. The 24-frame night burst
remains excluded from fitting, but is consumed calibration/regression evidence.
It is not an independent validation session.

## Recorded checks

| Check | V15 | Final v16 |
| --- | --- | --- |
| Two new bright Open/clear snapshots accepted | 0/2 | 2/2 |
| Reviewed closed snapshots recognized | 212/212 | 212/212 |
| Reviewed Open/clear snapshots accepted | 66/68 | 68/68 |
| Reviewed obstacles warned | 60/60 | 60/60 |
| Reviewed unknown/transition images rejected | 35/35 | 35/35 |
| Blank/noise probes rejected | 4/4 | 4/4 |
| Night clear frames after confirmation | 14/14 | 14/14 |
| State changes after clear confirmation | 0 | 0 |
| Clear permission during eight closing frames | 0 | 0 |
| Consumed 100-obstacle bank warned | 100/100 | 100/100 |
| Consumed 90-case bank obstacles warned | 58/58 | 58/58 |
| Consumed 90-case bank clear views accepted | 11/16 | 10/16 |

All 46 user-reviewed cases still match. The additional simulated clear warning
is retained in the report; the change does not improve every development case.
Fresh preview checks later showed the now-closed, empty garage and were also
classified Closed. They were not fitted and provide no fresh open-clear test.

The clearance head's consumed whole-event development check at 0.0625 warns on
all 60 original blocked images but accepts only 7/52 clear originals. Its
photometric fold checks have **5/540 false clears** and accept 75/468 clear
variants. These fold models differ from the final refit and show a material
generalization limit. Final fitting/replay success does not establish reliable
performance on unseen lighting, obstacles or camera positions. The retained
door head also has the raw held-event limitation recorded in the v15 report.
No reserved future 120-case bank was read. No physical opener is connected.

## Artifacts and reproduction

Bundle: `data/models/door-first-recent-v16/active.json`.
Model ID: `garage-door-first-20261102T153546`.
SHA-256: `26978c23f3fe278245489712e9e57cf29244f546b3ed7799b3f3fe7de298505c`.

Clearance: `data/models/clearance-recent-v16-calibrated/refit-all-model.json`,
SHA-256 `4189509b8f383dee9f61e109a72f923ea4e57cf0d6cee20f2b377f3870ea7264`.
The source 0.03 fit remains in `data/models/clearance-recent-v16-deep80/`.
Door head: `data/models/door-recent-v15-c1/door-model.json`, SHA-256
`ab3ee132aca09c5d08b878a124c7e0f2f18f3fcb37c608f7d21e5a563df4c3de`.

Frozen labels are under `data/training-recent-v16-20261102T153228Z/`.
Private detailed evidence is under `data/audit/recent-v16/` and
`review/recent-v16/`. Source images, labels and weights remain ignored by Git.
The desktop review UI provides the five images, provenance, model comparisons,
limits, and the last verified deployment record.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$fit = 'data/training-recent-v16-20261102T153228Z/fit-manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest $fit --output data/models/NEW-CACHE --features-only
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest $fit --cache data/models/NEW-CACHE --output data/models/NEW-FOREST --trees 80 --depth 18
```

Preserve the source fit, copy it to a separate calibrated artifact, and set its
thresholds to 0.0625 / 0.062501 with the calibration provenance. Bundle with the
v15 door head. Require reviewed-image, blank/noise, consumed-obstacle and
ordered-sequence checks before checksum-verified Pi replay and deployment.

Unknown audio is independent of model training: it speaks its warning once
without tones or repeats while Unknown persists. Only Blocked repeats beeps;
confirmed Clear speaks and plays the happy chime. Closed speaks once, then rests.

## Deployment outcome

The Pi reproduced all 379 recorded/quality decisions with zero score difference.
Live verification then encountered a newly dark, empty garage: the shared v15
door head rejected that appearance as unfamiliar. The installer rolled back to
v15 automatically. This was also reproducible with v15, rather than a change
caused by the new clearance head. The [v17 update](RETRAINING_MORNING_V17.md)
retains this verified clearance component and adds a guarded door-position
refit covering the lit and dark empty-garage views.
