# Overnight garage learning workflow

**Current policy, November 3, 2026: training is on demand only.** The user stopped
scheduled nightly training and periodic chat checks. Both
`improve-garage-detection-overnight` and `process-garage-training-requests` were
deleted from the app. Do not enqueue, train, deploy or recreate scheduled work
from a stale heartbeat or an old prompt.
Run the procedure below only after a new explicit user training request.

The former nightly task ran at **02:00 America/Los_Angeles**. Its deleted
automation ID was `improve-garage-detection-overnight`; this is historical context,
not an active schedule or authorization to recreate one.
Before any training work, follow `ops/TRAINING_QUEUE.md`: enqueue the scheduled
retraining request, claim work serially, and publish checkpoints/results to the
desktop Training page. Do not duplicate a running queue job. Pending schedule
requests are applied using the official app automation tool.
The desktop must be on for manually requested work. The Pi's separate systemd timer saves
approximately one image per hour, including during Detection mode and after reboot.
It does not depend on the desktop or play collection announcements.
At the user's November 4 request, `garage-open-door-snapshot.timer` additionally
checks every 15 seconds and samples fresh confirmed Open views at most once a
minute, in either Clear or Blocked state. It uses the same bounded archive and
keeps model observations as unreviewed provenance. This is image collection,
not authorization for scheduled training. See `capture_service/README.md`.

## Current components

- Pi `robot@pi3-robot.local`, currently `192.168.1.47`; existing strict host keys
  and authentication are handled by `ops.deploy_reviewed_model.Remote`.
- Collector data: `/var/lib/garage-capture`; hourly receipts:
  `hourly-snapshot.json` and `hourly-snapshots.jsonl`. These receipts **are not labels**.
- Timer: `garage-hourly-snapshot.timer`. It starts at boot, catches up after downtime,
  retries failures with bounded frequency, and deduplicates the current UTC hour.
- Local project: `C:\Users\roman\Documents\dev\hardware\garage-lock`.
- Desktop review: `http://127.0.0.1:8766/`, home network
  `http://192.168.1.54:8766/`. Preserve the existing LAN/firewall settings.
- Selected model: read `data/models/deployment.json` each run, rather than assuming
  a fixed version. V19 was active when this workflow was installed.
- Unattended SSH uses `~/.ssh/garage_capture_ed25519`, protected by the desktop
  user's filesystem permissions. The Pi entry is restricted to this desktop's
  observed LAN address, with forwarding, PTY and user rc disabled. The original
  password is not stored. A changed desktop address needs deliberate reconciliation.

## 1. Health and synchronization

Keep each run's receipts under a new `data/nightly-learning/<UTC timestamp>/`
directory. Do not overwrite previous experiments or change unrelated local work.
Check the Pi camera, capture timer, available disk space, service and active model.
Check the Open-door sampler's latest `open-door-snapshot.json` outcome/error too;
`open-door-snapshots.jsonl` and its `.1` backup are provenance, never labels. The
sync helper carries hash-matched capture event IDs into the copied manifests.
Compare the latest scheduled receipt with expected hourly progress. Investigate
missing/stale captures before treating a lack of data as successful collection.

```powershell
.\.venv\Scripts\python.exe ops/sync_capture_archive.py
.\ops\start_desktop_review.ps1
```

Use the already authorized SSH access from this chat if a password prompt occurs;
never put a password in source, command arguments, automation text or logs. Do not
create new credentials or expand access as part of an unattended run. The sync
helper hashes both remote originals and downloaded bytes, keeps an incremental
watermark, and leaves new JPEGs unreviewed. Reindex the desktop catalog afterward
using its existing CSRF-protected `/api/reindex` endpoint. Preserve user overlays.

## 2. Review new images and freeze labels

Visually inspect the full new JPEGs. Use trusted earlier annotations for scene
context, but **never train against the active model's predictions as ground truth**.
Preserve all human corrections. Append assistant annotations with their image
hashes, source and confidence; use the existing assistant-seed import rather than
writing user overlays. Reindex and freeze the current authoritative review export.
For automatically sampled Open photos, copy the hash-matched manifest's
`capture_session_group`/`capture_context.event_id` into new visual annotations.
The catalog does not automatically import manifest grouping into review event
IDs. Do not split the API's individual snapshot sessions across training folds;
preserve a human's explicitly corrected event grouping when present.

