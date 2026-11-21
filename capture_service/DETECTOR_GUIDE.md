# Garage detector: runtime, model, training and validation

The Pi runs the [November 20 dusk-hatch correction](HATCH_DUSK_20261120.md),
which fits two reviewed hatch-open snapshots and preserves all earlier tested
states. It retains the [November 15 outside-person Clear correction](OUTSIDE_PERSON_CLEAR_20261115.md)
and the [November 14 hatch correction](HATCH_LIGHTS_ON_OFF_20261114.md),
with real rear-lights-on/off hatch examples,
with a fitted Clear-scene residual, the [raised-hatch veto](HATCH_OBSTACLE_VETO.md),
earlier rear-light corrections and the [v43 motion check](SCOPED_MOTION_V43.md).
The same selected weights now execute in FP32 LiteRT 2.1.2; no quantization or
decision-threshold change was used. It builds on **v40**, a visibility filter
followed by one three-class MobileNetV3-Large. The underlying v40 and v43 builds
matched **90 of 96 readable held photos (93.75%)** in their recorded comparison.
Six historical obstruction misses remain in the current model. The detector drives the camera dashboard
and advisory sound cues. It has no connection to the garage door opener.
This guide describes the underlying v40 build,
`garage-joint-large-20261105T064808Z-f726f0877910` (November 4, 2026 at
10:48 PM Pacific), and links to subsequent corrections. The November 14 report
records its feature residual, full paired conversion tests, rejected full-network
retrains and runtime changes. The November 20 report records the current identity,
2,970 paired comparisons, the completed 47-case Pi replay, USB/network recovery,
strict replay-evidence reuse and fresh live installation checks.

## From a camera frame to a door status

```mermaid
flowchart TD
    A["Latest camera JPEG<br/>720 × 1280 portrait, rotation setting 90°"] --> B{"Fresh, connected and calibrated?"}
    B -->|No| U["Unknown"]
    B -->|Yes| C["Visibility filter<br/>Grayscale, blank/noise check, local contrast"]
    C -->|Blank, noisy or invalid| U
    C -->|Low contrast| D["Assumed Closed<br/>Skip the model"]
    C -->|Readable| E["Create three RGB views<br/>Letterbox each to 192 × 320"]
    E --> F["Shared MobileNetV3-Large + spatial pooling<br/>Three scene scores"]
    F --> G{"Apply score thresholds"}
    G --> H["Model Closed"]
    G --> I["Open / Blocked"]
    G --> J["Open / Clear candidate"]
    G --> U
    J --> K{"Three consecutive fresh Clear frames?"}
    K -->|Yes| L["Open / Clear"]
    K -->|Still confirming| U
    D --> M["Dashboard and advisory audio"]
    H --> M
    I --> M
    L --> M
    U --> M
```

1. **Read a fresh portrait frame.** Detection mode reads the newest frame
   from the NexiGo camera. The capture service has already rotated the image
   into portrait orientation. The detector skips an already processed
   timestamp and rejects disconnected or stale video. A frame older than
   three seconds cannot sustain a decision, including if it became stale
   during inference.
2. **Measure visibility.** The filter uses the portrait frame and an
   upper-left reference crop. If that crop has very little contrast and the
   full frame passes the other quality checks, the detector publishes
   **Assumed closed · low contrast**. The model does not run for that frame.
3. **Classify readable frames.** One forward pass considers three overlapping
   views of the same image. It produces scores for **Closed**, **Open/Clear**
   and **Open/Blocked**. A threshold rule turns the scores into a per-frame
   result and can also return **Unknown**.
4. **Confirm Clear over time.** The detector requires three consecutive
   fresh Clear predictions. While it is collecting those predictions the
   published result is Unknown. Closed, Blocked or Unknown resets the
   Clear counter. Closed and Blocked publish immediately once the frame
   passes its applicable checks. Lightweight observations target a half-second
   iteration. Costlier observations use a pause up to half a second when the
   estimated freshness margin permits it, reducing unnecessary CPU load; that
   pause shrinks towards a 50 ms floor as inference takes longer. The actual
   three-second freshness rejection is unchanged.

