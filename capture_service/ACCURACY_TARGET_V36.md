# Accuracy study on saved recordings

The target is 95% exact scene-state accuracy on held recording events. The
frozen replay has 108 photos from seven events: 63 Closed, 28 Open/Clear,
and 17 Open/Blocked. The reference is the saved review for each image. A
prediction of Unknown on a labeled Closed or Open photo counts as an error.
The archived events and lighting checks have informed earlier experiments.

| Full detector replay | Correct | Accuracy |
| --- | ---: | ---: |
| Installed v31 on all held photos | 90/108 | 83.3% |
| Research combination with the legacy dark-frame behavior | 104/108 | 96.3% |
| Research combination with the visibility check, all held photos | 92/108 | 85.2% |
| Research combination with the visibility check, visible doorway subset | 92/96 | 95.8% |

The 96.3% score includes 12 inherited Closed predictions on photos below the
doorway visibility threshold. Fixed-gain inspection found no discernible door
in 11 of them. One contains a faint backlit silhouette. The stricter replay
keeps all 108 labels and returns Unknown on these 12 images. The subset score
diagnoses performance when the doorway is visible. It does not replace the
full score.

The study preserved all 474 saved reviews and human corrections. One new
hourly image showed only indicator lights and was marked Needs review. It was
excluded from fitting and scoring.

## What improved

The clearance experiment fit four new heads and screened 52 policies. The
selected stack uses raw and luminance-normalized Small embeddings, separate
forest and logistic scores, and the existing independent obstacle veto. It
classified 44 of 45 held Open photos correctly, including all 17 obstructions.
It also warned on all 630 relit obstacle cases and all 158 previously used
simulated obstacles, retaining all previously accepted clear simulation IDs.
An independent direct JPEG replay matched all 1,695 cached decisions. The
logistic head reached its iteration limit and was evaluated as fitted.

The door stage added a geometry check for Open and signed panel seam matching
for Closed. The combination correctly called three additional dim, visibly
seated doors Closed. The signed feature union and clearance margin were
selected after reviewing reused regression results. Their scores are
development evidence. The full combination warned on 15 of 17 held
obstructions. The two remaining partly closed frames were Unknown. It had zero
false Clear or false Closed decisions on held obstructions, preserved all
158 simulated obstacle warnings, and passed all four quality probes.

Three fresh CUDA models also tried predicting Closed, Open/Clear and
Open/Blocked directly. The best of those scored 96/108, with six held
obstructions called Clear and one called Closed. It was rejected.

The existing detection policy replayed the final branch decisions in original
timestamp order. The motion check compares consecutive door-region features.
With the check enabled, the research combination retained all 14 settled Clear
observations and removed the two Clear decisions during eight closing frames.
The calibration used five moving and 48 stationary pairs from fitting events.
The original checks cover two previously inspected movement events. Motion is
reported separately from still-image accuracy.

The results are in **Models → 95% accuracy study** on the desktop review UI.
Detailed receipts are under `review/accuracy-v36/`. The Pi is running v31. The
research branches still need a prospective check and Pi inference verification.

## Recording a new validation event later

Run this from the desktop while performing an ordinary open-and-close cycle
with the doorway visible. Start a few seconds before motion and let it record
through the settled position.

```powershell
.venv\Scripts\python.exe ops/capture_validation_event.py dusk-clear-close --seconds 45
```

The recorder samples the existing preview twice per second, preserves the
original JPEGs and saves their hashes and receipt timestamps under
`data/validation-events/`. This folder is outside the review catalog's automatic
fitting inputs. Keep day and night cycles, steady Clear scenes and steady
obstruction scenes in separate event folders. Score the first observed movement
frame at the recorder's sampling cadence.
