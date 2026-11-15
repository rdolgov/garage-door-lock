# Raised hatch with rear lights on and off, November 14, 2026

The new deployed model is
`garage-hatch-upper_pair-20261115T023001Z-ac325b83b85f-fp32`, trained at
18:30:01 Pacific on November 14. The model JSON SHA-256 is
`0ef4ff02773d58f4792e5b8d694a83fa4e7aace855fede27297b3d8eb69c8ed2`.
Its activation receipt is
`data/nightly-learning/20261115T022255Z-hatch-lights-off/deployment/report.json`.
The previous model was the morning Clear correction ending `d18d9f84921e-fp32`.

## Reproduced failure

Fifty-five new originals were copied from the Pi with verified hashes. Five
recent images show the vehicle hatch raised towards the overhead door: two
with rear lights off and three with them on. These labels come from visual
inspection and the user's explicit obstruction report, not detector predictions.
All five belong to one appearance event. Other new unreviewed images were not
silently assigned training labels. Existing human corrections were preserved.

The active model incorrectly returned Clear on both lights-off originals and
two of the three lights-on originals. Its morning Clear residual was not firing
on those photos. The older hatch prototype check matched only the fifth photo:
the measured regional distances were 0.744–0.797 on the misses, beyond its
0.6857 radius. This was limited appearance coverage, not solely a lamp switch
or an error introduced by the FP32 runtime conversion.

## Fitted model

The shared MobileNetV3-Large encoder, three portrait crops, existing Clear
residuals, older hatch veto, visibility filter, global thresholds and motion
guard remain. The new veto reuses spatial CNN features; it does not run a
second encoder. This was a regional prototype fit, not fresh CNN backpropagation.

```mermaid
flowchart LR
    A[Portrait JPEG and visibility check] --> B[Shared CNN spatial features]
    B --> C[Existing scene scores and corrections]
    B --> D[Upper-region vector, L2 normalization]
    D --> E[Nearest of five on/off hatch prototypes]
    E --> F{Within fitted radius and confirmed Open?}
    C --> F
    F -->|Yes| G[Assign Open probability mass to Blocked]
    F -->|No| H[Retain previous outputs]
    G --> I[Existing thresholds and temporal policy]
    H --> I
```

Five original prototype vectors and 40 exposure/contrast derivatives supply the
positive fitting coverage. Eighty-six Clear originals in the existing fitting
and calibration partitions supply 774 negative views: 86 originals and 688
derivatives. Held events and the reserved future bank do not fit the prototypes
or radius. Related originals and derivatives keep the same event partition.

Three regional recipes were compared. All gave identical tested decisions:

| Region | Dimensions | Radius |
| --- | ---: | ---: |
| Existing upper-pair geometry, selected | 3,840 | 0.6387707651 |
| Full-view upper-right cell alone | 1,920 | 0.6668905020 |
| Both top rows | 7,680 | 0.6480468512 |

The selected indices are `[1920,3840)` and `[17280,19200)` in the existing
23,040-dimensional feature vector. Each combined vector is normalized to unit
length. Its nearest Euclidean distance to the five original prototypes is
compared with the radius. The maximum positive fitting distance is 0.5807007;
the minimum Clear fitting/calibration distance is 0.7736342. The radius is the
smaller of 1.10 times the former and 0.90 times the latter. The existing upper
pair has more fitting separation than the smaller single-cell recipe and
retains the previously used feature geometry.

On a match, the exported graph changes both final and baseline outputs, after
the earlier corrections. It preserves Closed/Open probability mass and assigns
the Open portion to Blocked. The earlier Clear residual cannot override it.
The veto can withdraw Clear; it cannot grant Clear. The exporter now supports
an explicit unused tensor namespace, allowing a second veto to compose with
the existing one without duplicate graph tensor names.

## Paired results

| Identical comparison inputs | Previous | New |
| --- | ---: | ---: |
| Two new lights-off hatch originals | 0/2 Blocked | 2/2 Blocked |
| Three new lights-on hatch originals | 1/3 Blocked | 3/3 Blocked |
| Their 70 exposure/gamma/directional derivatives | 19/70 Blocked | 70/70 Blocked |
| Four earlier raised-hatch originals | 4/4 Blocked | 4/4 Blocked |
| Eight morning Clear originals | 8/8 Clear | 8/8 Clear |
| Their 112 lighting derivatives | 110/112 correct | 110/112 correct |
| Historical held originals | 102/108 correct | 102/108 correct |
| Consumed simulation bank | 99/190 correct | 99/190 correct |

Across all 2,805 cases, the only state changes are the 55 corrected target
original/lighting decisions. No previously accepted reviewed Clear scene is
lost and no obstacle miss is added. The actual exported ONNX graph and actual
FP32 production adapter were verified independently. Both historical closing
replays remain identical, with no Clear permissions during closing. A separate
Clear/hatch/lights-toggle/Clear sequence stays Blocked throughout all raised-
hatch on/off frames and eventually confirms Clear after the hatch shuts.

## Pi installation and heat handling

The selected graph was converted with the checked-in FP32 export helper and
the same pinned converter/runtime as the previous deployment. No quantization,
threshold change, camera orientation change or new CNN pass was introduced.
Strict Pi replay matched 30/30 sentinels, with three fresh policy observations
per case. Maximum score drift was 4.37e-9, below the declared 1e-8 tolerance.
All preservation and live-health installation checks passed.

The Pi initially measured about 86°C. The worker now uses available estimated
freshness margin for a bounded CPU pause, rather than keeping a fast FP32
backend busy almost continuously. Lightweight observations retain the half-
second cadence. Readable observations can pause up to half a second, shrinking
that pause as inference approaches the freshness budget, with a 50 ms floor.
The hard three-second rejection and separate motion worker remain unchanged.
The user also improved airflow. Before replay, temperature fell to about 79.5°C.

An opt-in deployment thermal guard pauses only its own isolated replay child
at 85°C and resumes at 82°C. Waits are bounded, and interruption resumes then
terminates/reaps that child. It never stops the live capture service. Unit tests
and real-Pi sleeping-child tests exercised pause/resume and interruption cleanup.
The actual model replay paused twice for roughly 2.5 seconds each; its maximum
wall-time observation therefore includes a cooling pause and is not a pure
inference latency. Blocked replay median was about 831 ms. Five live readable
Closed observations after activation took roughly 551–622 ms.

The following 30 live status samples remained fresh and healthy. The dashboard,
simple page and preview answered successfully, both capture timers and seven-day
retention remained enabled, and final temperature was about 76.3°C. Camera,
settings, mode, audio, originals, service tuning and model-install service PID
were preserved. No physical garage controls or speaker tests were used.

## Evidence and limits

The five new originals are fitting samples from one event; lighting derivatives
are development probes. They do not establish every future light condition or
hatch position. Six inherited held-photo obstruction misses and 91 consumed-bank
errors remain. The deployment remains an advisory trial, not a zero-miss release.
The reserved future bank was not opened, and no scheduled training was enabled.

Plans, current review export, annotations, source snapshots, all three fitting
reports, paired comparisons, actual-graph checks, sequences and rollout receipts
are local under `data/nightly-learning/20261115T022255Z-hatch-lights-off/`. The
desktop Models page publishes the measured evidence without exposing weights.
All 273 service tests and 14 deployment/thermal tests passed.
