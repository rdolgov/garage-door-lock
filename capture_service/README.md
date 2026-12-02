# Garage camera data collector

Installed on the existing Raspberry Pi 3 (`pi3-robot`) with the NexiGo N60 USB
camera. This service captures training images and runs a local advisory model.
Detection mode estimates door position and clearance. It does not operate GPIO
or control the garage opener. See the latest [training and verification notes](RETRAINING_MORNING_V19.md).

Open on your home network:

- http://pi3-robot.local:8080/
- http://192.168.1.47:8080/ (the Pi's current address)

Use the numeric address if a browser cannot resolve `pi3-robot.local`. The Pi
can remain online and continue detection while that browser's name lookup fails.

Use the explicit **http://** link. Port 8080 serves HTTP on the home network;
an HTTPS attempt on that port cannot complete a TLS connection.

## Connection reliability

The service's default `--host auto` listens on IPv4 and IPv6 together, so a
browser can use either address advertised by `pi3-robot.local`. It falls back
to IPv4 when IPv6 is unavailable. It still starts at boot and restarts after
a process failure.

The dashboard keeps one status request in flight, retries after a failed
request, and requests fresh status when the browser reconnects or the page
becomes visible. A late response from before a successful control action
cannot replace the newer state. Unsaved form values are retained during
reconnection. After updating the service, refresh an already-open page once
to load the new JavaScript.

**Reconnect** restarts dashboard reads without changing the workspace mode,
recording state, audio preferences or unsaved form values. All JSON operations
have an application-level deadline as well as network cancellation. Even if a
browser leaves `fetch()` or `response.text()` pending after abort, the dashboard
releases that attempt and continues. A read transport failure selects
XMLHttpRequest for subsequent GETs. Control POSTs are never automatically retried:
a timeout may mean the server completed the action but its reply was lost.

Foreground, online and `pageshow` events cancel obsolete reads, including pages
restored from the browser's back/forward cache. The last assessment and preview
are covered after six seconds without fresh status. This does not cancel a slow
status request before its own eight-second deadline. Preview/gallery requests
pause while status recovers, and image loading has a cancellation deadline.
Controls keep their existing longer deadline; recovery preserves unsaved settings.

`/api/health` is independent of camera, capture, inference and disk status. A
failed status request therefore need not imply that the Pi is offline. Slow
status components are logged to the service journal. The browser distinguishes
rendering errors, stale status and transport failures rather than labeling every
failure as "Pi disconnected."

The dashboard loads `/preview-small.jpg` at most every two seconds. Its cached
JPEG has a longest edge of 854 pixels at quality 80, with no crop. The original
`/preview.jpg`, saved captures and inference frames remain full resolution.
Preview uses a native image request instead of fetch/body streams, blob URLs or
`Image.decode()`. The already-loaded image node is promoted directly, avoiding a
second transfer of a no-store image. Failed/cancelled loads are discarded after
4.5 seconds. A preview older than six seconds is covered independently of door
status, so a stalled image cannot appear to be a current camera view.

`ops/install_dashboard_update.py` deploys these three static assets in an
immutable clone of the current Pi release. It verifies unrelated source files,
served asset hashes, model identity, settings, sessions and image hashes, with
automatic release rollback if checks fail. It retains the existing Pi Python
runtime, trained model, systemd unit and network configuration.
Its explicit `--include-http-diagnostics` option also permits the HTTP/status
modules (`server.py`, `web_diagnostics.py` and `status_probe.py`), retaining
other source files. The separate `--include-door-quality` option can stage the
backward-compatible, opt-in door-quality module after its own verification;
it never changes the installed model or enables a new model option itself.

If the full dashboard's browser connection gets stuck, open **Simple view**
from its header, or visit **http://pi3-robot.local:8080/simple** (numeric IP also
works). This page renders current status on the Pi, loads the camera image as
a normal image and saves a full-resolution snapshot through a CSRF-protected
native form. It uses no JavaScript, fetch or XHR. Page navigation refreshes it
every four seconds; the assessment expires after six seconds if navigation
stalls. A successful snapshot redirects to GET, so Refresh cannot replay the
save. A delayed status sampler shows an unavailable assessment without hiding
the snapshot form or substituting an old Clear result. This alternative cannot
restore a phone's lost network route to the Pi.

