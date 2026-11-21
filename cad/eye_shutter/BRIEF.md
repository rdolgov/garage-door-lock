# Photo-eye shutter — concept A

2026-11-15, America/Los_Angeles. New compact assembly, millimetres.

The user's approximately 64 × 32 mm housing section is provisionally width ×
height. Front-to-back housing depth is unmeasured; 32 mm is a context envelope,
not a fit claim. The mounting contact strip is 30 mm long. Origin is the lens
centre, front face Y=0, rear +Y, up +Z. The lens is provisionally centred and
18 mm diameter. Confirm housing orientation, profile, lens offset, available
upper clearance and nearby bracket before making fit-dependent parts.

Use the existing-project ST3215 12 V servo and Waveshare Bus Servo Adapter (A)
SKU25514. Catalog search found the exact servo and no adapter STEP. Retain the
checksum-verified servo STEP, repair only its known internal tangent microvoid,
and model the adapter as a documented 42 × 33 mm PCB, 37 × 28 mm hole pattern,
with a conservative unverified 20 mm component-height envelope. Connector
details and cable bend space remain physical-fit checks.

Plan: padded U saddle with 30 mm engagement and 12 mm side cheeks; two removable
4–5 mm nylon bands retain the servo through saddle slots. Four outer posts carry
a removable M3-fastened electronics deck. Four M2.5 screws mount the adapter on
4 mm insulating standoffs. A 2 mm flag attaches to the existing metal horn using
its 14 mm cross-pattern holes and four 0.8 mm spacers; retain the factory spline
and centre screw. Screw engagement must be measured, not guessed.

The flag has a 24 mm diameter opaque paddle, 36.1 mm pivot-to-lens reach and a
65° lateral swing. The servo pivot is (12,-4.5,34). Closed flag is in front of the
lens, open flag moves above and left. Both are static source-authored poses of
the same revolute joint. A separate parts layout exposes the printed geometry.

Paths: shutter_parts.py, shutter_closed.step.py, shutter_open.step.py,
parts_layout.step.py and sibling STEP outputs. STEP is primary. This pass makes
reviewable concept CAD, not print releases or a door controller.

Validation: valid positive-volume solids; baseline refs/facts/planes/positioning;
64 × 32 reference housing, 30 mm clip depth, board hole pattern; frame/deck/horn
datums; lens coverage and open clearance; flag sweep against fixed parts; saved
CAD snapshots. CAD checks do not establish physical grip, IR opacity or safety.

Optical interruption supplements the original eyes while retaining their wiring.
For WD822KD it inhibits ordinary closing/reverses a closing door; it is not an
open command and constant-pressure wall control can override a sensor fault.
An unpowered ST3215 has no guaranteed return position. Do not claim fail-blocked
behavior without a separate spring-return flag/latch and independent sensing.
