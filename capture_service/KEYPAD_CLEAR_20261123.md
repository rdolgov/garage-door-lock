# Exterior keypad clearance on Pi 5

The November 23 manual snapshots show the door open, the vehicle hatch shut and
the user standing at the exterior keypad beyond the visible closing plane. The
previous model's Clear scores were 0.9951–0.9994, below the 0.9999 acceptance
threshold. All three snapshots came from one reviewed opening event.

The update uses the existing MobileNetV3-Large encoder and FP32 LiteRT runtime.
It fits a feature centroid from the three originals and a small contribution
from their relighting variants. The distance cutoff was constrained by 70
Blocked fitting and calibration originals and their relighting variants. Among
six recipes, the selected RMS feature radius was 1.146970. The correction applies to a fresh,
confirmed Open scene within that feature region with compatible baseline logits.
The global score thresholds and motion policy stay fixed. A strong hatch veto
still excludes this Clear correction.

| Check | Result |
| --- | --- |
| Three original keypad snapshots | 0/3 Clear before, 3/3 after |
| Lighting variants of the same event | 9/42 Clear before, 42/42 after |
| Prior development inputs | 3,000/3,000 decisions preserved, including known errors |
| Closing and hatch replay | Zero Clear decisions during the historical closing segments, earlier hatch sequence preserved |
| Pi 5 replay | 60/60 matched the desktop, three observations per case |

Activated and verified on the Pi 5 at **7:31 PM PST** on November 23, 2026.
The live dashboard showed the expected model and fresh camera frames. Follow
was restored. The shutter encoder read 1046 in the lowered position while the
door was Closed.

Model `garage-clear-keypad-20261124T032447Z-a0e23be6b783-fp32`. The local replay,
comparison, installation and review receipts are under
`data/nightly-learning/20261124T031353Z-pi5-keypad/`.

The keypad photos and relighting variants measure one fitting event. A new
keypad event would test whether the change generalizes. Six previously measured
held obstacle misses remain.