Closed means Closed with clearance Not applicable. For a confirmed open door,
label Clear only when the relevant doorway is visibly clear. A raised hatch in
the closing path, a person or another obstruction is Blocked. Occlusion, transition,
an uncertain closing plane or insufficient light means Needs review/Uncertain.
Do not force a Clear label to make the system more assertive. Preserve blank-image
quality rejection and detect a changed camera mounting/view before reusing its ROI.

Freeze immutable fitting, calibration and evaluation manifests with JPEG/label
hashes. Keep entire appearance events, adjacent sequences and all derivatives in
the same partition; near-duplicate hourly views do not become independent tests.
Keep a later time/event block out of fitting and threshold selection. Keep the
reserved future 120-case bank unopened. Record the exact split before experiments.
If new captures are all Closed or add no useful labeled variation, record the
coverage gap rather than refitting clearance on pseudo-labels or duplicates.

## 3. Train on the desktop

Prefer the existing `data/ml-cuda-env/Scripts/python.exe` CUDA environment on this
desktop's RTX 5090. `requirements-gpu-training.txt` pins its verified packages.
Confirm `torch.cuda.is_available()` and an actual forward/backward operation;
the older `data/ml-env` environment is CPU-only. Do not install desktop training
packages on the Pi. The trainer supports `--device cuda`, mixed precision,
`--augmentation-strength` and `--minimum-finetune-epochs`; a CUDA request must
fail explicitly rather than silently falling back to CPU.

The user requests parallel experiments. Freeze a bounded parameter/dataset plan
and run up to three or four separate CUDA trials with
`tools/run_gpu_experiments.py` under the existing queue lease. Record every trial,
failure, source hash and measured GPU use. Vary seeds, learning rates, fine-tuned
blocks and fitting-only augmentation while retaining comparable event splits.
Keep original frames and their derivatives together. Serialize candidate selection
and deployment; parallel work does not justify comparing different data folds or
selectively reporting only winning trials. See `capture_service/GPU_EXPERIMENTS_V27.md`.

Larger encoder and input-resolution options are documented in
`capture_service/LARGER_MODELS_V28.md`: `clearance_large`,
`clearance_small_hr`, `clearance_large_hr` and `clearance_strip`. Compare a
matched Small control before attributing gains to capacity. Use actual Pi Open
latency, rather than a median dominated by Closed frames. More detail and a
gradient-only veto did not automatically improve the v28 comparisons. Never
remove the independent veto solely because raw CNN calibration looks better.

The current MobileNet hybrid recipe is documented in
`capture_service/MOBILENET_V26.md`. Read the live deployment identity first.
The targeted morning-veto update is documented in
`capture_service/RETRAINING_MORNING_V29.md`: diagnose door/fusion/veto scores
separately before choosing what to retrain. It retains the CNN and production
fusion, with a separately fitted cost-sensitive veto. Reproduce the active
guard's recorded depth, lighting weight and `blocked_training_cost` for matched
controls; the trainer's default cost1 describes older recipes. This is a fitting
loss multiplier after event/class balancing, not an inference threshold change.
Do not silently replace a hybrid clearance component with the older edge-only
recipe below. For hybrid updates, retain or explicitly retrain its encoder, fit
the fusion forest with `tools/train_mobilenet_fusion.py`, and compose the
independent veto with `tools/add_mobilenet_veto.py`. Use fresh frozen manifests,
an isolated desktop ML environment and Pi-compatible preprocessing. Record which
sources trained the encoder, forest and veto separately. A final all-source refit
does not preserve the original event holdout; describe it as fitting regression.

