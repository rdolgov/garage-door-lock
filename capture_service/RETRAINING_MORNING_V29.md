# Morning Clear correction, November 3, 2026

This explicitly requested run uses the four real manual snapshots taken at
07:27:46â€“55 Pacific, Pi capture IDs 389â€“392. They show the overhead door open,
the parked car's hatch shut, and a clear visible doorway. The user confirmed
Clear, and each original was visually reviewed before annotation. Their bright
exterior/darker interior differs from the earlier lighting. These adjacent photos
are **one event**, not four independent validation examples.

The deployed v27 door head already accepted Open and its MobileNet/fusion branch
accepted all four. The separate edge/grayscale veto rejected three, with raw
blocked-evidence scores 0.3361, 0.3209, 0.3675 and 0.2898 against its fixed 0.3 boundary.
That diagnosis motivates a targeted veto update. The production door head, CNN
weights, fusion forest, thresholds and three-fresh-frame policy are retained.

## Data and comparison integrity

Nine new originals were copied and SHA-256 verified. The five hourly images were
too dark to assign a trustworthy door/clearance label; they remain Needs review
and were excluded from fitting. All 71 human overlays and prior assistant entries
were preserved. No detector prediction supplied a training label.

The frozen common manifest contains 407 reviewed originals: 59 Open/Clear,
84 Open/Blocked, 229 Closed, 11 transitions and 24 quality/Unknown views. Prototype
clearance fitting uses 86 Open sources, including the four new snapshots in one
event; 18 calibration and 39 evaluation sources stay outside that fit. All related
derivatives inherit the original event. The later Closed block remains outside
prototype fitting/calibration. The final veto refit uses all 143 reviewed Open
originals, while the retained CNN and production fusion still use their earlier
82- and 139-source fits respectively.

Preprocessing matches the Pi's Pillow 10.2.0. The source/label hashes and partitions
were frozen before experiments. The RTX 5090 CUDA runtime was checked, but the
diagnosed component is an ExtraTrees veto, so these forest fits run on desktop
CPU. No new CNN training is claimed.

## Experiments, including failures

All recipes retain 128 trees and the runtime veto boundary 0.3. They use
event/class balancing, exposure/gamma/directional-light variations on both Clear
and Blocked sources, and the existing fitting-only synthetic occlusions. Those
synthetic interventions are appearance assumptions, not physical measurements.

The first comparison reused the old 82-source fusion proxy. It rejected the new
morning views despite the new veto accepting them. Those reports failed and were
retained. A comparison-only fusion forest was then refitted on the same 86-source
prototype fit, using the **exact retained ONNX encoder bytes**. Its runtime/export
score difference was 2.22e-16. This proxy is never installed on the Pi.

The same prototype gates were repeated without changing partitions or thresholds:

| Veto recipe | Held Clear accepted | Held obstacle misses | Lighting obstacle misses | Clear lighting warnings | Outcome |
|---|---:|---:|---:|---:|---|
| depth 18, lighting weight 0.35 |22/24|0/15|3/756|184/531|Rejected |
| depth 24, weight 0.35, matched control |22/24|0/15|3/756|189/531|Rejected |
| depth 32, weight 0.35 |22/24|0/15|1/756|196/531|Rejected |
| depth 48, weight 0.35 |22/24|0/15|1/756|197/531|Rejected |
| depth 32, weight 1 |22/24|0/15|1/756|180/531|Rejected |
| depth 48, weight 1 |22/24|0/15|1/756|183/531|Rejected |
| depth 32, weight 1, obstacle cost 2 |22/24|0/15|0/756|204/531|Selected recipe |
| depth 32, weight 1, obstacle cost 4 |22/24|0/15|0/756|226/531|Qualifies; more warnings |
| depth 32, weight 1, obstacle cost 8 |21/24|0/15|0/756|236/531|Rejected: lost Clear coverage |

The remaining failure after depth/lighting changes was a person near the car in
an exposed, low-contrast variant. The cost study multiplies Blocked fitting
weights **after** event/class balancing; it does not rescale inference scores or
relax thresholds. Cost 2 was selected among zero-miss recipes because it produced
fewer warnings. All three cost trials accepted the four latest originals. The
consumed bank remained 158/158 obstacle warnings; 13/16 synthetic Clear cases were
accepted. The latter three warnings remain documented.

`tools/experiment_night_clearance.py --blocked-cost` reproduces this fitting loss.
The default 1 preserves the earlier recipe. Tests check default forest equivalence,
the exact class-weight change and rejection of invalid costs. The run used an
isolated frozen copy of that implementation; its actual source hash is recorded.

## Final validation and installation

