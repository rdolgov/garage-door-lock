# Reclassified photos and MobileNet capacity (v35)

This on-demand run froze 474 saved reviews: 281 Closed, 99 Open/Clear,
70 Open/Blocked and 24 Unknown. It included 43 newly reviewed photos and 33
changed reviews, preserving all 125 human overlays. Twenty-two photos moved
from Blocked to Clear; the installed v31 still warned on 21 of them. Both
clearance classifiers contributed to those 21 warnings. Of the 43 newly
reviewed photos, 40 were Closed, so the added labels are useful without adding
many new Open situations.

The RTX 5090 trained three fresh MobileNetV3 networks, each with the same 106
Open fitting originals and 18 calibration originals. Forty-five Open originals
(28 Clear, 17 Blocked) from separate events stayed out of all new clearance
fits. Preprocessing matched the Pi (Pillow 10.2.0). Event/class weighting and
exposure, gamma and directional-light variants covered both classes. All three
trials used the same seed, four head-only epochs and up to twelve fine-tuning
epochs, unfreezing the same number of final encoder blocks.

| CNN | Parameters, including classifier | Three input crops | Held Clear accepted at 0.5 | Held Blocked missed at 0.5 |
| --- | ---: | --- | ---: | ---: |
| Small | 954,658 | 192 × 320 | 27/28 | 4/17 |
| Large | 3,018,034 | 192 × 320 | 27/28 | 7/17 |
| Large, higher resolution | 3,018,034 | 256 × 448 | 28/28 | 7/17 |

The CNN-only result is a capacity comparison, not the complete detector. At
their own frozen calibration cutoffs, all three missed four held obstacles;
the larger networks changed *which* obstacles they missed. The hybrid runs add
an edge-feature fusion forest per encoder and a shared, separately fitted
obstacle veto. Two threshold policies were declared in advance: the existing
fusion cutoff and a cutoff from calibration Blocked scores only. Test results
were not used to move the cutoffs.

## Hybrid results

Each full pipeline replay used all 474 current reviews, 190 previously used
simulation cases and four quality probes, with three fresh observations per
case. The separate clearance test bypasses door position so it can show missed
obstacles the door stage would otherwise hide. The common lighting grid has
891 Clear and 630 Blocked cases. These replays include correlated and fitting
images; they are not a new independent estimate of real-world accuracy.

| Configuration | Clear accepted, full replay | Held obstacle misses, clearance alone | Lighting false warnings | Lighting obstacle misses |
| --- | ---: | ---: | ---: | ---: |
| Installed v31 | 63/99 | 0/17 | 437/891 | 0/630 |
| Fresh Small, calibrated | 91/99 | 0/17 | 370/891 | 1/630 |
| Fresh Large, calibrated | 93/99 | 1/17 | 360/891 | 1/630 |
| Fresh Large higher resolution, calibrated | 92/99 | 1/17 | 341/891 | 3/630 |
| Fresh Small, fixed cutoff | 95/99 | 2/17 | 250/891 | 15/630 |
| Fresh Large, fixed cutoff | 95/99 | 2/17 | 239/891 | 18/630 |
| Fresh Large higher resolution, fixed cutoff | 95/99 | 2/17 | 244/891 | 18/630 |

The calibrated Large fixed 21 of 24 Clear reviews that were either changed or
newly added, versus zero for v31. It still missed one held obstacle in the
clearance branch and one obstacle on the lighting grid. Small preserved the
held originals, but its single lighting miss was a dimmed bike-and-person
case. All three fixed-cutoff candidates let an obstacle reach a full-pipeline
Clear. All six warned on all 158 consumed simulated obstacles and passed the
ordered stationary/closing regression. Those passes do not cancel the other
misses. None qualified for final refit or Pi installation; **v31 remains
active**. No future reserved bank was opened.

## Door position and movement

The installed door stage abstained on 14 Open reviews (12 Blocked, two Clear),
so changing the clearance model cannot affect those results. Four experimental
refits of the door stage on 315 visible originals, one with additional lighting
variants, all introduced the same false Closed result on a held Open/Blocked
frame. That result persisted across all nine common lighting variants. The
previous low-light quality candidate also left the Open abstentions unresolved.
Fifteen saved Closed stills were effectively unreadable; their human labels
were kept and the new door fits excluded them as training targets.

Two newly corrected Open/Clear stills are also the first two frames of the
recorded closing sequence. The appearance label describes a photo, while the
sequence test asks whether the door is moving. The existing detector can carry
Clear forward if those images classify as Clear. A separate motion check is a
better next experiment: adjacent-frame door features separated the first
closing frame from the stationary frames in this sequence. It needs fresh
opening, closing and stationary sequences across lighting conditions before
setting a production threshold.

The desktop Models page exposes the case comparisons. Detailed local receipts
are under `review/retrain-v35/`. The Pi stayed in Detection mode on the same
model and service process, with its collection timers and settings preserved.
