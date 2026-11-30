# Desktop spatial clearance experiment

The November 29 experiment tested whether a person at the outside keypad could be recognized separately from an obstruction in the door's path. All components run on saved pictures. They have no connection to the shutter.

| Component | Input | Evidence |
|---|---|---|
| Person location | Original portrait photo and two fixed camera landmarks | A pretrained Keypoint R-CNN estimates ankles. Each ankle is compared to a floor seam marked on a reference photo, at the ankle's own height. The check can abstain when the camera view changes or the feet are hard to locate. |
| Person silhouette | Original photo | A pretrained Mask R-CNN estimates a separate mask for each detected person. The path comparison may attribute exterior pixels only for a single pose and single silhouette with matching boxes. |
| Full-height change check | Original photo and two independently reviewed earlier empty views from the same opening | Floor, hatch, interior and near-camera change regions, registration, exposure, occluded fraction and a reason for the decision. |
| Trained obstruction map | Full portrait letterboxed to 192 × 320 | A MobileNetV3-Small encoder combines stride-8 and stride-16 features and image coordinates. A convolutional head emits a 40 × 24 map. The strongest three cells supply the image score. This score can respond to correlated background and shadows. |
| Combined decision | Confirmed position, existing obstruction veto, person location, path comparison and trained map | A desktop prediction with the reason and any fallback to the current model. Ordered replay also exercises the existing motion policy. |

## What the experiment established

Pose located the person outside on all four reported November 29 photos and found the feet on opposite sides during a photographed furniture crossing. Of two later openings containing an outside person, it confirmed one and abstained on the other. A change to the appearance of the upper camera landmark was sufficient to abstain.

The full-height change check flagged a darkened strip of floor near the person's feet. A version trained with whole-photo labels and run without the reference check cleared the four originals. It also newly cleared 33 of 48 simulated threshold boxes and all six long projecting rods. The primary combined candidate preserved obstacle warnings and added 25 false warnings in one earlier opening. A third head trained with 21 hand-located genuine obstructions from eight fitting events improved calibration loss. It continued to warn on the four originals. On all four, its three highest-scoring image cells touched the protected floor region. Excluding cells contained entirely in the outside person's silhouette changed zero final decisions. The Pi kept its existing release.

The local evidence is under `data/nightly-learning/20261129-spatial-clearance/`. The 3,789-input benchmark contains reused images and synthetic derivatives. A separate 12-photo replay covers later captures.

## Replaying the study

Use the desktop CUDA environment and the project Pillow 10.2.0 preprocessing. The camera template, images, approved reference pairs, per-image labels and weights reside in private local storage. Run from the repository root. Choose a new output path for each replay.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$python = 'data/ml-cuda-env/Scripts/python.exe'
& $python tools/spatial_clearance/replay_pose.py INPUTS.json POSES.jsonl
& $python tools/spatial_clearance/instances.py INPUTS.json INSTANCE-DIRECTORY
& $python tools/spatial_clearance/replay_path.py INPUTS.json PATH-RESULTS.json --references EMPTY-PAIRS.json --poses POSES.jsonl --instances INSTANCE-DIRECTORY/evidence.json
```

Each input row identifies its source `sha256`, `id`, `path`, `opening`, `registration` and timezone-aware `captured_at`. The path CLI accepts image paths relative to the manifest or absolute paths. Each element in the reference manifest's `pairs` contains two chronological `frames` with the same geometry and opening and `visually_verified_empty` set to true. An empty list of pairs is valid and causes abstention. A current model prediction does not establish that a reference is empty.

For model training, a fresh run directory needs a frozen `benchmark.json` and `experiment-plan.json` with the corresponding benchmark SHA-256. Rows distinguish fit, calibration, test and historical regression. The two head recipes use identical fit and calibration partitions. The follow-up region recipe also needs `region-fit.json` with manually reviewed positive boxes in source coordinates.

```powershell
& $python tools/spatial_clearance/localizer.py fit RUN bag
& $python tools/spatial_clearance/localizer.py fit RUN bag_and_shapes
& $python tools/spatial_clearance/localizer.py replay RUN bag
& $python tools/spatial_clearance/localizer.py replay RUN bag_and_shapes
& $python tools/spatial_clearance/regions.py RUN
```

The study selected the primary arm by event-balanced calibration loss and recorded it in `localizer-selection.json` before testing. `fusion.py` accepts an explicit arm or this locked selection. It reads cached per-hash pose/path results, active veto evidence and obstruction scores. Use `--poses POSES.jsonl` to supply a fresh pose replay. `audit.py` compares exactly one prediction for every frozen input and can replay the ordered closing and hatch sequences against the matched model reference.
## High-resolution doorway obstruction map

`train_path_map.py` trains a heatmap of obstruction evidence for this camera's
portrait view. It uses a frozen MobileNetV3-Small encoder with shallow and deep
features aligned to a 90 × 160 grid. The heatmap head scores local regions at
eight-pixel spacing in the original photo. A marked object region supervises
the location. Reviewed open photos without a marked region supply frame-level
labels. The current capture service estimates door position and motion separately.

Each training pair places the same rendered box either across the visually marked
floor seam or outside it. The paired loss compares the changed patch with its
unedited source under the same photometric transform. Annotated real obstacles,
including hazards above the floor, remain in the training objective. At inference,
the map covers the full camera view.

Run on the desktop with the CUDA training environment and Pi preprocessing library.
The manifest uses local JPEG paths and SHA-256 hashes, along with `event`,
`split`, and `expected`. Optional `box` supplies source-image coordinates
`[left, top, right, bottom]`. Only reviewed fitting Clear photos may supply a
`seam` as two `[x,y]` points for generating training pairs. The paired morning
evaluation lists each edited photo's `source_sha256` and keeps the entire parent
event outside fitting. Preserve all photograph groups when preparing a new split.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
.\data\ml-cuda-env\Scripts\python.exe tools/spatial_clearance/train_path_map.py MANIFEST NEW-RESULT-DIRECTORY
```

The output keeps the feature encoder, fitted heads, fit and calibration curves,
coordinates of each strongest score, paired regression results and local heatmap
contact sheets. `held-evening` reserves the latest real box opening for testing.
`included-evening` includes it in fitting and uses separate openings for testing.
The report separates direct map decisions from a policy that adds warnings to
the reference model only.