The full dashboard and the server-rendered `/simple` view both label the
contrast assumption separately. In `/api/status`, that branch has
`state: "closed"`, `pipeline_stage: "low_contrast_assumed_closed"`, null
confidence, no model scores and `can_close: null`. The last field is an
advisory status value. It is true for confirmed Open/Clear, false for
Open/Blocked and null for Closed or Unknown. The open-door image sampler
requires a model-confirmed door view. Assumed Closed does not count as
a confirmed Closed observation for it.

With sounds enabled, the existing audio controller speaks a state change
once. Clear adds one short chime after confirmation. Blocked repeats
warning beeps while it persists. Both Closed paths use the Closed spoken
cue and then go quiet. Unknown uses its own spoken cue and stays quiet.
See [detector state management](detection.py) and [capture and sound controls](README.md).

## Visibility filter

The exact code is [`frame_reason()` in the runtime](joint_scene.py).
This is a small image-processing rule that runs before inference.

| Order | What it checks | Result if the check fires |
| --- | --- | --- |
| 1 | JPEG decoding, rotation setting of 90°, dimensions of 720 × 1280 | Unknown for an invalid frame |
| 2 | Convert the whole frame to grayscale. Check whether its minimum and maximum are equal. | Unknown for a uniform frame |
| 3 | Crop `(left=0, top=38, right=288, bottom=512)`. Compute the mean absolute difference between adjacent grayscale columns. | Unknown if the mean is at least `0.18 × 255 = 45.9` |
| 4 | Bilinear-resize that same crop to 10 × 15. Subtract the 5th percentile from the 95th percentile of those 150 pixel values. | Assumed Closed if the difference is below `0.5` on the 0–255 scale |
| 5 | Remaining frames pass to the model | Run three-state inference |

The percentiles measure how much the brightness varies across most of the
small crop. They reduce the effect of isolated bright pixels. For example, a
crop with 5th and 95th percentiles of 3 and 3 has a contrast of 0, so a
non-uniform full frame can take the shortcut. A crop with percentiles 3 and
15 has a contrast of 12 and passes this check even though it is fairly dark.
An open scene in deep darkness can take the same shortcut as a closed door.
The assumption and its measured failure are documented in the validation
section below.

## Input, layers and output

