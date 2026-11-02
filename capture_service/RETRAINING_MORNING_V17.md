# Morning lighting and clear-path update — November 2, 2026

The final update uses five recent user-triggered snapshots and two diagnostic
Closed previews. The assistant reviewed the full JPEGs: three manual Closed
views, two manual Open/clear views in strong morning sun, and two Closed views
of the empty garage with different lighting. User corrections were preserved.
The desktop catalog now contains 385 images: 377 reviewed, including assistant
reviews, and eight moving-door images still needing review. These additions are
not new user confirmations or independent physical validation trials.

## Problem and final choice

The [v15 door head](RETRAINING_MORNING_V15.md) fixed the brighter parked-car
Closed views. The later morning Open/clear snapshots still warned, so the
[v16 clearance refit](RETRAINING_MORNING_V16.md) added those views. Its recorded
and Pi replay passed, but installation encountered a newly dark empty garage.
The unchanged door head rejected that Closed appearance, and installation
automatically rolled back. V15 also rejected the same live image; this was a
door-position coverage gap, not a clearance regression.

V17 combines the verified v16 clearance head with a new guarded door head.
The latter fits 326 actual Open/Closed images: 214 Closed and 112 Open. Its
361-record frozen fit manifest also contains 35 rejection examples. The
clearance head retains its separate 112-image open-only fit, 80 trees, depth 18,
and 0.0625 / 0.062501 boundary. Both stages use Pillow 10.2.0 preprocessing.

## Closed-view quality guard

The initial C=1 door refit recognized the recorded positives, but the default
Closed radius expanded to about 1.093 and admitted three blank probes. That
artifact is rejected and retained in `door-recent-v17-c1` for inspection.

The guarded artifact preserves its learned arrays and confidence floor 0.95,
and shrinks the Closed radius to **0.30245982585872444**. The largest actual
Closed reference distance is 0.17873882452895518. The nearest consumed negative
probe is 0.3253568548006857. Photometric positives separable from that probe
reach 0.2795627969167632; the guard is their midpoint to the probe.

Three more strongly altered Closed variants overlap the rejection region and
remain Unknown. Every unaltered reviewed positive remains accepted. Of the
472 door lighting/blur derivatives, 469 match their source label and three
Closed variants are rejected as Unknown. The Open radius is 0.8683986796164493.
This calibration prioritizes rejecting unreadable inputs; it does not establish
coverage of arbitrary future lighting.

The versioned `tools/calibrate_door_quality_guard.py` reproduces the radius and
preserves the learned arrays. It refuses overlap with actual recorded positives,
nonfinite/missing evidence, or a change requiring radius expansion. Its four
software tests pass. Full snapshot and Pi checks remain separate requirements.

## Recorded verification

| Check | V15 baseline | Final v17 |
| --- | --- | --- |
| Reviewed Closed recognized | 213/214 | 214/214 |
| Reviewed Open/clear accepted | 66/68 | 68/68 |
| Reviewed obstacles warned | 60/60 | 60/60 |
| Reviewed unknown/transition rejected | 35/35 | 35/35 |
| Blank/noise probes rejected | 4/4 | 4/4 |
| Night clear frames after confirmation | 14/14 | 14/14 |
| State changes after clear confirmation | 0 | 0 |
| Clear permissions in eight closing frames | 0 | 0 |
| Consumed 100-obstacle bank warned | 100/100 | 100/100 |
| Consumed 90-case bank obstacles warned | 58/58 | 58/58 |
| Consumed 90-case bank clear views accepted | 11/16 | 10/16 |

All 46 user-reviewed cases still match. The recorded snapshot replay has 377
cases; with four quality probes, the Pi preflight contains 381. The added
simulated clear warning is retained in the results rather than hidden.

The clearance head still has five false clears among 540 photometric held-event
development examples, and accepts only 7/52 original held-event clear images.
Its fitting/replay results are much stronger than its unseen-event behavior.
The door head's raw held-event class argmax has one Open-to-Closed error among
112 Open images, before final confidence/view gates; 111/112 Open and 214/214
Closed match. These checks are consumed development evidence. The 24-frame
burst was excluded from fitting, but used for calibration/regression. No reserved
future 120-case bank was read. No physical garage opener is connected.

## Artifacts and reproduction

Bundle: `data/models/door-first-recent-v17/active.json`.
Model ID: `garage-door-first-20261102T154537`.
SHA-256: `27943bc16bd83356a79fd36515b374a14ec630143ac2edbf55bfd7aed0e53507`.

Door: `data/models/door-recent-v17-guarded/door-model.json`, SHA-256
`fd562a82925c9f2a2c7d3b1e7586e86ebc9105bc086d6fdb3877ac8ffa9a54a3`.
Clearance: `data/models/clearance-recent-v16-calibrated/refit-all-model.json`,
SHA-256 `4189509b8f383dee9f61e109a72f923ea4e57cf0d6cee20f2b377f3870ea7264`.

Frozen door labels: `data/training-recent-v17-20261102T154312Z/`.
The separate clearance fit remains under the v16 manifest described in its report.
Private audits and installation evidence are in `data/audit/recent-v17/` and
`review/recent-v17/`. Private images, labels and weights remain ignored by Git.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$fit = 'data/training-recent-v17-20261102T154312Z/fit-manifest.json'
.\.venv\Scripts\python.exe tools/train_reviewed_door.py --manifest $fit --output data/models/NEW-DOOR-FIT --regularization-C 1 --min-confidence 0.95 --expected-pillow 10.2.0 --calibrate-view-gates --quality-rejection-probes
# This initial fit intentionally fails the quality gate. Do not deploy it.
.\.venv\Scripts\python.exe tools/calibrate_door_quality_guard.py --source-model data/models/NEW-DOOR-FIT/door-model.json --source-report data/models/NEW-DOOR-FIT/report.json --output data/models/NEW-GUARDED-DOOR
```

The calibration command is not deployment approval: rerun snapshot, quality,
ordered-sequence, consumed-obstacle, and strict Pi checks before installing.
Unknown audio speaks once and then rests without tones. Blocked repeats its
warning beeps, while confirmed Clear speaks and plays the happy chime.

## Deployment outcome

The Pi reproduced all 381 recorded/quality decisions, but a later dark Closed
frame still exceeded the distance-only guard. The installer restored v15.
Its reference RMS was about 0.452, above 0.302; a uniform blank probe was nearer
at about 0.325, so radius adjustment alone could not support that view while
rejecting blank input. The [v18 update](RETRAINING_MORNING_V18.md) separates
explicit uniform-image rejection from the reference-view gate and retains
these learned arrays.
