# MobileNet hybrid clearance, v26

This update adds **MobileNetV3-Small to open-door clearance**, retaining the
existing independent door-position head. A standalone CNN did not qualify:
several trials missed small obstructions or rejected too many clear views.
The selected hybrid combines learned visual context with higher-resolution edge
evidence. This is an advisory camera system; there is no opener connection.

## What runs

1. The existing v19 normalized grayscale/gradient logistic-regression door head
   checks its fixed ROI, supported view references and explicit uniform-image
   quality guard. It returns Closed, confirmed Open or Unknown. It is unchanged
   from the previously deployed v24 bundle.
2. Only confirmed Open runs the new clearance backend. A fine-tuned ImageNet
   MobileNetV3-Small encoder processes three letterboxed views at 192 × 320:
   the full portrait image, the lower doorway and the hatch region. There is no
   center crop that could discard the edge of an obstruction.
3. Spatial mean/max features over a 2 × 2 grid produce 13,824 CNN values.
   Together with 6,076 detailed HOG/grayscale values, they feed a 128-tree,
   depth-24 ExtraTrees classifier.
4. A separate edge-only forest can veto Clear. Both branches must accept a
   scene before it can be Clear. The veto cannot grant Clear on its own.
5. Existing fresh-frame confirmation, stale-frame rejection and audio behavior
   remain in effect. Blocked retains its warning; Unknown speaks once and stays
   quiet. Closed skips clearance and stays quiet.

This design addresses two observed weaknesses: the old edge model was sensitive
to lighting, while CNN classifiers could overlook small obstructions after
downsampling. The hybrid retains edge detail and adds learned context. Its
normalized evidence score is **not a calibrated probability of safety**.

The frozen raw fusion cutoff is 0.6400488362420564 and the edge veto cutoff is
0.4. The public normalized boundaries are 0.5 / 0.500001. These values are part
of the audited model, not user-facing confidence percentages.

## Data and experiment ledger

The frozen catalog contains 400 reviewed sources: 226 Closed, 55 Open/clear,
84 Open/blocked and 35 Transition/Unknown. Human corrections are preserved.
An additional hourly Closed image was visually reviewed before freezing.
Old landscape frames are retained for geometry rejection, not silently rotated
into training. The reserved future 120-case bank was not opened.

The initial event-separated experiment used 82 Open fitting originals, 18
calibration originals and 39 evaluation originals. Adjacent captures and their
derivatives stayed together. The evaluation events were inspected during model
development, so they are consumed development evidence, not a blind test.

| Trial | Result and decision |
|---|---|
| CNN clearance A/B, two detail views | Missed small/closing-door obstructions; rejected. |
| CNN clearance C, full context and synthetic interventions | Fine-tuned encoder selected at epoch 9, after one fine-tuning epoch. Standalone classifier missed 10/158 consumed obstacle-bank cases; classifier rejected, encoder retained. |
| CNN clearance D2, auxiliary negatives | Warned on the 15 event-held conditional obstacle originals, but accepted only 1/10 calibration Clear views and missed 6/158 bank obstacles; rejected. The first D run stopped before training because of a missing import, then D2 reran with the fix. |
| CNN door A/B/C | False Closed/transitional decisions or excessive rejection of known Closed views; rejected. Existing door-position head retained. |
| CNN/HOG fusion, automatic boundary | Rejected all calibration Clear scenes; boundary unsuitable. |
| Calibrated fusion | Better Clear coverage, but missed 4/158 consumed bank obstacles; rejected without veto. |
| Fusion plus independent edge veto | All 158 consumed bank obstacles warned, with useful Clear coverage; selected recipe. |
| v26 final refit | Same encoder and frozen boundaries; forests refitted on all 139 reviewed Open originals. All final-original checks are fitting regression. |

For a matched-data comparison, an edge-only baseline and the guarded prototype
were fitted on the same 82 originals. Both accepted 22/24 event-held Clear views
and warned on all 15/15 conditional obstacle views. Calibration Clear coverage
was 5/10 for edges and 6/10 for the hybrid. This comparison separates the model
change from the benefit of adding corrected labels; it does not establish
independent physical accuracy.

The encoder was trained with exposure, gamma, contrast, color, shadow and noise
variation. The final fusion forest used 2,432 examples derived from 139 sources,
including photometric variations and assumed 2D bar/box interventions. Synthetic
interventions are development probes, not measured objects in the closing plane.
The final refit reuses original calibration/evaluation sources; the old split
names in frozen reports describe the prototype partitions, not final holdouts.
The later Closed hourly block remained outside fitting.

## Final desktop evidence

| Check | Previous v24 | Selected v26 |
|---|---:|---:|
| Reviewed Clear originals accepted | 55/55 | 55/55 |
| Reviewed Closed originals recognized | 226/226 | 226/226 |
| Reviewed Blocked originals falsely Clear | 16/84 | 0/84 |
| Reviewed Blocked originals warned / Unknown | 61 / 7 | 77 / 7 |
| Clear lighting variants warned | 262/495 | 172/495 |
| Blocked lighting variants falsely Clear | 52/756 | 0/756 |
| Consumed bank obstacles warned | 158/158 | 158/158 |
| Consumed bank Clear views accepted | 9/16 | 13/16 |