Use the Pi-matched preprocessing profile and a fresh output directory:

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
.\.venv\Scripts\python.exe tools/train_reviewed_clearance.py --manifest FIT-MANIFEST --output NEW-CACHE --features-only --lighting-profile garage-v2 --lighting-weight .35
.\.venv\Scripts\python.exe tools/experiment_night_clearance.py --manifest FIT-MANIFEST --cache NEW-CACHE --output NEW-CLEARANCE --trees 80 --depth 24
```

The stronger lighting profile includes exposure, gamma, warm light and directional
shadows on **both** Clear and Blocked sources. Original images/mild transforms
retain their larger weight. Event/class balancing prevents a long static recording
from dominating the fit. All synthetic lighting is development evidence, not new
physical observations. Other model configurations may be tried when the recorded
failure supports them; track each trial and compare inference cost on the Pi.

For recurring daily appearance failures, also distinguish fitting a reported
event from generalizing to it. Use repeatable `--holdout-group NAME` arguments
with `tools/prepare_mobilenet_dataset.py` to exclude complete challenge events
before normalization/fitting and calculate counts from the final assignments.
Keep a chronological prior-data-to-new-event comparison, with identical source
exclusions for the encoder, fusion and veto. A later final all-source refit is
still fitting regression. Report event counts and paired Clear/Blocked lighting
coverage, not just frame counts. See
`capture_service/LIGHTING_GENERALIZATION_STUDY.md` for the 39-fit rejected
approach study; pure edges and localized-shadow augmentation did not establish
next-morning reliability. Do not substitute a lower warning rate for retained
obstacle detection. This adds no scheduled work.

Refit the independent door-position head only when reviewed door-position data
supports it. Its current tools are `train_reviewed_door.py`,
`calibrate_door_quality_guard.py`, and `add_reviewed_door_references.py`. Preserve
the explicit uniform-ROI guard, supported rotation and input geometry. Only a
confirmed Open position invokes clearance. See
`capture_service/LIGHTING_EXPERIMENTS_V20_V21.md` and
`capture_service/RETRAINING_MORNING_V19.md` for accepted/rejected configurations.

## 4. Compare before any installation

Compare the active and candidate models on identical frozen data/folds, recording
what is fitting, calibration, reused regression and untouched later-event evidence.
Require a useful improvement with no added false Clear or false Closed decisions
on obstacles in held-event/later-event checks. Replaying fitting images perfectly
does not establish reliability. Do not relax thresholds to conceal a regression.

When new reviews change the dataset, do not compare two old CV summaries with
different folds. For an edge-only candidate, use `ops/compare_clearance_event_folds.py` with the candidate's
frozen manifest/cache/report and the active clearance component. It refits the
accepted recipe from its original verified cache, excluding the same current
events as the candidate. Current event names apply to all older derivatives,
including when a reviewer has merged or renamed an event. Compare missed obstacle
IDs as well as totals; swapping which obstacle is missed is still a regression.
`tools/select_clearance_boundary.py` selects the smallest fitting-admissible
cutoff that adds no held-event obstacle misses and does not reduce held-event
Clear coverage. It verifies model/report/baseline/manifest hashes. This remains
consumed development calibration and does not approve deployment by itself.

The older fold helper cannot refit a CNN/hybrid baseline. For a hybrid candidate,
use identical event partitions and source exclusions for both encoder and forest
recipes; compare conditional clearance and the complete gated pipeline separately.
`tools/audit_mobilenet.py` performs common lighting/bank/original comparisons.
`ops/audit_mobilenet_release.py` is the v26 release auditor; its required paired
comparison and sequence inputs must describe the candidate recipe, never stale
evidence from a different dataset/model. Preserve hash provenance throughout.
Do not use final fitting replay alone to justify another model deployment.

Run `ops/audit_reviewed_models.py` for current human reviews, all reviewed images,
closed/transition cases and the consumed obstacle banks. Preserve zero missed
recorded obstacles, blank/noise rejection, Closed skipping clearance, and rejection
of unfamiliar/transitional views. Also run `ops/audit_clearance_lighting.py` on a
common grid for the active and candidate models. Count both false warnings and
missed obstacles; reducing warnings alone is insufficient.

Use `ops/replay_scene_sequence.py` with the existing frozen ordered clear/closing
sequence: retain Clear after confirmation without flicker and revoke Clear when
the door moves. The older sequence is consumed development evidence. Do not label
nearby copies as a new independent accuracy test.

V21's best lighting candidate reduced warnings by 22.6% on its grid, but missed
2/60 held-event original obstacles versus 0/60 for the active clearance component.
It was **not deployed**. An overnight run must not bypass that regression check.

If no candidate qualifies, keep the current model, save the failed trials and the
specific data needed. No new data is not a successful new model. Maintain a local
run ledger so repeated unchanged gaps are not presented as new findings.

## 5. Deploy only a qualifying improvement

Build a versioned bundle with `tools/build_door_first_model.py`. Create a release
audit with candidate/image hashes and all required checks, including held-event
non-regression. Use `ops/deploy_reviewed_model.py` for strict Pi replay and atomic
model-only installation with automatic rollback. That helper rejects failed
release audits and mismatched data. Do not connect GPIO or operate the garage door.
For the unchanged v19 door head, v26 records seven existing partly closing-door
Unknown outcomes under Open/blocked review labels. Never rewrite their labels or
count them as Blocked warnings. The narrow compatibility allowance requires the
actual active baseline hash and an identical door payload on actual Pi replay;
it cannot excuse a new Unknown, clearance failure, false Closed or false Clear.
An explicit `--allow-door-calibration` release may instead retain the exact
learned arrays, geometry, confidence and distance gates while appending reviewed
Closed references and tightening the optional raw contrast-quality gate. This
requires frozen unreadable quality cases and complete combined-model replay of
the consumed banks, not only their conditional clearance scores. Every prior
obstacle abstention must still match the verified baseline; all 158 bank obstacles
must warn, bank Clear IDs must be preserved, and later validation cases remain
outside fitting. Use the same strict three-observation Pi replay. Declare any
newly consumed calibration events and low-light abstention tradeoffs explicitly.

Preserve mode, camera orientation, capture settings, audio preference, original
images, current service unit/tuning and boot behavior. Never play speaker tests
overnight. Unknown continues to speak once and stay quiet; Blocked retains its
warning and confirmed Clear its chime. A healthy Unknown result is not permission
to close and is distinct from a failed camera/model.

Only after successful Pi verification, update `data/models/deployment.json`, the
desktop model report and training history. Preserve the replaced deployment's
folder/component names as `previous_model_folder` / `previous_component_folders`
so the Models page can distinguish superseded artifacts from new candidates.
Keep review data available on the LAN.
Commit/push relevant source and concise experiment notes to the existing private
repository; keep photos, labels, model weights, credentials and detailed artifacts
local under ignored paths. Record failures and unchanged runs locally as well.

### Pi 5 startup Follow rollout

Pi 5 adopted startup Follow with its November 24 evening keypad release.
Use this sequence to ship startup Follow with a qualifying model on a Pi
that still starts in Preview. Use the strict model installer first while the shutter is in Preview.
With the door still stationary Closed and the shutter at Block, retain Preview
for the service update. Archive the committed `capture_service` folder and
`ops/update_shutter_release.py` using the existing Git archive and verified SSH
workflow. Run the source updater on the Pi as root with `--host pi5-4g-garage
--boot-follow-only --model-sha256 REVIEWED_BUNDLE_SHA256`, using the checksum
from that model installation. The updater checks the parked shutter, retains
the newly verified model, restarts the service, and verifies that Follow became
armed and aligned on its own. Record both receipts as part of the same release.

### Pi 5 model reload memory

The capture process can briefly hold both LiteRT interpreters during a hot
reload. On November 27 a swap hit the capture service's 384 MiB memory cap
while the host had over 3 GiB free. The normal PID-preservation check detected
the restart and rolled the installation back. The kernel journal identified a
service-cgroup OOM kill. Monitor the service's `MainPID`, `memory.current`,
`memory.max` and the `oom_kill` counter in `memory.events` when investigating
a similar failure.

For a verified overlap shortage on this Pi, the bounded retry procedure uses
the normal strict replay and parked-shutter gate. Record the original limit
and confirm host headroom first. Arm an independent restoration action before
temporarily raising the running capture cgroup limit for the swap. The
November 27 retry budgeted 640 MiB with at least 1 GiB available on the host.
Verify steady memory is comfortably below the original limit before restoring
it, then check the same process is delivering fresh assessments, the OOM
counter is unchanged, and shutter Follow is aligned. Check those conditions
again after any rollback. The systemd unit and its boot-time limit stay intact.

## Limits of the schedule

Hourly photos give lighting coverage but can miss brief open-door or obstacle
events. They supplement manual Clear/Blocked examples; they do not establish
physical clearance or guarantee a reliable obstruction detector by themselves.
The current installation remains an advisory camera system with no opener control.

## Testing changes to the exterior-person correction

The November 29, 2026 probe found that the active three-state head could give a
single person standing outside essentially its entire Blocked score. The two
overlapping close-up views contributed 75–85% of the raw head's margin change
relative to matched empty views. The same person at the same pixel coordinates
sometimes scored Clear when composited on a different day's background.

An appearance radius fixed before this event corrected all four manual photos
and introduced zero obstacle misses on the existing 3,661-image desktop
comparison. In a new check combining each exterior pose with a box at the
threshold it newly cleared 33 of 48 synthetic JPEGs. Both sizes of gray box
were also newly cleared on all eight checked pairs on the actual Pi 5. The
candidate was rejected. The private November 29 incident report is under
`data/diagnostics/20261129-single-exterior/REPORT.md`.

When testing a correction for people outside, compare matched clear and
obstructed versions of the same scene. Include real crossings and raised
hatches alongside the synthetic cases. The following offline generator uses
the twelve existing development boxes on a floor seam registered to the
source camera view. Supply a local JSON list containing the `path` and
`sha256` of each reviewed Open/Clear original, and use a new output directory.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
data/ml-env/Scripts/python.exe ops/make_exterior_box_pairs.py SOURCES.json NEW-DIRECTORY --seam-x 365
```

