# Offset camera support prototype

## Parts to print

Print one `offset_arm.stl` and one `offset_carrier.stl`. Reuse the selected 53 mm
track clip, enclosure base, camera lid and permanent housing adapter. The bundle
also contains the middle 52.6 mm clip and all three small fit coupons; choose the
clip opening from an actual fit check, not from this assembly illustration.

The arm export places the flat root docking face on Z0. The upper fork and its
wide crossbar need supports. The carrier export places its long receiver edge
on Z0; support the rear lug and inspect the horizontal bores/nut-pocket roofs in
the slicer. Meshes are unsliced, and these orientations are starting points.

Compared with the direct housing-to-clip arrangement, the added root dock needs
two more M4x12 screws, two nominal 1 mm washers (OD at most 9 mm) and two M4 nuts.
The existing two M4 screws/nuts/washers remain at the removable camera dock. The
pitch hinge adds one M5x35 bolt, two outside washers and one M5 nyloc nut, with
optional 0.5 mm inside shims as described below. Hardware has not been ordered.

## Layout and interfaces

The new arm docks into the existing 53 mm trial track clip using its unchanged
key and two external M4 positions. The housing keeps its original adapter and
can be removed independently from a new pitch carrier.

Coordinates: X is across the track, +Z is up the track, +Y is the clip opening,
and the arm extends toward -Y. The default lens is 55 mm outward from the clip's
Y=-5 receiver-back datum. The carrier rotates -145 degrees about X: its optical
+Z axis points back toward +Y and 55 degrees downward. The lens-offset parameter
controls the camera position, rather than an ambiguous overall arm length.
This is the nominal 55-degree design position. Changing the assembly's angle
rotates the carrier about the same physical arm/pivot; the lens's horizontal
offset then changes naturally.

The exact pivot Y is computed from the current camera lens envelope. Pivot Z is
32.5 mm. Two 8 mm-wide rails at X=+/-60 clear the 110 mm receiver footprint. The
fork hangs from an upper crossbar, keeping its stems behind the tilted receiver
instead of crossing its broad plate. Its 16 mm gap surrounds a 14.8 mm carrier
lug: 0.6 mm axial clearance per side. Standard washers belong outside the fork
ears, under the M5 head/nut; two ordinary 1 mm washers do not fit inside that gap.
An M5x35 bolt, two nominal 1 mm outside washers and an M5 nyloc nut are a candidate
stack. Optional 0.5 mm thin shims inside each ear occupy 1 mm of the total 1.2 mm
clearance. Avoid excessive tightening to bend the ears across that full gap;
actual friction locking and purchased fastener dimensions require a fit check.

At the nominal pose the housing body reaches approximately 100.4 mm from the
clip-back datum. The receiver/arm envelope reaches about 104.3 mm. The lens
offset remains 55 mm; those are different dimensions.

Root M4 bearing geometry remains the original 4 mm adapter. Holes through the
added backing admit the existing M4 heads, nominal 1 mm washers and a long bit.
The earlier M4x12 plus 1 mm washer stack is retained at both modular docks.
Purchased hardware dimensions, torque, friction lock and retention need checking.

New source: `offset_parts.py`; entry generators: `offset_arm.step.py`,
`offset_carrier.step.py`, `offset_assembly.step.py`. Existing geometry is imported
from source and has not been changed. No purchased fastener models are added.

Validation targets: each new printed part is one valid closed positive solid;
root/carrier/housing bores agree; pitch bores share one X-axis; lens axis and
offset agree with the parameters; no printed-part interference; camera viewing
center/corner rays clear the arm and clip; nominal fastener envelopes clear the
printed parts at both docks and the pitch hinge.

Recorded checks: CAD validity and exact STEP/export bounds passed; both print
meshes are watertight. Static 40/55/70-degree poses retain the same arm and pivot,
with no unexpected printed-part or nominal fastener-envelope intersections.
Nine sampled viewing rays per pose clear the modeled printed parts. This does
not verify the continuous field of view, real garage coverage, cable/plug fit,
tool-handle access, or clearance from moving door hardware.

This is a fit prototype. Actual track profile, friction retention, print strength,
creep and support strategy remain unverified. The arm's one-piece separated rails
and crossbars require deliberate print orientation/support review. Do not call it
support-free. No hardware connection, printer action or physical motion is implied.
