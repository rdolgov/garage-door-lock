# Night-view correction study and dashboard repair, November 4–5, 2026

**The dashboard repair is installed. No new model qualified; v31 remains active.**
The user reported an inaccessible Pi dashboard and an Open/Clear garage being
reported Open/Blocked. Twenty-five new forest fits completed. Correcting the new
photos was possible, but the candidates regressed on preserved reviewed
closing-door cases. No labels, runtime decision thresholds or validation gates
were loosened to approve a release.

## Dashboard

Both hostname and numeric-IP health/status reads worked from the desktop. The Pi
camera and detector continued running. A real status 503 at 03:42:23 UTC followed a
snapshot write: a control invalidation discarded an in-flight status sample. The
status probe now permits one fresh replacement inside its original deadline,
without adding concurrent sampling workers or reusing an old Clear assessment.
This explains that observed transient; it does not establish the cause of every
phone outage. No new phone trace reached the Pi during this investigation.

The installed `/simple` page uses ordinary HTML navigation, native image loading
and a CSRF-protected snapshot form, without JavaScript API requests. It refreshes
every four seconds and expires the displayed assessment after six seconds if
refresh stops. Snapshot POST redirects with 303, so refreshing cannot save twice.

- `http://pi3-robot.local:8080/simple`
- `http://192.168.1.47:8080/simple`

The combined source update passed the 257-case capture-service regression suite,
focused native-form/status tests and 38 client tests. Ten actual hostname/IP reads
returned 200 in 31–312 ms. A real native form POST saved frame 448 once; two subsequent
GET refreshes did not resave it. Model bytes, settings, audio preferences,
original images, hourly collection and Open-door sampling were preserved.
The installed release is `dashboard-20261105t035223z`. Browser visual review was
unavailable because Computer Use could not validate its current browser URL;
HTTP/functionality verification succeeded. No visual-review success is claimed.

## New data and failure diagnosis

Fifteen originals 425–439 were copied with verified hashes. Visual review added:

- Six legible Closed views 425–430. These are not clearance examples.
- Two nearly black views 431/432, retained Unknown/Needs review.
- Empty-garage Open/Clear 433, initially withheld as a separate opening event.
- Four Open/Clear views 435/436/438/439 from one later opening. Frame 438's person
  is visibly outside the closing plane; the other three show the parked car with
  hatch shut and a visible clear closing strip.
- Two Open/uncertain views 434/437, retained Needs review. Moving red-lit car
  appearance and a hand near the jamb were not blindly labeled Clear from the
  user's overall description.

All 71 saved human corrections were preserved. The frozen main review contains
423 reviewed images, including 152 Open originals (68 Clear/84 Blocked). The four
uncertain/unreadable additions stay outside clearance fitting. Later frame 448
was visually confirmed Closed and reserved outside all fitting/calibration.

The active door head correctly recognizes the new clear scenes as Open. Its
clearance branches reject the unfamiliar night appearances:

| Source | Fusion evidence (cutoff 0.689489) | Edge veto (cutoff 0.3) |
|---|---:|---:|
| 433, empty | 0.9066 | 0.7356 |
| 435, parked car | 0.3738 | 0.3768 |
| 436, parked car | 0.4511 | 0.3915 |
| 438, person outside | 0.9375 | 0.4923 |
| 439, parked car | 0.6133 | 0.5226 |

The parked-car failures principally involve the veto. Empty 433 and 438 fail both
branches. This establishes an appearance-coverage problem, not a uniquely proven
lighting cause. Merely choosing a previously trained larger backbone also
rejects these scenes.

## Experiments and partitions

All numerical training/evaluation used Pi-compatible Pillow 10.2.0. Existing
hash-verified Small/Large encoders were reused; these are 25 new forest fits,
**not 25 fresh CNN trainings or CUDA experiments**. Original hashes, source IDs,
derivatives, recipes and export parity were verified. The reserved future 120-case
bank was not opened.

1. Six fixed recipes compared retained Small with depth 24/depth 32 guards,
   gradient-only 256 trees, localized cast-shadow augmentation, a regularized
   gradient guard, and the prior Large encoder with refitted forests. There were
   94 prototype fitting originals, 18 calibration and 40 event-held originals.
   Final 151-source fits excluded empty 433 and all its derivatives. All six still
   rejected that held empty scene. Their final lighting warnings were 128–136/612.
2. After preserving that failure, a separate correction plan explicitly consumed
   433 in 152-source final fitting. The 94-source prototypes remained unchanged;
   their original held-event failure was not erased or called generalization.
   Retained Small with standard and localized-shadow guards was compared, plus
   a new `max_features=sqrt` fusion hypothesis with matched prototype/final
   recipes. Large's second-stage correction was not started because its
   prototype already regressed on held obstacles.
