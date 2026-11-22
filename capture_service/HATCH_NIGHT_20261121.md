# Raised-hatch correction for the Pi 4

The two manually saved photos at 6:15:34 and 6:16:38 p.m. PST on November 21
show a raised hatch at the doorway with the tail lamps dark and the driveway
lit. The prior deployed FP32 model assigned each a Clear score of about
0.99999977. The two originals form one photographed event. They entered the
desktop catalog with hash-verified provenance and an assistant Blocked
annotation following full-resolution visual review and the user's report.

The fit uses two regional reference vectors from the existing MobileNetV3-Large
encoder. Twelve trials compare four feature regions and three radius factors,
using 91 fit or calibration Clear originals and lighting variations. The chosen
region uses 1,920 features from the top right of the full view. The normalized
Euclidean radius is 0.575744. For a confirmed Open view within this radius, the
exported head assigns the Open probability mass to Blocked. The FP32 LiteRT
bundle is about 1% larger and uses the existing three encoder views.

The new event and all of its derivatives belong to fitting and development.
The matched comparison covers 2,970 earlier cases and 30 current-event cases.
The fit preserves the inherited six held obstacle misses. The reserved future
obstacle bank stays sealed.

The FP32 export reclassified both originals and all 28 lighting variants to
Blocked, with identical decisions on all 2,970 earlier inputs. Both historical
closing replays retained zero Clear permissions during movement. The new
sequence stayed Blocked throughout the raised-hatch segment and returned to
Clear after confirmation.

The Pi 4 reproduced all 53 audited decisions in isolated replay, with three
fresh observations per case and maximum score difference 4.37e-9. The activation
gate found the shutter in Follow mode, so production still runs the previous
bundle. The completed replay can be reused after a local operator chooses
Preview, following the [Pi 4 migration guide](../ops/GARAGE_PI_MIGRATION.md).
