# Garage Door Lock

A fixed camera watches the path of a garage door. A parked car can clear the
factory photo-eye near the floor while its raised hatch still reaches into the
doorway. A Raspberry Pi uses the camera view to report **Closed**, **Open and
clear**, **Open and blocked**, or **Unknown**. It serves a local dashboard,
announces status changes, and can position a small shutter in front of the
factory photo-eye. The opener runs its own door and reversal logic.

**Current deployment · November 30, 2026.** The Pi 5 runs the three-state
MobileNetV3-Large model with selective FP16 arithmetic in Google LiteRT 2.1.2.
The model describes this particular camera view. It can miss a real obstruction,
including a raised hatch. [CPU runtime and deployment](capture_service/SELECTIVE_FP16_PI5.md)

[Model and decisions](#how-a-frame-becomes-a-decision) · [System architecture](#system-architecture) · [Training](#local-model-training) · [Validation results](#reading-the-results)

## How a frame becomes a decision

The NexiGo N60 is mounted on its side. The capture service rotates each frame
90° clockwise, giving the detector a **720 × 1280** portrait view. A wide lens
can see the driveway as well as the opening. Three overlapping crops let the
network consider both the whole scene and details near the door.

```mermaid
flowchart TB
    accTitle: Garage image classification
    accDescr: A visibility filter sends readable frames through a three-view neural network. The runtime checks the scores and recent frames before publishing a door status.
    view["Fresh portrait frame"] --> check{"Visibility check"}
    check -->|Invalid, blank or noisy| unknown["Unknown"]
    check -->|Very low local contrast| assumed["Assumed closed"]
    check -->|Readable| crops["Three RGB views<br/>192 × 320 pixels each"]
    crops --> encoder["Shared MobileNetV3-Large<br/>15 inverted residual blocks"]
    encoder --> pool["2 × 2 spatial pooling<br/>Mean and max per quadrant"]
    pool --> head["Garage classifier and corrections<br/>23,040 features → three scores"]
    head --> policy["Thresholds, motion check<br/>and Clear confirmation"]
    assumed --> policy
    policy --> result["Closed · Open and clear · Open and blocked · Unknown"]

    classDef frame fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef learned fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef rule fill:#fef3c7,stroke:#a16207,color:#422006
    classDef published fill:#dcfce7,stroke:#15803d,color:#052e16
    class crops,encoder,pool,head learned
    class view,unknown frame
    class check,assumed,policy rule
    class result published
```

**Visibility.** The service rejects a disconnected camera, stale frame, wrong
orientation, or invalid geometry. The filter measures contrast in an upper-left
patch of the door. It reduces that patch to 10 × 15 grayscale pixels and
subtracts the 5th percentile from the 95th. A range below **0.5** on a 0–255
scale skips the network and yields **Assumed closed**, with no confidence or
clearance score. A completely uniform frame or one that fails the noise check
yields Unknown. A genuinely open garage in deep darkness can also trigger the
Closed assumption. [Filter implementation](capture_service/joint_scene.py)

![Three crops drawn to scale on the same portrait frame: the full image, a tall left strip, and a lower doorway window.](capture_service/diagrams/camera-views.svg)

**What the network learns.** Each crop is resized with padding to preserve
shape, then normalized using the ImageNet RGB means and standard deviations.
Three concurrent encoder instances process the crops using the same weights.
The runtime combines their features before the final two encoder blocks and
decision heads, which run together in FP32.
Starting from ImageNet-pretrained MobileNetV3-Large, each view produces 960
feature maps of 10 × 6 cells. Pooling each quadrant separately lets the classifier
distinguish a strong response above the car from the same response near the floor.
The three views contribute 7,680
features each. The base encoder and three-class head have **3,041,075 parameters**.
The two deployed graph files total **12.75 MiB**, including corrections. Their output
describes the scene as a whole. A Clear score expresses confidence in a learned
appearance. Measuring the hatch's distance to the door would require different
information. [Layer-by-layer guide](capture_service/DETECTOR_GUIDE.md#input-layers-and-output) · [Pi runtime](capture_service/split_litert_scene.py)

**How a hatch mistake is corrected.** Two nighttime snapshots showed a raised
hatch with the rear lamps off. The previous model gave both a Clear score above
0.999999. The deployed update compares 1,920 existing features from the top-right
quadrant of the full view with two reviewed hatch examples. A close match in an
established Open scene shifts its Open score to Blocked. Earlier corrections also
handle specific Clear scenes, such as rear-light reflections. A separate
correction recognizes the reviewed view of a person at the exterior keypad.
The corrections
reuse the same network features and run inside the exported graph. [Nighttime hatch fit](capture_service/HATCH_NIGHT_20261121.md) · [Clear-scene correction](capture_service/CLEAR_CORRECTION_20261114.md)

**How the Pi publishes a state.** The runtime converts the three network
outputs to scores with softmax and applies these rules in order. Open score
means `1 − Closed score`.

| Frame evidence | Result |
| --- | --- |
| Closed score ≥ 0.95 | Closed |
| Open score < 0.85, after the Closed check | Unknown |
| Open established and Clear score ≥ 0.9999 | Clear candidate |
| Open established and clearance remains below threshold | Open and blocked. An optional learned Clear correction can promote the frame only if it passes the Open and Clear thresholds and improves Clear-versus-Blocked log odds by at least 3.538 (rounded). |

The **motion check** compares the door region across frames. When it sees the
door start moving, it withdraws Clear and suppresses Closed. Blocked can still
be reported during travel. After two quiet motion comparisons, publishing Clear
requires **three consecutive fresh Clear predictions**. A frame older than three
seconds yields Unknown. This is why the dashboard can correctly show Unknown
while an individual frame already looks clear. [Motion check](capture_service/door_motion.py) · [State and freshness logic](capture_service/detection.py)

## System architecture

The Pi can keep detecting with the desktop asleep. The desktop stores reviewed
images, fits models, and sends a validated bundle back to the Pi.

```mermaid
flowchart TB
    accTitle: Garage camera system
    accDescr: The Pi processes live video locally. Saved photos go to desktop review and training. A validated model returns to the Pi, which serves the dashboard and drives the speaker and shutter.
    cam["NexiGo USB camera"] --> capture
    subgraph pi["Garage · Raspberry Pi"]
        capture["Capture service<br/>V4L2, rotation, latest JPEG"]
        decide["Local inference and state confirmation"]
        photos["Saved snapshots and collection sessions"]
        capture --> decide
        capture --> photos
    end
    capture -->|Live preview| ui["LAN dashboard<br/>Preview, status and controls"]
    decide -->|Door status| ui
    decide --> sound["Sansui Bluetooth speaker<br/>Voice and warning cues"]
    decide --> flag["USB servo controller<br/>Encoder-checked photo-eye shutter"]
    subgraph desktop["Desktop · review and training"]
        review["Image archive and review UI"]
        train["GPU training and calibration"]
        validate["Compare with active model<br/>Replay on target Pi"]
        review --> train --> validate
    end
    photos -->|Hash-verified originals| review
    validate -. Verified model bundle .-> decide

    classDef edge fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef lab fill:#ede9fe,stroke:#7c3aed,color:#2e1065
    classDef device fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style pi fill:#eff6ff,stroke:#93c5fd,color:#172554
    style desktop fill:#f5f3ff,stroke:#c4b5fd,color:#2e1065
    class capture,decide,photos edge
    class review,train,validate lab
    class cam,ui,sound,flag device
```

| Interface | What happens |
| --- | --- |
| **Pi dashboard** · port 8080 | Shows the camera, model, frame age and published state. Use `/simple` for lightweight status and snapshots, or `/shutter` for the requested endpoint and encoder feedback. [Pi dashboard on the home LAN](http://pi5-4g-garage.local:8080/) |
| **Audio** | A state change is spoken once. Confirmed Clear adds a chime. Blocked repeats warning beeps. Closed and Unknown stay quiet after the announcement. [Audio controls](capture_service/README.md#audio-and-spoken-status) |
| **Photo-eye shutter** | In Follow mode, fresh stationary Clear raises the flag out of the beam. Blocked, Closed, or Unknown requests the lowered position. Door travel holds the position. The controller checks the encoder, retries a missed endpoint once, and stops following on a persistent fault. The startup-Follow release enables Follow after restart when both endpoints are saved and waits for a fresh stationary assessment before moving. [Follower](capture_service/shutter_follow.py) · [Mechanical design](cad/eye_shutter/COMPACT.md) |
| **Desktop review** · port 8766 | Images saves one-click label corrections. Spot checks compares the Pi’s recorded decision with two independent visual reviews and flags disagreements. Models shows evaluation evidence. Training queues an on-demand run. [Spot checks on home Wi-Fi](http://192.168.1.54:8766/#spot-checks) · [Review guide](desktop_review/README.md) · [Queue policy](ops/TRAINING_QUEUE.md) |

## Local model training

1. **Collect and review.** The Pi can save manual snapshots or collect by motion
   or interval. An hourly timer and a sampler for confirmed Open views add
   coverage during normal use. The latter saves at most once per minute. Manual,
   hourly and automatic Open snapshots expire from the Pi after seven days;
   desktop copies have independent retention. The desktop verifies original
   file hashes and keeps reviewer corrections and event IDs. Visual review
   supplies the labels. The original prediction stays available for comparison. [Capture and retention](capture_service/README.md#automatic-open-door-examples) · [Desktop review](desktop_review/README.md)
2. **Fit and calibrate.** Keep an opening event and all its nearby frames and
   lighting variants in one partition. The base model used 315 readable fitting
   photos across 19 events, with 24 separate calibration photos. Training on the
   desktop GPU first tuned the new head, then the last four encoder stages.
   Weighting by event and class limited the influence of long bursts. Exposure,
   gamma, color, and directional lighting varied during fitting. Later hatch
   fixes used the frozen encoder and compared narrow corrections against the
   active model. [Training recipe](capture_service/DETECTOR_GUIDE.md#training-and-calibration) · [Joint-model trainer](tools/train_joint_scene.py)
3. **Compare and deploy.** Compare candidate and active decisions on the same
   inputs, including held events, difficult lighting, and ordered clear and
   closing sequences. Count obstructed views called Clear **and** obstructed
   views called Closed. Replay the selected export on the target Pi. The installer
   verifies hashes, activates the model atomically, checks live frames and saved
   settings, and can restore the prior bundle on failure. Photos, review labels,
   model weights, and private replay records stay local. [Deployment helper](ops/deploy_reviewed_model.py) · [Pi migration guide](ops/GARAGE_PI_MIGRATION.md)

### Reading the results

| Test | Result | What it measures |
| --- | --- | --- |
| Historical readable holdout | **90/96** correct | The base model identified 51/51 Closed, 28/28 Clear, and **11/17 Blocked**. Three obstructions were called Clear and three Closed. Those six misses remain. Another 12 dark photos took the Closed shortcut and are excluded from the 96. |
| November 21 hatch correction | **2/2** originals and **28/28** lighting variants called Blocked | Both photos came from one event used to fit the correction. Future hatch events still need separate evaluation. |
| November 23 exterior keypad correction | **3/3** originals and **42/42** lighting variants called Clear | The snapshots show a person outside the closing plane. All examples came from one event used to fit the correction. |
| Regression comparison | **3,000/3,000** earlier decisions preserved | Includes previously correct decisions and previously known errors. |
| Pi 5 replay | **60/60** agreed with desktop policy | Checks the exported model and final state on the device using three fresh observations per case. |

The keypad training results were established with
`garage-clear-keypad-20261124T032447Z-a0e23be6b783-fp32`.
The selective FP16 runtime preserved all decisions on the 60-case Pi replay
and on the 131-image evaluation. [Held-photo breakdown](capture_service/CONTRAST_FILTER_V40.md) · [Keypad deployment evidence](capture_service/KEYPAD_CLEAR_20261123.md) · [FP16 verification](capture_service/SELECTIVE_FP16_PI5.md)

The November 24 exterior-person trial corrected two false Blocked warnings
from one event. Each of three full MobileNetV3-Large retrains corrected both
frames and added obstacle misses in the 131-photo held set. The selected
correction kept the encoder and all eight obstacle vetoes. It preserved the
124/131 held result and all 3,045 historical decisions. The split
LiteRT export matched all 70 Pi 5 replay cases, including 29 known obstacles,
and preserved the recorded closing and raised-hatch sequences. The two
new photos were fitting examples. Only 6/28 synthetic lighting variants
from that event were classified Clear.

Pi 5 loaded `garage-clear-exterior-20261124T161354Z-4715dbc7844c-fp16-b14`
at 8:25 a.m. Pacific on November 24.

The later November 24 keypad fit covered three new views of a person outside
the jamb. It gives more weight to the lower and left parts of the existing
network views and retains every obstacle veto. The new export called the
three fitting photos and two earlier exterior photos Clear. It still called
the doorway-crossing control Blocked, preserved 3,077 previous decisions,
and matched the extended 88-case Pi 5 replay. It cleared 26 of 42 synthetic
lighting variants of the new event.

Pi 5 loaded `garage-clear-keypad-20261124T165208Z-0ff0a4c92100-fp16-b14`
at 8:57 a.m. Pacific after the strict replay and live checks passed.

The November 24 evening keypad update cleared four photos of a person
outside the lit jamb. Two photos fit the update and the two adjacent views
stayed out of fitting. The exported model preserved all 3,130 earlier
decisions and passed the extended 110-case Pi 5 replay, including the
new vehicle-crossing control. Pi 5 loaded
`garage-clear-keypad-20261125T021821Z-78a1a193c7d6-fp16-b14` and verified
automatic shutter Follow on the same service restart.

The November 26 daytime keypad update learned from five snapshots of a
person standing outside the jamb. Pi 5 replay called all five Clear and
matched the previous model's decisions on all 131 held images. The
137-case activation replay kept all 31 labeled obstructions Blocked.
Pi 5 loaded `garage-clear-keypad-20261127T005014Z-b4df05d5d4a1-fp16-b14`
at 4:55 p.m. Pacific and verified fresh live detection and shutter Follow.

On November 27, four morning keypad photos reproduced a false Blocked warning.
Replacing the exterior-person region with empty driveway pixels cleared the
warning in all eight paired tests. Replacing pixels on the car side changed
none. The new clearance layer learns which image features distinguish keypad
poses from obstructions. Its fitting and ONNX export can be reproduced with
[`fit_weighted_clear_scene.py`](tools/fit_weighted_clear_scene.py).

Pi 5 loaded `garage-clear-keypad-20261127T173045Z-cd59a70e9c4b-fp16-b14`
at 9:37 a.m. Pacific. All four snapshots and 56 lighting variants now replay
as Clear. A person crossing the threshold stayed Blocked in the original and
all 14 lighting variants. The device matched all 202 release cases and kept
identical scores on all 131 held photos (124 correct). The four new photos
come from one event. Live detection, camera preview and shutter Follow passed
after installation.

The November 27 afternoon driveway trial covered eight manual photos, from
beside the keypad to the near left edge of the camera view. The morning
model warned on seven. Four photos fitted the new clearance layer and four
other poses helped select it. The layer uses a reference for each fitting
pose and gives more weight to features in the doorway. The trainer's
`--recipe doorway-exemplars` option reproduces the exported ONNX graph.
The earlier `mean-pose` recipe remains reproducible.

Pi 5 installed `garage-clear-keypad-20261128T003547Z-aa83f7b43c61-fp16-b14`
at 4:50 p.m. Pacific. All eight manual photos replayed as Clear. The Pi
matched the desktop on 279 release cases, kept all 32 labeled obstruction
warnings, and returned identical probabilities on all 131 held photos
(124 correct). One of two outside-person photos from a separate morning
event still warned. After an initial memory-related rollback, the verified
swap used temporary service headroom and restored the original 384 MiB
limit. Live camera, detection and shutter Follow passed.

The November 28 morning run reproduced false Blocked warnings on five
manual photos of a person outside. The first fit missed the nearest pose
after a driveway car left. A revised layer used four reference poses,
weighted MobileNet features and lighting-calibrated clearance margins.
The `lighting-exemplars` trainer recipe reproduces its ONNX graph.
On Pi 5 the five originals went from 0/5 to 5/5 Clear, and fourteen
lighting variants of the pose excluded from fitting went from 0/14 to
14/14 Clear. All 32 labeled obstructions in the release replay still
warned. All 131 held probabilities were identical, with 124 correct.
One older false warning remained on a separate outside-person event.
At 10:56 a.m. Pacific the Pi 5 loaded
`garage-clear-keypad-20261128T184651Z-e551cb555c3c-fp16-b14`. The live
camera supplied a fresh frame and shutter Follow matched the Closed state.

That evening, six matched MobileNetV3-Small trials compared the full photo
with two doorway masks. All three selected clearance heads corrected the
three afternoon driveway warnings and kept the furniture crossing Blocked.
The conservative mask added two false Clear results on lighting variants of a
real threshold obstruction. The narrow mask also cleared an ambiguous
equipment scene and hid part of the near-side door path. Neither qualified
for installation. [Comparison, geometry and reproduction](capture_service/DOORWAY_MASK_GEOMETRY.md)

On November 29 a desktop prototype estimated the person's position relative
to the floor threshold and checked the doorway independently for obstructions.
It located the outside person on all four reported photos. The combined
classifier still warned on all four, and a more permissive version missed
simulated boxes and carried rods. The Pi kept its existing model.
[Spatial detector design and evaluation](tools/spatial_clearance/README.md)

The November 30 stationary-doorway replay isolated a false floor-obstruction
warning on one of three photos taken with the door fully open. A separate
reference match can review that particular warning when the scene classifier
already sees a clear opening. The match uses selected MobileNet features and
references calibrated with small brightness, translation and JPEG changes.
The separate obstruction veto still has the final decision. The detector
continues to drop Clear on one Blocked frame and restore it after three
consecutive Clear frames. The graph change can be reproduced from the
earlier reference bundle and the local calibration with
[`tools/add_stationary_floor_scope.py`](tools/add_stationary_floor_scope.py).
The Pi replay went from one to ten Clear decisions after confirmation on
the ten readings in that incident sequence. The 2,436-image regression
changed only the false warning and one brightness variant. All 347
expected obstruction warnings passed the final 704-case policy test.
The verified release is `garage-empty-floor-20261130T172639Z-0ea1916d5d2a-fp16-b14`.
The live check confirmed a fresh camera feed and shutter alignment while
the door was closed.

That evening the Pi again warned while someone stood by the outside
keypad. Its main scene classifier called ten of eleven manual photos
Blocked while identifying the door as Open in all eleven. Uniform
brightness changes of plus or minus 12% kept every decision. In a
matched-scene experiment, moving the person-shaped image region between
the keypad photo and the empty view flipped the prediction both ways.
Moving just the shadow kept both decisions. The additional fitted
clearance branch uses the existing MobileNet features and runs before
the final obstruction veto.
[`tools/add_keypad_clearance_branch.py`](tools/add_keypad_clearance_branch.py)
exports the branch from the earlier ONNX graph and local fitted parameters.
Pi replay classified all eleven reported photos as Clear. A comparison
across 3,080 images preserved all previous obstruction and closing
decisions and corrected the eleven local fitting warnings, including one
nearby automatic snapshot. The independent motion guard still reported
Unknown on two frames from the person's walk past the camera, where
their head and shoulders crossed its tracked image region. A separate
empty dusk opening continued to trigger warnings.
At 6:12 p.m. Pacific the Pi 5 loaded
`garage-keypad-20261201T015327Z-4d30c4b3c0df-fp16-b14` after all 943 strict
policy checks passed, including 574 obstruction warnings. The live checks
confirmed the camera and shutter Follow with the door closed.

The 7:25 p.m. keypad visit reproduced the issue in a second opening. The
base scene model warned on five of seven photos. All seven were outside
the earlier correction's appearance range. Removing the parked car from
one image kept its warning, while removing the exterior person's image
region restored Clear. The repeat fit balances both reviewed openings and
adds a separate score and match ahead of the same final obstruction veto.
[`tools/add_repeat_keypad_branch.py`](tools/add_repeat_keypad_branch.py)
reproduces the repeat export from the verified earlier graph and the
local fitted parameters.
The Pi replay recovered all seven photos and retained earlier obstruction
decisions across 3,470 inputs. All 1,061 strict policy cases passed,
including 685 warnings. Three later real photos stayed Clear with the
outside car's headlights on and then after it left. At 7:50 p.m. Pacific
the Pi 5 loaded `garage-keypad-repeat-20261201T033015Z-494ccd9fa1c8-fp16-b14`.
The live camera showed Closed and shutter Follow was aligned.

A third keypad visit at 7:53 p.m. produced six false Blocked warnings.
The existing scene model saw an open door, but the appearance match
rejected all six outside poses. The motion guard stayed inactive for
this sequence. The new fit uses three reviewed openings and pairs
synthetic exterior variations with corresponding obstructions. It feeds
the existing guarded clearance branch, with the independent obstruction
veto applied last.
[`tools/add_multievent_clearance_branch.py`](tools/add_multievent_clearance_branch.py)
reproduces its export from the previous reference graph and local fit.
The Pi classified all six reports as Clear in replay and passed all
1,204 strict policy checks, including 822 expected obstruction warnings.
A later headlight burst still produced false warnings on all seven
held person-outside photos. At 8:17 p.m. Pacific the Pi loaded
`garage-exterior-multievent-20261201T035829Z-a5edf29a25d7-fp16-b14`.
The camera and shutter alignment were verified while Closed.

The earlier held 8:02 p.m. headlight burst was the next set of seven
reviewed Clear originals. That burst belongs to the same physical
opening as the 7:53 p.m. photos, under different lighting. Fitting
compared a conventional appearance distance with a learned projection
from 768 MobileNet features to 20 dimensions. Both retain the
independent obstruction veto. The projected candidate accepted more
small camera and lighting variations of the fitting photos. A separate
held comparison showed no advantage on previously unseen real poses.
[`tools/add_headlight_clearance_branch.py`](tools/add_headlight_clearance_branch.py)
reproduces both candidate exports from the protected reference graph.

On November 30 at 8:45 p.m. Pacific the Pi loaded
`garage-exterior-headlights-20261201T042247Z-9a1c68de05d9-fp16-b14`.
All seven reported fitting photos replayed as Clear. The comparison of
4,578 images found no added obstruction misses. The 1,349-case strict
policy replay preserved all 960 obstruction warnings and the ordered
closing and raised-hatch sequences matched the active baseline. The
camera and shutter alignment were verified while the door was Closed.

The farther-driveway pose in frame #506 failed the previous appearance
and clearance-score checks. A separate fit uses an independent clearance
score and a local diagonal distance over 192 selected MobileNet features.
Its fitting data contains three originals from one opening and matched
obstruction examples under several lighting conditions. It retains the
existing encoder and requires the legacy floor and final obstruction
checks before emitting Clear. The exact graph can be reproduced with
[`tools/add_farther_outside_clearance_branch.py`](tools/add_farther_outside_clearance_branch.py).

In the Pi replay, #506 and 19 camera and lighting variants changed
from Blocked to Clear. All 41 simulated obstruction warnings built
from #506 stayed Blocked, and the 4,837-image comparison found no
added obstruction misses. Separate simulations on two neighboring
backgrounds retained 19 existing misses.

The strict policy replay passed all 1,367 cases and retained 977
warnings. At 10:06 p.m. Pacific on November 30, the Pi 5 loaded
`garage-farther-outside-20261201T054334Z-4b5da537783c-fp16-b14`.
The live camera and shutter alignment were verified while Closed.

On December 1, an empty garage bay produced false Blocked warnings
in two morning openings, including one view with nobody in frame.
A fit covering both openings uses 768 selected MobileNet features
and retains the floor and final obstruction vetoes. The compiled
Pi model corrected the three original photos and 57 fitting-derived
lighting variants across 5,850 native comparisons. All 40 matched
obstruction warnings remained Blocked. Three older monitored
empty-bay views still produced false warnings. The exact fit can
be exported with
[`tools/add_empty_bay_clearance_branch.py`](tools/add_empty_bay_clearance_branch.py).

The detector revokes Clear immediately on a Blocked result and
requires two consecutive seconds of fresh Clear evidence to restore
permission after that interruption. A recent Clear phrase and chime
are also coalesced when a brief interruption ended before any other
status speech or warning finished.

The Pi 5 loaded
`garage-daylight-empty-bay-20261201T184443Z-7dad0b87eaf5-fp16-b14`
and the new recovery and audio logic on December 1 at 11:10 a.m.
Pacific. The 1,416-case policy replay retained all 1,017 obstruction
warnings. Live camera freshness and shutter alignment were verified.

The next December 1 evening review reproduced five Clear scenes
with the person outside that the Pi reported as Blocked. All five
fell outside the existing exterior appearance ranges. Controlled
image edits isolated two separate signals: the exterior person and
shadow that triggered false warnings, and a raised hatch that
correctly triggered a warning with the person still outside.

Both broader fits trained on previous openings missed all five
untouched new photos and added misses to the obstacle comparison.
The selected fit uses a separate score, 256 selected features and
30 appearance anchors. It corrects the five reported photos and
their nearby automatic frame with the existing motion, floor and
obstruction checks. All five actual hatches and 16 older real
obstructions retained their warnings. The measured gain was specific
to this opening, and the earlier outside-person false warnings in the
historical trace remain. Reproduce the exact graphs with
[`tools/add_exterior_event_clearance_branch.py`](tools/add_exterior_event_clearance_branch.py).

At 6:54 p.m. Pacific the Pi 5 loaded
`garage-exterior-events-20261202T022738Z-b11d27796862-fp16-b14`.
The native comparison covered 6,914 images, and all 1,495 strict
policy cases passed, including 1,071 obstruction warnings. The
camera and shutter alignment were verified while Closed.

Another December 1 evening opening exposed four false Blocked decisions
among five snapshots of a person outside. Replacing the person pixels
cleared all five raw warnings in the longer capture burst. Pasting those
pixels onto four reviewed Clear backgrounds restored all 20 warnings.
The side camera projects part of the driveway into pixels the closed
panel also covers. A ground-contact cue can locate feet, while elevated
obstructions such as a raised hatch need separate evidence.

The three-region prototype retained 52 of 52 new simulated obstruction
warnings but also warned on all 12 newly reviewed Clear images. A mask
prototype suppressed 30 of the 42 warnings the active model produced
on that same challenge. Fitting-only shifts and rescaling of the person
did not improve an earlier, held same-opening view. Those experiments
remain offline.

The bounded update fits a clearance score on frozen MobileNet features
using five reviewed stills, their lighting variants and matched
obstruction examples. It compares 256 selected feature dimensions with
30 matching anchors and keeps the existing floor and final obstruction
checks. The earlier held outside-person view remains a false warning.
The exact graph is reproducible with
[`tools/add_exterior_event_clearance_branch.py`](tools/add_exterior_event_clearance_branch.py).

At 8:09 p.m. Pacific the Pi 5 loaded
`garage-exterior-compat-20261202T033723Z-2f0caa90ef1e-fp16-b14`.
All five submitted photos replayed Clear. The 7,700-case native comparison
changed four originals and 44 fitting lighting variants. All 1,549 strict
policy cases passed, including 1,113 obstruction warnings. The new paired
obstruction challenge retained 42 warnings and the same ten existing
misses. The live camera and armed shutter alignment were verified while
Closed.

On December 2, the rolling incident history captured false floor-obstruction
warnings both with the car's rear lamps on and with them already dark. The
update fits a narrow appearance match on frozen MobileNet features using nine
reviewed originals and their fitting-only lighting variants. The match helps
the existing floor check distinguish that clear doorway from small obstructions.
It still requires the existing clearance evidence and keeps the final independent
obstruction veto. A stable Softplus calculation also prevents an older driveway
score from overflowing in the compiled Pi head. The exact graph is reproducible
with [`tools/add_rear_lamp_floor_scope.py`](tools/add_rear_lamp_floor_scope.py).

In 7,799 paired Pi 5 comparisons, the ten decision changes all corrected false
warnings from the reported opening. All 22 reviewed frames from that opening
replayed Clear, including 13 kept outside fitting. All 16 photographed
obstruction controls still warned, including four small floor boxes. The
saved closing sequences issued zero Clear decisions during motion. Two false
warnings from a separate held opening and existing simulated obstruction
misses remain.

At 4:48 p.m. Pacific the Pi 5 loaded
`garage-lamp-floor-20261203T002227Z-5c93b5e60305-fp16-b14`.
All 1,626 strict policy cases passed, including 1,143 obstruction warnings.
The live camera and armed shutter alignment were verified while Closed.

On December 3, three evening photos with a person outside the doorway
reproduced false Blocked warnings. The rear-lamp floor veto was inactive.
Swapping the outside person region between matched frames induced and removed
the warnings. Most of the keypad example's raw score change came from the
two overlapping close-up crops. A separate pose check also found outside
people in real raised-hatch and floor-box photos. Person position alone is
insufficient evidence about the rest of the doorway.

A desktop study fit 12 clearance recipes, then tested 20 single-scope and 12
split-scope variants. The selected offline candidate uses a tight learned
appearance check for near-cutoff warnings and a wider one only for strong
warnings with learned Clear evidence. The compiled Pi comparison corrected
all three photos and preserved the other decisions on 284 exact cases and
the saved motion sequences. All 130 focused policy cases passed, including
107 obstruction warnings. Earlier false warnings and previously missed
synthetic obstructions remain. The preceding model is still the live
release. Reproduce the candidate from the local fitted parameters with
[`tools/add_exterior_event_clearance_branch.py`](tools/add_exterior_event_clearance_branch.py).

### Separate person and obstruction checks

The spatial clearance branch learns three independent scores over the shared
MobileNet features. The two person scores distinguish someone on the driveway
from someone intersecting the door plane. The third score checks for another
object in that plane, including a floor box or a raised hatch. The paired
training examples include obstructions in scenes where someone is outside.

```mermaid
flowchart LR
    Features["Spatial MobileNet features"] --> Outside["Person outside"]
    Features --> Crossing["Crossing the door plane"]
    Features --> Other["Other path obstruction"]
    Outside --> Candidate["Consider Clear with positive exterior evidence"]
    Crossing -->|"Require low crossing score"| Candidate
    Other -->|"Require low obstruction score"| Candidate
    Candidate --> Veto["Existing floor and obstruction checks"]
    Veto --> Motion["Motion check and Clear confirmation"]
```

This branch supplies additional evidence to clear a prior warning. Existing
door state, camera-quality limits, obstruction vetoes and motion confirmation
still apply. The release keeps the prior keypad correction for the three
reported evening photos and uses the independent path checks to recover some
earlier held views. The heads share the installed image encoder and stay within
the existing Pi model-size limit.

An additional near-cutoff warning requires both crossing and other-obstruction
evidence. It corrected an actual raised-hatch photo that the Pi previously
accepted at the edge of the Clear cutoff. The other 15 later comparison
frames kept their previous decisions. The hatch photo informed this warning
and is calibration evidence. Earlier corrected photos are development
evidence because their opening contributed related threshold-calibration data.

At 8:21 p.m. Pacific on December 3 the Pi 5 loaded
`garage-spatial-clearance-20261204T035243Z-d6839c1d87a7-fp16-b14`.
The 7,934 paired native cases yielded 12 false-warning corrections and one
raised-hatch correction. All 1,704 strict policy cases passed, including 1,200
obstruction warnings. The live camera and armed shutter alignment were
verified with the door Closed.

[Independent head training](tools/train_spatial_clearance_heads.py) ·
[Model exporter](tools/add_spatial_clearance_heads.py)

### December 5 daylight recurrence

The latest mixed-person snapshot scored 99.943% Clear on the installed Pi,
below the 99.99% cutoff. Two nearby frames with just the person outside
scored strongly Blocked. In paired edits, replacing the outside-person
region cleared all six comparisons. Replacing only the indoor-person region
kept both warnings. The independent obstruction vetoes did not fire.

The offline candidate adds a fitted appearance and clearance check for
that opening. The compact graph preserved all 8,560 historical desktop
decisions and corrected the three manual warnings in the 503-case native
comparison. It retained the 17 photographed obstruction warnings, including
the prior raised-hatch correction. The current Pi release stays selected.
The clearest next architecture comparison is direct supervision of
person-to-door-plane position and a separate upper/floor object check on
held physical openings. [Daylight candidate exporter](tools/add_daylight_clearance_scope.py)

## Current camera mount

The portrait NexiGo mount uses a **50 mm rail clip**, a removable arm, and a
tilting carrier. The camera socket sits nominally **100 mm past the end of the
110 mm back plate**. The camera points perpendicular to that plate and tilts
down toward the opening. Use the printed B14 screw to check fit and a suitable
metal tripod screw for final attachment. [Portrait fitting guide](cad/camera_mount/PORTRAIT.md) · [Mount dimensions](cad/camera_mount/NEXIGO.md) · [Tripod screw and spacers](cad/tripod_fit/ATTACH_CAMERA.md)

- [Rail clip and side arm print project](print/camera-mount-remaining/camera-mount-remaining-X2D-PLA.3mf) and [PLA print settings and assembly](print/camera-mount-remaining/README.md)
- [Portrait carrier v2 print project](print/camera-mount-portrait/portrait-platform-v2-X2D-PLA.3mf) with the through-hole for the M5 tilt hardware

## Repository layout

| Directory | Contents |
| --- | --- |
| [capture_service/](capture_service/) | Pi capture service, classifier, motion policy, dashboards, audio, and shutter control |
| [desktop_review/](desktop_review/) | Image labeling, model evidence, and training queue UI |
| [tools/](tools/) and [ops/](ops/) | Desktop training, capture sync, device replay, installation and rollback |
| [cad/](cad/) and [print/](print/) | Parametric hardware models, assembly instructions, and printable parts |

<details>
<summary>Earlier models and experiments</summary>

The earlier door-first model used a separate door-position stage and open-door
clearance model. The desktop **Models → Interactive model map** at `/model-explorer`
illustrates **historical v31**. Its saved feature maps and standalone HTML stay
in the local `review/model-explorer/` directory.

| Topic | Reports |
| --- | --- |
| Early models and reviewed data | [First obstacle audit](capture_service/OBSTACLE_AUDIT.md) · [Replacement classifier](capture_service/RETRAINING_V5.md) · [Two-model design](capture_service/DOOR_FIRST.md) · [Saved reviews](capture_service/RETRAINING_V7.md) · [Night captures](capture_service/RETRAINING_NIGHT.md) · [Completed review](capture_service/RETRAINING_REVIEWED_V12.md) |
| Lighting and stability | [Clear/Blocked flicker](capture_service/STABILITY_V14.md) · [Morning lighting](capture_service/RETRAINING_MORNING_V19.md) · [Exposure experiments](capture_service/LIGHTING_EXPERIMENTS_V20_V21.md) · [Night Clear](capture_service/RETRAINING_NIGHT_CLEAR_V22.md) |
| CNNs and capacity | [Small encoder](capture_service/MOBILENET_V26.md) · [Parallel GPU trials](capture_service/GPU_EXPERIMENTS_V27.md) · [Higher resolution](capture_service/LARGER_MODELS_V28.md) · [Morning correction](capture_service/RETRAINING_MORNING_V29.md) · [Brake lights](capture_service/RETRAINING_BRAKE_LIGHTS_V30.md) · [v31 comparisons](capture_service/RETRAINING_CAPACITY_V31.md) |
| Generalization and failure analysis | [Morning warnings](capture_service/LIGHTING_GENERALIZATION_STUDY.md) · [Night views](capture_service/RETRAINING_NIGHT_V33.md) · [Evening captures](capture_service/TRAINING_TIME_WINDOW_V34.md) · [Reclassified data](capture_service/RECLASSIFIED_CAPACITY_V35.md) · [Accuracy study](capture_service/ACCURACY_TARGET_V36.md) |
| Joint model and targeted corrections | [Three-state model](capture_service/CONTRAST_FILTER_V40.md) · [Closing motion](capture_service/SCOPED_MOTION_V43.md) · [Clear correction](capture_service/CLEAR_CORRECTION_20261114.md) · [Outside person](capture_service/OUTSIDE_PERSON_CLEAR_20261115.md) · [Dusk hatch](capture_service/HATCH_DUSK_20261120.md) · [Night hatch](capture_service/HATCH_NIGHT_20261121.md) |

To regenerate the v31 explorer from its saved historical deployment:

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
& data/ml-cuda-env/Scripts/python.exe tools/build_model_explorer.py --deployment review/contrast-v40/deployment-before.json
```

</details>

<details>
<summary>Local launch and test commands</summary>

Launch the desktop review UI from Windows:

```powershell
.\ops\start_desktop_review.ps1 -Open
```

From the repository root, run the capture-service, dashboard and print-mesh
checks with their respective dependencies installed:

```sh
python -m unittest discover -s capture_service -p 'test*.py' -v
node --test ops/test_status_polling.js ops/test_detection_ui.js
python -m unittest discover -s print -p 'test_native_mesh.py' -v
```

The CAD generators use build123d and the CAD skill's `cadgen` runtime.
[CAD requirements](requirements-cad.txt)

</details>
