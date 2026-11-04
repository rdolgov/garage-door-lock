# Evening Clear correction, November 3, 2026

The user requested retraining on two fresh manual captures, IDs 404/405, taken
at 18:16:35 and 18:16:38 Pacific. Each full original was visually inspected:
door overhead, hatch shut, visible threshold/floor clear, no person. The older
image has bright brake lights; the newer one has them mostly off. The explicit
user Clear correction supports both labels. They form one correlated fitting
event, not two independent validation cases.

The active v29 head accepted Open for both. On 404, fusion evidence 0.688653 was
below its 0.689489 boundary but veto evidence 0.843783 exceeded 0.3. On 405, veto
evidence 0.050404 accepted Clear while fusion evidence 0.712576 rejected it.
Both forests therefore needed updating. Door parameters, exact MobileNet ONNX
bytes, runtime boundaries, orientation and three-fresh-frame policy are retained.

Thirteen new originals were hash-verified during synchronization. The other 11
hourly captures remain unreviewed and excluded. The two new attributed assistant
annotations preserve all 71 human overlays. The 409 reviewed originals contain
61 Clear, 84 Blocked, 229 Closed and 35 quality/transition cases.

The frozen event partition uses 88 fitting Open sources, 18 calibration and 39
evaluation sources. Historical held events and the later Closed block stay
outside prototype fitting. A fixed-recipe prototype is compared with the previous
v29 prototype on the identical current manifest: both retain 22/24 held Clear
views and warn on 15/15 held obstacles. These historical events are consumed
development evidence. No future 120 bank was read.

The final forests use 145 Open originals. Fusion remains 128 trees/depth 24 with
the retained 82-source CNN; the veto remains 128 trees/depth 32, lighting weight 1
and Blocked fitting cost 2 after event/class balancing. Both classes receive
lighting augmentation. Synthetic band interventions assume projected depth and
are not physical clearance measurements. All derivatives remain with their
source event. Cached originals/photometric labels were checked against current
saved reviews; preprocessing uses Pi-compatible Pillow 10.2.0.

| Identical final comparison | Active v29 | v30 candidate |
|---|---:|---:|
| New originals accepted Clear |0/2|2/2|
| All reviewed Clear originals accepted |59/61|61/61|
| Clear lighting warnings |135/549|115/549|
| Lighting obstacle misses |0/756|0/756|
| Consumed-bank obstacle misses |0/158|0/158|
| Reviewed Closed correct / clearance skipped |229/229|229/229|
| Existing closing-door Unknown results |7/84|7/84|

The ordered Clear/closing sequence passes. The existing strict release auditor
passes every gate without threshold relaxation. The legacy general-audit CLI
still assumes 35 human Blocked / 9 Clear labels, while current saved human overlays
contain 59 Blocked / 1 Clear / 11 Closed. Its failure is preserved. Supplemental replay
uses its unchanged policy/grouping functions for every current review and consumed
bank. The seven identical door-head Unknown cases are retained, never counted as
Blocked warnings; the existing exact-baseline compatibility check applies.

Local immutable evidence is under `review/retrain-v30-night/`: frozen labels,
source hashes/partitions, fitting provenance, paired/final lighting comparisons,
sequence, current-review supplemental audit, release audit and strict Pi replay.
The desktop Models page publishes the selected evidence only after verified
installation. Photos, annotations, caches and weights remain local and ignored.
This run was explicitly requested; scheduled training remains disabled.

The two corrected photos overlap fitting. Passing this correction and consumed
obstacle checks does not establish accuracy on future lighting or obstacle events.
The installation remains advisory, with no opener or GPIO connection.

The strict Pi replay matched 413/413 decisions with zero score difference. Both
new originals pass the three-fresh-observation rule as Open/Clear. Atomic
installation completed at 18:37 Pacific with all camera, mode, settings, saved
image, audio and service preservation checks passing. Bundle SHA-256:
`ef3bccf760a6a629452fa35d533c907b4cd85c898ad5b01ca01131f922015da5`.
The Models page, selected-deployment record and regenerated model guide now use
this verified v30 identity. The brief deployment-command failure in the desktop
ML environment (missing SSH dependency) is retained in `deployment.log`; the
actual deployment used the existing dedicated SSH environment and identity.
