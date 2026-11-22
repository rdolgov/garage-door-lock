# Garage Pi migration

The Pi 4 (`pi4-8g-garage.local`) was staged from the Pi 3 with the same camera
service, active model, shutter calibration and audio preferences. The Pi 4 now
serves the live garage at `http://192.168.1.61:8080/`. The same release updater
supports a staged installation and the live camera.

The staged Pi 4 was updated on November 21, 2026 at 11:36 AM Pacific using
source revision `e0344a14b3dc207bc7228f3fdf144dd50312a9ef`. The model checksum,
saved endpoints, dashboard and Unknown-to-Block policy were verified on the Pi 4.
That staging check used Preview with the camera unplugged. The live Pi 4 now
uses the [November 21 nighttime hatch model](../capture_service/HATCH_NIGHT_20261121.md).

The current shutter policy raises the flag on fresh, confirmed, stationary Open
and clear. Unknown, stale views, camera loss, Closed and Blocked request the
lowered position. Detected door travel holds the previous target. A service
restart starts in Preview. When a model produces valid Blocked logits and its
optional Clear correction fails, the detector keeps the Blocked result.

On the shutter page, the camera status requests a position and the encoder
confirms arrival. A stationary servo that misses a requested endpoint can receive
one correction. A persistent miss stops following and reports the target, last
encoder reading and retry count. Check the flag and linkage after this fault.

## Update the staged Pi 4

On the Windows desktop, build an archive from the intended Git commit in this
repository. Record the commit and archive hash to identify exactly what was sent.

```powershell
$revision = git rev-parse HEAD
git archive --format=tar -o garage-shutter-source.tar $revision capture_service ops/update_shutter_release.py
Get-FileHash -Algorithm SHA256 garage-shutter-source.tar
$pi4 = '192.168.1.61'
scp -o StrictHostKeyChecking=yes garage-shutter-source.tar "rd@${pi4}:~/"
ssh -o StrictHostKeyChecking=yes "rd@$pi4"
```

Use the address with a verified SSH host key. `192.168.1.61` was the verified
address at staging. Confirm the current address if DHCP changes it. On the Pi 4,
check the archive hash against the desktop. Extract into a fresh
directory and run the updater with the matching model hash. The expected model
for the November 2026 staged system is the dusk-hatch FP32 bundle.

```sh
sha256sum ~/garage-shutter-source.tar
sudo sha256sum /var/lib/garage-capture/models/active.json
staging=$(mktemp -d)
tar -xf ~/garage-shutter-source.tar -C "$staging"
sudo python3 "$staging/ops/update_shutter_release.py" \
  --host pi4-8g-garage --staged \
  --model-sha256 aee0d50cd04fa585d21f8708a2be9c2c9b1ebaa9f8cdfb357d1a228b6889aed9
```

`--staged` allows verification before the USB devices are moved. For a live
update, omit it to require fresh camera assessments and use the SHA-256 of the
currently approved deployment. The updater selects a
new source release over the installed runtime and verifies the dashboard, model,
saved preferences and shutter endpoints. The receipt records the hashes and
previous release. If the health checks fail, it restores the previous source
release and starts the service again. Running it against matching source reports
that the target is current.

## Local artifacts and a fresh SD card

Source and tests live in Git. Keep the active model bundle, calibration and
preferences in a private backup. Use the model receipt referenced by the desktop
`data/models/deployment.json` or the verified `/var/lib/garage-capture/models/active.json`
on the live Pi. Confirm its SHA-256 against that receipt. Keep `shutter-endpoints.json`,
`detection-settings.json` and `audio-status.json` from that same data directory.
The saved shutter endpoints, 1044 Block and 2046 Clear, apply to the same mounted
servo and linkage. Recheck or teach both endpoints if the mounting changes.

The staged Pi 4 uses arm64 Ubuntu with a dedicated Python 3.12.13 environment at
`/opt/garage-capture/runtime`. Its production packages include LiteRT 2.1.2,
Pillow 10.2.0, NumPy 1.26.4 and PySerial 3.5. ONNX Runtime 1.22.1 is present for
legacy bundles. The systemd service runs as `robot` with access to `video`, `audio`
and `dialout`. Preserve the target's service unit and drop-ins when restoring the
same image, or reconstruct the configuration on a fresh board and verify its
local device paths. Use the udev camera power rule in
[`99-garage-nexigo-power.rules`](99-garage-nexigo-power.rules).

