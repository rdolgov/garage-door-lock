# Parallel GPU experiments, v27

The desktop has an NVIDIA RTX 5090 with 32,607 MiB reported VRAM. Previous model
training used a CPU-only PyTorch environment. This experiment series installs a
separate CUDA environment, verifies a real forward/backward operation and runs
six training configurations with **three concurrent workers**. No Pi packages
or opener wiring are changed by training.

## Runtime and throughput

- Isolated environment: `data/ml-cuda-env`, Python 3.12.13.
- PyTorch 2.14.1+cu130, torchvision 0.29.1+cu130, CUDA runtime 13.0; compiled
  architecture `sm_120` and capability 12.0 verified on the actual GPU.
- Official [PyTorch installation source](https://pytorch.org/get-started/locally/)
  and [CUDA wheel index](https://download.pytorch.org/whl/cu130/torch/).
- Training uses mixed precision; epoch selection and exported CPU ONNX parity
  are checked without mixed precision. The Pi retains its existing CPU runtime.
- Six complete training/export jobs finished in **50.65 seconds** wall time,
  excluding package installation and later forest fitting/audits. All succeeded.
- Five-second, machine-wide GPU samples peaked at 68% utilization, 240.64 W and
  42°C. These samples can miss short peaks and include other desktop applications.
  Per-training-process peak allocated GPU memory ranged from 189 to 1,013 MiB.

The small models and limited dataset do not require all 32 GB. The goal is useful
parallel experiments, rather than maximizing power consumption. Evaluation uses
CPU ONNX inference to match the deployment path; high training throughput does
not remove the need to check actual Pi latency and decisions.

## Frozen protocol

The catalog contains 401 reviewed originals. The newly synchronized 03:00 UTC
Closed-door photo was visually reviewed and kept outside fitting/calibration.
The clearance split is unchanged: 82 fitting originals, 18 calibration originals
and 39 event-separated evaluation originals. Each image's lighting and object
derivatives remain in its source event. All historical Open events have already
been inspected during project development, so this is not a blind accuracy test.
The reserved future 120-case bank remains unopened.

All six trials use MobileNetV3-Small, batch 32, four head-only warm-up epochs and
28 fine-tuning epochs, head learning rate 0.0007 and frozen ImageNet batch-norm
statistics. The selection rule is fixed before evaluation. Clearance first
minimizes original fitting obstacle misses at the fixed 0.25 check, then balanced
calibration loss. Door position uses balanced calibration loss. Every selected
checkpoint in this series actually fine-tuned the encoder.

| Trial | Feature LR | Last blocks | Augmentation strength | Synthetic / Clear source | Selected epoch | Calibration argmax correct |
|---|---:|---:|---:|---:|---:|---:|
| Gentle | 0.00001 | 4 | 0.65 | 0 | 12 | 17/18 |
| Synthetic 8 | 0.00003 | 6 | 1.00 | 8 | 25 | 18/18 |
| Deep light | 0.00001 | 12 | 1.35 | 8 | 12 | 17/18 |
| Auxiliary 16 | 0.00003 | 4 | 0.85 | 16, plus non-open negatives | 20 | 15/18 |
| Door gentle | 0.00001 | 4 | 0.65 | 0 | 18 | 25/25 |
| Door deep | 0.00003 | 6 | 1.00 | 0 | 9 | 25/25 |

Seeds are 9157, 30211, 8179 and 7731 for the four clearance trials; the two door
trials use 9157 and 30211. Deep light and Door deep require at least two
fine-tuning epochs before a checkpoint is eligible. Synthetic interventions
assume a projected 2D closing band; they are training variations, not physically
measured obstructions. Argmax correctness is not the gated operational result.

## Door-position results

Both GPU door trials are rejected despite 25/25 calibration argmax results.
On all 401 reviewed sources with the existing clearance component:

- Gentle falsely called one Open/blocked image Closed and one transitional view
  Open/clear; five known Closed images became Unknown.
- Deep made 160 known Closed images Unknown and one transitional view Open/clear.

This is why calibration accuracy alone cannot approve a model. The current
independent door-position head remains the baseline.

## Clearance comparison and final decision

The four learned encoders are compared inside the same 128-tree, depth-24
CNN/HOG hybrid. For a fair architecture comparison, they use the same 82-source
forest fitting set and independent edge veto as the earlier guarded prototype.
Calibration alone selects each fusion boundary: 0.9 times the lowest calibration
obstacle score, capped at 0.75. The edge veto stays at 0.4.

The live v26 forest saw all 139 Open originals, so it is not presented as a
matched-fit baseline for an 82-source prototype. A qualifying prototype must
preserve event-held Clear coverage, add no missed obstacle IDs, improve common
lighting warnings and preserve the ordered sequence. A final refit must then
outperform the live v26 bundle and pass actual Pi replay before installation.

Detailed comparison results and the final outcome are published in the local
Models page under **RTX 5090 · parallel experiment comparison**.

The first-stage guarded comparisons were:

| Encoder | Event-held Clear accepted | Clear lighting warnings / 495 | Missed lighting obstacles / 756 | Missed bank obstacles / 158 |
|---|---:|---:|---:|---:|
| Earlier matched-fit prototype | 22/24 | 219 | 0 | 0 |
| GPU gentle | 22/24 | 218 | 0 | 0 |
| GPU synthetic 8 | 22/24 | 221 | 1 | 0 |
| GPU deep light | 22/24 | 219 | 1 | 0 |
| GPU auxiliary 16 | 22/24 | 220 | 0 | 0 |

Branch attribution found that the unchanged edge veto itself caused 218 lighting
warnings. The Gentle CNN branch alone warned on 151 Clear variants, but removing
the veto would give up its small-obstacle checks. CNN-only tuning cannot remove
warnings imposed by the other branch.

A second frozen plan therefore tested stronger `garage-v2` photometric fitting
for the independent veto, holding the Gentle encoder, fusion boundary, 82 fitting
originals and veto cutoff 0.4 fixed. Four CPU forest jobs ran concurrently; their
source-event cross-validation is recorded as development evidence. Tree count is
128 and minimum leaf size is 1 in every case.

| Lighting weight | Tree depth | Clear lighting warnings / 495 | Missed lighting obstacles / 756 | Missed bank obstacles / 158 | Decision |
|---|---:|---:|---:|---:|---|
| 0.35 | 18 | 169 | 0 | 1 | Rejected |
| 0.35 | 24 | 171 | 0 | 0 | Selected for final refit |
| 0.70 | 18 | 166 | 0 | 1 | Rejected |
| 0.70 | 24 | 166 | 0 | 1 | Rejected |

All four retained 22/24 event-held Clear views and warned on 15/15 conditional
event-held obstacle originals. The selected prototype reduced warnings 21.9%
against its matched-fit baseline. The variants with still fewer warnings were
rejected because they missed a consumed obstacle. This is a development selection,
not an independent physical accuracy estimate.

As a control, the final 139-source Gentle fusion refit with the unchanged live
veto produced 171 lighting warnings versus live v26's 172. Most of the useful
prototype gain therefore came from the veto's fitting illumination, rather than
additional CNN computation. The final selected-veto refit must be checked
separately before attributing any improvement to the live system.

## Final refit failure and stricter veto

The first full refit with the stronger-light veto at 0.4 reduced warnings to
101/495, but falsely accepted one dimmed obstacle source
`2931cced30c10876b0ad43826d64802cae934b5bac787e1d0b2605523ebb197c`
under `brightness_0.4_contrast_0.6`. Its fusion score was 0.6508 and veto evidence
0.3658, below both acceptance boundaries. This candidate was **not installed**.
A passing prototype does not exempt a final refit from verification.

A new recorded development step tightened only the veto cutoff from 0.4 to
**0.3**, preserving every learned array and the fusion boundary
0.6894891358392661. The stricter cutoff adds margin below that failure. This
operating point was selected after inspecting consumed-development evidence;
it is explicitly **not calibration-only or blind validation**.

The actual repeated comparisons found:

| Check | Live v26 | Final strict-veto candidate |
|---|---:|---:|
| Reviewed Clear originals accepted | 55/55 | 55/55 |
| Reviewed Closed originals recognized | 227/227 | 227/227 |
| Reviewed Blocked originals warned / Unknown | 77 / 7 | 77 / 7 |
| Clear lighting warnings | 172/495 | 111/495 |
| Missed lighting obstacles | 0/756 | 0/756 |
| Consumed bank obstacles warned | 158/158 | 158/158 |
| Consumed synthetic Clear bank accepted | 13/16 | 12/16 |

Lighting warnings decrease **35.5%** against the live v26 bundle. One additional
synthetic Clear bank case warns; this tradeoff is retained rather than hidden.
The strict 82-source prototype still accepts 22/24 event-held Clear originals,
warns on 15/15 conditional obstacles and produces 189/495 lighting warnings versus
219/495 for its matched baseline. The final fitting replay is not that holdout.

Seven preexisting partly closing-door Unknown outcomes remain unchanged and
cannot grant Clear. The ordered clear/closing replay preserves 14/14 Clear
observations after confirmation, zero subsequent flips, and no Clear permission
on eight closing frames. Blank/noise rejection and current-label hashes are
checked before installation. All 401 saved labels still matched the frozen export
immediately before the Pi deployment check.

An isolated Pi benchmark of the identical learned weights before tightening the
scalar veto measured 0.65–0.71 seconds for an Open frame, 119 MiB peak process
RSS, and a 282 ms maximum sampled WebUI response. The camera remained healthy.
The final actual-Pi replay receipt supplies timing and exact decision parity for
the stricter model file; the earlier benchmark is not misattributed to its hash.

The strict candidate was installed on **2026-11-03 at 04:22 UTC** (November 2,
20:22 Pacific). Actual Pi replay matched **405/405 desktop decisions**, with
maximum score difference **0**. Median Open/clear inference was 687 ms,
Open/blocked 651 ms and Closed 45 ms; overall p95 was 688 ms and maximum 740 ms.
The running detector hot-reloaded the atomic model replacement without a service
restart. All preservation/live checks passed, including original images,
settings, mode, fresh camera frames and boot enablement. A post-load WebUI poll
took 113 ms and reported a fresh Closed view without a model error.

The selected model is `garage-gpu-v27-final-tight-15bfeced389f4102`, SHA-256
`2a0f759074d2f8934ddeabe9e96857212318b50beb6d7b88692b9c32c441521d`.
Its local bundle is `data/models/door-first-gpu-v27-final-tight/active.json`;
the receipt is `review/gpu-experiments-v27/deployment-report.json`. The desktop
Models page includes both its full final replay and the complete experiment ledger.

Parallel training also exposed second-resolution model-ID collisions. New
training/export IDs include microseconds, calibration/veto IDs include source and
configuration hashes, and default bundle IDs include both component hashes.
SHA-256 remains authoritative. The CUDA runner now snapshots training sources
and detects source edits during a trial; the exact trainer used for this run was
recovered and verified against its saved hash under `source-at-training/`.

## Reproduction

The CUDA environment is already installed. To reproduce it in a fresh location:

```powershell
uv venv --python 3.12 data/ml-cuda-env
uv pip install --python data/ml-cuda-env/Scripts/python.exe -r requirements-gpu-training.txt --index-strategy unsafe-best-match
```

Use `PYTHONPATH=data/pi-preprocessing` for the Pi-compatible Pillow 10.2.0 profile.
The installed Pillow 13 is not used for model feature preprocessing. The runner
sets this profile for each child and requests CUDA explicitly. Failure to load
CUDA is an error, never a silent CPU fallback.

`tools/run_gpu_experiments.py` accepts the frozen plan, CUDA interpreter, queue
context, a fresh receipt directory and `--max-parallel 3`. It verifies the running
queue owner and records independent logs/results plus GPU samples. Multiple
experiments share one coordinated queue request; deployment remains serialized.

Local ignored evidence is under `review/gpu-experiments-v27/`,
`data/training-gpu-v27/`, `data/models/gpu-v27-*`,
`data/models/gpu-fusion-v27-*` and `data/audit/gpu-v27/`. Source and this ledger
are committed to the private repository; photos, labels and model bytes stay local.
