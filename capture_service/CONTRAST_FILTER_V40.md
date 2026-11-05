# Readability filter and dark frames

The desktop experiment checked contrast before running the model. It reduced
the grayscale door crop to 10 × 15 and flagged a 95th-to-5th percentile
range below 0.5 on the 0–255 scale. Invalid, blank and noise-only frames
returned Unknown. The experiment assigned Closed to other low-contrast frames
without running the model. This was a scoring assumption.

The frozen holdout has 108 photos from seven events. Twelve low-contrast
photos, all saved as Closed, were counted separately. The other 96 contain
51 Closed, 28 Open/Clear and 17 Open/Blocked photos. We kept the same
readable images across models and preserved the event splits and corrections.

The matched MobileNetV3-Large retrain removed two photos from the earlier
317-photo fit and reused its three views, training recipe and 24 calibration
originals. The more recent direct Large already fit only readable originals,
with synthetic obstruction examples added during fitting. No new captures
arrived in the archive sync for this study.

| Replay | Correct / 96 readable | Real blocked called Clear | Real blocked called Closed |
| --- | ---: | ---: | ---: |
| Installed model | 78 | 0 | 0 |
| Earlier Large, highest score | 87 | 7 | 2 |
| Earlier Large, calibrated | 88 | 6 | 1 |
| Recent direct Large, highest score | 83 | 5 | 6 |
| Readable-only matched Large, highest score | 86 | 7 | 3 |
| Readable-only matched Large, calibrated | 90 | 3 | 3 |

The calibrated retrain recognized all 28 Clear photos and 11 of 17 Blocked
photos. Its 90/96 (93.75%) is the model score. Adding the 12 Closed
assumptions yields 102/108 label matches for the combined rule, with no
additional correct model inferences. The top-score comparison went from
87 to 86, so removing the dark fitting photos did not improve raw accuracy.

The filter skipped none of the 1,521 ordinary relighting cases. In a
separate synthetic stress test, we dimmed 45 held Open photos to 10%, 3%
and 1% of their original brightness. At 1%, three Open photos (including
one with an obstruction) were assumed Closed without inference. At 10%
and 3%, no photos triggered the Closed default. Low contrast does not
establish door position.

The calibrated model warned on 67 of 158 previously used simulated
obstructions, compared with 158 for the previous model. In the ordered
closing replay it retained Clear on five closing frames, compared with zero
for the previous model. The obstacle accuracy audit failed.

The user requested an advisory Pi trial of the calibrated model and the
contrast default. The Pi matched all 108 frozen desktop decisions. Median
processing took 1.01 seconds on readable frames and 41 ms on skipped frames.
The running detector reported fresh frames, and both dashboard views showed
**Assumed closed · low contrast** for the current view. That state has no
model confidence or clearance result. The operational receipt and failed
accuracy audit are recorded separately. The previous model and service
release are available for rollback.

The desktop Models page lists **Readability filter and dark frames**.
Local fit, plans, ONNX predictions, replay and deployment receipt are in
`review/contrast-v40/`.