The shutter drop-in sets `GARAGE_SHUTTER_PORT` to the adapter path under
`/dev/serial/by-id/` and permits `char-ttyACM`. The service's `--device` uses the
camera's path under `/dev/v4l/by-id/`. Verify both paths on the replacement Pi
after the swap. On the Pi 4, preload `cdc_acm` so the serial device class exists
when systemd applies the capture service's device permissions. With shutter
following in Preview, run:

```sh
printf '%s\n' cdc_acm | sudo tee /etc/modules-load.d/garage-shutter.conf
sudo modprobe cdc_acm
sudo systemctl restart garage-capture.service
```

Use **Read position** on the shutter page to verify adapter access. In the
dashboard, set **Image orientation** to the model's input rotation. The dusk-hatch
model expects 90° clockwise and receives 720 × 1280 portrait images.

Pair and trust the Sansui on the replacement Pi using BlueZ. For the T1, a
`NoInputNoOutput` pairing agent with the controller temporarily pairable can
establish a persistent bond. Turn pairability off after setup. Confirm
`Paired: yes`, `Bonded: yes` and `Trusted: yes` in `bluetoothctl info`.
[`configure_speaker.py`](configure_speaker.py) sets up the BlueALSA alias and
reconnect timer on fresh installations. On this Pi 4, BlueALSA 4.3.1 lost its
playback stream when an alert triggered a change to the negotiated audio format.
The Sansui negotiated 48 kHz stereo. In
`/etc/alsa/conf.d/99-garage-speaker.conf`, keep the existing BlueALSA device,
profile and hint and set the outer `plug` PCM's slave properties to
`slave.rate 48000` and `slave.channels 2`. ALSA converts the app's WAV input
before passing it to BlueALSA. Reconnect the speaker once after applying this
change, then verify **Test speaker** and a spoken detection status from the
dashboard. [BlueALSA format conversion notes](https://github.com/arkq/bluez-alsa/issues/774)

The snapshot jobs are documented in the [capture service guide](../capture_service/README.md).
Keep host keys, Bluetooth bond data and user credentials out of the repository.

## Hardware cutover

1. Archive any recent Pi 3 photos with the existing desktop sync before changing
   hosts. Preserve that archive and start a separate sync state for the Pi 4's
   capture database. The Pi 4 was staged with its own empty capture store.
2. Move the NexiGo camera and Waveshare shutter USB cable to the Pi 4. Open
   [its dashboard](http://pi4-8g-garage.local:8080/simple) and confirm the live view
   and door status. The [shutter page](http://pi4-8g-garage.local:8080/shutter)
   should read the current servo position and show both saved endpoints in Preview.
3. Pair the Sansui to the Pi 4, verify Bluetooth playback and run the dashboard's
   speaker test. Check that the hourly and open-door snapshot timers are active.
4. With the doorway visible and the door stopped, confirm the flag position and
   enable **Follow camera detection** locally. Keep the existing opener photo-eyes
   operational. Check the first Clear and Block transitions while supervising.
5. After cutover, point desktop capture sync and future reviewed model deployments
   at the verified Pi 4. Existing desktop defaults still target the Pi 3.

## Reviewed model updates on Pi 4

Use the existing release audit and strict replay with
`ops/deploy_reviewed_model.py --host 192.168.1.61 --username rd
--pi4-service-account --baseline-copy PREVIOUS.json`, plus the model, audit,
replay manifest and report arguments. Use the address with the saved Pi 4 host
key. The local rollback copy must match the live bundle's checksum.

The Pi 4 option verifies the host and app user, stages uploads outside the
service account's home, and uses the Pi 4's installed Python runtime as the
app user for replay and atomic replacement. SSH and sudo prompts hide input.
Preview is required before activation. The service hot-reloads the bundle
after the audited replay and automatically rolls back
if the live preservation checks fail.

If activation stopped because the shutter was following, switch to Preview
locally. A later attempt can use `--resume-replay-report` with the saved stopped
attempt and a fresh `--report` path. The runner checks the same host key, source
release, baseline, settings, images and replay decisions before reusing the
completed evidence. It runs the Preview, activation and live checks again.
