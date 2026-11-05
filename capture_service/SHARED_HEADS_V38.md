# One encoder for door position and obstruction

The prototype computes two scores from one MobileNetV3 pass through the full
portrait frame. One head estimates whether the door is open. The other
estimates whether the opening is obstructed. A sufficiently strong obstruction
score can trigger a warning even when the door head is uncertain. Clear still
requires a sufficiently open door and a low obstruction score.

Six CNNs trained on the RTX 5090. The initial four compared Small and Large,
higher input resolution, and a small Closed negative loss for the obstruction
head. Only Open/Clear and Open/Blocked photos supervise that head in the
masked variants. The follow-up added synthetic projected-band obstructions
from fitting photos only and gave their examples zero door-position loss.
Both heads are exported together in a single ONNX graph. Its logits were
checked against the trained PyTorch model.

The same-weights comparison disables the obstruction override for the serial
control and enables it for the parallel version. The calibrated rules use
original and relit calibration photos. The 0.75 and 0.90 overrides are fixed
diagnostic settings. The 108 held photos
from seven whole events stayed outside fitting and calibration. They are
previously used development evidence.

| Configuration | Held exact labels | Held obstruction warnings | Obstructions called Clear | Obstructions called Closed |
| --- | ---: | ---: | ---: | ---: |
| Installed detector | 90/108 | 7/17 | 0 | 0 |
| Small, door-first control | 13/108 | 12/17 | 0 | 1 |
| Same Small, parallel override at 0.75 | 17/108 | 16/17 | 0 | 1 |
| Large with fitting overlays, best exact score | 87/108 | 9/17 | 3 | 4 |

The Small parallel rule warned on nine of the ten obstructions that the live
detector left Unknown. It also warned on every held Clear photo and 50 Closed
photos, so the gain in obstruction recall does not give a usable detector.
The Large follow-up improved simulation warnings from 43/158 for the Large
Closed-negative arm to 157/158. Seven held real obstructions were still
mistaken for Clear or Closed. On the 96 held photos that pass the strict
visibility check, this arm scored 87/96 and the installed detector scored
78/96. The full 108-photo results include all saved labels.

In the ordered closing sequence, the Large follow-up retained Clear on four
closing frames under the current temporal policy. A separately tested motion
veto removed those four Clear decisions and preserved all 14 settled Clear
decisions. The false Clear and false Closed results on held obstructions still
fail the release checks. The Pi is running the installed v31 model.

The 30 policy comparisons are in desktop Models under **Shared encoder and
parallel heads**. Frozen plans, exact scores, and export receipts are under
`review/shared-heads-v38/`.
