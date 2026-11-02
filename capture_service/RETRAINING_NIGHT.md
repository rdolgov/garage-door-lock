# Nighttime model update — November 1, 2026

This records the previous v10 update. The current
[completed-review update](RETRAINING_REVIEWED_V12.md) includes the two final
dark closed-door labels and retains this update's clearance component.

The selected pipeline keeps the two independent stages: first identify closed
versus open, then classify clear versus blocked only when open is confirmed.
Closed skips clearance and music. A supported open view now gets a direct
clear/blocked decision; a blind, transitioning or unrelated view remains unknown.
No GPIO or garage-door wiring is enabled.

## Data and the cause of the nighttime failure

The 20 newly imported captures were recorded around 6:18–6:21 PM Pacific.
They include 12 open-clear scenes, two person obstructions, four lit closed
scenes and two almost-black scenes with unconfirmed door state. The vehicle's
hatch is shut in the new open scenes. The nearly black pair is excluded from
fitting and retained as unknown rejection checks pending confirmation.

The frozen dataset has 349 distinct SHA-verified images. Its 347 reviewed images
and two unconfirmed views comprise 207 closed, 45 open-clear, 60 open-blocked,
11 transitions and 26 unknown/commissioning views. All 44 user corrections
(9 clear, 35 blocked) retain priority over imported assistant annotations.

The previous v8 door head strongly favored **closed** for all 14 open nighttime
images. Its reference-view gate withheld those answers and returned unknown.
Its separate clearance head would have called all 14 blocked. Lowering confidence
or widening the gate would therefore have admitted wrong answers. This update
fits the actual night appearances and recalibrates rejection separately.

The new night batch is one correlated recording session. Lighting appearances
are grouped separately for development, but they are not independent physical
door/hatch trials. There are no new nighttime raised-hatch examples.

## Compared models

Every run and failed candidate is retained locally. Counts below are development
or fitting evidence, not independent accuracy estimates.

| Candidate | Result | Decision |
| --- | --- | --- |
| Previous deployed v8 | Latest batch: 16 unknown, four closed | Replace |
| Door linear refit, original broad reference gate | All 312 fitted views recognized; six unrelated/transition/black views admitted | Reject |
| Door linear refit, calibrated reference gate | 312/312 fitted views, 37/37 rejection checks, 416/416 lighting/blur checks match | Select |
| Clearance linear, C=0.01 | Held-event originals: 4/60 obstacles falsely clear; 22/45 clear accepted | Reject |
| Clearance linear, C=0.1 | Held-event originals: 6/60 falsely clear; 26/45 clear accepted | Reject |
| Clearance forest, depth 6 | Held-event originals: 6/60 falsely clear; 21/45 clear accepted | Reject |
| Clearance forest, depth 10 | Held-event originals: 2/60 falsely clear; 18/45 clear accepted | Reject |
| Clearance forest, depth 14 / leaf 2 | Zero held-event original misses, but four fitting lighting variants falsely clear | Reject |
| Clearance forest, 80 trees / depth 18 / leaf 1 | Zero held-event obstacle misses, 8/45 clear accepted; all fitting lighting checks match | Select |
| Clearance forest, 128 trees / depth 24 / leaf 1 | Zero held-event obstacle misses, only 5/45 clear accepted; larger and slower to fit | Keep as alternative |

The selected forest also has zero misses among 540 held-event obstacle lighting
variants, but accepts only 59/405 clear variants. The corresponding original
clear scenes receive 37 false warnings. This is a substantial generalization
limitation: a perfect replay of fitted frames does not establish that a new
clear arrangement will be accepted. The smaller forest offered better clear
coverage than the deeper alternative without introducing obstacle misses in
these checks. Both whole-event CV and threshold selection consume the same
development data. All derivatives stay with their source event during CV.

## Final model and behavior

Bundle: `data/models/door-first-night-v10/active.json`.
Model ID: `garage-door-first-20261102T023412`.
SHA-256: `fbff6d4985ecd5e588b2cb631d43c921e92a56822b7c39658d13b0fa5e64f61b`.
The JSON bundle is 1,356,093 bytes; it contains both heads.

The door component is `data/models/door-night-v10-gated/door-model.json`, SHA-256
`9bf39898ead1997c4854c0b417db39c672937140bfd78e7f6a3f52cd44d557e7`.
It uses the existing fixed-view linear features, C=1.0 and 312 reviewed
open/closed frames, balanced by class and appearance event. Minimum confidence
remains 0.95. Reference RMS cutoffs are 0.739013 closed and 0.821292 open.
Calibration only shrinks an existing cutoff when known supported views and
confidently classified rejection views separate. It never expands a cutoff or
discards a supported positive to hide an overlap. Rejection calibration is
consumed development evidence.

The clearance component is
`data/models/clearance-night-v10-deep80/refit-all-model.json`, SHA-256
`2f5564d97b426fd7e0de6088a925b6c1690765e721ec72f9494a7bf5cf7f6208`.
It uses 6,076 contrast-normalized HOG/grayscale features from doorway, floor and
hatch regions, and an ExtraTrees forest with 80 trees, depth 18, minimum leaf 1,
max-features 0.25, seed 17. It fits only 105 reviewed open frames (45 clear,
60 blocked), plus lighting/blur and assumed-depth occlusion augmentations.
Fitting weights give equal mass to each event/class cell and then each class.

