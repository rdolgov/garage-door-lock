# Larger model and resolution experiments, v28

This series compares additional CNN capacity, more input detail, a dedicated
closing-strip crop and a gradient-only veto. It uses the existing RTX 5090 CUDA
environment and three concurrent training workers. Five complete training/export
jobs took 35.5 seconds according to the coordinator receipt; later feature
extraction, forest fitting, regression audits and Pi measurements are separate.

## Fixed comparison

The frozen catalog contains 402 reviewed originals: 228 Closed, 55 Open/clear,
84 Open/blocked and 35 transitional/Unknown views. A newly synchronized 04:00 UTC
Closed photo was visually reviewed and kept outside fitting/calibration. The
clearance prototype split remains 82 fitting sources, 18 calibration sources and
39 event-separated evaluation sources. All historical Open events have already
been consumed during project development. These results are development
comparisons, not an independent estimate of real-world accuracy. The reserved
future 120-case bank remains unopened.

All five CNN trials use seed 9157, batch 16, four head warm-up epochs, 28
fine-tuning epochs, four trainable encoder blocks, encoder learning rate 0.00001,
head learning rate 0.0007 and augmentation strength 0.65. They share original
event splits and do not use synthetic object examples during encoder fitting.
The hybrid forest recipe and its fitting-only object/lighting derivatives are
unchanged. Calibration selects each fusion boundary; the independent veto stays
at 0.3. The original door-position head is unchanged.

| Encoder | Crop size (width × height) | Crops | Encoder parameters | Calibration argmax correct |
|---|---:|---:|---:|---:|
| Small control | 192 × 320 | 3 | 927,008 | 16/18 |
| Large | 192 × 320 | 3 | 2,971,952 | 18/18 |
| Small, more detail | 256 × 448 | 3 | 927,008 | 18/18 |
| Large, more detail | 256 × 448 | 3 | 2,971,952 | 18/18 |
| Small, closing-strip crop | 160 × 448 | 4 | 927,008 | 17/18 |

Large uses torchvision's official ImageNet V2 pretrained weights; Small retains
V1. The parameter comparison counts the retained convolutional encoder, excluding
the temporary classification head. Spatial mean/max pooling in four quadrants
retains 23,040 Large features versus 13,824 Small features across three crops.
See the [official MobileNetV3-Large specification](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_large.html).

## Prototype results

Every guarded prototype accepted 22/24 event-held Clear views and warned on all
15 conditional obstacle originals. Seven unchanged door-position Unknown cases
remain in complete pipeline replay; they are not counted as audible Blocked.

| Recipe | Clear lighting warnings / 495 | Missed lighting obstacles / 756 | Clear bank accepted / 16 | Missed bank obstacles / 158 |
|---|---:|---:|---:|---:|
| Small control | 195 | 0 | 13 | 0 |
| Large | 183 | 0 | 13 | 0 |
| Small, more detail | 233 | 0 | 12 | 0 |
| Large, more detail | 186 | 0 | 13 | 0 |
| Small, closing-strip crop | 195 | 0 | 13 | 0 |
| Earlier v27 encoder + gradient-only veto, 128 trees | 178 | 0 | 13 | 0 |
| Earlier v27 encoder + gradient-only veto, 256 trees | 183 | 0 | 13 | 0 |

The gradient experiment disables 784 raw grayscale columns and keeps 5,292 HOG
columns. Export verification forbids any tree from using a disabled column and
tests grayscale-only perturbations. This is not full illumination invariance:
shadows and contrast can still change gradients. Both gradient variants use the
same earlier v27 encoder/fusion fit, isolating the veto change. Their matched
baseline is recorded separately from the new-seed/batch Small control.
That earlier matched baseline has 189 lighting warnings, so gradient128 improves
it to 178. The new Small control has 195; these are distinct comparisons.