The final 143-source veto refit passes the existing strict release auditor without
changing its gates. All 59 Clear originals are accepted, including all four new
photos. The 229 Closed originals are recognized and skip clearance. Of 84 recorded
Blocked views, 77 warn Blocked and the same seven partly-closing-door views remain
Unknown under the unchanged door head. No recorded obstacle becomes Clear or
Closed. The existing exact-baseline, identical-door compatibility allowance
verifies those seven abstentions; they are not counted as Blocked warnings.

The old general-audit CLI stops because it assumes 35 human Blocked / 9 Clear
labels. The current frozen overlays actually contain 59 Blocked, 1 Clear and 11
Closed. The failed invocation is retained. A supplemental audit uses its unchanged
replay/grouping/gate functions on every current label and the consumed banks;
it keeps the obsolete population-gate and seven-abstention failures visible.
All 71 human corrections retain their labels and revisions. Installation authority
comes from the existing strict release audit and actual Pi replay, not a claim
that this legacy audit passed.

The common lighting comparison uses 531 Clear and 756 Blocked variants for both
models. Its denominator differs from the old 495-Clear report because these four
new originals add 36 lighting cases. Compare old/new on this same grid, rather
than comparing unrelated historical percentages.

| Final full pipeline, identical checks | Active v27 | v29 candidate |
|---|---:|---:|
| Latest four Clear originals accepted |1/4|4/4|
| All current Clear originals accepted |56/59|59/59|
| Clear lighting false warnings |146/531|121/531|
| Lighting obstacle misses |0/756|0/756|
| Consumed-bank obstacle misses |0/158|0/158|
| Synthetic Clear-bank warnings |4/16|4/16|
| Closed correct, clearance skipped |229/229|229/229|
| Existing recorded Blocked door Unknown |7/84|7/84|

The lighting warning reduction is 25/146, about 17% relative. The ordered sequence
also passes: after confirmation, static Clear does not flicker; closing withdraws
Clear permission. The candidate SHA-256 is
`285882d895c67b1906a1822fbeb764761fbad6019e56e794d8280b5db78dbabe`.

To reproduce the selected guard recipe with a fresh cache/output directory:

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
data/ml-cuda-env/Scripts/python.exe tools/train_reviewed_clearance.py --manifest FROZEN-GUARD-MANIFEST --output NEW-CACHE --features-only --lighting-profile garage-v2 --lighting-weight 1
data/ml-cuda-env/Scripts/python.exe tools/experiment_night_clearance.py --manifest FROZEN-GUARD-MANIFEST --cache NEW-CACHE --output NEW-GUARD --trees 128 --depth 32 --blocked-cost 2
```

Compose it with the retained production fusion using `add_mobilenet_veto.py`
(veto 0.3, fusion 0.689489135839266), retain the existing door with
`build_door_first_model.py`, and repeat the complete paired/final/sequence/release
audits. These fitting commands alone do not qualify installation.

The first strict Pi replay matched 411/411 desktop decisions with zero score
difference. Its subsequent installation automatically rolled back: a Closed
status phrase was still playing at the instant of the final silence check.
Audio metadata showed no repeating warning and no new music cue. The installer
now gives that one busy/pending condition a bounded 20-second settling period.
Every original preservation check is retained; another failure returns
immediately, and persistent busy audio still fails and rolls back. Seven helper
tests pass, including transient speech, stuck playback and changed-settings
cases. The original failed deployment receipt remains immutable; a fresh strict
deployment attempt is recorded under `retry-after-audio-settle/`.

The fresh attempt completed successfully at 08:21 Pacific: 411/411 Pi decisions
match, maximum blocked-score difference is zero, and all post-install preservation
checks pass. Its receipt is `retry-after-audio-settle/deployment-report.json`.
The selected bundle is `data/models/door-first-v29-morning-final/active.json`.
The desktop Models page and regenerated explorer use this verified identity.

## Evidence and limits

The local ignored run is `review/retrain-v29-20261103T152901Z/`. Its frozen
manifest is `data/training-v29-morning/manifest.json`, SHA-256
`e065a6f7e5b1a2fd934f201cee8e4c2384e91f320df9c80e7a19ba9feaa1051a`.
Initial, proxy-refreshed, follow-up, cost-study and final reports are preserved in
separate `data/audit/v29-morning*` directories. The new originals remain in the
local archive and desktop review catalog. Photos, annotations and weights stay
out of Git; the source and this history belong in the existing private repository.

All original-event checks and synthetic banks described here are consumed
development evidence. The new four images are a fitting correction, not fresh
independent accuracy. New physical obstacle events, particularly under changing
light, are still needed to assess generalization. The reserved future 120 bank
was not opened. This remains an advisory installation with no opener/GPIO control.
The user-disabled training automations remain deleted; this was a one-off request.
