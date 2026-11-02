# Lighting robustness investigation — November 2, 2026

**V19 remains deployed.** Four new forests were trained. The best calibrated
candidate improved a lighting development grid but regressed held-event obstacle
rejection, so it was not installed. Unknown's single spoken update is unchanged.

## Available images and the missing reported failure

Two SSH checks of the Pi's read-only capture database found no frames after ID
362. Its newest saved images are the two Open/clear manual snapshots at 07:29:55
and 07:29:57 PST. Both already return Clear on v19. The desktop catalog remains
387 images, including 379 reviewed labels. No newly reported snapshots were
present to copy or label. Three read-only live previews at approximately
08:18 PST showed the Closed door and were correctly classified Closed; these
were not labeled Open/clear or added to clearance training.

The targeted false warning therefore has not been reproduced from a new JPEG.
The next useful input is an actual saved snapshot of the new Open/clear view.
A preview alone is not stored. The Pi WebUI's **Take snapshot** action must
finish successfully; the saved image should appear in its gallery.

## Training changes

Fitting uses the latest available frozen reviewed sources: 112 Open images,
52 Clear and 60 Blocked. Door-position weights/references remain those of v19.
JPEG preprocessing stays pinned to the Pi's Pillow 10.2.0 profile. Existing
source hashes, event/class balancing and whole-event development folds remain
in effect. Current saved review labels are authoritative.

The optional `garage-v2` lighting profile adds ten deterministic transformations
to every Clear and Blocked source: exposure factors 0.35/0.55/1.6; gamma 0.65/1.6;
left, right and top shadows; diagonal illumination; and warm light. It preserves
image geometry. Together with the existing mild exposure/contrast, blur, JPEG,
resolution and assumed-depth occlusion augmentations, fitting has 3,376 examples.
Synthetic lighting does not provide new physical ground truth.

Trials were preserved separately:

| Trial | Trees / depth | Extra-light weight | Outcome |
| --- | --- | --- | --- |
| v20 depth 18 | 80 / 18 | 1.0 | No admissible cutoff: clear coverage overlapped altered obstacle scores. |
| v20 depth 24 | 128 / 24 | 1.0 | Fitting passed at 0.02, but the night sequence regressed. A 0.04 calibration retained two held-event original false clears. |
| v20 depth 26 | 80 / 26 | 1.0 | Fitting passed at 0.02, but a night-clear score reached 0.0710. Sequence-restoring calibration worsened held-event obstacle rejection. |
| v21 depth 24 | 80 / 24 | 0.35 | Real photos and mild transforms dominate harsh lighting. Fitting passed at 0.02; final development calibration examined 0.06. |

V21's 0.06 boundary is the smallest tested preset above the consumed night
sequence's largest Clear score, 0.058927975580013135. It accepts all 988 fitting
Clear photometric examples and warns on all 1,140 fitting Blocked photometric
examples. Original/source weights are unchanged; only the ten new lighting
simulations receive weight 0.35 before event/class normalization.

## Measured comparison and release decision

A separate development grid applies brightness 0.4/0.85/1.2/1.8 crossed with
contrast 0.6/1.4, plus originals. It uses the same 112 source scenes, so this is
consumed robustness testing, not independent accuracy.

| Check | Active v19 clearance | Calibrated v21 |
| --- | --- | --- |
| Lighting-grid Clear accepted | 234/468 | 287/468 |
| Lighting-grid false warnings | 234/468 | 181/468 |
| Lighting-grid obstacles warned | 540/540 | 540/540 |
| Reviewed full-pipeline snapshot matches | 379/379 | 379/379 |
| Night sequence Clear after confirmation | 14/14 | 14/14 |
| Night sequence state flips after confirmation | 0 | 0 |
| Closing frames retaining Clear permission | 0/8 | 0/8 |
| Consumed synthetic obstacles warned | 58/58 + 100/100 | 58/58 + 100/100 |
| Held-event original obstacles falsely Clear | 0/60 | **2/60** |
| Held-event original Clear accepted | 7/52 | 19/52 |

The lighting-grid false-warning reduction is 53/234, or **22.6%**. However, the
two missed held-event obstacles are a regression. Identical source-event fold
memberships were verified against the active clearance component. V21's held-event
photometric checks miss 16/1,140 obstacle variants; v19 misses 5/540 on its older,
smaller transform set. Those transform totals differ and are not interchangeable.

The fitting/snapshot/sequence checks cannot override the observed held-event
regression or replace the missing new failure image. The release audit therefore
records `all_checks_passed=false`. No Pi model installation, service restart,
mode change, audio change, GPIO action or garage-door operation was performed.
V19's verified deployment record remains selected in the desktop review UI.

## Artifacts and reproduction

The candidate is `data/models/door-first-light-v21/active.json`, ID
`garage-door-first-20261102T163217`, SHA-256
`5304f76dd603ceda882eeffb815d49cee1012b3a29cbb8c1ce9e2be8f68d4856`.
Its clearance component is `data/models/clearance-light-v21-calibrated/`.
Reports are in `data/audit/light-v21-final/`; earlier trials remain in
`data/models/clearance-light-v20-*`, `data/audit/light-v20*`, and
`review/clear-light-v20/`. Captures, labels, weights and detailed predictions
remain local and ignored by Git. The desktop review UI exposes these runs.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$ctx = Get-Content review/recent-v19/context.json | ConvertFrom-Json
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest $ctx.fit_manifest --output data/models/NEW-LIGHT-CACHE --features-only --lighting-profile garage-v2 --lighting-weight .35
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest $ctx.fit_manifest --cache data/models/NEW-LIGHT-CACHE --output data/models/NEW-LIGHT-MODEL --trees 80 --depth 24
```

The automatic cutoff is a fitting/development selection, not deployment approval.
For calibration, preserve that artifact, copy its learned arrays into a new model,
select the recorded admissible 0.06 / 0.060001 threshold row, and update model and
report metadata together. The exact local calibration is retained in
`review/light-v21/calibrate.py`. Require snapshot, sequence, lighting, quality,
obstacle and held-event comparisons before considering installation. Do not open
the reserved future 120-case bank for this development loop.