The feature extractor is **TorchVision MobileNetV3-Large**, initialized from
`IMAGENET1K_V2` weights. The garage recipe keeps the convolutional feature
extractor and replaces the original ImageNet classification head with a
garage-specific pooling and linear head. The three views share one set of
encoder weights. This is fixed-view **scene classification**: the output
describes the whole view and contains no object coordinates or measurements
of distance to the door. See the [MobileNetV3 paper](https://openaccess.thecvf.com/content_ICCV_2019/html/Howard_Searching_for_MobileNetV3_ICCV_2019_paper.html)
and [TorchVision's pretrained weights](https://docs.pytorch.org/vision/main/models/generated/torchvision.models.mobilenet_v3_large.html).

### Three views of one image

All coordinates below are `(left, top, right, bottom)` in the original
portrait JPEG. The names describe why the crop was chosen. Each crop is
still an input to the same scene model.

| View | Crop coordinates | Intended context |
| --- | --- | --- |
| Whole image | `(0, 0, 720, 1280)` | Entire camera view and its surrounding scene |
| Left context | `(0, 0, 400, 1200)` | Door-side geometry over most of the frame height |
| Lower opening | `(190, 350, 590, 1280)` | Lower doorway and likely obstruction area |

The runtime keeps each crop's aspect ratio and centers it on a 192 × 320
canvas. Padding uses RGB `(124, 116, 104)`, approximately the ImageNet
mean. The pixels are divided by 255, then each RGB channel is normalized
with `(value − mean) / standard_deviation`. The means are
`(0.485, 0.456, 0.406)`; the standard deviations are
`(0.229, 0.224, 0.225)`. The graph receives `[3, 3, 320, 192]` in
views, channels, height, width order. The leading 3 represents the three
views of one frame. See [letterbox preprocessing](mobilenet_head.py).

### Layer diagram

```mermaid
flowchart TB
    A["Three RGB views<br/>3 views × 3 channels × 320 H × 192 W"]
    A --> B["Stem: 3 × 3 convolution, stride 2<br/>16 × 160 × 96 per view"]
    B --> C["Inverted residual blocks 1–6<br/>16 → 24 → 40 channels"]
    C --> D["Inverted residual blocks 7–12<br/>80 → 112 channels"]
    D --> E["Inverted residual blocks 13–15<br/>160 × 10 × 6 per view"]
    E --> F["1 × 1 convolution<br/>960 × 10 × 6 per view"]
    F --> G["2 × 2 spatial grid<br/>Mean and max for each channel in each quadrant"]
    G --> H["7,680 numbers per view<br/>Concatenate in crop order: 23,040"]
    H --> I["Training dropout, then linear layer<br/>23,040 → 3 logits"]
    I --> J["Stable softmax in the runtime<br/>Closed, Open/Clear, Open/Blocked"]
```

The following are the TorchVision feature stages, measured with the garage
input shape. Dimensions are `channels × height × width` **per view**.
`k` is the spatial kernel size. In the residual blocks, it refers to the
depthwise convolution. `Expanded` is the number of channels before the
block projects back down to its output width. SE means squeeze-and-excitation.

| Index | Layer | k | Stride | Expanded | SE | Main activation | Output |
| ---: | --- | ---: | ---: | ---: | :---: | --- | --- |
| 0 | Stem convolution | 3 | 2 | — | — | Hard-swish | 16 × 160 × 96 |
| 1 | Inverted residual | 3 | 1 | 16 | — | ReLU | 16 × 160 × 96 |
| 2 | Inverted residual | 3 | 2 | 64 | — | ReLU | 24 × 80 × 48 |
| 3 | Inverted residual | 3 | 1 | 72 | — | ReLU | 24 × 80 × 48 |
| 4 | Inverted residual | 5 | 2 | 72 | Yes | ReLU | 40 × 40 × 24 |
| 5 | Inverted residual | 5 | 1 | 120 | Yes | ReLU | 40 × 40 × 24 |
| 6 | Inverted residual | 5 | 1 | 120 | Yes | ReLU | 40 × 40 × 24 |
| 7 | Inverted residual | 3 | 2 | 240 | — | Hard-swish | 80 × 20 × 12 |
| 8 | Inverted residual | 3 | 1 | 200 | — | Hard-swish | 80 × 20 × 12 |
| 9 | Inverted residual | 3 | 1 | 184 | — | Hard-swish | 80 × 20 × 12 |
| 10 | Inverted residual | 3 | 1 | 184 | — | Hard-swish | 80 × 20 × 12 |
| 11 | Inverted residual | 3 | 1 | 480 | Yes | Hard-swish | 112 × 20 × 12 |
| 12 | Inverted residual | 3 | 1 | 672 | Yes | Hard-swish | 112 × 20 × 12 |
| 13 | Inverted residual | 5 | 2 | 672 | Yes | Hard-swish | 160 × 10 × 6 |
| 14 | Inverted residual | 5 | 1 | 960 | Yes | Hard-swish | 160 × 10 × 6 |
| 15 | Inverted residual | 5 | 1 | 960 | Yes | Hard-swish | 160 × 10 × 6 |
| 16 | Final feature convolution | 1 | 1 | — | — | Hard-swish | 960 × 10 × 6 |

A convolution slides learned filters across the image or feature map. A
**depthwise** convolution applies a spatial filter to each channel separately.
The **1 × 1** convolutions mix information across channels. The inverted
residual block expands to more channels, applies the spatial operation and
projects to a narrower output. It adds a shortcut connection when stride
and channel sizes allow. SE uses a global summary to rescale channels in
selected blocks. ReLU and hard-swish add nonlinearity. Together these
operations let a small model build scene-level features from local image
patterns. The architecture is detailed in the [MobileNetV3 paper](https://openaccess.thecvf.com/content_ICCV_2019/html/Howard_Searching_for_MobileNetV3_ICCV_2019_paper.html)
and [TorchVision implementation](https://github.com/pytorch/vision/blob/v0.29.1/torchvision/models/mobilenetv3.py).

The garage head splits each 10 × 6 map into four 5 × 3 quadrants. For
each quadrant it takes the mean and maximum of each of the 960 channels.
Mean captures the typical response within a quadrant, and max preserves
strong local responses. Keeping the quadrants separate gives the linear
head some information about where features occurred. The resulting
`4 × 2 × 960 = 7,680` values per view become **23,040** values after
concatenation. A 15% dropout layer is active only in training. The final
linear layer outputs one logit for each class.

### Model size and Pi cost

| Measure | v40 |
| --- | ---: |
| Shared encoder parameters | 2,971,952 |
| Garage linear head weights and biases | 69,123 |
| Total model parameters | **3,041,075** |
| Exported ONNX graph (float32, opset 18) | **12,159,362 bytes (11.60 MiB)** |
| PyTorch checkpoint | 12,353,107 bytes |
| Pi JSON bundle with Base64 graph | 16,213,088 bytes (15.46 MiB) |
| Pi median / p95 on 96 readable replay frames | 1,012 / 1,070 ms |
| Pi median / p95 on 12 skipped replay frames | 41 / 44 ms |
| Peak memory of the isolated Pi replay process | 148.4 MiB |

There are 17 feature stages in the table, including 15 inverted residual
blocks. The exported graph has 195 ONNX operations, including constants,
slices and pooling. The operation count is a different measure from stage
count or parameter count. Runtime uses ONNX Runtime CPU with two
intra-op threads and one inter-op thread. The measured replay used ONNX
Runtime 1.22.1, NumPy 1.26.4 and Pillow 10.2.0 on the Pi.

### How the scores become a decision

The graph returns `[1, 3]` raw logits in this order:
`closed`, `open_clear`, `open_blocked`. Python subtracts the largest
logit, exponentiates, and divides by the sum. This softmax gives
three scores that sum to 1. They express the model's relative preference
among these classes. The runtime then evaluates the following rules in order.

| First matching condition | Per-frame output |
| --- | --- |
| Closed score ≥ **0.95** | Closed |
| Open score `1 − Closed` < **0.85** | Unknown |
| Open/Clear score ≥ **0.9999** | Open/Clear candidate |
| Remaining frames with Open score ≥ 0.85 | Open/Blocked |

For example, scores `(0.03, 0.96, 0.01)` establish Open under this rule but
produce Open/Blocked because 0.96 is below the Clear threshold. This is why
an Open/Blocked result can mean “clearance not established” even when Blocked
is not the largest score. Conversely, an unseen obstruction can still
receive a high Clear score. The scores are not measurements of physical clearance.

## Training and calibration

### Data and split

The source was a frozen export of 474 reviewed originals. The fit used current
saved labels and preserved 125 human corrections. Captures and their
derivatives share an event group. An entire group is assigned to one split,
which prevents nearby frames and their relit variants from appearing on both
sides of a split. Closed, Open/Clear and Open/Blocked are supervised class
labels. Uncertain and transitioning views are not a fourth class.

| Partition | Use | Closed | Open/Clear | Open/Blocked | Total |
| --- | --- | ---: | ---: | ---: | ---: |
| Fit | Weight updates, after the filter | 209 | 60 | 46 | 315 across 19 used events |
| Calibration | Checkpoint and threshold selection | 6 | 11 | 7 | 24 across 4 used events |
| Held evaluation | Readable photos scored by the model | 51 | 28 | 17 | 96 |
| Held evaluation | Low-contrast defaults, shown separately | 12 saved Closed | 0 | 0 | 12 |

The 474 rows comprised 318 fit, 48 calibration and 108 evaluation rows.
Three low-contrast fit photos and 24 unscored calibration rows did not enter
their respective used sets. There were seven held recording events across
the 108 evaluation rows. The held originals were excluded from both weight
updates and threshold selection. These are reused project development events.
The reserved future test bank remained unopened.

### How the model learned

- **Initialization.** TorchVision supplied the ImageNet V2 encoder.
  The garage head started as a new 23,040-to-3 linear layer.
- **Sampling and loss.** The run used shuffled batches of 12 originals.
  Each original provided three views. The loss was weighted cross-entropy.
  For a given class, the weight of one example is inversely proportional to
  the number of examples of that class in its event and the number of events
  containing that class. Weights are normalized to have mean 1. A long
  recording contributes the same class weight as a shorter recording of
  that class.
- **Fit-only augmentation.** All three views of an original share the
  random exposure, gamma, contrast and channel-balance settings. Exposure
  is sampled on a log scale (`exp(U[-0.75, 0.75])`); gamma ranges from
  0.65 to 1.60, contrast from 0.65 to 1.45, and channel gain from 0.85 to 1.15.
  The trainer sometimes adds a horizontal or vertical light gradient,
  or small Gaussian noise. It does not flip the view, move the crop geometry
  or paste synthetic obstructions into the v40 fit. The shadow/noise bank
  and simulated obstacles are separate evaluations.
- **Optimization.** Seed 1661, AdamW, weight decay 0.01, gradient norm
  limit 5, CUDA float16 autocast and gradient scaling. The run used the
  desktop RTX 5090. Four warm-up epochs trained the head with learning
  rate `0.001`. Fourteen further epochs trained the head at `0.0003` and
  encoder stages 13–16 at `0.00003`. Feature BatchNorm running statistics
  stayed in evaluation mode. Head dropout remained enabled during fitting.
- **Checkpoint selection.** From epoch 12 onward, weighted calibration
  log loss selected the checkpoint. Epoch **17 of 18** won, with
  weighted log loss about 0.429. Its highest-score result matched 23 of the
  24 calibration labels. That figure is part of model selection.
- **Score thresholds.** From calibration predictions, take the highest
  score for each target among the corresponding negative examples. Add
  0.01 for Closed or Open, and 0.02 for Clear. Use floors of 0.95,
  0.85 and 0.50 respectively and cap each threshold at 0.9999.
  For Open, the negatives are Closed photos. For Clear, they are both
  Closed and Open/Blocked. The selected run yielded the exact thresholds above.
- **Export.** Export the fixed-shape graph as float32 ONNX opset 18.
  Six calibration examples checked Torch against ONNX Runtime on the
  desktop. The maximum absolute logit difference was about `5.91e-5`.
  The active JSON bundle includes the graph checksum, class order,
  thresholds and camera geometry. The Pi validates the checksum and graph
  input/output contract when it loads the bundle.

See the [joint-model trainer](../tools/train_joint_scene.py) and the
[shared model, class weighting and augmentation code](../tools/train_mobilenet.py).

## What the validation showed

The **90/96** score is the exact per-photo match rate on readable held photos.
The full breakdown shows what the aggregate accuracy hides.

| Saved label | Predicted Closed | Predicted Open/Clear | Predicted Open/Blocked |
| --- | ---: | ---: | ---: |
| Closed | 51 | 0 | 0 |
| Open/Clear | 0 | 28 | 0 |
| Open/Blocked | 3 | 3 | 11 |

All 12 excluded dark photos had saved Closed labels. Adding their defaults
to the count gives 102 label matches over 108 photos for the combined rule.
Those 12 matches came from the assumption. On the same 96 readable photos,
the earlier calibrated Large scored 88/96 and the previous v31 deployment
scored 78/96. v31 had no false Clear or false Closed results on the 17 held
obstacles, but called 10 of them Unknown.

The other checks expose important failure modes:

- **Dark Open stress test.** At 1% simulated brightness, the filter
  defaulted three of 45 Open views to Closed. One contained an obstruction.
  The filter skipped zero of 1,521 ordinary relighting variants.
- **Simulated obstacles.** v40 warned on 67 of 158 previously used cases,
  compared with 158 for v31. These images are development simulations.
- **Closing sequence.** With the same temporal confirmation, v40 continued
  to report Clear for five frames during a recorded closure. v31 had zero
  such frames on this sequence.
- **Pi replay and deployment.** The Pi reproduced all 108 desktop decisions,
  including the 12 assumptions. The largest probability difference was
  about `7.17e-7`. Post-install checks verified fresh camera frames,
  the selected model, the dashboard and preserved capture settings. The
  user requested an advisory trial after the failed obstacle audit. The
  operational checks and accuracy results are recorded separately.

For the full paired comparison, see [the v40 experiment report](CONTRAST_FILTER_V40.md).
The [dusk snapshot retrain](RETRAINING_DUSK_V41.md) used two later Clear photos
and records why that candidate stayed on the desktop.
The [rear-lights-on follow-up](RETRAINING_REAR_LIGHTS_V42.md) adds a third
Clear photo to the same event and compares it against the live model.
The [controlled sweep](RETRAINING_CONTROLLED_V43.md) compares seeds, depth,
resolution, head size and a scoped update to v40.
The [scoped update and motion guard](SCOPED_MOTION_V43.md) describes the
follow-up Pi release, which retains the v40 encoder and visibility filter.

## Where to inspect or reproduce it

| Item | Location |
| --- | --- |
| Filter, scores and candidate schema | [`capture_service/joint_scene.py`](joint_scene.py) |
| Resize and RGB normalization constants | [`capture_service/mobilenet_head.py`](mobilenet_head.py) |
| Camera age and Clear confirmation | [`capture_service/detection.py`](detection.py) |
| Full and simple dashboards | [`static/app.js`](static/app.js) and [`server.py`](server.py) |
| Freeze a new private review export | [`tools/prepare_mobilenet_dataset.py`](../tools/prepare_mobilenet_dataset.py) |
| Fit, calibrate and export a new candidate | [`tools/train_joint_scene.py`](../tools/train_joint_scene.py) |
| Current local verification record | `data/models/deployment.json` |
| Exact v40 manifest, scores and Pi receipt | `review/contrast-v40/` |
| Installed weights on the Pi | `/var/lib/garage-capture/models/active.json` |

The Pi exposes the runtime model ID and thresholds under
`GET /api/status → detection.model`. The desktop review lists the study
under **Models → Readability filter and dark frames**. Its earlier
interactive Small-model map describes the historical two-model pipeline.
The diagrams above describe the active Large model.

Use the project's isolated CUDA environment with
[`requirements-gpu-training.txt`](../requirements-gpu-training.txt).
For identical preprocessing, put Pillow 10.2.0 ahead of the GPU
environment's default Pillow using the project's `data/pi-preprocessing`
directory. The original fit used PyTorch 2.14.1+cu130, TorchVision
0.29.1+cu130 and desktop ONNX Runtime 1.31.1.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
$manifest = "review/contrast-v40/manifest.json"
$sha = "4fadcdc02e921d43e91d3284b533cd6cd292bdc3d4554b7924e8b256de92889f"
& data/ml-cuda-env/Scripts/python.exe tools/train_joint_scene.py --manifest $manifest --manifest-sha256 $sha --check-only
```

To train after freezing and verifying a private manifest, run the same
command without `--check-only` and pass `--output` with a new private
directory and `--scene-id` with your camera setup's identifier. It saves
`plan.json`, `fit.json`, `weights.pt`, `network.onnx` and `candidate.json`.
The trainer reads original JPEG bytes from fit and calibration only. A
fresh run repeats the recipe. CUDA, package, hardware and input ordering
differences can change its output bytes. Evaluate any new candidate using the
[comparison procedure](../ops/NIGHTLY_LEARNING.md) before installation.

The original ONNX SHA-256 is
`f726f087791055740864fa38f34816e1cc7ae99efff7875df2da7f7b1849603b`.
The deployed JSON SHA-256 is
`bd2c4954804f2dcf27fdbbeb6aba0585b1364f277b755d831d9f9bcdaf006af9`.
These identify the original deployment independently of any later refit.
Private captures, labels, weights and operational receipts are kept locally.