3. Blocked fitting costs 3/4/8 were tested with otherwise fixed prototype recipes.
   All retained the same three misses; 4/8 also reduced held Clear coverage 22→21.
   No qualifying extra final guard was fitted.
4. New-event loss mass 0.1/0.25/0.5 was tested separately. Every derivative shared
   its event multiplier; class totals were restored before the existing
   Blocked loss cost. All retained the three misses and 22 held Clear acceptances.
   No final guard was fitted. This rejects the simple event-weighting repair;
   it does not prove that event weighting caused the original error.

The optional event-mass tool preserves exact default/identity behavior. Eight
focused tests cover class totals, derivative grouping, invalid/missing fitting
events and backward compatibility. Existing immutable reports were not rewritten.

## Why no release

These are conditional-clearance development comparisons, not field accuracy:

| Final recipe | Original Clear accepted | Lighting warnings | Lighting obstacle misses | Bank obstacle misses |
|---|---:|---:|---:|---:|
| Active v31 on the common new dataset | 63/68 | 165/612 | 0/756 | 0/158 |
| Matched Small correction | 68/68 | 123/612 | 0/756 | 0/158 |
| Localized-shadow Small correction | 68/68 | 118/612 | 0/756 | 0/158 |
| Random-feature Small correction | 68/68 | 127/612 | 1/756 | 0/158 |

The final corrections fit all new Clear examples. However, the matched and
shadow prototypes add 3/15 held conditional obstacle misses versus 0 for the paired
baseline. The three IDs are `7dccaaac73…`, `72917a5885…` and `abe87e6546…`, from
the preserved closing sequence. Two already produce door Unknown with clearance
skipped. **72917a5885… is confirmed Open**, so the failure cannot be dismissed as
only an out-of-domain conditional-head result. Large adds 4 held misses. The
random-feature final recipe additionally misses a lighting obstacle.

Those frames retain their human Open/Blocked corrections. A visual interpretation
as partly closing is not permission to overwrite them. The user has been asked
whether partly closing doors should remain Blocked or be Transition/Unknown;
until clarified, the saved labels and existing gates stay authoritative.

No full release audit or 620-case final Pi deployment replay was attempted for a
known-failing candidate. There is no new installed model, selected-deployment
record, benchmark claim or regenerated model explorer. v31 remains the selection.
The desktop Models page contains the rejected study and its fitting/held limits.

## Door-quality candidate, staged only

The later Closed view 426 was rejected by the old reference gate. Nearly black
431/432 were incorrectly called Closed: a tiny light makes the full pixel range
nonzero even though the 5th–95th-percentile ROI range is zero.

A separate candidate adds only reviewed Closed reference 426 and opt-in
`quality.min_roi_quantile_range = 0.5/255`. Learned arrays, confidence and distance
thresholds remain unchanged. Runtime support is installed with default zero,
which preserves the active v31 model's behavior; the opt-in candidate is not
installed. Its observed components are:

- All 236 reviewed Closed originals supported; 426 repaired.
- Both unreadable views Unknown; prior 35 Unknown and seven Open abstention IDs
  preserved. No added false Closed or Open abstentions on recorded/bank cases.
- All 1,368 Open lighting decisions unchanged. On Closed lighting, 11 additional
  compressed views become Unknown and six previous Unknowns become Closed:
  abstentions rise 11→16/2,124. This quality tradeoff is explicit.
- Seven staged actual Pi door predictions exactly match the desktop, including
  the two unreadable views and later Closed 448. No active model was replaced.

Closed 425–430 became consumed **door calibration** after reference 426; they are not
an independent door holdout merely because the clearance manifest calls their
group evaluation. The unreadable pair is consumed rejection calibration.

For future eligible releases, the explicit calibration contract permits only
appended Closed references and stricter raw quality rejection with exact learned
arrays and decision gates. Release validation now includes complete combined
door/clearance consumed-bank replay, preserves accepted bank Clear IDs, and
keeps all three fresh Pi observations per case. Conditional bank scores alone
cannot hide a new false Closed from the door head. Twelve contract/deployment
tests pass. These tool changes do not approve this rejected model study.

Private originals, annotations, weights and detailed receipts remain local in
`review/retrain-v33/` and `review/webui-recurrence-20261105/`. Only source and this
concise history are versioned. All fitting processes finished. Training stays
manual; no scheduler, speaker test, GPIO or opener control was added.
