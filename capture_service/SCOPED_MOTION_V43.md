# Scoped clearance correction and door motion

This release uses the scoped candidate from the
[controlled retraining sweep](RETRAINING_CONTROLLED_V43.md). It keeps v40's
feature extractor, visibility filter and score thresholds. A single ONNX
pass emits the original and adjusted scores from the same features. When
v40 reports Open/Blocked, the adjustment can promote it to Clear only if
it clears the original 0.9999 cutoff and raises the Clear-versus-Blocked
log odds by at least 3.54. Closed, Unknown and already-Clear decisions
retain the original scores.

The motion worker independently samples the camera while the CNN runs.
It compares brightness-normalized features from the upper-left door
region and uses the previously measured RMS threshold of about 0.192.
It checks recent frames across up to 1.5 seconds to catch changes that
accumulate over several closely spaced samples. A detected change withdraws
the Clear status, including when an older Clear prediction is still
in flight. A moving view can still report Blocked. The guard waits for
two quiet comparisons to release, and Clear then needs its usual three
fresh confirmations.

The production code matched the scoped reference on all 108 held photos,
three dusk fitting photos, 405 held lighting cases and 190 simulations on
the desktop. The same recorded 24-frame sequence kept 14 steady Clear
readings and reported zero Clear readings on eight closing frames. The
desktop also checked five CNN sampling offsets with independent motion
sampling. These are replays of previously examined scenes. Motion is a
camera observation whose timing depends on frame availability and visible
change in the door region.

The staged Pi matched the desktop on 111 stills and both motion replays.
In a paired timing check while the live detector was running, median
readable-frame inference was 1.43 seconds for the update and 1.44 seconds
for v40.

The model still inherits the six v40 obstruction misses on readable held
photos. The first activation restored the previous release after the USB
camera stopped producing frames on service restart. The Pi reboot restored
the feed, and the second activation passed the operational checks with
fresh live predictions, a running motion worker, and the existing settings,
audio and stored photos intact. The live trial is
`garage-scoped-motion-20261106T024304Z-2b56923f7182`. The dashboard displays
its training time as **2026-11-05 18:08:14 PST**. The evaluation and rollout
receipts are stored locally under `review/deploy-v43/`.

## November 10 rear-light follow-up

Three local corrections were fitted from one reviewed event where bright rear
lamps drove an unobstructed view below v43's Clear cutoff. Each variant keeps
the encoder, motion guard and global thresholds. The correction uses distance
from the fitted event in the existing feature space, and applies only when the
original model already strongly favors Clear. The narrow candidate corrected
the problem still and removed the flip in an illustrative replay of the event.
It preserved decisions on the 108 historical held photos, 190 consumed
simulations, held lighting variants and both closing replays. It matched v43 on
18 photos from seven separate events and matched desktop output on five
isolated Pi checks. The separate events did not contain another reproduced
rear-light failure. At the user's request, the narrow candidate became the
active advisory trial after a paired replay of 16 cases on the Pi matched
the desktop and showed similar median inference times. The Pi hot-loaded the
model without restarting the service. Fresh camera and motion samples,
settings and stored images passed the preservation checks. The existing
obstacle misses remain unresolved. The previous v43 bundle is retained for
rollback.
