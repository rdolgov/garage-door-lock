# Controlled retraining sweep after the dusk correction

The best candidate corrected the lights-on dusk photo that v40 called
Blocked and preserved every v40 decision on the 96 readable held originals,
405 held lighting cases, and 190 consumed simulations. This was a scoped
clearance update to v40, evaluated on the desktop. The original v40
obstruction misses still remain.

## Controlled comparison

Ten runs completed on the desktop RTX 5090. The study kept the 24
calibration photos and seven held events fixed. Fresh-fit controls used
315 readable fitting originals before the three dusk photos or 318 with
them. The three photos are one fitting event. Results on those photos show
how the fit handles the reported case.

The table reports the exact decision with v40 thresholds for each trial.
Where recalibration changed the thresholds, the last column gives the
result of that same checkpoint using its recalibrated thresholds.

| Trial | Dusk photos Clear / 3 | Readable held / 96 | Held relighting / 405 | Held obstacles missed / 17 | Simulated warnings / 158 | Held with recalibration / 96 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Live v40 | 2 | 90 | 337 | 6 | 67 | — |
| Original seed, 315 originals | 2 | 90 | 337 | 6 | 67 | — |
| Alternate seed 2729, 315 originals | 2 | 87 | 307 | 7 | 142 | 86 |
| Seed 2729, 318 originals | 3 | 88 | 326 | 8 | 109 | 86 |
| Seed 4903, 318 originals | 3 | 88 | 331 | 7 | 89 | 85 |
| Fine-tune eight encoder stages at a lower learning rate | 3 | 87 | 260 | 7 | 83 | — |
| Higher resolution, 256 × 448 per view | 3 | 86 | 316 | 10 | 58 | — |
| Larger head, 96 hidden units and 5.18M total parameters | 2 | 86 | 315 | 6 | 141 | 87 |
| Frozen v40, tight clearance adjustment | 3 | 90 | 337 | 6 | 66 | — |
| Frozen v40, adjustment fit on three exposure settings | 3 | 90 | 337 | 6 | 66 | — |
| Frozen v40, smaller adjustment | 2 | 90 | 337 | 6 | 66 | — |
| Tight adjustment with scoped decision rule, exact ONNX | 3 | 90 | 337 | 6 | 67 | — |

The original-seed control reproduced the v40 held score. Changing the seed
with the same 315 originals dropped the score to 87. At seed 2729, adding
the dusk examples improved 87 to 88 at fixed thresholds and reduced
simulated obstruction warnings from 142 to 109. This shows the earlier
drop cannot be assigned to adding photos alone. A fresh fit changes the
global decision function, and the small calibration set can also move
the Clear threshold. In v42 that threshold moved from 0.9999 to 0.5.
Retaining 0.9999 still gave v42 only 85/96.

## Scoped clearance update

The chosen fit freezes v40 and fits one regularized linear adjustment to
the difference between Clear and Blocked logits. It uses the three dusk
photos as correction targets and anchors the adjustment near zero on the
315 prior fitting photos at three brightness levels. The graph preserves
the total Open probability by redistributing it between Clear and Blocked.
That leaves the door-position decision and all original thresholds intact.

Both useful adjustments initially promoted one simulated obstruction
to Clear. The follow-up only promotes an Open/Blocked frame when the
adjusted model meets the original Clear threshold and the Clear-versus-
Blocked log odds improve by at least 3.54. This minimum was computed from
half the largest correction requested by the dusk training targets.
The scoped rule was designed after inspecting the simulation regression.
Its replay uses consumed development data.

The exact ONNX comparison changed one of 477 reviewed originals and three
of 1,548 lighting-grid cases. All four changes were Clear corrections.
It preserved the four quality rejections and every prior held and simulated
decision. The six held obstacle misses and 91 simulated false Clears from
v40 remain. In a separate replay, the existing research motion check
removed all five Clear decisions during the recorded closure and retained
all 14 steady Clear readings. This uses one previously examined sequence.

The candidate stayed on the desktop at the end of this sweep. The scoped
variant later passed Pi runtime verification and was installed as a
[user-requested advisory trial](SCOPED_MOTION_V43.md). The obstacle release
checks still require improvements beyond preserving v40's existing misses.
The review dashboard lists
**Controlled retraining sweep**. The frozen plan, individual fits, 14
threshold policies, exact scoped replay and execution logs are in
`review/retrain-v43/`.
