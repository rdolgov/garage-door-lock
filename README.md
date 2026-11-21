# Garage Door Lock

Local garage-camera data collection and printable camera mounts. The current
setup uses a Raspberry Pi 3, a NexiGo N60 USB webcam and a SANSUI T1 Bluetooth
speaker to gather images and run an experimental fixed-view detection model.

The software collects and exports training images and can switch to local
detection. It does not operate GPIO or control the garage door.

The Pi is running the [outside-person Clear correction](capture_service/OUTSIDE_PERSON_CLEAR_20261115.md),
`garage-clear-broad-20261115T223408Z-150ffabeecf3-fp32` (November 15, 2:34:08 PM Pacific).
It corrects two reviewed person poses outside the closing path while retaining
the rear-lights-on/off hatch vetoes and earlier Clear, rear-light and motion checks.
All 135 known trunk-open originals and lighting variants remain Blocked. Actual
ONNX/FP32 comparisons cover 2,880 inputs with no earlier decision regressions;
strict Pi replay matched 35/35 sentinels. Live post-install checks passed after
the user's reboot. Prior-boot undervoltage warnings remain a power-delivery
concern; isolated validation now supports one-CPU affinity to reduce load.
A visibility filter skips
low-contrast frames and displays **Assumed closed**. Readable frames go to
one three-state **MobileNetV3-Large** with 3.04 million parameters. The
underlying calibrated v40 matched **90/96** readable held photos; six historical
held obstruction misses remain. The new Clear photos are fitting examples,
not independent proof of future lighting reliability. The [detector guide](capture_service/DETECTOR_GUIDE.md)
includes the full layer diagram, filter, thresholds, training recipe,
validation and Pi measurements. The [v40 experiment report](capture_service/CONTRAST_FILTER_V40.md)
records the model comparisons.

The [November 20 dusk-hatch candidate](capture_service/HATCH_DUSK_20261120.md)
fixes the newest raised-trunk photos and their 84 lighting variants, with no
earlier comparison regressions. Its 47-case Pi replay passed, but installation
rolled back after the live webcam stalled in its USB driver. It remains pending
webcam reconnection and successful live deployment checks; the model above is
still selected.

The earlier [MobileNet hybrid update](capture_service/MOBILENET_V26.md) adds a
fine-tuned MobileNetV3-Small encoder to open-door clearance, alongside detailed
edge features and an independent edge veto. The door-position head remains
unchanged after CNN door trials performed worse. The report records rejected
experiments, actual Pi timing, fitting overlap and remaining limitations.

The [parallel GPU experiments](capture_service/GPU_EXPERIMENTS_V27.md) use this
desktop's RTX 5090 through a separate CUDA environment. They record every trial,
including rejected door-position candidates, and keep deployment conditional on
the same recorded obstacle and event checks. The selected v27 model was
deployed: 405/405 Pi replay decisions match, Open inference is about 0.65–0.69 s,
and consumed development lighting warnings decreased from 172/495 to 111/495.
The report records the failed first refit, stricter veto, one additional synthetic
Clear-bank warning and seven existing door-position Unknown cases.

The [larger-model comparison](capture_service/LARGER_MODELS_V28.md) tests
MobileNetV3-Large, higher input resolution, a dedicated closing-strip crop and
gradient-only warning checks. It records paired obstacle/lighting outcomes and
actual Pi memory and latency, including options that performed worse.

The earlier [morning Clear correction](capture_service/RETRAINING_MORNING_V29.md)
uses four user-confirmed snapshots from 07:27 Pacific in one new fitting event.
v29 was deployed after 411/411 actual Pi replay decisions matched. All four photos
now read Open/Clear; the independent veto is retrained while the door head,
MobileNet encoder, fusion weights and runtime thresholds stay fixed. On the same
lighting grid, false warnings decreased from 146/531 to 121/531, with no added
obstacle misses. The report includes all nine veto recipes, remaining seven
closing-door Unknown results and the deployment check's transient-speech fix.

