# November 5 dusk Clear snapshots

The two newest manual snapshots, taken at 5:54:42 and 5:55:05 PM Pacific,
showed the door raised and the vehicle hatch shut. The first had the rear
lights off, the second had them on. Both were confirmed Open/Clear and added
to fitting as one event. Other newly synced captures stayed unreviewed.

The desktop retrained the v40 MobileNetV3-Large recipe with 317 readable
fitting photos and the same 24 calibration photos. The original event
assignments and review corrections were preserved. Epoch 17 was selected.
The ONNX export retained the same score thresholds.

| Check | Active v40 | v41 retrain |
| --- | ---: | ---: |
| The two new photos called Clear | 1/2 | 2/2 |
| Correct on the same 96 readable held photos | 90/96 | 85/96 |
| Held blocked photos called Clear | 3/17 | 5/17 |
| Held blocked photos called Closed | 3/17 | 5/17 |
| Simulated blocked cases warned | 67/158 | 86/158 |
| Clear decisions during the recorded closure | 5 | 5 |

The first photo's Clear score rose from about 0.94764 to 0.99999981, crossing
the 0.9999 threshold. The second photo already passed that threshold in v40.
Both photos were used for training, so the correction measures fit on this
event. The lower held score and added obstruction errors prevented deployment.
The previous model remained on the Pi.

The desktop Models page shows **Two dusk Clear snapshots**. The frozen
manifest, fit artifacts and paired replay are stored locally under
`review/retrain-v41/`.
