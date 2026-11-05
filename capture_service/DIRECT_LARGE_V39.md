# Direct three-state Large retrain

One MobileNetV3-Large reads a 256 × 448 full portrait input and produces
Closed, Open/Clear and Open/Blocked scores. The fit used all 315 readable,
reviewed originals assigned to fitting. It also used 300 synthetic examples
generated from fitting Clear photos with the existing projected opening
geometry. Archive synchronization found no additional captures since the
previous run. The two newest unreadable hourly photos served as quality
probes. All user corrections and seven held recording events were preserved.

The RTX 5090 trained the model and the exported ONNX graph matched the
PyTorch output. The raw result selects the highest score. A second result
adds confidence thresholds selected on 24 calibration originals and their
lighting variants. Both use the same strict visibility check from v38.

| Replay | All 108 held | Same 96 visible held | Held obstacles called Clear | Held obstacles called Closed | Simulated obstacles warned |
| --- | ---: | ---: | ---: | ---: | ---: |
| Installed model | 90 | 78 | 0 | 0 | 158/158 |
| Earlier three-state Large | 96 | 88 | 6 | 1 | 57/158 |
| New Large, highest score | 83 | 83 | 5 | 6 | 156/158 |
| New Large, calibrated | 68 | 68 | 0 | 5 | 156/158 |

Twelve held photos fail the strict visibility check. Their saved Closed
labels remain part of the full score, where Unknown counts as an error.
The visible subset uses the same exact photos across all comparisons. The
earlier Large used different input views and fitting augmentation, so this
compares complete recipes.

The new recipe warned on far more simulated obstructions than the earlier
Large. It did not improve the held real-photo result. The calibrated setting
warned on 11 of 17 held obstructions and classified six of 28 Clear photos
correctly. It returned Unknown on one held obstruction and called five Closed.
The highest-score setting retained Clear on four closing frames under the
current temporal policy. The research motion veto removed those four decisions
in the reused sequence and preserved all 14 steady Clear decisions. The
obstruction errors still fail the release checks.

The local Models page lists **Direct Large retrain**. The fit, exact ONNX
scores, calibration, and ordered replay are under `review/direct-large-v39/`.
The Pi is running the installed model.
