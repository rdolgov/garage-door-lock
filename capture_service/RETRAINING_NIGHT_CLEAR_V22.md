# Night snapshot false-warning correction — November 2, 2026

The three new manual snapshots at **17:55:07, 17:55:10 and 17:55:13 Pacific**
show an open door and the parked car with its hatch shut. The tail lights are on
in two views and off in the third. The user confirmed the doorway is Clear, and
the assistant inspected all three full JPEGs. V19 reported Blocked on all three,
with blocked scores 0.38582, 0.23799 and 0.31178 respectively. The live pre-fit
assessment was also Blocked, about 0.3241.

All three images are now labeled Open/clear in the desktop dataset. Human
corrections were preserved. They share one appearance event, so adjacent photos
and all their transformations stay together during event checks. The sync also
copied eight hourly images, which remain unreviewed. The frozen catalog contains
399 images: 382 reviewed, nine unreviewed and eight needing review, including
46 saved user reviews.

## Selected and deployed model

**V24** is the selected bundle: `data/models/door-first-recent-v24/active.json`.
Model ID: `garage-door-first-20261103T020508`.
SHA-256: `7dc1a92a38b20c6e934b94061ae3eb366125bb593647416ae8a00fb15a350e9d`.
The v23 trial was built in the same second; folder and checksum distinguish it.

The v19 door-position head and its reference bank remain unchanged. Clearance is
refitted on **115 real Open sources**, comprising 55 Clear and 60 Blocked images,
using 128 ExtraTrees, maximum depth 24, minimum leaf size 1 and max-features 0.5.
Fitting has 2,355 examples including mild photometric variants and assumed-depth
synthetic occlusions. Events/classes have balanced weight. Preprocessing remains
the Pi-compatible Pillow 10.2.0 profile.

The accepted boundary is **0.03 / 0.030001**. The automatic 0.02 cutoff reduced
held-event Clear coverage. Paired calibration selects the smallest existing
fitting-admissible cutoff with no newly missed original obstacles and no reduction
in held-event Clear coverage. This preserves the learned arrays; it does not
blindly copy v19's 0.0625 cutoff into different weights.

Clearance component SHA-256:
`8c9a0919702ec644c8dc4c0c6457a15608bbc43579f99726181ebd2b121cfb12`.
The authoritative value is also stored in the bundle's `training.clearance_sha256`.

## Evidence and remaining limits

| Check | V19 | Selected V24 |
| --- | --- | --- |
| Three new original Clear snapshots accepted | 0/3 | 3/3 |
| Full reviewed snapshot matches | 379/382 | 382/382 |
| Original recorded obstacles warned | 60/60 | 60/60 |
| New snapshots plus their mild variants | Not used as a fitting regression | 27/27 Clear |
| Fitting Clear photometric examples accepted | Different prior fitting set | 495/495 |
| Fitting Blocked photometric examples warned | Different prior fitting set | 540/540 |
| Paired held-event original obstacle misses | 0/60 | 0/60 |
| Paired held-event original Clear accepted | 9/55 | 9/55 |
| Night sequence Clear after confirmation | 14/14 | 14/14 |
| Night sequence subsequent state flips | 0 | 0 |
| Closing frames retaining Clear permission | 0/8 | 0/8 |
| Consumed obstacle banks warned | 58/58 + 100/100 | 58/58 + 100/100 |
| Consumed 90-case bank Clear accepted | 10/16 | 9/16 |
| Wider lighting-grid Clear accepted | 234/495 | 206/495 |
| Wider lighting-grid obstacles warned | 540/540 | 540/540 |

The paired check recomputes the accepted training recipe from its original
verified fitting cache, excluding the same current events as the candidate.
It aligns renamed/merged review events and compares missed obstacle IDs, not
only totals. The candidate's ordinary transformed CV has 1/540 obstacle variants
falsely Clear; this is not an independent physical test.

This is a **targeted correction**, not a uniform lighting improvement. The wider
clearance-only stress grid still warns on 289/495 Clear variants versus 261/495
for v19. The stronger-light training candidates were not installed: the 80-tree
trial missed a held-event obstacle, and the 128-tree trial reintroduced two false
warnings and six state flips in the consumed night sequence. The selected model
preserves that sequence and all critical obstacle checks while correcting the
actual new images. Further lighting diversity remains a data-collection goal.

The corrected images and their mild variants were used for fitting. Their success
does not establish accuracy on an unseen event. The prior ordered sequence is
also consumed development evidence. Eight read-only fresh Closed probes were
collected after fitting, visually checked and recognized Closed; these are from
the same camera/event, not an independent event test. No reserved future 120-case
bank was read, and no physical garage control is connected.

## Pi installation

The Pi matched **421/421 replay decisions** with zero desktop/Pi score difference:
382 reviewed originals, four quality probes, eight fresh Closed probes and 27
new-source photometric cases. Some cases reuse the same original bytes; this is
not a count of independent images. Installation was atomic and did not restart
the capture service. Live post-install samples reported Closed with fresh frames.
Camera settings, mode, audio preference and stored originals were preserved;
hourly collection and the overnight learning schedule continue.

The desktop model index now loads summary cards without resolving every old
experiment's image cases. A cold list of 68 runs took about 0.9 seconds, and
opening the selected detail took about 1.3 seconds. Full case inspection remains
available when a model is opened; summary requests do not populate incomplete
detail-cache entries.

## Reproduction and artifacts

Frozen labels: `data/training-recent-v22-20261103T015724Z/`.
Selected clearance: `data/models/clearance-recent-v24-calibrated/`.
Selected pipeline reports: `data/audit/recent-v24/`.
Copy/label/trial/deployment evidence: `review/recent-v22/`.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$ctx = Get-Content review/recent-v22/context.json | ConvertFrom-Json
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest $ctx.fit_manifest --output NEW-CACHE --features-only --lighting-profile baseline
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest $ctx.fit_manifest --cache NEW-CACHE --output NEW-RAW --trees 128 --depth 24
.\.venv\Scripts\python.exe ops/compare_clearance_event_folds.py --manifest $ctx.fit_manifest --candidate-cache NEW-CACHE --candidate-report NEW-RAW/training-report.json --baseline-model data/models/clearance-recent-v16-calibrated/refit-all-model.json --output NEW-PAIRED.json
.\.venv\Scripts\python.exe tools/select_clearance_boundary.py --source-model NEW-RAW/refit-all-model.json --source-report NEW-RAW/training-report.json --paired-report NEW-PAIRED.json --baseline-model data/models/clearance-recent-v16-calibrated/refit-all-model.json --output NEW-CALIBRATED
```

Use fresh directories and rerun snapshot, sequence, lighting, quality, obstacle
and strict Pi replay checks before any later deployment. Photos, labels, weights
and detailed reports remain local under ignored paths. Source/tests/notes belong
in the existing private repository.
