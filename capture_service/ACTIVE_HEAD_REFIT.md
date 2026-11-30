# Refitting the active three-state classifier

Use `tools/train_active_scene_head.py` to warm-start the final affine classifier
from the exact FP32 ONNX reference of the installed three-state MobileNetV3-Large
model. The three portrait crops, encoder, guarded outputs and runtime thresholds
stay fixed. Deployable artifacts also require conversion, native replay and the
release checks in `ops/NIGHTLY_LEARNING.md`.

Run in the desktop CUDA environment with `PYTHONPATH` pointing to
`data/pi-preprocessing`. Prepare a private frozen manifest with a `rows` list
and an `incident_event`. Each row includes a local JPEG `path`, `sha256`,
`expected` state, `event` and `split`. Supported splits are `fit`,
`calibration`, `test`, `morning`, `challenge` and `quality`.
An edited paired challenge row gives its parent's `source_sha256` and
keeps the entire parent event in `morning`. Preserve all original evidence.

1. Run `features --manifest MANIFEST --reference ACTIVE_ONNX_BUNDLE --output CACHE`.
   This hashes the originals and caches the exact frozen encoder's outputs.
   Only fitting photos generate lighting variants.
2. Run `fit --manifest MANIFEST --reference ACTIVE_ONNX_BUNDLE --cache CACHE
   --recipe RECIPE --output SWEEP/RECIPE` for each of `anchored`, `relaxed`,
   `hard-light`, `new-obstacle`, `clearance-only` and `long`.
   Each stores the raw loss and margin leaders plus its final checkpoint.
3. Run `audit --manifest MANIFEST --reference ACTIVE_ONNX_BUNDLE --cache CACHE
   --sweep SWEEP --output AUDIT`. Checkpoints are selected using guarded
   validation cross-entropy before held replay. The audit checks cached replay
   against the full model. The resulting JSON bundle uses desktop ONNX.

On November 29, six full updates used 360–640 epochs each. They improved the
unadjusted head loss and corrected the eight fitting photos from the new box
opening. None lowered the guarded loss at full strength. A calibration sweep
of smaller parameter updates reduced guarded loss from 0.3319 to 0.3258 while
retaining all eight fitting corrections. Held accuracy improved from 219/238
to 222/238, with all 11 labeled held obstructions warned. Four new false Clears
on the consumed synthetic challenge blocked release. The installed model
remained active.
