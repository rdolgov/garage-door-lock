# Raised hatch correction, November 13, 2026

The reported failure was reproduced on four consecutive saved photos. The
garage door was raised and the vehicle hatch extended towards the overhead
door. The active model returned Open/Clear on all four, with approximately
0.9999997 Clear probability on the live view. A later frame showed the hatch
shut. Visual reviews distinguish those frames and preserve human corrections.

The candidate is `garage-hatch-upper-prototype-20261114T024837Z-833123a75227`.
Its training time is November 13 at 18:48:37 Pacific. Detailed local evidence
is in `data/nightly-learning/20261114T023612Z-raised-hatch/`. Activation is
established by that directory's deployment receipt and `data/models/deployment.json`.

The existing MobileNetV3-Large encoder and three-state head remain the basis
of inference. One portrait JPEG supplies three existing letterboxed regions
at 192 by 320 pixels. The encoder produces 23,040 spatial features, covering
mean and maximum pooling in four cells of each region. The earlier contrast
filter, rear-light corrections, Open/Closed thresholds, Clear threshold,
and independent motion worker keep their existing roles.

The additional fitted model uses 3,840 features from the upper-right cells
of the full view and central strip. Those cells cover the raised hatch.
The feature vector is normalized to unit length. Four prototype vectors
come from the four original raised-hatch photos. The smallest Euclidean
distance to those prototypes is compared with a radius of 0.6856648982.

The radius was fitted before the scoped comparison, using 36 positive
original/lighting views and 702 Clear original/lighting views from the
existing fitting and calibration partitions. The largest positive distance
was 0.6233317256 and the smallest Clear distance was 0.8020139933. The chosen
radius is the smaller of 1.10 times the positive maximum and 0.90 times the
negative minimum. The fitting and calibration pools contain 78 real Clear
originals. The four positive originals belong to one appearance event.
Variants of an original stay in the same partition.

When the prototype condition fires on a confirmed Open view, the exported
graph moves its Open probability mass to Blocked. Both graph outputs receive
the same veto, including the output used by the earlier Clear correction.
The veto cannot promote a state to Clear. It preserves the Closed/Open mass.
The existing detection manager still withdraws Clear on motion and requires
three fresh Clear observations before restoring permission. A replay of the
new Clear, raised hatch, Clear sequence confirmed Blocked throughout the hatch
portion and eventual return to Clear afterwards.

Six variants were tested. Three CUDA-trained, event-balanced linear heads
used the whole feature vector, L2 penalties 0.1, 0.01 and 0.001, and a Blocked
loss multiplier of two. They fixed the four hatch photos but added a warning
on an empty-garage night photo and other lighting variants. They were rejected.
Three upper-region variants then combined the prototype condition with each
of two linear heads, or used the prototype alone. All three gave identical
tested decisions. The prototype alone was selected. The shared CNN itself
was frozen during this update.

| Comparison | Active model | Selected candidate |
| --- | --- | --- |
| Four reported raised-hatch originals | 0/4 Blocked | 4/4 Blocked |
| Their 32 exposure/contrast derivatives | 0/32 Blocked | 32/32 Blocked |
| Their 24 gamma/directional derivatives | 0/24 Blocked | 24/24 Blocked |
| Paired shut-hatch original | Clear | Clear |
| Other 395 reviewed originals | 390 correct | 390 correct |
| Historical 108 held originals | 102 correct | 102 correct |
| Consumed simulation bank, 190 cases | 99 correct | 99 correct |
| Other 1,216 reviewed lighting variants | 1,118 correct | 1,118 correct |
| Historical 360 held lighting variants | 298 correct | 298 correct |

The exact exported graph independently matched all 2,610 comparison decisions.
Both historical closing replays retained their full decision sequences and
zero Clear permissions during closing. Four quality probes retained Unknown.
The 300 directional cases include the 24 corrected target derivatives.

The new target originals and derivatives are fitting evidence. The scope was
selected after rejecting the broad heads, so these comparisons are consumed
development evidence. The reserved future bank was not opened. Six real
historical held obstacle misses and 91 errors in the consumed simulation bank
remain. This targeted advisory update does not pass a zero-missed-obstacle
release standard or demonstrate detection of every future raised hatch.

The model JSON is 16,720,369 bytes and its ONNX graph is 12,539,687 bytes.
The previous JSON was 16,464,792 bytes. The added prototype operations reuse
the encoder result. The training/export helper is
`tools/train_scene_obstacle_veto.py`. Exact frozen plans, source snapshots,
hashes, actual-graph results and rollout receipts stay in the local run folder.

Deployment uses the existing atomic installer and strict three-observation Pi
replay. Its historical score tolerance is 1e-9. The initial CNN replay matched
all 21 decisions but differed from desktop scores by 4.59e-9, so installation
was refused. The explicit `--score-tolerance 1e-8` option admits that FP32
rounding difference for this scene network. Exact decisions, candidate hashes,
all runtime checks and model thresholds remain required. The option is limited
to schema-3 scene networks and capped at 1e-6. A local `--baseline-copy` can
supply rollback bytes only when their hash matches the live Pi inventory,
avoiding the large SFTP backup transfer that stalled in the first attempts.

The final activation passed every preservation and live-health check. One
earlier activation rolled back when the live readable Closed view briefly
reported stale frames. A subsequent baseline sample had 24 healthy results
after the view became dark, and the retry succeeded. The cause of the earlier
freshness pauses is unresolved. Live checks after activation cover the current
Closed view. Readable hatch cases were verified by the isolated Pi replay.