The [evening brake-light correction](capture_service/RETRAINING_BRAKE_LIGHTS_V30.md)
was deployed as v30. It adds the two Clear snapshots from 18:16 Pacific and
refits both decision forests with the existing CNN, door head and boundaries.
Both photos read Open/Clear in actual Pi replay; all 413 replay decisions match.
On the same lighting grid, false warnings fall from 135/549 to 115/549 without
added obstacle misses. These two photos are fitting examples in one event.

The [v31 capacity experiments and morning correction](capture_service/RETRAINING_CAPACITY_V31.md)
led to the previous Pi deployment after comparing six detector variants, including
new Small, Large, more deeply fine-tuned Large and higher-resolution Large CNNs.
The retained CNN with refitted forests and a depth24 veto performed best: both
07:39 Pacific snapshots read Open/Clear, lighting warnings fall from 133/567 to
120/567, and consumed Clear-bank acceptance is unchanged. No tested obstacle
misses were added. All 415 actual Pi replay decisions match the desktop; median
Open/Clear inference is about 0.70 seconds. The report preserves every trial,
fitting/held-event distinctions and the seven existing closing-door Unknowns.

The [recurring morning-warning study](capture_service/LIGHTING_GENERALIZATION_STUDY.md)
traces the failures across historical models and completes 39 fits across 13
feature/learner/augmentation recipes. The door-position head was correct; the
clearance branch failed on unfamiliar appearances. No candidate improved the
chronological morning test while preserving obstacle checks, so v31 stayed
installed at the time. The report separates correction fitting from new-event evidence and
records the whole-event holdout tooling and matched-data coverage gap.

The [night-view correction study and dashboard repair](capture_service/RETRAINING_NIGHT_V33.md)
adds a native `/simple` status-and-snapshot page and fixes a snapshot/status race.
Twenty-five new forest fits correct the latest Clear photos but regress on
reviewed closing-door cases, so v31 stayed active at the time. The report
preserves the failed comparisons, pending label clarification,
and a separately staged low-light quality repair.

The [7:46–7:49 PM photo follow-up](capture_service/TRAINING_TIME_WINDOW_V34.md)
downloads every original in that requested interval and includes its four Clear
views in four new training fits. The resulting prototypes still regress on held
Blocked cases, so the study retained v31. Exact coverage and exclusions are recorded.

The [reclassified-photo capacity comparison](capture_service/RECLASSIFIED_CAPACITY_V35.md)
trains fresh Small, Large and higher resolution Large MobileNetV3 networks on
the same corrected event split. Larger hybrids reduce false warnings but miss
obstacles in held or relit cases. All six candidates were rejected, and
the study retained v31. Separate door-stage experiments explain the movement gap.

The [95% accuracy study](capture_service/ACCURACY_TARGET_V36.md) combines
door geometry, a relighting-tolerant clearance stack, and a motion check.
It records the results on visible and unreadable archived frames separately
and provides a short validation-event recorder for future recordings.

The historical **v31 interactive model explorer** is available from the desktop review
**Models → Interactive model map** link, or `/model-explorer` on port 8766.
Its default **Start here** view is an eight-chapter, plain-English guide covering
the two questions, photo preparation, door position, convolution, channels/layers,
pooling, tree decisions, and training limitations. A sliding-filter illustration,
quadrant summaries and real early/middle/late feature maps connect the terms to
examples. The technical diagram and each layer link back to expanded explanations.
It follows five recorded scenes through the previous v31 model: door
position, calibrated crops, all 13 MobileNet encoder stages with actual feature
maps, spatial pooling, fusion/veto tree traces and fresh-frame confirmation.
Its Decision lab simulates the thresholds without controlling the Pi. The
downloadable HTML works offline. These development examples explain computation;
they are not an independent accuracy test.

