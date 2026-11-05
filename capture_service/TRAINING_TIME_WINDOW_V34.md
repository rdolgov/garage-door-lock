# November 4, 7:46–7:49 PM photos

All five originals in the requested Pacific-time window were downloaded and
verified against their Pi SHA256 hashes. The previous training archive stopped
at 7:42 PM, so these photos were missing from that run.

| Pi frame | Pacific time | Visual annotation | Use |
|---|---|---|---|
| 443 | 7:46:10 PM | Open/Clear | Prototype fitting |
| 444 | 7:46:29 PM | Open/Clear | Prototype fitting |
| 445 | 7:46:52 PM | Open/Clear | Prototype fitting |
| 446 | 7:47:07 PM | Open/Clear | Prototype fitting |
| 447 | 7:49:07 PM | Open/uncertain: person partly hidden near jamb | Needs review; not forced Clear |

The interval was November 4, 2026, 19:46:00 through 19:49:59.999 in
`America/Los_Angeles`, equivalent to November 5, 03:46:00 through 03:49:59.999 UTC.
A read-only archive query confirmed that these five are all stored originals in
that interval. The adjacent captures were downloaded too: frames 440–442 are
Clear, 448 is Closed, and 449 is too dark to establish position/clearance.

Seven new Clear originals, including the four requested-window Clear photos,
were added to training. They share the existing 7:39 PM opening event with
435/436/438/439. Individual manual-snapshot session IDs do not create separate
events. These are correlated additional views, not seven independent trials.
All 71 human corrections and the older closing-door labels were preserved.

## Actual training and outcome

The immutable review contained 431 reviewed images and 159 eligible Open
originals: 75 Clear and 84 Blocked. The prototype partition has 101 fitting
originals, 18 calibration originals and 40 event-held originals. Empty-garage
433 remains outside prototype fitting; its earlier use in a previous final
correction remains disclosed. Closed 448 and unreadable 449 were not clearance
fitting targets.

Four new fits completed: one shared fusion forest with the retained MobileNet
Small encoder, plus depth24, depth32 and localized-shadow depth24 veto forests.
All used the same Pi-compatible Pillow 10.2.0 preprocessing and frozen source
hashes. The deployed fusion boundary, veto boundary and Blocked fitting cost
were retained. No fresh CNN training or reserved future-bank access occurred.

All three prototype hybrids accept the 11 fitting Clear views from the current
night event, including all four Clear photos in the requested interval. However,
each has four conditional-clearance misses among the 15 held Blocked-labeled
originals, versus zero for the paired baseline. Held Clear coverage remains
22/25 and consumed-bank obstacle
misses remain zero. Fitting the new photos successfully cannot erase that
held-event regression.

The four conditional misses are reviewed closing-sequence frames. Three already
produce door Unknown with clearance skipped; `72917a5885…` is confirmed Open and
is a full-pipeline regression. Their human Blocked labels remain unchanged.

The staged plan therefore stopped before any 159-source final refit. **No new
model was installed; v31 remains active.** The three comparisons and exact photo
coverage are available in desktop Models under the 7:46–7:49 PM study. The older
closing-door label clarification remains pending; no human labels were changed.

Detailed originals, annotations, cache receipts and reports stay local under
`review/retrain-v34/`. Training remains on demand only. No Pi settings, audio,
capture timers, GPIO or opener control were changed by this run.
