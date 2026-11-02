# Completed-review update — November 1, 2026

This records the previous v12 bundle. The current
[stability update](STABILITY_V14.md) retains its door head and calibrates the
clearance cutoff after observing clear-scene flicker.

This update incorporates the final two user reviews: both nearly black images
show a closed door. All 349 images now have saved reviews. The frozen export
contains 209 closed, 45 open-clear, 60 open-blocked, 11 transitions and 24
unrelated/unknown views. The user-reviewed subset has 46 images: two closed,
nine clear and 35 blocked. Historical imported labels remain provenance; current
saved fields determine fitting and replay truth.

## What was retrained

The door-position head was refitted on all 314 reviewed open/closed images.
The 105 reviewed open images, labels, event IDs and image hashes are unchanged
from the previous night update. Their canonical subset digest is
`05369ff5c478f4b911465268ffe3e4f56701b739eb3d07289637c3164ca2b69d`.
The verified 80-tree clearance head is therefore reused byte-for-byte, rather
than presented as a newly trained component. The complete two-stage policy was
replayed against the new labels.

The model first identifies door position. A confirmed open view invokes the
clear/blocked head; closed and unknown skip that work. Existing temporal
confirmation, audio settings and state-change melodies are retained. No physical
garage-door control or GPIO is enabled.

## Candidate selection and checks

| Candidate | Recorded result | Decision |
| --- | --- | --- |
| Default held-event-loss selection, C=0.01 | Two closed and seven open images uncertain at the existing 0.95 confidence floor | Reject |
| Explicit C=1.0, recorded-view calibration | All 314 fitting images and 35 rejection views match, but uniform black/white/gray frames incorrectly closed | Reject |
| C=1.0 with explicit blank/noise rejection calibration | All 314 fitting images, 35 rejection views, four quality probes and 424 lighting/blur derivatives match | Select |

The confidence floor remains 0.95. Calibration can only shrink reference RMS
cutoffs while retaining supported fitting/photometric positives. The final
cutoffs are 0.3312302452120151 closed and 0.8969709104525198 open. Deterministic
black, white, gray and seeded-noise JPEGs are explicit consumed calibration
inputs, recorded with their hashes. They are not independent validation images.
The existing runtime schema and Pi preprocessing remain unchanged.

Full desktop policy replay matches all 349 saved labels: 209 closed, 45 clear,
60 blocked and 35 unknown/transition. All 46 user-reviewed cases match. The
latest night batch now gives six closed, 12 clear and two blocked, with zero
unknown results on those 20 recorded images. All closed/unknown heads skip
clearance. Four additional quality probes remain unknown through the actual
detection manager and never invoke clearance.

The previously consumed synthetic regressions are unchanged: the 90-case bank
warns on all 58 obstacles, accepts 11/16 clear scenes and recognizes all 16
closed scenes; the 100-obstacle bank warns on all 100.

These are reused-data checks. Door leave-event-out raw classification is
311/314: the two dark closed frames become open when their entire appearance
group is withheld, and one withheld open frame becomes closed. C=1 was chosen
to satisfy fitting/rejection coverage, not because it minimized held-event
loss. New lighting generalization is still limited. The unchanged clearance
head's held-event development accepts only 8/45 clear images and warns on the
other 37, with no misses among 60 blocked originals. See the
[nighttime experiments](RETRAINING_NIGHT.md) for full clearance results and
their shared-session and assumed-depth limitations. No reserved future
120-case bank was read.

## Final artifacts and reproduction

Bundle: `data/models/door-first-reviewed-v12/active.json`.
Model ID: `garage-door-first-20261102T030617`.
SHA-256: `adbe779a2f71db5c79c211f8f7c3c8623dbcf844901d8e521073ed3cc759bc43`.
Size: 1,373,788 bytes.

Door: `data/models/door-reviewed-v12-final/door-model.json`, SHA-256
`4cc97e503e3e2830b7fe084cee10a9b670e8af574c3ef232d5745e1a705bb46a`.
Clearance: `data/models/clearance-night-v10-deep80/refit-all-model.json`, SHA-256
`2f5564d97b426fd7e0de6088a925b6c1690765e721ec72f9494a7bf5cf7f6208`.

Frozen manifest: `data/training-reviewed-v12-20261102T030403Z/manifest.json`,
SHA-256 `2359a9605f3944c5a688266c0ed090964b47dff34413243bb805f3abd730734d`.
All source JPEG hashes were checked, and the live review export was unchanged
between freezing and deployment preparation. Images, labels, weights and
detailed reports remain in ignored local data folders.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$manifest = 'data/training-reviewed-v12-20261102T030403Z/manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --expected-pillow 10.2.0 --calibrate-view-gates --quality-rejection-probes --regularization-C 1 --manifest $manifest --output data/models/NEW-DOOR
.\.venv\Scripts\python.exe tools/build_door_first_model.py --door-model data/models/NEW-DOOR/door-model.json --clearance-model data/models/clearance-night-v10-deep80/refit-all-model.json --output data/models/NEW-BUNDLE/active.json --enable-experimental-clearance
.\.venv\Scripts\python.exe ops/audit_reviewed_models.py --manifest $manifest --expected-pillow-version 10.2.0 --baseline data/models/door-first-night-v10/active.json --candidate data/models/NEW-BUNDLE/active.json --output data/audit/NEW-AUDIT
```

Desktop audit evidence is under `data/audit/reviewed-v12/`; actual Pi replay,
rollback backup and live checks are under `review/reviewed-v12/`. The selected
model and current-label evidence are available in **Models & training** at
`http://192.168.1.54:8766/` or the desktop loopback address.

## Verified deployment

Before installation, the actual Pi runtime reproduced all **353/353** desktop
decisions (349 recorded images plus four quality probes), with maximum score
difference **0.0**. Median inference was 44.2 ms closed, 149.3 ms blocked and
156.6 ms clear; overall p95 was 158.1 ms. These are replays of reused data.

Installation was atomic and the service hot-reloaded the bundle without a
restart. Checks preserved the service process, settings, capture state, mode
and every original image hash. Five fresh live polls showed closed, no detector
error, clearance skipped and music silent. Detection mode remains active for
later testing at `http://192.168.1.47:8080/`. The previous bundle is backed up
for rollback, and the desktop selected-model record points to this verified
deployment.