Regenerate the v31 snapshot with the saved historical deployment record:

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
& data/ml-cuda-env/Scripts/python.exe tools/build_model_explorer.py --deployment review/contrast-v40/deployment-before.json
```

The builder verifies deployment/checkpoint hashes, Torch/ONNX feature parity and
exact forest evidence. Private recorded images and feature maps stay in ignored
`review/model-explorer/`, alongside the offline HTML and `garage-model-layers.svg`.
Only the builder and UI source are versioned. No training or deployment runs.

The original clearance model failed verification. Its replacement uses
higher-resolution local features and newly trained weights for the hatch,
doorway and floor. It passed replay of the historical 100-obstacle bank, while still
warning unnecessarily on some shadows and degraded images. It remains an
experimental fixed-view advisory model, with no physical opener connection.
The former pipeline checked door position first and ran a separate clear-path
model only for a confirmed open door. See [the two-model design and clear-only
experiments](capture_service/DOOR_FIRST.md). A model score is not a probability
of safety. See [retraining results](capture_service/RETRAINING_V5.md) and the
[original failed-model audit](capture_service/OBSTACLE_AUDIT.md).

The [saved-review update](capture_service/RETRAINING_V7.md) retrains both heads
from the latest reviewed labels and dusk captures. It documents recorded replay
improvements alongside the held-event generalization limits, and repairs a
browser preview-rendering hang while retaining camera operation.

The [nighttime model update](capture_service/RETRAINING_NIGHT.md) records the
earlier dark-capture experiments and the remaining false warnings on unfamiliar
events. The pipeline produces closed / open-clear / open-blocked for supported
views; unreadable or unrelated views remain unknown. Recorded replay includes
training data.

The [completed-review update](capture_service/RETRAINING_REVIEWED_V12.md)
incorporates the two final user-confirmed dark closed images. All 349 images are
reviewed, and all 20 recorded nighttime views now match. It retrains door
position, retains the unchanged open-door clearance component, and explicitly
checks blank/noise rejection before deployment.

The [clear-scene stability update](capture_service/STABILITY_V14.md)
fixes the observed blocked/clear flicker by calibrating the retained forest's
cutoff to 0.10. The recorded clear sequence has zero state changes after normal
confirmation, versus six before. It also checks the closing-door sequence and
records the remaining generalization limits.

The earlier [morning lighting and clear-path update](capture_service/RETRAINING_MORNING_V19.md)
uses five recent manual snapshots and four diagnostic closed-door views. It
handles bright closed-door lighting, morning reflections in a clear doorway,
and lit/dark empty-garage views. The report records the earlier candidates,
the quality guard, and the remaining generalization limits.

The subsequent [lighting experiments](capture_service/LIGHTING_EXPERIMENTS_V20_V21.md)
add exposure, gamma and directional-shadow training. Their best candidate reduced
lighting-grid warnings but regressed held-event obstacle rejection, so v19 remains
deployed. No snapshots newer than 07:29 PST were found during that investigation.

The latest [night snapshot correction](capture_service/RETRAINING_NIGHT_CLEAR_V22.md)
adds the three user-confirmed Clear night snapshots from 17:55 Pacific and deploys
a 128-tree clearance refit. All three originals and their 24 mild lighting/quality
variants now return Clear. Paired event checks add no original obstacle misses,
and the recorded clear sequence stays stable. The report also records the wider
lighting stress limits. Broader lighting coverage remains limited.

**Training is on demand only, as requested November 3, 2026.** Nightly training
and periodic queue processing have been removed. Ask for a training run when needed;
the [learning procedure](ops/NIGHTLY_LEARNING.md) retains its comparison and
deployment gates. The Pi gathers hourly snapshots and now also samples a freshly
detected Open door about once a minute, whether Clear or Blocked. This separate
[automatic collection](capture_service/README.md#automatic-open-door-examples)
resumes after reboot, respects the existing storage limits and needs no desktop
or browser. New captures remain unreviewed until visually labeled; model
predictions are never ground truth.

## Camera collector

For reviewing copied images and training results on this desktop, open
**http://127.0.0.1:8766/**. The separate [desktop review guide](desktop_review/README.md)
explains label corrections, provenance, exports and model evidence. Restart or
open it with `.\ops\start_desktop_review.ps1 -Open`. Its private data stays local.
Home-network review uses **http://192.168.1.54:8766/** from a phone on home Wi-Fi,
with the desktop awake. The launcher remembers `-Lan` mode; the review guide
describes its scoped firewall exception and how to return to desktop-only access.

The global **Images / Models / Training** menu includes category piles with live
counts and one-click label corrections. Corrections save immediately and move
out of a mismatching pile; **Undo last label** restores a mistaken change.
**Training** can queue a run using the latest saved reviews, or a schedule change.
There is no periodic request processing; ask Codex to process a request when ready.
Queued work is distinct from running/completed work;
only a verified qualifying candidate is deployed. See the [queue guide](ops/TRAINING_QUEUE.md).

The LAN WebUI provides a live preview, motion-triggered or interval collection,
manual snapshots, a gallery, ZIP exports, storage limits and Start/Stop controls.
English status announcements and the speaker test run locally, without cloud
speech services.

On the configured Pi, open **http://pi3-robot.local:8080/**. The dashboard is for
the trusted home network and currently has no login. Detailed operation,
dependencies and service diagnostics are in the
[collector guide](capture_service/README.md).

The WebUI and collector start automatically at boot. Collection resumes when it
was running before shutdown; pressing Stop keeps it paused across restarts.
With spoken status enabled, startup waits for a live camera and says **“Ready
to start collection.”** when paused, or **“Image collection resumed.”** when
running. Bluetooth reconnects automatically, and delayed startup speech retries
in the background. Existing images and saved settings remain on the Pi.

The installed application was tested with Python 3.12, Pillow and NumPy on
Linux. Live USB capture uses V4L2. Optional spoken audio uses `espeak-ng` and
ALSA; the configured Bluetooth route also uses BlueZ and BlueALSA.

Run the software tests from the repository root in an environment with Pillow
and NumPy installed:

```sh
python -m unittest discover -s capture_service -p 'test*.py' -v
```

Tests use fake cameras, temporary data and
mocked audio playback. A separate normal Pi reboot verified automatic startup,
camera recovery, startup speech and preservation of existing captures.

The WebUI listens on both IPv4 and IPv6 by default and reconnects after
temporary network failures. On this Pi, a scoped networkd setting retains its
addresses during brief mesh Wi-Fi handoffs. Use the explicit HTTP dashboard
link above; port 8080 does not serve HTTPS. See the collector guide for details.
Browser sleep, tab restoration and connection changes cancel obsolete reads and
request fresh status. Stale assessments are hidden after six seconds. Dashboard
previews use a smaller cached image; full captures retain their original size.
Local, bounded browser diagnostics distinguish a failed status request from an
offline Pi without recording image contents or control tokens.
Status sampling now also has a one-second budget and at most one underlying
sampler. A slow storage lock returns a retryable delayed-status response while
the independent health endpoint remains responsive. This does not diagnose
every possible client Wi-Fi or browser failure.

Dashboard polling recovery tests run with Node.js:

```sh
node --test ops/test_status_polling.js ops/test_detection_ui.js
```

Image orientation is configurable in the WebUI and persists across reboots.
The current setup uses a 90° clockwise rotation for a 720 x 1280 portrait
preview and new captures. Mount the physical webcam on its side for more
vertical coverage; existing images keep their original orientation.

## Local model training

`tools/train_scene_model.py` trains a regularized linear classifier on reviewed
CSV labels and exports JSON weights, reference features, metadata and evaluation
reports. Desktop-only dependencies are in `requirements-training.txt`. Pi
inference reuses NumPy and Pillow; no GPU or cloud service is required.

Raw captures, reviewed labels, model weights and detailed reports stay in the
ignored `data/` directory. Do not commit images or reference features: they
contain private scene information. The latest night-correction catalog snapshot
contains 399 images, including 46 saved user reviews. Its report distinguishes
fitted images, calibration snapshots, ordered motion checks and reused
evaluation evidence, with their remaining coverage limits.

The WebUI's **Detection** button pauses automatic saving and starts inference.
**Collection** restores the prior running/paused collection state. The selected
mode and detection-sound preference survive restarts. State changes announce
“Door closed,” “Door open and blocked,” “Door open and clear,” or
“Door status unknown. Do not close the door” once. Danger beeps repeat for
blocked states; a happy chime plays once confirmed clear.
Closed and unknown stay quiet after their announcements.
Snapshots remain available in either mode.
See the [collector guide](capture_service/README.md) for training,
installation and interpretation details.

## Current camera mount

The portrait NexiGo mount reuses the **50 mm rail clip** and removable side arm,
and replaces the landscape platform with a carrier that holds the camera on
its side. The portrait camera socket sits nominally **100 mm past the end of
the 110 mm back plate**, aimed perpendicular to that plate's long axis and
downward. The earlier landscape carrier's socket position is 75 mm past the end.

- [Portrait-carrier v2 print project](print/camera-mount-portrait/portrait-platform-v2-X2D-PLA.3mf):
  one replacement carrier, using the same M5 tilt hardware. Print this instead
  of the landscape camera platform when mounting the camera sideways. Revision 2
  opens the full M5 passage and fixes the native mesh export so slicing retains
  the bolt hole.
- [Clip-and-arm print project](print/camera-mount-remaining/camera-mount-remaining-X2D-PLA.3mf):
  the full rail clip and side arm together, with their receiver, adapter and tilt
  fork integrated. These parts work with either camera carrier.
- [Portrait fitting and assembly guide](cad/camera_mount/PORTRAIT.md).
- [Print settings, hardware and assembly guide](print/camera-mount-remaining/README.md):
  X2D 0.4 mm nozzle, PLA, 0.20 mm layers, five walls, 40% gyroid, supports and brim.
- [Mount dimensions and CAD details](cad/camera_mount/NEXIGO.md).
- [Tripod-screw fitting guide](cad/tripod_fit/ATTACH_CAMERA.md).

The printed B14 screw is a fit prototype. Its extra length does not establish
the camera socket's usable depth; check engagement with the platform and
spacer stack. Use a suitable metal tripod screw for the final attachment.
The full mount's physical retention and stiffness still need checking after
printing. Older CAD variants are retained as design history.

## Repository layout

| Path | Contents |
| --- | --- |
| `capture_service/` | Collector, WebUI, camera/audio support and software tests |
| `desktop_review/` | Desktop image annotation review and training evidence dashboard |
| `ops/` | Deployment, speaker setup, live checks and reboot verification scripts |
| `cad/camera_mount/` | Parametric mount generators, STEP/STL exports and design notes |
| `cad/tripod_fit/` | Camera screw/platform fit prototypes and attachment instructions |
| `cad/` | Earlier sensor and enclosure prototypes |
| `print/` | Printable projects and preparation scripts |

Primary CAD geometry is STEP; STL and Bambu 3MF files support printing. The
Python generators use build123d and the installed CAD skill's `cadgen` runtime.
[requirements-cad.txt](requirements-cad.txt) records package versions, but does
not by itself provision the CAD skill's command-line tools or viewer.

Runtime captures, credentials, caches and machine-specific review/export
archives stay local. Authored software, setup scripts, design sources and
printable STEP/STL/3MF artifacts are retained in the repository.

Check native print-mesh exports with the CAD dependencies installed:

```sh
python -m unittest discover -s print -p 'test_native_mesh.py' -v
```

These regression checks verify shared 3MF vertex indices, a closed indexed
mesh and an open bolt bore without silently repairing the exported mesh.
