# Saved-review model update

The v8 bundle uses the desktop review labels saved on November 1, 2026,
including 44 user reviews and four recent closed-door dusk captures. The
frozen export contains 329 unique images: 203 closed, 91 open, 11 transitioning,
and 24 unrelated commissioning views. Current saved labels override the older
assistant annotations; notes and original annotation sources remain preserved.

The independent door-position head fits all 294 reviewed open/closed images.
Fitting gives equal mass to each class and each event within that class; 135
near-duplicate closed frames cannot outweigh the four-image dusk group. A
small diverse reference set fits the existing Pi runtime. Closed or unconfirmed
door position skips clearance entirely.

The clearance head fits only the 91 open-door images: 33 clear and 58 blocked.
It uses the existing spatial HOG/grayscale features with an 80-tree, depth-14
forest and clear/blocked thresholds of 0.05/0.5. Closed images are never labeled
clear-path examples. Both components retain the existing runtime schemas; model
installation does not require a service restart or new Pi dependencies.

## Results and their limits

| Evidence | Result | Interpretation |
| --- | --- | --- |
| Current 329-frame policy replay | 203 closed, 33 clear, 58 blocked and 35 unknown/transition all matched | Includes fitting data |
| 44 user-reviewed frames | All 9 clear and 35 blocked matched; baseline missed 11 blocked frames | Corrected fitting/replay cases |
| Four dusk captures | All closed; clearance not evaluated | One correlated static scene |
| Door held-event development | 293/294 raw classifications matched | Used to select configuration |
| Door lighting/blur checks | 341/344 matched; three open views became uncertain | Consumed development transforms |
| Clearance held-event originals | 1/58 false clear; only 9/33 clear accepted, seven warnings and 17 uncertain | Limited generalization |
| Clearance held-event transforms | 3/522 blocked views falsely clear | Development limitation; not hidden by refit scores |
| Clearance refit transforms | All 297 clear and 522 blocked matched | Source images were fitted |
| Consumed 90-case simulation | 58/58 blocked warned; 9/16 clear accepted, seven warnings | Historical regression, assumed obstacle depth |
| Consumed 100-obstacle bank | 100/100 blocked warned | Historical regression, not fresh validation |

The new bundle improves the recorded user-review cases. This is not an
independent demonstration that arbitrary new objects or nighttime scenes will
be recognized. The reserved future 120-case protocol was not generated or read.
No garage opener control or wiring is enabled.

## Reproduction and deployment

Private captures, manifests, weights and reports remain in ignored `data/` and
`review/` folders. Source, tests, and this procedure are versioned.

Training and audit use Pillow 10.2.0, matching the Pi's existing installation.
The earlier Pillow 13 candidate produced different bilinear-resized threshold
pixels; its 329 decisions matched on the Pi, but exact-score preflight correctly
stopped installation. With the matching profile, probe features agreed to
floating-point precision. The earlier candidate and failed preflight are retained
locally. The normal desktop/CAD Python environment was not downgraded.

```powershell
uv pip install --python .venv\Scripts\python.exe --target data/pi-preprocessing --no-deps Pillow==10.2.0
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --expected-pillow 10.2.0 --manifest data/training-reviewed-v7-20261102T004311Z/manifest.json --output data/models/NEW-DOOR
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest data/training-reviewed-v7-20261102T004311Z/manifest.json --output data/models/NEW-CLEARANCE
.\.venv\Scripts\python.exe tools/build_door_first_model.py --door-model data/models/NEW-DOOR/door-model.json --clearance-model data/models/NEW-CLEARANCE/refit-all-model.json --output data/models/NEW-BUNDLE/active.json --enable-experimental-clearance
.\.venv\Scripts\python.exe ops/audit_reviewed_models.py --expected-pillow-version 10.2.0 --candidate data/models/NEW-BUNDLE/active.json --output data/audit/NEW-AUDIT
```

`ops/deploy_reviewed_model.py` requires a matching passed audit and a
SHA-verified desktop-policy replay manifest. It verifies saved SSH host keys,
prompts for credentials without saving them, and replays the actual classifier
and detection policy on the Pi before installation. The old model is backed
up, installation uses the existing atomic installer, and the service hot-reloads
the bundle. Post-install checks retain settings, mode, sessions, original image
hashes, service process and live-camera operation. A failed post-install check
restores the previous model. The desktop dashboard's selected model comes from
the verified local deployment record, rather than a fixed version name.

The deployed bundle is `garage-door-first-20261102T010127`, SHA-256
`bc84a59330489ec8ce5eae05f39963ccb7d01f3213f9b68332ba520a82367c2c`.
Its actual Pi replay matched all 329 desktop decisions with zero score
difference. Median inference was 44.6 ms for closed frames and 150–156.6 ms for
open frames. Post-install checks preserved every existing image, capture
settings and mode, and the service process. Live closed-door checks skipped
clearance inference and kept music silent.

## Preview repair

The outage investigation found a healthy service and fresh camera frames while
the browser repeatedly stalled awaiting a detached image's `decode()` promise.
Preview readiness now uses native load/error events installed before assigning
the image source. Timeout, cancellation, and load failure are distinct; late
events cannot replace a newer frame, abandoned blob URLs are released, and
preview failures do not disable camera controls or claim the Pi is offline.

The JavaScript fix was installed atomically with a backup of the old asset.
The service process and camera continued running. The user confirmed all three
speaker-test beeps. Detection music remains a cue on state changes; a stable
blocked state does not play continuously.
