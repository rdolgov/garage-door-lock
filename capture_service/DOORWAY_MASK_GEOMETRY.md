# Doorway masks for the November 28 clearance experiment

The source is a 720 × 1280 portrait JPEG. Coordinates run from the top-left
pixel centre, with x increasing to the right. Each polygon includes its edge.
The trainer fills the complement with the training RGB mean, then letterboxes
the whole image to 192 × 320 using the same function during fitting and replay.
Door position and motion use the original view.

Save each JSON object below as a single line followed by a newline. The
experiment's geometry receipts identify the exact files by SHA-256.

`mask-polygon.json` retains the visible swept area and a margin for a
protruding hatch, bumper or foot. It masks 9.82% of the source pixels.

```json
{"width":720,"height":1280,"points":[[0,0],[719,0],[719,700],[644,770],[577,870],[545,1050],[470,1279],[0,1279]]}
```

`mask-jamb-band.json` masks 33.73%. It keeps a full-height band at the far
jamb and suppresses a larger portion of the visible driveway. This also hides
part of the near side of the projected door.

```json
{"width":720,"height":1280,"points":[[0,0],[719,0],[719,700],[644,770],[577,870],[545,1050],[470,1279],[181,1279],[267,940],[291,825],[264,612],[231,497],[0,283]]}
```

Six archived frames span a complete door descent over seven seconds. In the
last frame, the closed panel occupies pixels where the driveway appears in
the first. The far jamb met the floor around (350, 850) in these older frames
and around (400, 940) in the more recent view. Margins account for both visible
registrations. Four November 28 morning photos helped align the geometry.
The afternoon incident and its threshold crossing were held out for both
mask design and weight fitting.

After freezing both masks, we compared the 126 simulated obstacle/clear pairs
with known object locations in the previously used development and held
lighting/obstacle banks. The narrow mask retained at least 54.7% of the changed
object pixels for every pair. Those objects had been placed near the threshold
line on the floor. A separate post-freeze test placed a synthetic protrusion in
a near-side image patch occupied by the closed panel. That changed 889 pixels
in the full and conservative model inputs. The narrow mask produced identical
input bytes for the clear image and simulated protrusion. The assumed depth
of the overlay remains synthetic. On photographed threshold crossings, the
narrow mask hid substantial parts of a carried object or a person's upper body.

The experiment's local `mask-geometry-provenance.json` records source hashes,
mask hashes and areas. `mask-geometry-comparison.jpg`, `held-geometry-coverage.jpg`
and `near-side-challenge/receipt.json` document the registration and coverage
tests. These masks were calibrated for these garage views. New camera positions
require new geometry and checks on the near and far sides of the opening.

## What changed in detection

Six ImageNet-initialized MobileNetV3-Small trials used the same 203 Open
fitting photos and 18 Open calibration photos. Each of the three views had a
matched shallow and deeper fine-tuning run on the desktop RTX 5090. Fitting
and replay used the same fixed mask, letterbox and Pillow 10.2.0 preprocessing.
The trial selected each view's checkpoint and clearance cutoff on calibration
events before replaying the held cases. The deployed full-view model supplied
door position, motion checking and its existing obstruction vetoes to each
offline comparison.

The table compares the guarded policy, which changes an existing Open/Blocked
reading only when the new head meets its Clear cutoff and the existing vetoes
allow it. The obstruction regression column counts distinct images formerly
classified correctly, including lighting derivatives. Whole held recordings
and the broader 3,661-image comparison answer different questions.

| Clearance model | Clear photos recognized in afternoon event (46) | Clear photos recognized across held Open events (125) | Blocked photos recognized across held Open events (24) | Additional false Clear on known obstacles in broader comparison |
|---|---:|---:|---:|---:|
| Active Pi 5 detector | 43 | 119 | 18 | Baseline |
| Newly trained full image | 46 | 124 | 18 | 5 |
| Full door sweep | 46 | 124 | 18 | 2 |
| Narrow far-jamb band | 46 | 125 | 18 | 0 |

All three corrected manual captures 318–320 and kept the actual furniture
crossing (frame 292) Blocked in the same 47-frame event. The full-image
control achieved these improvements too. The two added full-sweep misses
were relit versions of the same photographed person at the threshold.
All three changed a previously warned, visually ambiguous scene with a person
and equipment near the jamb to Clear. The narrow model also has the near-side
blind area illustrated above. None qualified for live deployment. The three
guarded policies retained the active decisions on the ordered hatch and
closing replays, with zero Clear during the tested closing sequences.

Across the 24 labeled held obstruction photos the active and guarded models
all warned on 18. In the separate simulated bumper-bar bank, every guarded
policy and the active model called 48 of 49 Clear. The available holdout
does not establish performance on a real projecting bumper. The morning
registration examples were excluded from weight fitting but informed the mask
geometry. The 47-frame afternoon opening was excluded from both.

## Reproducing the trial

The [trainer](../tools/train_doorway_mask.py) freezes source and dataset
hashes, trains the six arms and exports the selected heads to ONNX. The
[study assets](../tools/doorway_mask_study/) include the exact polygons.
With the frozen split, original JPEGs, cached ImageNet weights and project GPU
environment on the desktop, place `split.json` and the two polygon files in
a fresh run directory. Set `PYTHONPATH` to `data/pi-preprocessing`. Run
`tools/train_doorway_mask.py freeze --run RUN`, then `fit --run RUN --arm ARM`
for each combination of `full`, `mask`, or `jamb` with `-shallow` or `-deep`.
Finish with `select --run RUN`. The November trial and detailed per-image
receipts are local under `data/nightly-learning/20261129-doorway-mask/`.
