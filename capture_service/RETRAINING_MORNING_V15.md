# Morning closed-door update — November 2, 2026

Three new manual snapshots were copied from the Pi: one dark closed-door view
at 6:24 a.m. Pacific and two brighter closed-door views at 7:14 a.m. The v14
bundle recognized the dark view but returned Unknown for both bright views.
Its position classifier favored Closed at about 0.99977 confidence, but its
reference-view gate rejected the unfamiliar morning lighting.

The full JPEGs were visually annotated as Closed, with clearance Not applicable,
by the assistant. These are assistant reviews, not new user confirmations.
Existing user corrections were preserved. The desktop catalog now contains
381 images: 373 reviewed and eight moving-door frames still needing review.

## Training and selection

The independent door-position head was refitted on 322 reviewed open/closed
images: 212 closed and 110 open. This includes the three new closed images and
the five manual clear snapshots previously prepared for the flicker experiment.
The 24-frame ordered burst remains excluded from fitting. The fit manifest has
357 records; 35 unknown/transition examples are rejection checks rather than
positive fit targets.

The model uses the existing normalized grayscale/gradient door ROI, event/class
weighting, logistic regression with C=1, and minimum confidence 0.95. Blank/noise
and consumed rejection examples calibrate the view gate. JPEG preprocessing is
pinned to the Pi-compatible Pillow 10.2.0 profile. The resulting closed/open
reference RMS limits are 0.3100531415371055 and 0.8794434512448676; normalization
and references were refitted, so raw radius sizes across models are not an
independent measure of coverage or safety.

The open-door clearance forest and its 0.10 / 0.100001 decision boundary are
unchanged. No new open-door or obstacle examples were supplied in this batch.
Only one new door candidate was fitted; it passed the existing regression gates.

## Recorded verification

| Check | Previous v14 | New v15 |
| --- | --- | --- |
| New bright closed snapshots recognized | 0/2 | 2/2 |
| New dark closed snapshot recognized | 1/1 | 1/1 |
| Reviewed closed snapshots recognized | 210/212 | 212/212 |
| Reviewed open-clear snapshots accepted | 66/66 | 66/66 |
| Reviewed obstacles warned | 60/60 | 60/60 |
| Reviewed unknown/transition snapshots rejected | 35/35 | 35/35 |
| Blank/noise probes rejected | 4/4 | 4/4 |
| Ordered clear frames after startup confirmation | 14/14 | 14/14 |
| State changes after clear confirmation | 0 | 0 |
| Clear permissions during eight closing frames | 0 | 0 |

All 46 current user-reviewed cases still match. The consumed 100-obstacle bank
still warns on all 100, and the consumed 90-case bank warns on all 58 obstacles
while accepting 11/16 clear cases. The door head's 456 fitting-reference lighting
and blur variations match their source labels. These are reused development
checks, not independent physical validation.

The door head's raw class argmax in held-event development still has one
Open-to-Closed error among 110 open examples; 109/110 open and 212/212 closed
predictions match. Those fold counts precede the final confidence/view gates.
The full refit matches the recorded audit, but generalization to unseen events
is not established. The unchanged clearance head retains the limitations in
[the v14 report](STABILITY_V14.md), including transformed held-event false clears.
The reserved future 120-case bank was not read.

## Artifacts and reproduction

Bundle: `data/models/door-first-recent-v15/active.json`.
Model ID: `garage-door-first-20261102T152111`.
SHA-256: `2e622ff1a0fc4602358e2e0ce9bd72a60dd541d522468e17047915c8af056d73`.

Door component: `data/models/door-recent-v15-c1/door-model.json`, SHA-256
`ab3ee132aca09c5d08b878a124c7e0f2f18f3fcb37c608f7d21e5a563df4c3de`.
Clearance component: `data/models/clearance-stable-v14/refit-all-model.json`,
SHA-256 `992e63abfea0b84891878d095f8ea13bbfaa13617ccd51e6d38c38169c0d02b6`.

Private images are under `data/recordings/recent-v15-20261102T151654Z/`.
Frozen current labels are under `data/training-recent-v15-20261102T151919Z/`.
Detailed audits and deployment evidence are under `data/audit/recent-v15/` and
`review/recent-v15/`. The desktop review UI exposes the new images, assistant
provenance, training report, and last verified deployed model. Private images,
labels and model weights remain ignored by Git.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$fit = 'data/training-recent-v15-20261102T151919Z/fit-manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --manifest $fit --output data/models/NEW-DOOR-RUN --regularization-C 1 --min-confidence 0.95 --expected-pillow 10.2.0 --calibrate-view-gates --quality-rejection-probes
```

Use a new output folder to preserve prior experiments, bundle with the unchanged
clearance component, then run the snapshot, quality, and ordered-sequence audits
before the checksum-verified Pi replay and atomic deployment.

## Installed verification

The Pi reproduced all 377 snapshot/quality decisions with zero score difference
from the desktop before installation. This includes 212 closed, 66 clear,
60 blocked and 39 unknown decisions. Median Pi inference was 44.2 ms for closed,
149.5 ms for blocked and 156.7 ms for clear; overall p95 was 160.5 ms.

The bundle was atomically installed and hot-reloaded without restarting the
capture service. Five subsequent fresh live checks reported Closed, with
clearance skipped and no error. Original images, settings, capture session,
operation mode, sound preference and service process were preserved. The
previous bundle remains available for rollback. The desktop review's selected
model and training evidence now refer to v15.

Separately, Unknown audio was changed to speak its warning once, without a tone
or repeat while the status stays unknown. Blocked still repeats danger beeps;
confirmed clear speaks and plays the happy chime. The audio update was installed
and verified while the live door was still Unknown, before the model update.