The lighting grid has nine variants per reviewed Open original and evaluates
clearance conditionally, independent of door gating. False warnings decreased
by 34.4%, but **172/495 Clear lighting variants still warn**. These transformations
and older banks were used during development. They are correlated, consumed
regressions, not hundreds of independent real-world trials. The previous model
also predates some corrected Blocked labels; the matched-data prototype above
is the fairer architecture comparison.

Seven partly closing-door sources labeled Open/blocked still return Unknown
because the unchanged door head cannot confirm Open. These labels were not
changed. The release permits only this identical baseline door abstention:
same door payload, same hash-verified baseline and image, Unknown at door position,
clearance not evaluated, and no Clear permission. A new abstention, a clearance
runtime failure, false Closed or false Clear fails the release audit. These seven
cases are not counted as audible Blocked detections.

The consumed ordered sequence retains Clear on all 14 frames after confirmation,
with zero subsequent state changes and no Clear permission on eight closing
frames. Four blank/noise probes are rejected. More future-session validation is
needed, particularly small obstructions, changed camera aim and unfamiliar light.

## Pi runtime and release checks

The Pi uses CPU ONNX Runtime 1.22.1 from a SHA-verified official PyPI aarch64
wheel, isolated inside the versioned service release. System NumPy 1.26.4 and
Pillow 10.2.0 remain unchanged. Two inference threads and disabled thread spinning
limit contention with the WebUI and camera. PyTorch and scikit-learn are desktop
training dependencies; neither runs on the Pi.

The guarded prototype measured approximately 0.67–0.73 seconds for an Open frame,
44 ms for Closed, and 116 MiB peak process RSS. The WebUI's slowest sampled
response during that benchmark was 300 ms and the camera remained healthy.
The final release passed all **404/404 actual-Pi replay decisions** with maximum
score difference 0. Its median Open/clear inference was 688 ms, Open/blocked
651 ms, Closed 45 ms; overall p95 was 691 ms and maximum 749 ms. It was installed
atomically and hot-reloaded without restarting the service. Five live checks
confirmed fresh Closed frames and skipped clearance. Settings, images, capture
mode and boot enablement were preserved. Full evidence is in the deployment
receipt and desktop Models page. The installer requires matching
desktop decisions and scores before atomic replacement and checks camera,
settings, saved images, boot enablement and service health afterward. Rollback
data is retained. The install does not connect GPIO or operate the door.

## Reproduction and local artifacts

- `tools/prepare_mobilenet_dataset.py`: freeze authoritative reviewed labels and
  event partitions; never replace labels with detector predictions.
- `tools/train_mobilenet.py`: CPU transfer learning, augmentation and ONNX export.
- `tools/train_mobilenet_fusion.py`: spatial encoder plus detailed edge forest.
- `tools/calibrate_mobilenet_fusion.py`, `tools/add_mobilenet_veto.py`: recorded
  boundary selection and one-way veto composition.
- `tools/audit_mobilenet.py`, `ops/audit_mobilenet_release.py`: paired comparisons,
  quality/sequence/regression gates and immutable replay manifest.
- `ops/benchmark_mobilenet_pi.py`, `ops/install_mobilenet_runtime.py`,
  `ops/deploy_reviewed_model.py`: isolated benchmark, runtime release and verified
  model-only deployment.
- `ops/publish_mobilenet_report.py`: hash-check successful receipts and publish
  curated evidence to the local Models page without changing labels or hardware.

Desktop training uses `requirements-embedding-training.txt` in an isolated
environment. Set `PYTHONPATH` to `data/pi-preprocessing` for Pillow 10.2.0 during
feature extraction and audits. Training used CPU PyTorch 2.15.0, torchvision
0.29.2, ONNX 1.23.2 and desktop ONNX Runtime 1.31.1. Pi replay checks exported
results against its actual 1.22.1 runtime.

Detailed local, ignored evidence:

- `data/training-mobilenet-v25/`: immutable exports, event splits and refit manifests.
- `data/models/mobilenet-*-v25*/`: rejected trials and selected encoder weights.
- `data/models/door-first-mobilenet-v26/active.json`: selected bundle.
- `data/audit/mobilenet-v25/paired-guarded-comparison.json`: matched-fit experiment.
- `data/audit/mobilenet-v26/`: final comparison, sequence and release audit.
- `review/mobilenet-v25/`: Pi benchmarks, runtime-install and model-deploy receipts.
- `data/models/deployment.json`: last verified deployment identity and checksum.

Photos, labels, model bytes and detailed reports stay local. Source and this
experiment record are kept in the private repository. Open **Models** in the
desktop review UI for outcomes and case review.