The example x coordinate is for the November 29 view at row 1090 of the
720 × 1280 portrait. Recheck it against the visible seam after a camera move.
The manifest records hashes, the original image for each derivative, and its
box location. The generated depth is hypothetical. Keep every derivative
with its original event, compare both models on identical bytes, and record
new false Clears individually. Testing the background alone misses interactions
between the outside person and an obstruction at the threshold.

The November 29 evening run trained a paired exterior-clearance head on the
frozen MobileNet features. It used reviewed exterior-person scenes and matched
obstruction insertions, with separate complete older opening events for
calibration and regression checks. `tools/train_paired_exterior_head.py` fits
the frozen features and records each recipe. `tools/add_paired_exterior_head.py`
exports the learned score and bounded feature scope into the existing ONNX graph. It
preserves baseline logits, Open probability mass, every existing obstruction
veto (including the floor-box veto), and the runtime motion and confirmation
gates. Reuse the exact native encoder when compiling its downstream head.
The same-event insertions are useful for detecting regression under a controlled
change. They do not establish accuracy on a new physical opening.

For a later opening outside the previous feature scope, compare original-only
scope anchors with training-only lighting anchors using `--lighting-scope`.
Score the additional lighting profiles separately and keep a subset outside
candidate ranking. When exporting a new correction into the current graph,
use a distinct tensor namespace and verify that the existing correction and
all obstruction vetoes retain their prior decisions. Recheck simultaneous
obstructions with and without the lighting variation before release.

When the main classifier returns direct Clear on a matched obstruction, compare
its score with the paired head before changing base thresholds. The paired
exterior amendment runs only on Blocked and leaves direct decisions intact.
`tools/train_paired_obstruction_veto.py` tests a separate obstruction score and
camera-scene scope, with optional matched lighting on fitting inserts and their
Clear parents. `tools/add_paired_obstruction_veto.py` exports the resulting
one-way veto. It preserves the Closed score and total Open mass and can
withdraw either direct or amended Clear. Replay earlier quality, warning, Clear
and motion cases on the exact native bundle and report simulated results
separately from observed physical obstructions.

For the next exterior correction, reconstruct the installed graph from the
prior clearance graph and the exact selected obstruction parameters. Check
that its hash matches the deployed reference, append the new exterior head,
and reapply the same obstruction veto last. A veto that is inactive only
because the old decision is Blocked needs to be evaluated after any new Clear
amendment. If a visually Clear opening trips the older floor-box veto, compare
the original logits and replay the genuine boxes with lighting variations.
The scoped floor review requires both an originally direct Clear and the new
paired clearance evidence. Keep the legacy thresholds fixed and compare every
previous warning in the native release checks.