The follow-up [phone investigation](PHONE_WEBUI_STABILITY.md) records the actual
Safari failure timeline, a Wi-Fi power-saving comparison, guarded stuck-session
reload, and bounded client/server request correlation. Both hostname and IP
access work; the intermittent failure cannot be attributed to the hostname alone.

The November 3, 2026 update passed 35 client regression tests, including ignored
abort signals, hanging response bodies, late stale replies, XHR recovery,
non-repeated control POSTs, unsaved settings and stale-image masking. The actual
Pi passed 90 concurrent status/health/preview reads with no failures: median
172 ms, p95 344 ms and maximum 625 ms. Browser review confirmed a fresh Closed
assessment, updating native previews and successful Reconnect. These checks
verify this update; they do not guarantee future network availability.

Browser lifecycle/failure diagnostics keep at most 40 events locally and upload
small CSRF-protected batches after reconnecting. On the Pi,
`/var/lib/garage-capture/client-events.jsonl` rotates at 256 KiB to one `.1` backup.
Records include request stage/timing, page visibility, error category, client
address and bounded browser version, without image data, request bodies, cookies
or control tokens. Diagnostics failures do not block the dashboard.

The existing Pi uses netplan with systemd-networkd. Its wlan0 drop-in at
`/etc/systemd/network/10-netplan-wlan0.network.d/80-garage-roaming.conf` sets
`IgnoreCarrierLoss=5s`, retaining DHCP/SLAAC configuration during brief mesh
access-point handoffs. Longer link losses still trigger normal network
reconfiguration. `ops/configure_network_reliability.py` installs this scoped
setting without changing Wi-Fi credentials or pinning an access point. See
the [systemd setting documentation](https://www.freedesktop.org/software/systemd/man/255/systemd.network.html#IgnoreCarrierLoss=).

## Use

1. Mount/aim the camera and check the live preview.
2. Select **Motion + periodic samples** or **Every interval**, adjust settings,
   then press **Start collection**. Start also applies the visible form values.
3. Press **Stop** to pause saving. The preview remains available. **Save snapshot**
   saves one image even while collection is stopped.
4. Click a gallery image for full-size review/download. Use **Export this session**
   or **Export all · ZIP** for original JPEGs plus a `manifest.jsonl` metadata file.

The dashboard is left **paused after installation/testing**, because the current
view is a desk rather than the garage. Existing test images are preserved.

## Defaults

### Automatic Open-door examples

Detection mode also gathers sparse **unreviewed** training photos in the
background. The separate `garage-open-door-snapshot.timer` checks about every
15 seconds. With a fresh, confirmed Open result it saves the first eligible
frame, then at most one per minute while Open. Both Clear and Blocked views
are collected; a changing clearance prediction does not start a new burst.
Closed, Unknown, stale/disconnected camera views and Collection mode do not
trigger this sampler. The existing hourly sampler remains enabled separately.

The timer starts after reboot and needs no browser or desktop session. It uses
the existing snapshot API and storage guards (2 GiB configured cap and 512 MiB
disk reserve) and leaves the detector, audio and
operating mode untouched. Photos appear in the Pi gallery and are copied by
the normal desktop archive sync. Capture/API failures have a one-minute retry
cooldown; the latest outcome/error is in
`/var/lib/garage-capture/open-door-snapshot.json` and the sampler journal.

Receipts in `open-door-snapshots.jsonl` retain capture hashes, timestamps,
observed model/state and an Open-event ID. These are collection provenance,
**not review labels**. The desktop sync matches receipts by frame ID, filename
and hash, retains event grouping, and keeps every new image unreviewed. Raw
API snapshots retain the existing `manual` reason; the sidecar receipt and
synced `collection_source: auto_open` identify automatic captures.

This collection does **not** schedule training. Retraining stays on demand.
To pause or resume just these automatic Open-door photos:

```sh
sudo systemctl disable --now garage-open-door-snapshot.timer
sudo systemctl enable --now garage-open-door-snapshot.timer
```

Inspect it with `systemctl status garage-open-door-snapshot.timer` and
`journalctl -u garage-open-door-snapshot.service -n 5`. The normal Collection
Start/Stop buttons and the separate hourly timer keep their existing behavior.

### Saved snapshot retention

On the Pi, the capture service checks for snapshots older than seven days at
startup and once an hour. This covers **Save Snapshot**, hourly snapshots, and
automatic Open-door snapshots. Expiration removes the gallery entry, original,
and thumbnail. It applies in both Detection and Collection modes, including
while collection is paused. Frames recorded by a Collection session's motion
or interval sampling and originals already copied to the desktop stay available.
Sync wanted snapshots to the desktop within seven days of capture.

Retention is enabled by `snapshot-retention.enabled` in the service data
directory (`/var/lib/garage-capture` on the Pi). To pause future cleanup,
remove that marker. To resume it, recreate the marker with `touch`. No service
restart is needed. An interrupted file deletion is retried at the next check.

### Rolling detection history

Detection mode keeps a short incident history on the Pi. It records status
changes and a sample about once a minute, capped at three hours or 128 MiB of
records, whichever is reached first. When a record includes an image, it is the
exact JPEG used by the detector for that observation. Camera and freshness
failures can produce metadata-only records. `observed_at` and `captured_at`
use UTC Unix seconds. `captured_at` and `image_sha256` are null when there was
no image. The status records the previous and current states, the raw model
decision and scores, and whether the frame came from classification or motion.

Sign in to the Pi with your existing SSH account. Run these commands on the
Pi with an account that can read `/var/lib/garage-capture/detection-history.sqlite3`.
Use `sudo` if your account needs it to read that file.

```sh
cd /opt/garage-capture/current
python3 read_detection_history.py list --limit 25
python3 read_detection_history.py metadata 42
python3 read_detection_history.py jpeg 42 --output "$HOME/detection-42.jpg"
```

Replace `42` with an ID from the list. `list` shows newest records first, and
`--before-id 42` returns older rows. `jpeg` writes the original bytes to stdout
when `--output` is omitted, and an explicit output path must be new. Copy an
exported file from the Pi with `scp` if needed. Export an incident before the
history expires.

This history is separate from the snapshot gallery and the desktop training
archive. A recorded detector status is evidence of what the Pi reported.
Review the image to establish its label before using it for training.

### Manual collection settings

- Native camera capture at **1280 x 720**; preview publication/scene analysis up
  to 3 frames/second. This is image collection, not continuous video recording.
- Motion means at least **2%** of a blurred 160 x 90 grayscale frame changes by
  20 intensity levels. This is a scene-change heuristic, not an obstruction label.
- At most one motion-triggered save per **2 seconds**. Save a background image
  after **30 seconds** without another save, so stationary/clear scenes are kept.
- Interval mode defaults to one image every **5 seconds**. Each session starts
  with a baseline frame; settings changes/restarts may also establish a baseline.
- Storage setting defaults to **2 GiB** (2,147,483,648 bytes, approximately
  2.1 decimal GB), counting original images and thumbnails. The UI control is
  labeled GB. Collection pauses at that cap or before disk free space drops
  below **512 MiB**. The cap pauses collection without deleting recordings.

The WebUI and capture service start automatically with the Pi. Settings and
capture state persist: leaving collection running resumes it after a service
restart/reboot; pressing Stop keeps it paused. A camera disconnect is retried
and is shown on the page. Storage/write errors pause collection with a visible
error. No browser tab or SSH session needs to be open for startup or collection.

With spoken status enabled, startup waits for a live camera and then says
**“Ready to start collection.”** if paused, or **“Image collection resumed.”**
if collection was already running. If Bluetooth reconnects later, the startup
message retries in the background, with a delay capped at 30 seconds, until
playback succeeds. It does not repeat after success. An explicit Start/Stop,
capture error or mute cancels a pending startup announcement. A phrase already
playing may finish. The existing speaker reconnect timer also starts at boot.

## Portrait orientation

For a taller field of view, physically mount the webcam on its side. In the
WebUI, choose **Portrait · 90° clockwise** or the opposite quarter-turn under
**Image orientation**, then apply settings. The orientation persists across
service restarts and Pi reboots. The current garage installation is configured
for a 90° clockwise image rotation, producing **720 x 1280** images from the
1280 x 720 sensor stream. Choose the opposite direction if the physically
mounted camera's image is upside down.

The live preview, new snapshots, motion samples, thumbnails and exports share
the same orientation. The whole frame is retained. Software rotation aligns
the image; vertical coverage comes from mounting the physical sensor sideways.
The preview and gallery fit both portrait and landscape images without cropping.

Rotation uses Pillow's right-angle transpose and re-encodes each new camera
frame once as a quality-95 JPEG, cached for preview and saving. A 0° setting
passes through the camera's original JPEG bytes. Existing captures are never
rewritten. Frame/export metadata includes `rotation_degrees`; older images are
marked 0°. Motion analysis resets its baseline when orientation changes and
uses a 90 x 160 analysis frame for portrait images.

In Detection mode, the motion guard and the joint-scene classifier share one
lazy JPEG decode when they receive the same oriented frame. Each still uses
its calibrated crop and resize. The camera stream and saved JPEGs use the
same encoding as before.

## Audio and spoken status

The dashboard includes **Test speaker**, independent of image collection and
camera availability. It plays a brief three-beep test chime only when
pressed. The separate **Spoken status** checkbox enables brief English updates
when collection, camera availability or storage status changes. It also
announces motion when a threshold-triggered image is successfully saved, then
announces that motion stopped after five seconds of fresh frames below the
quiet threshold (70% of the configured motion threshold).
Motion announcements have a 30-second cooldown. Individual manual, background
and interval images do not produce chatter. Motion remains a scene-change
heuristic, not an obstruction verdict or garage-door safety interlock.

Spoken status is enabled by default and the checkbox preference persists in
`/var/lib/garage-capture/audio-status.json`. Muting this checkbox affects collection
speech; Detection's state speech and tones use **Detection sounds**. Meanwhile,
**Test speaker** remains available. The page shows the last spoken phrase/time
and any speech error. Speech runs in the background; saving, the preview and
**Stop** remain available. A failed speech command does not stop collection.
Opening or polling the dashboard does not itself generate announcements.

Speech uses local `espeak-ng` with a fixed English voice; it does not send text
to a cloud service. Only these fixed phrases can be spoken:

- “Ready to start collection.” / “Image collection resumed.” (startup)
- “Image collection started.” / “Image collection stopped.” /
  “Image collection is paused.” (current state after unmuting)
- “Motion detected. Recording images.” /
  “Motion stopped. Waiting for motion.”
- “Camera ready.” / “Camera disconnected.”
- “Image collection paused. Storage is full.” /
  “Image collection paused. Disk space is low.” /
  “Image collection paused. Check the dashboard.”

Audio output defaults to **unconfigured**. After identifying a working ALSA output, the
service can receive its fixed PCM name through `GARAGE_AUDIO_DEVICE` in the
optional `/etc/garage-capture/audio.env` file, or directly with
`--audio-device=...`. An empty value leaves audio disabled. The playback tool
is `/usr/bin/aplay` from `alsa-utils`; Bluetooth routing, if needed, must be
configured separately. The web page cannot supply speech text, commands,
devices or files. The voice toggle waits for the actual service status and is
unavailable if audio or the speech tool is missing. The API still accepts a
mute request when the speech tool is unavailable.

The test sends a generated 5.8-second, 48 kHz stereo WAV through standard input:
a softly faded two-second 700 Hz priming tone at 2% of full scale, a 0.4-second
gap, then three 0.6-second 700 Hz beeps at 23% of full scale with 0.4-second gaps
and a 0.8-second silent tail. The priming tone gives Bluetooth speakers time to
wake up; confirm by listening that all three main beeps are audible. It uses a
ten-second timeout and rejects overlapping tests. Speech uses the same gentle
Bluetooth priming tone and a shared playback lock so chimes and speech cannot
overlap. Speaker errors appear in their own status row; image collection and
Stop remain available during playback. A completed playback command does not establish that the chime was
audible: confirm by listening. Last-test status is kept for the current service
process and resets when it restarts.

## Camera recovery

The camera watchdog reconnects after eight seconds without a publishable JPEG,
including streams that keep returning invalid buffers or report readiness but
cannot return a frame. If the webcam remains detected but supplies no video
after reconnect attempts, unplug its USB cable for five seconds and reconnect
it. During commissioning, this camera still supplied no frames after a USB
reconnect; a graceful Pi reboot recovered it. That reboot also loaded the
already-installed `6.8.0-1065-raspi` kernel, so the effect of each change was
not isolated. Check that the preview is live before starting a collection session.

On November 5, 2026, a capture-service restart coincided with a `dwc2` USB
controller halt warning. The NexiGo stayed enumerated but supplied no frames for
about three hours, through service retries, a device reset and a USB
deauthorization cycle. A Pi reboot restored video. Another service restart
logged the same warning and recovered, so the warning alone does not identify
the cause. Neither boot journal recorded an undervoltage warning, and the
firmware reported `0x0` after recovery.

The Pi's [NexiGo udev rule](../ops/99-garage-nexigo-power.rules) keeps this
webcam awake across service restarts and USB reconnections. Install it in
`/etc/udev/rules.d/`, check it with `udevadm verify` and reload the udev rules.
The rule applies to the listed USB identity on the next device add event.
The live setting was also applied without restarting capture and verified by
reading the webcam's `power/control` value (`on`). USB autosuspend is a
possible contributor. Its role in the original failure remains unconfirmed.

## Data and service

- Service: `garage-capture.service`, enabled at boot.
- Installed code: `/opt/garage-capture/current`, pointing to a versioned release.
- Original images: `/var/lib/garage-capture/images/`
- Thumbnails: `/var/lib/garage-capture/thumbs/`
- SQLite metadata/settings: `/var/lib/garage-capture/capture.sqlite3`
- Service account: `robot`, with the `video` and `audio` supplementary groups inside
  this service. It runs without root and with a read-only code/system namespace.
- Uses installed Python 3, Pillow and NumPy. No OpenCV, cloud account,
  remote inference service, package upgrade, or Raspberry Pi OS replacement was needed.

This dashboard currently has no login and is intended for devices on your
trusted home network. No router forwarding, external hosting or cloud upload
was configured. Controls require same-origin requests and a per-process CSRF
token; unexpected Host headers are rejected. Do not expose it to the internet
without adding an authenticated access layer.

### USB shutter test

Open **Shutter test** from the dashboard header. Drag the circular dial and
release it to move the servo. Arrow keys turn the dial by about 5°, or 1° with
Shift held. The **Speed** slider sets the next move from 1 to 45 RPM and
saves the setting in this browser. **Stop** releases torque.

Use **Align dial**, rotate the displayed marker to match the horn, then select
**Save alignment**. The reference is saved in this browser. Alignment changes
the display without moving the servo.

Turn off the door opener and disconnect the linkage before enabling
**Multi-turn bench test**. The dial counts signed turns through 0° and uses
the ST3215's volatile multi-turn position limits. Bench mode uses the servo's
configured torque limit so the motor can reach its no-load speed. It supports up to seven turns
in each direction from the servo's reference. Switching off bench mode restores
the previous single-turn limits. The firmware resets its turn count at power-up.

The Pi uses system PySerial and the adapter's persistent USB serial path from
`GARAGE_SHUTTER_PORT`. The panel uses the dashboard's same-origin and CSRF
checks. Opening the page reads the current angle.

**Follow camera detection** commands 45 RPM between the two saved encoder
positions with reduced torque for the attached shutter. In the startup-Follow
release, saving both positions and configuring the adapter is sufficient for
Follow to start on each service boot. It waits for a fresh stationary camera
assessment and encoder feedback before the first move. A fresh, stationary
**Open · clear** assessment requests Clear eye.
**Open · blocked**, **Closed**, and **Unknown** request Block eye, including an
unavailable, stale or invalid assessment once following has started.
Detected door motion holds the previous target so the flag does not interrupt
travel while the motion guard reports Unknown. Collection mode also holds.
Manual movement, **Stop**, and unchecking Follow switch to Preview for the
current session. The installed photo-eyes provide the opener's obstruction
sensing, and the shutter servo only moves the flag.

See the [Pi migration guide](../ops/GARAGE_PI_MIGRATION.md) to apply the
versioned shutter sources to a replacement board and verify the hardware cutover.

Useful SSH diagnostics:

```sh
systemctl status garage-capture.service --no-pager
journalctl -u garage-capture.service -n 50 --no-pager
sudo systemctl restart garage-capture.service
```

To reboot normally while preserving the saved capture state, use `sudo reboot`.
After it returns, open the same dashboard address. A sudden power interruption
also triggers the enabled boot services when power returns; the reboot check
uses a normal reboot rather than deliberately cutting power during an SD write.

## Validation and reproducibility

Run local integration tests (fake camera, temporary files, loopback HTTP):

```sh
python -m unittest discover -s capture_service -p 'test*.py' -v
```

The suite covers HTTP controls, collection, spoken-status settings, speaker
playback, camera watchdogs and announcement scheduling. Audio subprocesses are mocked in local
tests; no real speaker plays during the suite.
Real-camera smoke checks covered
720p JPEG preview, manual and interval saves, periodic background sampling,
thumbnail/image review, streamed ZIP plus metadata, Stop, and service restarts
with both running and paused states. An actual Pi reboot verified automatic
service startup, a live camera and preservation of the paused state. A physical
USB reconnect alone did not recover the earlier camera stall; see the recovery
note above. Garage lighting conditions and multi-day endurance have not been
tested. These earlier collector checks ended paused with a live preview;
the current detection setup is described below.

`ops/install_capture.py` deploys the supplied archive through the existing SSH
access, checks its SHA-256, changes only this service and its code/data paths,
and preserves data when updating. `ops/test_capture_live.py` records the live
test results in `review/capture-service-live.json`. That report contains no SSH
credentials or CSRF token. Original captures stay on the Pi unless exported;
the smoke test downloaded one local ZIP to verify export integrity.

## Detection mode and local training

The live Pi trial uses a visibility filter followed by a single three-state
MobileNetV3-Large. It displays **Assumed closed · low contrast** on the
filter shortcut and uses the network for readable frames. See the
[detector guide](DETECTOR_GUIDE.md) for the exact runtime, layers, training
and validation.

The [earlier GPU-trained update](GPU_EXPERIMENTS_V27.md) records the parallel
experiments, selected stricter lighting veto and verified Pi deployment. The
earlier [MobileNet hybrid release](MOBILENET_V26.md) documents the CNN backend and
isolated ONNX Runtime installation. That design evaluated door position
first. Older recipes below are retained for reproducibility.

The failed original model was replaced after [further spatial retraining](RETRAINING_V5.md).
The [former two-model pipeline](DOOR_FIRST.md) evaluated door position first.
Closed or uncertain doors skipped clearance entirely.
The following clear/blocked cues apply to an enabled experimental model. A
withheld or unusable model cannot produce clearance cues; its reason is shown
in the dashboard. The [original audit](OBSTACLE_AUDIT.md) is preserved separately.

Select **Detection** at the top of the dashboard to pause automatic image
saving and run the installed model on fresh camera frames. **Collection**
restores collection's earlier running/paused state. Mode and sound preferences
persist across restarts. Installing weights alone does not select Detection.
Manual snapshots remain available in both modes.

- **Door closed:** say “Door closed.” once, then stay quiet; no closing assessment.
- **Assumed closed · low contrast:** skip inference, mark the assumption in
  the dashboard and use the Closed sound behavior.
- **Open, appears clear:** three distinct fresh clear frames are required before
  “Door open and clear.” is spoken, followed by a short original happy motif.
  After the classifier withdraws confirmed Clear as Blocked, recovery also needs
  two seconds of consecutive Clear frames. Blocked takes effect immediately.
- **Open, blocked:** say “Door open and blocked.” once, then three warning beeps
  repeat with a one-second pause after
  each group until the state changes. Each group includes the Bluetooth warm-up,
  giving roughly five seconds between groups.
- **Possible obstruction:** a fresh, valid frame appears open but differs from
  training. Warn conservatively and show "Clearance not confirmed"; this does
  not claim the model has reliably identified the object. Both blocked and
  clear open-door candidates can trigger this warning when the view is unfamiliar.
- **Unknown:** insufficient match, stale/missing video, changed rotation, corrupt
  input or unusable model. Say “Door status unknown. Do not close the door.”
  once, then stay quiet. No beeps, music or repeated speech while the state
  remains unknown. It is not permission to close.

Speech plays once per state change. A brief interruption that produces no
completed status speech or warning cue does not repeat a recent Clear phrase
and chime. Only blocked warning beeps repeat. Changing to clear
cancels the warning before the happy chime starts. Closed cancels the warning
and speaks its status once. Muting **Detection sounds** or leaving Detection
cancels queued and in-flight speech
and tones. Speaker failures retry warnings with a five-second
backoff, without blocking inference or the WebUI. Collection speech is suspended
in Detection without changing the user's spoken-status preference. Detection
sounds have their own checkbox. The speaker's existing two-second Bluetooth warm-up remains, so
audio is slower than the visual assessment. Detection uses the same local
`espeak-ng` voice with four fixed phrases; no cloud speech service is used.
Spoken updates do not repeat with each warning group. Speech synthesis failures
are shown separately and do not prevent warning beeps or the happy chime.

Legacy 16 x 28 model files remain readable for audit compatibility. The
previous bundle contained separate door-position and clear-path models. Its
clearance head uses higher-resolution local grayscale/gradient
features and a small forest. Independent door position uses normalized grayscale
and gradients from the upper-left door/sky region, excluding the car and floor,
with its own familiarity gate. Confirmed closed doors stay quiet after their announcement. Confirmed
open doors require confident clearance for the happy cue; uncertainty produces
a possible-obstruction warning. Scores are not calibrated probabilities of
safety, and unseen obstacles can still be missed. This is a fixed-view advisory
prototype trained on one daylight scene, with no opener connection. Do not use
it as an automatic door interlock.

Desktop training dependencies: `requirements-training.txt`. The reviewed CSV
contains `filename,label,split,event_id,notes`; known labels are `closed`,
`open_clear`, `open_blocked`, with `unknown` challenge frames and `exclude`
for ambiguous examples. Preserve independent events across splits. If only one
closure is available, the explicit time-holdout override records that limitation.

```sh
python tools/train_scene_model.py --dataset data/recordings/EXPORT --labels data/recordings/EXPORT/labels.csv --output data/models/PROTOTYPE --allow-single-event-time-holdout --refit-reviewed --door-model data/models/door-state-v1/door-model.json
```

Hyperparameters and novelty threshold use validation frames only. Development
holdout predictions are saved before the optional final refit on all reviewed
examples. In-sample replay after refit is explicitly separate from validation.
The development check recognized 29/34 held-out frames and abstained on
five, with no false clear on that small set. The closed frames share a single
closure event. These results do not establish performance on another day.

The former clearance prototype was refit on 78 reviewed frames (22 clear,
17 raised-hatch blocked, 39 closed), with 35 unrelated-view/door-moving challenge
frames rejected as unknown in replay. All source images, labels, weights and
reports remain in ignored local `data/` directories; reference features contain
private scene information and must not be committed.

The first independent door-position head used 141 reviewed position labels. Its
development validation accepted 56/57 correctly and abstained once. A later,
empty-garage closure and both captured person-obstruction frames also passed
position checks. These are small development checks, not multi-day safety
validation. `tools/train_door_state_model.py` reproduces the current reviewed
batch and its failure-case probes. The newer `tools/train_door_state_v2.py`
uses normalized grayscale and gradients; see the audit for its development
checks. Class-specific reference gates keep open-door
foreground variation from weakening closed-door recognition. Both training
tools freeze the training normalization before calibrating familiarity gates
and retain it during final refit.

Runtime weights live at `/var/lib/garage-capture/models/active.json`. The detector
reloads atomically replaced weights every two seconds. `ops/install_scene_model.py`
validates schema/checksum and saves the previous weights before replacement.
Rotation/dimensions must match 720 x 1280 at 90 degrees. Physical camera movement
or changed scene requires review and retraining even when dimensions stay equal.

API: `POST /api/operation {"mode":"collect"|"detect"}` and
`POST /api/detection/settings {"audio_enabled":true|false}` use the existing
same-origin CSRF controls. `/api/status` includes `detection` with current state,
nullable `can_close`, model metadata, frame age, model score, inference duration,
and audio status. No model-upload, arbitrary speech or hardware-control route
is exposed.

`GET /api/status` samples through a single daemon worker with a one-second
deadline. A blocked or old sample returns HTTP 503 with `status_pending: true`,
without reusing an old clearance result. `GET /api/health` does not acquire
collector/camera/model locks. Completed controls may acknowledge with HTTP 200
and `status_pending: true` while a follow-up fresh poll recovers. The control's
own storage operation can still take time. Lock-stall regression tests exercise
these paths; no multi-day hardware endurance claim is made.
