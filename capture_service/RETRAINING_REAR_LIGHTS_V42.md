# November 5 rear-lights-on snapshot

The 5:58:07 PM Pacific snapshot shows an open door and closed hatch with
the vehicle's rear lights on and the driveway illuminated. It was added as
Open/Clear to the existing dusk event. The newer 6:00 PM archive image
shows the closed door and was excluded from fitting. The full retrain used
318 readable originals and the same 24 calibration photos. All seven
evaluation events kept their previous assignments.

The live v40 model already called the new photo Clear. It called the earlier
5:55:05 PM rear-lights-on photo Blocked and the 5:54:42 PM lights-off photo
Clear. This confirms a failure on one illuminated view. The two lights-on
views differ in driveway illumination as well.

| Check | Active v40 | v42 retrain |
| --- | ---: | ---: |
| Dusk fitting photos called Clear | 2/3 | 3/3 |
| Correct on the same 96 readable held photos | 90/96 | 86/96 |
| Held blocked photos called Clear | 3/17 | 4/17 |
| Held blocked photos called Closed | 3/17 | 5/17 |
| Simulated blocked cases warned | 67/158 | 60/158 |
| Clear decisions during recorded closure | 5 | 5 |

The v42 calibration reduced the Clear threshold from 0.9999 to 0.5.
Applying the original v40 threshold to the v42 scores kept all three dusk
photos Clear and increased simulated warnings to 111/158. It still scored
85/96 on held photos, called five real obstacles Closed and reported Clear
on five closing frames.

The three dusk photos are fitting examples from one event. The held
obstruction regressions prevented deployment. The review dashboard lists
the run under **Models → Rear-lights-on dusk retrain**. The private
manifest, weights and paired replay are in `review/retrain-v42/`.
