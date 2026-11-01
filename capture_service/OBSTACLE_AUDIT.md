# Obstacle verification, 2026-11-01

The previous composite model failed obstacle verification. Its positive
clearance indications are disabled. Collection remains available. Nothing in
this project is connected to the garage opener.

This document describes the failed original and the temporary withholding
state. See [the subsequent retraining](RETRAINING_V5.md) for its replacement,
new measurements and remaining limitations.

## What was tested

The deployed model was replayed through the actual classifier and actual
`DetectionManager`, including its repeated-fresh-frame gate. Only the camera
and collection source were substituted with recorded JPEGs and timestamps.
Model scores and runtime decisions were not mocked.

A visual review froze 180 labels before comparing predictions: 125 confident
labels, 44 uncertain labels and 11 door-transition frames. Uncertain physical
depth was kept separate instead of treating every visible person as blocked.
Seventy-seven confident frames overlap the model's fitted data; these are
development checks, not independent accuracy estimates.

| Confident recorded cases | Result from the former model |
| --- | --- |
| 23 blocked frames | 20 warned; **3 falsely clear**, all bicycle frames |
| 22 clear frames | 21 clear; 1 false warning |
| 56 closed frames | 56 closed |
| 24 unrelated commissioning views | 24 unknown |
| 11 transition frames, evaluated separately | No clear decisions |

The frozen development simulation has 90 cases. Of 26 inserted obstacles,
**24 were falsely clear**. All 26 raw candidates were clear; the two warnings
came from the unfamiliar-view heuristic. Even large boxes and person silhouettes
were missed. The other 64 cases varied illumination: 49 expected results, eight
false warnings and seven silent abstentions.

Synthetic overlays test image sensitivity, with an assumed obstruction label.
They do not measure whether an object intersects the physical door's sweep.
A separate 100-case synthetic bank is frozen and remains unevaluated because
there is no viable new obstacle candidate to test blindly.

## Why it failed

The clearance model reduces the entire portrait image to 16 by 28 RGB samples
plus gradients and applies linear weights. It mainly learned the car's raised
hatch. New obstacles can leave that appearance and the global familiarity score
almost unchanged. Three repeated predictions only repeat this error; they do
not add missing obstacle recognition.

A trial local image-change guard caught all 23 recorded blocked frames and all
26 simulated obstacles. It also rejected seven of eight later clear frames and
all 16 transformed clear frames. It mostly warns on everything, so it is
**not integrated into runtime detection**. Its code is retained for reproducible
experiments, not as a claimed fix.

The separate door-position head was improved with normalized grayscale and
gradients. It passed the 64 illumination probes and 28 blur/combined-transform
probes used during development. That says nothing about obstacle clearance.

## Temporary runtime behavior after the failed audit

The installed model carries `clearance_enabled: false` and a reason. This
persists across mode changes and restarts. A matched independent closed-door
result may remain closed and silent. All other scenes remain unknown with
clearance disabled; neither happy nor danger detection music plays. Raw model
scores remain visible for diagnosis and must not be interpreted as permission
to close. The dashboard keeps the failure notice visible in Collection mode.

New models produced by `tools/train_scene_model.py` also start with clearance
disabled. Loading legacy artifacts without the flag preserves their historical
behavior for audit reproduction; it is not evidence that they passed this audit.

The disabled deployment was replayed over all 270 development cases. It gave
zero clear permissions and never marked an open case closed. This verifies
withholding, **not improved obstacle recognition**. It still cannot warn reliably
about individual obstacles.

## Reproduction and local evidence

Raw images, labels, model/reference features and detailed results remain in
ignored local directories because they contain private scene information.

```sh
python ops/audit_obstacle_model.py --model data/models/garage-composite-v3/active.json --output data/audit/REPLAY
```

Do not use `--evaluate-heldout` while tuning. Results for the frozen old model
are in `data/audit/baseline-v3-frozen/`, including `audit.json`,
`manual-audit.json` and the mismatch contact sheets. Reviewed labels are
`data/audit/manual-labels.json`. The model SHA-256 is
`b28fe7cf42dccbc2a91b63d6dc633d0d2d18b6c6161b134d25e8f00f479f6e23`.

The next perception work needs a calibrated view of the actual door sweep and
staged clear/blocked examples across independent events and lighting. Separate
days or events must be reserved for evaluation. More frames from the same hatch
cycle alone will not establish general obstacle detection.

To reproduce the disabled door-position artifact without altering the old
model used by the baseline audit:

```sh
python tools/build_door_position_only.py --scene-model data/models/garage-composite-v3/active.json --door-model data/models/door-state-v2/door-model.json --output data/models/NEW-REVIEW/active.json
```

The builder preserves the old scene weights for diagnosis, replaces only the
door head and embeds the failed-verification reason. It does not improve or
approve clearance perception.
