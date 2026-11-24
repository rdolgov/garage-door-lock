# Selective FP16 on the Raspberry Pi 5

The November 23, 2026 Pi 5 release uses `garage-clear-keypad-20261124T065442Z-a0e23be6b783-fp16-b14`. It uses the existing keypad model’s learned weights and thresholds. LiteRT’s XNNPACK backend runs the encoder through block 14 using native FP16 arithmetic. Three single-threaded interpreter instances run this prefix concurrently, one per calibrated crop. The rest of the encoder, spatial pooling, and both decision heads run in FP32. The runtime reports `litert-selective-fp16` and a combined checksum for the two graphs. The model time shown in the dashboard records when the weights were trained.

```mermaid
flowchart LR
    jpeg[Portrait JPEG] --> verify[Visibility and three RGB crops]
    verify --> prefix[Three XNNPACK FP16 encoder calls]
    prefix --> suffix[FP32 final two blocks and heads]
    suffix --> policy[Existing decision thresholds and motion policy]
```

The device replay compared both runtimes on 60 sentinels and 131 evaluation images. They matched all decisions. Both scored 124/131 against the evaluation labels. The two closing replays yielded zero Clear decisions during closure, and the chronological raised-hatch replay matched the FP32 policy. After activation, a second replay of the installed bundle matched 60/60 and reduced median JPEG-to-decision time from 130 ms to 96 ms on the 56 readable frames. The service also reported live `joint_scene` detection immediately after activation.

## Native code and image decoding experiments

IREE compiled the FP16 prefix ahead of time for Cortex-A76 to an embedded ARM64 ELF. Keeping the existing FP32 suffix, the compiled prefix matched 12/12 decisions but took 191 ms from JPEG to decision versus 94 ms for the deployed XNNPACK split. The results include runtime dispatch and the transfer between prefix and suffix. [IREE CPU code generation](https://iree.dev/guides/deployment-configurations/cpu/)

The installed Pillow uses libjpeg-turbo 3.0.1. A full-size RGB decode took about 8 ms median on the 56 readable replay images. At half resolution, RGB decode took about 6 ms and the full prediction took 82 ms versus 104 ms with full-size RGB, but one obstacle was missed. Grayscale introduced seven obstacle misses. Sharing a full-size decode between the motion guard and the model preserved the exact motion features, visibility result, and model inputs on 60/60 images. The isolated preprocessing median dropped from 35.4 ms to 27.9 ms. JPEG and motion processing in the deployed service use the existing full-resolution path. [Pillow JPEG draft](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html#jpeg)

## Reproducing the runtime

Use the original keypad FP32 JSON bundle and its reference ONNX with checksum `a0e23be6b78380b4215b23709b27c80e7c23a8de2ebd9e5d36e747bf98a9e24b`. Under the pinned onnx2tf 2.6.0 environment, run `tools/export_block14_litert.py REFERENCE.onnx OUTPUT_DIRECTORY`. Then use `tools/package_selective_fp16.py` to combine the two exported TFLite graphs with the original calibration. The encoder’s `fp16accfp16` metadata selects native FP16 arithmetic in XNNPACK. The serialized graph retains the original weight precision. [XNNPACK precision documentation](https://github.com/tensorflow/tensorflow/blob/master/tensorflow/lite/delegates/xnnpack/README.md#floating-point-ieee-fp16-operators)

`ops/deploy_selective_fp16.py` expects the frozen read-only replay fixtures and reference decisions from the original experiment on the target Pi. It uses the managed Pi 5 release layout, verifies the source and model hashes, runs the pure-image and chronological replays, and switches the source and model together. The operation requires a stationary Closed door and the shutter at its block position. A failed startup or verification restores the previous source and model. The old bundle and release are retained on the Pi. Model files, photos and full receipts stay local under `data/diagnostics/pi5-native-cpu/`.