Removing the veto is rejected. Large's raw fusion branch reduced lighting
warnings to 130, but missed 15 transformed obstacles and four consumed bank
obstacles. Better calibration argmax and fewer false warnings cannot justify
that regression. Higher resolution also did not improve this comparison.

## Actual Pi measurements

These were separate staging processes, with the live v27 detector still running.
They did not install a model or restart the service. Values below are the final
repetition per selected Open case, not a mixed median containing fast Closed
cases.

| Encoder | Open inference | Peak test-process RSS | Maximum WebUI response during test |
|---|---:|---:|---:|
| Large | 1.18–1.24 s | 159 MiB | 275 ms |
| Large, more detail | 1.87–1.94 s | 187 MiB | 301 ms |

Both leave the camera connected. The existing live Small model takes about
0.65–0.69 seconds on Open views. More parameters are feasible on this Pi, but
the higher-resolution Large variant costs extra time without a corresponding
prototype improvement.

The full gradient-only refit did not retain its prototype gain: it produced
138/495 lighting warnings versus the live model's 111/495, while accepting all
55 original Clear sources and warning on all 158 bank obstacles. It is rejected
and was never installed. Fitting diagnostics do not replace the final common
comparison.

## Final selection: keep v27

The standard Large encoder and gradient128 were the strongest prototype options.
A separately audited combined prototype reduced lighting warnings to 169/495
while retaining 22/24 event-held Clear views and all consumed obstacle checks.
Those options were refitted with all 139 reviewed Open sources. The encoder
weights and operating boundaries stayed frozen from the prototypes; no threshold
was relaxed after seeing final results.

| Final recipe | Lighting warnings / 495 | Missed lighting obstacles / 756 | Clear bank accepted / 16 | Missed bank obstacles / 158 |
|---|---:|---:|---:|---:|
| Current v27 Small hybrid | 111 | 0 | 12 | 0 |
| Large, current veto | 112 | 0 | 12 | 0 |
| Current Small, gradient-only veto | 138 | 0 | 13 | 0 |
| Large, gradient-only veto | 135 | 0 | 13 | 0 |

Every final candidate accepted all 55 original Clear sources, recognized all 228
Closed sources and retained the same seven partly closing-door Unknown outcomes.
Both Large variants passed the ordered sequence with 14/14 Clear results after
confirmation, zero static state flips and no Clear permission during eight
closing observations. The complete release audits additionally check unreadable,
blank and incorrect-orientation inputs.

**No v28 model is deployed.** The extra capacity did not improve the final common
lighting comparison, and standard Large nearly doubles Pi Open inference time.
The faster verified v27 model, Pi runtime, settings and audio policy remain
unchanged. A 112-versus-111 difference is not evidence that Large is inherently
worse; it is insufficient evidence to replace the faster baseline. More
independent Open sessions are needed to distinguish model improvements from
development-set variation.

The useful next evidence is new, distinct real Open/clear and Open/blocked
sessions under different lighting, especially raised hatches, narrow objects
and people. Hourly Closed photos add Closed appearance coverage but cannot
validate open-door obstacle detection. The desktop Models page includes the
complete **Larger models · capacity, detail and lighting** ledger, including
the failed final refits and the no-veto obstacle misses.

## Evidence and reproduction

Use `data/ml-cuda-env/Scripts/python.exe` with
`PYTHONPATH=data/pi-preprocessing` (Pillow 10.2.0). The frozen plan, source
snapshots, queue coordination and training receipts are under
`review/larger-models-v28/`. Paired audits and branch attribution are under
`data/audit/larger-v28/`; the manifest is under `data/training-larger-v28/`.
Every candidate has its own immutable output directory and model hash.

`mobilenet_head.py` and `mobilenet_fusion.py` validate each architecture's exact
crop, feature width and ONNX interface. Legacy Small model calibration stays
unchanged. `train_gradient_guard.py` verifies cached original hashes/features
and fitting-source membership before fitting. All image/weight/label artifacts
remain local and ignored by Git; source and this report go to the private repo.
