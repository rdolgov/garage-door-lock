# Clear-scene stability update — November 1, 2026

The later, unchanged open-door scene exposed a calibration problem. Its blocked
vote score varied from about 0.027 to 0.090 across fresh camera frames. The old
clear cutoff was 0.0625, so small pixel changes crossed the decision boundary.
One blocked reading immediately reset the three-frame clear confirmation. The
result was repeated blocked/clear cues even though the doorway stayed clear.

The selected v14 bundle retains the v12 door head and the verified 80-tree
clearance weights, and changes the clear/blocked boundary to **0.10 / 0.100001**.
This is a calibration update, not a newly fitted forest. No warning delay,
temporal smoothing or permission latch was added. A blocked model reading still
warns immediately; clear still needs three fresh frames. Camera faults, unknown
door position and blank images retain their existing handling.

## Data and compared candidates

Five recent user-triggered snapshots were copied from the Pi and visually
reviewed as open-clear. A separate 24-frame burst contains 16 unchanged clear
views followed by eight frames of the door moving down. The moving frames are
not clear-path training examples. Clear snapshots are marked assistant-reviewed;
the eight moderate-confidence closing annotations remain **Needs review**.
Annotations preserve the user's scene description and all existing corrections.

The local catalog now has 378 images. The snapshot audit covers 370: the previous
349 plus 21 new clear images. The eight new closing frames are checked as an
ordered sequence, rather than scored as stationary clear/blocked images.

A fresh 80-tree/depth-18 refit used the five manual snapshots plus the prior
105 reviewed open images. All burst images and their hashes were excluded from
that fit. The automatic cross-validation objective chose a 0.03 cutoff: it
warned on **14/16** later clear burst frames and was rejected. Raising this
refit's cutoff helped that scene, but its held-event obstacle results were
worse than the retained forest. The selected retained-weight calibration has
no original held-event false clears at 0.10, versus one for that refit at 0.075.

The burst was used to select the final calibration, so it is consumed
development evidence even though it was never fitted. It is not a fresh,
independent physical validation session.

## Ordered replay and regressions

The new sequence tool runs the actual classifier and `DetectionManager`, once
per distinct supplied timestamp, without resetting state between images.

| Check | Previous v12 | Selected v14 |
| --- | --- | --- |
| False blocked results in 16 static clear frames | 4 | 0 |
| Clear results after three-frame startup confirmation | 7/14 | 14/14 |
| Published state changes after confirmation | 6 | 0 |
| Clear permission in eight closing frames | 0 | 0 |

The first two candidate frames remain unknown during normal startup
confirmation. Closing begins with permission withdrawn; one transitional frame
warns and the others remain unknown. The tool checks absence of clear
permission during motion, rather than pretending every moving frame has the
same stationary label.

All 370 snapshot audit cases match: 209 closed, 66 clear, 60 blocked and 35
unknown/transition. All 46 user-reviewed cases still match. Four blank/noise
checks remain unknown and skip clearance. Existing fitted photometric checks
at the new cutoff accept all 405 clear views and warn on all 540 blocked views.
The previously consumed 90-case bank still warns on all 58 obstacles and
accepts 11/16 clear cases; the 100-obstacle bank still warns on all 100.

Generalization remains limited. Reused whole-event clearance CV at 0.10 has
zero false clears among 60 original blocked images and accepts only 13/45
clear originals; its transformed cases have **5/540 false clears**, compared
with zero at the previous narrower cutoff. These fold models are different
from the deployed refit, but this is a material warning about unseen lighting
and obstacle appearances. No current recorded obstacle or deployed-model
photometric check was missed. This remains a fixed-camera advisory system with
no physical opener control. No reserved future 120-case bank was read.

## Artifacts and reproduction

Bundle: `data/models/door-first-stable-v14/active.json`.
Model ID: `garage-door-first-20261102T044052`.
SHA-256: `31a243c98fa54b4b73d80312e10fb640bba8dd9085d6f4f4e0f7963269ddd1a1`.

Calibrated clearance: `data/models/clearance-stable-v14/refit-all-model.json`,
SHA-256 `992e63abfea0b84891878d095f8ea13bbfaa13617ccd51e6d38c38169c0d02b6`.
The source forest is `clearance-night-v10-deep80`, SHA-256
`2f5564d97b426fd7e0de6088a925b6c1690765e721ec72f9494a7bf5cf7f6208`.
Its feature normalization and all tree arrays are unchanged. The door head is
`door-reviewed-v12-final`, SHA-256
`4cc97e503e3e2830b7fe084cee10a9b670e8af574c3ef232d5745e1a705bb46a`.

Private captures are under `data/recordings/clear-flicker-20261102T043415Z/`.
Frozen fit, snapshot-audit and full-catalog manifests are under
`data/training-flicker-v13-20261102T043754Z/`. Detailed static, temporal and
quality evidence is under `data/audit/stable-v14/`; deployment evidence is under
`review/clear-flicker/`. Current source and this report are versioned; private
images, weights and reports remain ignored by Git.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
# Reproduce the rejected refit in new output directories:
$fit = 'data/training-flicker-v13-20261102T043754Z/fit-manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest $fit --output data/models/NEW-CACHE --features-only
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest $fit --cache data/models/NEW-CACHE --output data/models/NEW-REFIT --trees 80 --depth 18
# Replay the selected existing bundle, preserving ordered state:
.\.venv\Scripts\python.exe ops/replay_scene_sequence.py --manifest data/audit/stable-v14/sequence-manifest.json --baseline data/models/door-first-reviewed-v12/active.json --candidate data/models/door-first-stable-v14/active.json --output data/audit/NEW-SEQUENCE-REPORT.json
```

The calibration is reproduced by copying the source clearance JSON, retaining
all learned arrays, setting `thresholds.clear_max=0.1` and
`thresholds.blocked_min=0.100001`, and recording source hash and calibration
provenance. Bundle it with the unchanged door head using
`tools/build_door_first_model.py`. Run the snapshot audit with
`audit-manifest.json`, quality probes and the ordered replay before using the
existing strict-checksum Pi deployment procedure.

## Installed verification

The Pi reproduced all 374 snapshot/quality decisions with **0.0 maximum score
difference**, then also executed the same ordered sequence tool:
14/14 clear after confirmation, zero subsequent state changes and zero clear
permissions across the eight closing frames. Both are reused-data replays.

The bundle was installed atomically and hot-reloaded without restarting the
service. All preservation checks passed, including original image hashes,
settings, mode, camera freshness and the service process. Five live polls showed
a closed door, clearance skipped and music silent. Median Pi inference was
43.9 ms closed, 149.2 ms blocked and 156.0 ms clear. Detection mode remains
active; the previous bundle is backed up for rollback.