For a supported, confirmed-open view, scores at or below 0.0625 mean clear;
scores at or above 0.062501 mean blocked. The tiny intervening numerical band
is conservative. These cutoffs were selected from a recorded sweep requiring
zero fitting-transform false clears, all real clear scenes accepted and at
least 95% clear lighting coverage, then comparing held-event obstacle misses
and clear acceptance. A score is **not a calibrated probability of safety**.
The door/view gate still rejects unreadable images before clearance runs.
Existing temporal confirmation and state-change audio behavior are retained.

## Verification

| Evidence | Result | Scope |
| --- | --- | --- |
| Latest night batch | 12 clear, two blocked, four closed match; two near-black unknown | New images used in this refit/calibration |
| Full recorded policy replay | 207 closed, 45 clear, 60 blocked and 37 unknown/transition match | Includes fitting data |
| User-reviewed subset | All 9 clear and 35 blocked match | Corrected fitting cases |
| Door held-event raw classification | 312/312 match | Configuration development; same location |
| Door lighting/blur regression | 416/416 match | Source-derived, reused checks |
| Clearance fitting lighting/blur regression | 405 clear and 540 blocked match | Includes fitted derivatives |
| Clearance held-event originals | 0/60 false clear; 8/45 clear accepted, 37 false warnings | Consumed model/threshold selection |
| Consumed 90-case bank | 58/58 blocked warned, 11/16 clear accepted, 16/16 closed | Historical synthetic regression, assumed depth |
| Consumed 100-obstacle bank | 100/100 warned | Historical synthetic regression |
| Blank black/white/gray and random noise | All unknown; no clearance invocation | Input-quality probes |
| Export parity | 200 cached feature vectors; maximum score difference 2.23e-16 | Actual NumPy export versus refitted sklearn forest |
| Actual Pi policy replay | All 349 desktop decisions match, maximum score difference 0.0 | Same SHA-verified JPEGs and model, before installation |

The model was installed atomically and hot-reloaded on the Pi. Median inference
was 44.4 ms closed, 151.2 ms blocked and 158.7 ms clear; overall p95 was
161.2 ms. The existing service process, image hashes, settings, mode and capture
state were preserved. Five fresh live polls showed closed, clearance skipped,
no detector error and no pending music. The previous bundle remains backed up
for rollback. The desktop selected-model record refers to this verified install.
The direct-address dashboard at `http://192.168.1.47:8080/` showed the new model
and fresh live preview. The in-app browser failed to resolve `pi3-robot.local`
during review, while the direct-address tab stayed connected; use the LAN
address if hostname resolution fails. This did not require restarting the Pi.

The reserved future 120-case bank was not read. Darker lighting, a moved camera,
new vehicle geometry and small unfamiliar obstacles remain outside demonstrated
physical coverage. The live system is an advisory test setup.

## Local reports and reproduction

Open the desktop lab at `http://127.0.0.1:8766/`, then **Models & training**.
The selected pipeline exposes the full recorded replay, latest-night subset,
baseline comparison and actual Pi benchmark. Component reports retain CV,
lighting checks, thresholds and limitations. Images and weights remain in
ignored local folders; source and this report are versioned in the private repo.

Frozen manifest:
`data/training-night-v9-20261102T022628Z/manifest.json`, SHA-256
`962187b217db436313f982e7b7a38e9796403366e26f4aa0f319de3eb3ea6762`.
The frozen export is not replaced when later UI reviews change. A future train
must freeze a new export so its labels and checksums remain reproducible.

Training and audit use isolated Pillow 10.2.0, matching the Pi; the desktop/CAD
environment is unchanged. No new Pi dependencies or service restart are needed.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$manifest = 'data/training-night-v9-20261102T022628Z/manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --expected-pillow 10.2.0 --calibrate-view-gates --manifest $manifest --output data/models/NEW-DOOR
# Cache generation also preserves the rejected depth-14 experiment:
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest $manifest --output data/models/NEW-CACHE
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest $manifest --cache data/models/NEW-CACHE --output data/models/NEW-CLEARANCE --trees 80 --depth 18
.\.venv\Scripts\python.exe tools/build_door_first_model.py --door-model data/models/NEW-DOOR/door-model.json --clearance-model data/models/NEW-CLEARANCE/refit-all-model.json --output data/models/NEW-BUNDLE/active.json --enable-experimental-clearance
.\.venv\Scripts\python.exe ops/audit_reviewed_models.py --manifest $manifest --expected-pillow-version 10.2.0 --baseline data/models/door-first-v8/active.json --candidate data/models/NEW-BUNDLE/active.json --output data/audit/NEW-AUDIT
```

The cache-generating trainer can exit nonzero when its selected model fails;
that candidate must not be deployed. The deeper experiment verifies the cache
manifest/profile and recomputes every real source feature before using it.
Raw evidence is under `data/audit/night-v10/`; deployment evidence is under
`review/night-v10/`. Deployment uses the strict-checksum, on-Pi replay and
rollback procedure described in [the earlier update](RETRAINING_V7.md).
