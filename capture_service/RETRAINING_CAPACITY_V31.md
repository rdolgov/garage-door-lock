# Morning false-warning correction and capacity experiments, v31

This user-requested run compares the current encoder with newly trained Small,
Large, more deeply fine-tuned Large, and higher-resolution Large encoders. Training
remains manual only. No scheduled worker, opener connection or speaker test is
introduced.

## Data and diagnosis

Two manual NexiGo originals, Pi IDs419/420 at 07:39:33/36 Pacific on November4,
2026, were copied with remote/local SHA verification and individually viewed.
The door is overhead, the car hatch is shut, and the visible closing strip/floor
is clear. The user's explicit Clear correction and the visual review are saved
as attributed assistant annotations. Both photos belong to one correlated event,
`morning-clear-20261104T1539`; they are not independent tests.

V30 correctly identifies Open in both. With Pi-compatible Pillow10.2.0,
the fusion evidence is0.3514/0.3591, below its retained0.689489 boundary, but the
independent veto scores0.6653/0.6029 exceed0.3. The veto, rather than the
door-position model, causes these two false warnings. Increasing CNN size alone
cannot correct a rejection from that separate branch.

All71 human overlays remain unchanged. The other13 hourly originals synchronized
in this batch remain unreviewed and outside fitting. The camera, service,22GiB
free disk and hourly snapshot timer were healthy; the hourly archive continued
to accumulate while Detection mode was running.

The frozen manifest contains411 reviewed originals:63 Open/Clear,84
Open/Blocked,229 Closed and35 transition/quality/Unknown. Prototype clearance
fitting uses90 originals (29Clear/61Blocked), calibration18, and event-separated
evaluation39 (24Clear/15Blocked). Historical groups and the later Closed block
stay outside fitting/calibration. All derivatives inherit the source partition.
These are consumed development events, not a blind estimate of field accuracy.
The reserved future120 bank remains unopened.

## Bounded experiment plan

Four successful CUDA jobs ran under one queue owner, up to three concurrently,
on the RTX5090. Each used4 head warm-up epochs,36 fine-tuning epochs, at least12
fine-tuning epochs before checkpoint eligibility, batch16 and head LR0.0007.
Frozen ImageNet batch-normalization statistics and coherent exposure, gamma,
contrast, color, noise and directional-shadow augmentation are retained.

| CNN trial | Encoder parameters | Crop size | Seed | Tuned blocks | Encoder LR | Augmentation strength | Calibration argmax |
|---|---:|---|---:|---:|---:|---:|---:|
| Matched Small |927,008|192×320|9551|4|0.00001|0.65|17/18|
| Matched Large |2,971,952|192×320|9551|4|0.00001|0.65|18/18|
| Deeper Large |2,971,952|192×320|61107|6|0.000015|0.9|18/18|
| Higher-resolution Large |2,971,952|256×448|9551|4|0.00001|0.65|18/18|

The Small/Large matched comparison shares the event split and optimizer settings.
Large uses official ImageNetV2 weights; Small uses V1. The other two trials change
additional parameters and cannot isolate capacity alone. Calibration argmax is
only development evidence and is not the complete detector's operating rule.

Five hybrid encoder recipes include the unchanged v27 encoder as a data-only
control. Each forest has128 trees and depth24. New encoder boundaries use only
calibration obstacles:0.9 times the minimum obstacle vote, capped at0.75. That
boundary is frozen for the final all147-source forest refit. The retained encoder
keeps its exact prior boundary. The CNN checkpoints themselves are not refitted
on evaluation sources: new CNNs fit90 originals; the retained CNN fit82.

The independent veto is separately compared at depth24 and32, with128 trees,
garage-v2 photometric weight1 and Blocked fitting cost2 after event/class
balancing. The parent veto boundary stays0.3. The depth24 variant uses the
retained encoder; the five encoder recipes use depth32, making six complete
detector variants. All147 original cached feature vectors were regenerated and
matched exactly; the previous cache's SHA matches the deployed v30 provenance.

Prototype forests exclude calibration/evaluation sources before normalization
and fitting. Final forests refit all147 reviewed Open originals, including
fitting-only lighting and assumed-band synthetic interventions. Final fitting
replay is reported separately from event-held prototype comparisons. Synthetic
interventions and lighting transforms are not new physical observations.

## Common comparisons

Every prototype accepts the same22/24 held-event Clear originals and warns on
all15 held-event obstacle originals. Every prototype warns on all158 consumed
bank obstacles and accepts13/16 consumed Clear-bank cases. Those are different
artifacts from the final all-source refits; do not compare a prototype's bank
count against a final model as though they were the same baseline.

