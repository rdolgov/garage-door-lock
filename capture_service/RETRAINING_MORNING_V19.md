# Recent snapshots and quiet Unknown — November 2, 2026

Unknown now says “Door status unknown. Do not close the door.” once per status
transition, then stays quiet. It plays no music or warning beeps and does not
repeat while Unknown persists. Blocked retains repeated beeps; confirmed Clear
retains its voice update and happy chime. Unknown never grants closing permission.

Five recent manual snapshots were copied from the Pi and visually labeled:
three Closed and two Open/clear. Four additional read-only diagnostic previews
show the empty Closed garage at changing light levels. Existing user corrections
are preserved. The desktop review catalog contains 387 images, 379 reviewed and
eight moving-door images still requiring review. These assistant annotations
remain editable in the desktop review UI.

## Selected model

Bundle `data/models/door-first-recent-v19/active.json`, ID
`garage-door-first-20261102T161105`, SHA-256
`04251ec67452aad4c7485bf72ee8f55f7e23cbf76b328b2964a269cdd1dba7e5`.

The door-position classifier was refitted on 326 actual frames: 214 Closed and
112 Open, with logistic regression C=1 and minimum confidence 0.95. Its explicit
uniform-ROI guard rejects unusable flat imagery. Two later reviewed dark Closed
views extend the reference bank from 118 to 120; this calibration leaves the
learned weights, normalization and thresholds fixed. Closed/Open reference
radius limits remain 0.720777990722852 / 0.8683986796164493.

The clearance head was refitted on 112 actual Open frames, 52 Clear and 60
Blocked, using 80 ExtraTrees with maximum depth 18. Its calibrated clear/blocked
boundary is 0.0625 / 0.062501. The two new bright Clear snapshots had been falsely
warned by v15; both are accepted by the updated component. Closed and Unknown
door positions skip clearance inference.

Door component SHA-256:
`e25ca2e7fbd2e17269dfc4fe231f6e2bf6124dd3245ae0388d071b91b7fdd710`.
Clearance component SHA-256:
`4189509b8f383dee9f61e109a72f923ea4e57cf0d6cee20f2b377f3870ea7264`.

## Verification and limits

The frozen snapshot audit covers 379 reviewed images: 216 Closed, 68 Open/clear,
60 Open/blocked, and 35 unknown or transitional views. Four additional blank/noise
probes must remain Unknown. The ordered regression sequence requires 14/14 Clear
decisions after initial confirmation, no subsequent state flips, and no retained
Clear permission during eight closing frames. The consumed obstacle banks must
warn on 58/58 obstacles and 100/100 obstacles respectively.

These checks include fitting and calibration data. They are regression evidence,
not an independent accuracy estimate. The consumed 90-case bank accepts 10/16
Clear views versus v15's 11/16. Clearance event-fold development has 5/540 false
clears on transformed obstacles and accepts only 7/52 original Clear views.
The raw door classifier has one Open-to-Closed error among 112 held-event Open
images before final confidence/view gates. Unseen lighting can still be Unknown.
The system remains an experimental advisory indicator without physical door
control. No reserved future 120-case bank was used.

Deployment completed at 08:14 PST. The Pi matched all **383/383** desktop replay
decisions with zero score difference: 216 Closed, 68 Clear, 60 Blocked and 39
Unknown, including four quality probes. Five subsequent live samples were all
Closed, with fresh frames and approximately 46–61 ms inference. The existing
service stayed running; settings, images, collection state and boot enablement
were preserved. The v19 bundle is now the selected deployment in the desktop UI.

The installer now distinguishes a valid Unknown decision from a broken model or
inference failure. Model availability, fresh camera frames, replay agreement,
settings preservation and the absence of closing permission for Unknown remain
required. A healthy Unknown result is not evidence that the scene is Clear.

## Reproduction and private artifacts

See [v16](RETRAINING_MORNING_V16.md) for clearance fitting and
[v18](RETRAINING_MORNING_V18.md) for the door fit and explicit quality calibration.
The earlier v16/v17/v18 model swaps rolled back during changing live lighting;
their evidence is preserved rather than overwritten.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$ctx = Get-Content review/recent-v19/context.json | ConvertFrom-Json
.\.venv\Scripts\python.exe tools/add_reviewed_door_references.py --source-model data/models/door-recent-v18-quality/door-model.json --source-sha256 72a01516c098f5c273e7106d7421123c58a469512654ebedacda6f658aa68dc3 --manifest $ctx.reference_manifest --output data/models/NEW-REFERENCES
```

The reference tool checks image labels/hashes and the learned class prediction,
rejects uniform or ambiguous examples, and preserves prior artifacts. Full
snapshot, quality, sequence, consumed-obstacle and Pi replay audits are still
required. Frozen labels are under `data/training-recent-v19-20261102T161059Z/`;
reports are under `data/audit/recent-v19/` and `review/recent-v19/`. Photos, labels,
weights and deployment evidence stay local and are ignored by Git. Source,
tests and these experiment notes belong in the private repository.
