# Spatial clearance retraining

The clearance component described here is retained in the newer
[door-first two-model pipeline](DOOR_FIRST.md). Its learned weights are unchanged;
the legacy global head is removed from that newer bundle.

The failed 16 by 28 full-scene model was not improved merely by running the
same fitting procedure longer. A new local-feature model was trained on reviewed
clear/blocked examples, including the bicycle and person failures. The original
failed-model artifacts and audit remain unchanged for comparison.

## Data and fitting

The initial event split used 23 open-door training frames (14 clear, nine
blocked), and 15 validation frames from separate hatch cycles (six clear,
nine blocked). Entire bicycle and reported-person events were kept out of the
initial fit: five blocked and three clear challenge frames. Uncertain physical
depth and door transitions were excluded from binary fitting.

Training included controlled illumination/JPEG changes and generated boxes,
bars, person silhouettes and wheels. These are assumed-depth synthetic examples,
not measurements of collision with the real door. Derivatives inherit their
source event partition. A generator placement error was corrected during source
review; both first-run and corrected reports are retained. Corrected challenge
results are development checks because the initial challenge had been inspected.

The fixed search compared three regularized linear fits and two small forests.
Only training and validation selected settings. The selected model uses 80
trees with maximum depth six, and 6,076 normalized grayscale/gradient features
from three higher-resolution regions. Its ~249 KB JSON head runs with existing
NumPy and Pillow on the Pi; it needs no PyTorch or scikit-learn at runtime.

After those development checks, a separately named final model was refit on
all 46 reviewed strict open-door frames (23 clear, 23 blocked), with 874 examples
including augmentation. Refit replay is explicitly in-sample.

## Results and limits

| Evaluation | Result |
| --- | --- |
| First event-separated challenge before correction | Four of five blocked warned; one unknown. Two of three clear accepted; one unknown. No false clear. |
| Corrected, reused development challenge | All eight correct; not an independent test |
| Final refit, recorded strict open frames | 23 blocked and 23 clear correct in-sample |
| Original 26 synthetic obstacles, actual detection policy | 26 warned, zero false clear |
| Previously untouched frozen 100-obstacle bank | 100 raw blocked and 100 policy warnings, zero false clear |
| 16 transformed clear scenes | 11 clear, five unnecessary warnings |
| Recorded 11 door transitions | All unknown, zero clear decisions |

The frozen 100-case bank was evaluated only after freezing the selected final
weights and thresholds. It varies synthetic obstacles on the same scene; it
does not establish real-world generalization across days, cars or viewpoints.
The clear-scene false warnings include shadows and very low-resolution inputs.
These limitations remain visible rather than reporting obstacle recall alone.

A second candidate used frozen pretrained MobileNet features and a trained
linear head. It handled the small real bicycle/person challenge, but falsely
cleared three thin bars in development simulation. It remains offline. Neither
candidate was combined or tuned using the frozen 100-case results.

The Pi's first 46-frame benchmark retained every class decision, at roughly
103 ms median and 114 ms p95 for the local head. Its numeric scores differed
from desktop by up to 0.024; exact numeric parity failed and is retained in the
report. The difference was localized to one-gray-level changes in resized
threshold-region pixels, changing two tree votes in the inspected case. It was
not a different JPEG or model. A subsequent 190-case actual Pi policy replay
matched every desktop decision: 158 blocked warnings, 16 closed, 11 clear and
five clear-scene warnings. Full inference measured 205 ms median and 211 ms p95.
The maximum score difference across that replay was 0.0473, with no decision
changes. Exact numeric parity remains a failed diagnostic; policy agreement and
decision margins are recorded separately. Scores are not calibrated safety
probabilities.

## Runtime and reproduction

The spatial head is embedded in the existing scene-model JSON under
`clearance_model`. It overrides the old global clearance vote; the old weights
remain only for compatibility and diagnostics. An independent validated door
head is required. Closed remains silent; stale/corrupt/rotated frames remain
unknown. Open but uncertain clearance produces a possible-obstruction warning.
Three fresh clear frames are still required for the happy cue. No door-control
or GPIO code was introduced.

```sh
python tools/train_spatial_clearance.py --output data/models/NEW-SPATIAL --refit-all
python tools/build_spatial_scene_model.py --base-model data/models/door-position-only-v4/active.json --clearance-model data/models/NEW-SPATIAL/refit-all-model.json --output data/models/NEW-COMPOSITE/evaluation.json --enable-experimental-clearance
```

Training/evaluation frames, features, weights and detailed reports remain local
and ignored by Git. Relevant artifacts are `data/models/spatial-v2/`,
`data/audit/spatial-v5-frozen/`, and `review/obstacle-audit/`. The frozen event
manifest is `data/training-v5/split-manifest.json`. The final spatial-head SHA is
`249a57815f7a45e6e534e33146c14fe845e13e6f3104d00cb854ea0184ea82af`;
the composite evaluated on the frozen bank is
`3334fe34d471a8748f5dfa2c33c85e7b2624a83b9be9dd56de4e975e812518da`.

An enabled experimental model does not make this a verified door interlock.
Independent staged events and a measured view of the actual door sweep are
still needed before considering a physical control connection.
