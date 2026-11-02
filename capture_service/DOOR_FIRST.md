# Door first, then clear path

The live bundle now contains exactly two independently fitted models. It has no
legacy global scene model or unused global scene weights.

```mermaid
flowchart TD
  A[Fresh camera frame] --> B[Door-position model]
  B -->|Closed| C[Silent; skip clearance]
  B -->|Uncertain| D[Unknown; skip clearance]
  B -->|Confirmed open| E[Clear / not-clear model]
  E -->|Three fresh clear results| F[Appears clear; happy cue]
  E -->|Blocked or unconfirmed| G[Clearance not confirmed; warning cue]
```

Closed and uncertain door positions return before the clear-path model is
called. The WebUI shows that the clear-path check was skipped, rather than
displaying a clearance score for a closed door. Old model formats remain
readable for audit reproduction, but the new live bundle uses schema 2.

## Clear-only experiments

Two additional candidates learned only reviewed CLEAR scenes. Neither used
obstacle labels for fitting, normalization, reference banks or thresholds.
Their initial fitting/calibration partition was 14 clear fitting frames and
six clear frames from separate validation events. All obstacle outcomes below
are post-freeze development checks, not training accuracy or new blind tests.

| Candidate | Clear-scene behavior | Obstacle behavior |
| --- | --- | --- |
| Spatial one-class RBF, strict threshold | Rejected 12 of 23 reviewed clear views | Rejected all 23 reviewed blocked views |
| Same RBF, threshold widened by a fixed positive-coverage rule | Accepted 21 of 23 reviewed clear views | Falsely cleared three tiny boxes and a thin silver bar in prior simulation |
| Clear-only pretrained patch references | Rejected all three later challenge clear views and 15 of 16 transformed clear views | Rejected the reviewed and prior simulated obstacles |

The strict versions largely warn on everything unfamiliar. Widening the RBF
acceptance range reduces false warnings, but also admits some small obstacles.
These candidates are retained offline; their zero false-clear counts must not
be presented without their false-warning counts.

The selected second-stage model therefore remains the better-tested binary
clear/not-clear spatial model. It learns clear scenes alongside known non-clear
examples, rather than trying to name individual object types. Its weights and
thresholds are unchanged from v5. Existing recorded/synthetic regression results
are unchanged, including five warnings on 16 transformed clear scenes. A new
balanced 120-case protocol is reserved for future candidates; no images from
that bank were generated or inspected in this update.

## Unknown and failed checks

An uncertain door position never permits a clear result. A clear-only anomaly
means the scene does not match learned clear views; it does not prove that a
physical object is present. A failed clearance backend retains the valid door
position while withholding clearance. Corrupt, rotated or stale frames cannot
retain a previous clear result. Closed and unknown states cancel clearance
music. No opener wiring or physical control was added.

## Reproduction and local evidence

```sh
python tools/build_door_first_model.py --door-model data/models/door-state-v2/door-model.json --clearance-model data/models/spatial-v2/refit-all-model.json --output data/models/NEW-CASCADE/evaluation.json --enable-experimental-clearance
python tools/train_clear_scene.py --output data/models/NEW-CLEAR-SPATIAL
data/ml-env/Scripts/python.exe tools/train_clear_embedding.py --output data/models/NEW-CLEAR-EMBEDDING
python tools/validate_clear_only_protocol.py
```

The semantic experiment uses the optional isolated desktop dependencies; it
does not add dependencies to the Pi. Raw captures, learned reference features,
weights and reports remain in ignored local directories:

- `data/models/door-first-v6/` and `data/audit/door-first-v6/` for the cascade.
- `data/models/clear-scene-v1/`, `clear-scene-v2/` and `clear-embedding-v1/` for the
  offline positive-only trials.
- `data/training-clear-only-v1/` for the frozen positive-only protocol.
- `review/obstacle-audit/` for installed-service verification.

The two-stage bundle SHA is
`7ec0124d46056124e0dc9edef2c4d367d5c5f3d772efed7a264e58334d573b3c`.
The two trained components retain their independent identities/checksums in
bundle metadata. The bundle is atomically installed as one file so a restart
cannot load mismatched component versions.

The Pi replay matched all 190 prior desktop decisions. Median model time was
44 ms on closed-door frames and 148–149 ms on open-door frames, versus about
205 ms overall for the previous wrapper. All 16 closed replay cases skipped
clearance. These are regression and timing checks, not new independent accuracy
estimates. The source suite passed 213 Python and 27 WebUI/recovery tests.
