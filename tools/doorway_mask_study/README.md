# Reproduce the doorway-mask comparison

The two JSON files define polygons in the fixed 720 × 1280 portrait camera
view. Each polygon's interior supplies pixels to the clearance model. The
training runner replaces other pixels with the normalization mean and applies
the same letterbox and normalization during inference. Copy these files
byte-for-byte into a new local run before freezing its training plan. The full
frame still supplies the existing door-position, motion and obstacle checks.

For the November 28 trial, the local study directory contains `split.json`,
`training-plan.json`, both polygons, and fitted `arms/<name>/{fit.json,model.onnx}`.
`release-manifest.json` gives the hash and archive path of each unique original
or derived image. `release-baselines.json` gives the reference graph digest,
precomputed states and obstacle vetoes, labeled comparison groups and
chronological sequences. These private files and their original image paths
are required to replay the trial.

Run this from the repository root on the training desktop. Use a new output
path for each comparison. The CLI checks the fitted source and mask hashes,
the candidate ONNX, the reference bundle, and each JPEG. It preserves
Unknown on rejected camera geometries. The report includes paired outcomes
for direct clearance replacement and guarded promotion, individual regressions,
and the settled-Clear and closing-frame results of the production temporal policy.

```powershell
$env:PYTHONPATH = (Resolve-Path data/pi-preprocessing).Path
data/ml-env/Scripts/python.exe tools/doorway_mask_study/audit.py `
  --run data/nightly-learning/20261129-doorway-mask --arm jamb-shallow `
  --reference data/nightly-learning/20261128-outside-review/near-person/scoped-candidate.json `
  --reference-sha256 51190fd16a251f04541ecacb5886ebedc8652b8d317734c4154dcaa836457b29 `
  --output data/nightly-learning/20261129-doorway-mask/replay-jamb.json
```

The reference is the FP32 desktop export corresponding to the installed
selective FP16 model. This command measures the offline comparison. The
special near-side geometry challenge has its own local receipt and is
additional to the photo groups and timelines in this replay.