| Complete detector | Prototype Clear lighting warnings /567 | Final Clear lighting warnings /567 | Final Clear bank accepted /16 |
|---|---:|---:|---:|
| v30 prototype / active v30 |239|133|12|
| Retained encoder, depth32 veto |219|123|11|
| New Small, depth32 veto |244|137|11|
| New Large, depth32 veto |204|127|11|
| Deeper Large, depth32 veto |199|129|11|
| High-resolution Large, depth32 veto |200|122|11|
| Retained encoder, depth24 veto |207|120|12|

All six final refits accept all63 reviewed Clear originals, including both new
ones. All warn on all756 lighting-transformed obstacle cases and all158
consumed obstacle-bank cases. Seven existing partially closing-door views
remain Unknown under the unchanged door head; they are not counted as warnings
or permission to close. Other reviewed Closed/quality cases retain their gates.

The depth24 retained-encoder recipe has the fewest final lighting warnings:
133→120, a9.8% reduction. It preserves exactly the same12 accepted Clear-bank
IDs as active v30; the depth32 recipes additionally reject `clear_left_shadow`.
Larger encoders improved prototype lighting results but did not outperform this
complete final recipe. These comparisons do not establish that Large is
inherently worse, nor do they prove reliability under new field conditions.

The old general-audit CLI still requires an obsolete35/9 human Blocked/Clear
population. Its failed invocations are retained; its unchanged replay functions
also replay all current71 human overlays and all current labels. Existing
population and seven door-Unknown failures remain visible. The strict MobileNet
release auditor, with the exact unchanged-door allowance and no added obstacle
misses, remains the deployment authority; no gate was relaxed.

## Verified selection and installation

V31 was installed at **08:26 Pacific on November 4, 2026**, using the existing
strict replay and atomic model-only deployment helper. The selected folder is
`door-first-v31-retained-d24-final`, model
`garage-door-first-20261104T160453-165cafe38bac`, SHA256
`4e5dcf7960f71d9e8fd9c96077235f3bb98d23cfa0c51d3551054847d9b4e5b6`.

All **415/415 actual Pi replay decisions match the desktop**, with zero score
difference. Both new originals are Open/Clear. Replay accepts all 63 Clear
views, recognizes all 229 Closed views, warns on 77 Blocked views, preserves
the same seven closing-door Unknowns, and rejects all 39 reviewed/extra quality
Unknown cases. The ordered sequence retains 14/14 Clear decisions after
confirmation, zero static flicker, and no Clear permission in eight closing
observations. Existing thresholds and the exact door/CNN bytes are retained.

Actual Pi median Open/Clear inference is **697 ms**; median inference on the
Open/Blocked-labeled group is 661 ms. The latter group includes the seven fast
door-position abstentions and is not a worst-case Open latency estimate.
Separate staging measured actual clearance-evaluated Open cases at 657–767 ms,
119 MiB peak test-process RSS and 327 ms maximum sampled WebUI response.
Three additional desktop LAN status requests during replay took 46–94 ms,
with the camera connected and the live door then Closed. These samples are
runtime observations, not a sustained-load guarantee.

The service stayed running with the same PID. Mode, settings, orientation,
original images, service tuning and audio preferences passed preservation
checks. No opener/GPIO control, scheduler or speaker test was added. Unknown
still announces once and stays quiet. The desktop Models page and offline
model explorer were regenerated from the verified deployment: five recorded
examples, the retained 13-stage encoder and the new forest traces/counts.

All four CUDA training jobs succeeded. A later orchestration metadata lookup
failed because the older fusion report lacks `encoder_parameters`; it occurred
after all twelve comparisons and before any deployment. The original failure
log is retained. Selection resumed from hash-verified completed reports using
the measured Small-architecture count; no images, labels, trained weights or
gates were changed to recover.

## Receipts and reproduction

The immutable plan, source snapshots, CUDA logs/GPU measurements, image/label
hashes, cache verification, per-recipe original/lighting/bank comparisons, human
replays and selection/deployment receipts are local under
`review/retrain-v31/`. Each trial has a separate directory under
`data/models/v31-*`. Use `data/ml-cuda-env/Scripts/python.exe` with
`PYTHONPATH=data/pi-preprocessing` for training, and `.venv/Scripts/python.exe`
for strict SSH benchmarking/deployment. Images, labels, weights and detailed
receipts remain ignored by Git.
