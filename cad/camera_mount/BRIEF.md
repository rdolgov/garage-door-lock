# Track-mounted AI Camera / Zero 2 W pod

## 50 mm fit-test coupon — latest physical fit feedback

The user reports that the 52 mm-region sample is too large and requests a 50 mm
fit test. Create `fit50_50_0.step.py` with exactly 50.0 mm between contact ribs,
using the existing sample profile and 12 mm along-track length. Expected outside
size: 60.2 x 29.1 x 12 mm. See FIT50.md for the focused brief and print handoff.

## Offset camera arm — latest layout revision

The housing must project away from the side-mounted clip and aim back toward the rail and downward. Add a separate arm and bolt-adjusted pitch carrier between the existing 53 mm clip and electronics module. Preserve both keyed, two-M4 removable interfaces and the existing enclosure. Use about 55 mm lens clearance from the clip back and about 100 mm overall housing projection in the default 55-degree downward pose. These are layout assumptions within the user's requested 50–100 mm extension, not new track measurements. Detailed dimensions and assembly instructions are in OFFSET.md.

Validate the new arm and carrier as single solids, the assembled static pose and non-interference, exact exported bounds and watertight print meshes. Review STEP snapshots, including a side view that shows where the lens points. Clip fit and cantilever retention still require physical tests; no printer or door hardware is to be actuated.

## 53 mm trial opening — latest user correction

The user says the previous 72 mm size is too large and requests around 53 mm, or slightly smaller, for fit prints. Interpret this as the **gripping opening**, rather than the overall outer size or 65 mm along-track length, and state that interpretation in the handoff. This supersedes the 72 mm trial size; it does not establish a newly measured complete track profile.

Create three small 12 mm-long samples with contact spans **53.0 / 52.6 / 52.2 mm**, and matching full clip variants. Hard cavity 53.4 mm; spring walls, rounded ribs, 24 mm provisional reach and 65 mm full length remain as previously modeled. Sample outside width is **63.2 mm**, not 53 mm. Preserve the electronics interface. Use new filenames so old 72 mm downloads remain identifiable. Verify actual contact spans and single-solid geometry, bed Z0, STEP/source bounds, watertight STLs, primary snapshots and an assembly check.

## Confirmed 72 mm push-on clip — current build

The user confirms **72 mm outside track width**; 65 mm is length along the track. Build a provisional outside-gripping U clip with two end grip zones and the existing modular receiver fused into a rigid spine. Housing adapter, enclosure, alignment key and two M4 swap axes remain the same. Omit the receiver's unused M3 attachment holes on this integrated clip. Include blind tip wells behind the M4 bores rather than exposing screw tips to the track.

Only width and along-track length are established. Use a **24 mm external leg reach** as a visible, named assumption; actual curvature/depth remain unmeasured. Do not add inward retaining hooks into an assumed channel. The cavity has a 72.4 mm hard span with rounded friction ribs giving effective contact spans 72.0, 71.6 and 71.2 mm. These are empirical fit variants, not predicted retention forces. Start with the loosest sample.

Local print coordinates: U cross-section in XY, open mouth +Y; track axis/build height +Z. Full clip length Z0..65. Lower grip band Z0..12; upper band's outer tip occupies Z53..65. Its root widens down to Z29 with a 45 degree underside ramp, reducing the unsupported upper-arm overhang when printed upright. Actual slicing/support and material behavior remain untested. Rounded external root patches strengthen the attachment without narrowing the hard cavity. A rigid 110 mm-wide spine supports the modular receiver's ears across the entire build height. Tether holes lie outboard of the measured track envelope.

Nominal spring wall 2.4 mm, root radius 2.5 mm, spine thickness 5.1 mm (0.1 mm fusion overlap with receiver), outward entry lead-in 1 mm per side, rounded tips. Full standard clip and two alternative full clips correspond to the three 12 mm-long fit samples. Coupons check cross-section access/contact only; the longer clip still needs its own insertion and retention checks.

Receiver is placed with its back datum at Y-5 and center Z32.5; native receiver +Z points toward -Y. Housing module back at Y-16, center Z32.5; camera faces -Y, away from the track mouth. Validate single solids, actual 65 mm length, cavity/contact spans, ramps/root connection, blind screw-tip wells, side nut insertion, mating key/planes, no unintended housing collisions, STEP/source/inspector bounds, watertight mesh exports and mandatory primary snapshots. No full C-track clearance, force/creep test, motion, printing, or structural simulation is claimed.

## Modular housing interface — established interface

The user explicitly requests independent, interchangeable track clamps and a screw-on electronics housing. This interface was built independently of track profile; the confirmed 72 mm outside-width input is now incorporated in the push-on design above. Reuse the existing 88 x 50 x 39 mm housing and board mounts. The permanent housing adapter mates to a common receiver, which is now integrated into the push-on clip.

Both plates are 110 x 44 mm. Housing adapter thickness 4 mm; clip receiver thickness 7 mm. Two removable M4 screws at X +/-49, Y0 sit beyond the case sides X +/-44 for front tool access without opening the enclosure. Permanent housing attachment uses the existing four M3 holes at +/-15, +/-15. The adapter's mating face has 6.5 mm diameter, 2 mm deep head recesses. A proposed M3 x8 low-profile screw and inside nut fit the floor/PCB stack; actual hardware must satisfy the stated envelopes.

Receiver nuts load from the side into 7.3 mm AF, 3.5 mm deep pockets at Z1.5..5.0, leaving at least 1.5 mm back wall and 2 mm front bearing wall. A nominal M4 x12 plus 1 mm washer reaches through both plates and ends at the receiver back plane. Receiver key 30 x20 x1.2 mates to a 30.4 x20.4 x1.5 pocket for nominal 0.2 mm lateral and 0.3 mm bottom clearance. The key is an alignment/shear feature, not a tight press fit. Receiver also carries four 3.4 mm holes on the common 30 mm square for attaching to a future clip's rigid spine; that clip's screw stack remains unspecified.

Coordinate convention for new parts: XY is plate footprint, +Z build direction. Receiver back at Z0, front at Z7, key above. Adapter housing face at print Z0, mating face at Z4. In the assembled model receiver is fixed, adapter is flipped and spans Z7..11, housing back at Z11. Modularity must work with the case closed. Validate mating surfaces, holes, key, captive nut insertion, external driver access, PCB clearance, STEP/source bounds, closed positive solids, STL topology and primary snapshots. No new track-fitting geometry is claimed.

## Push-on attachment intent

The user now wants a snug friction/push-on clip about 65 mm long along the track, with a rigid screw-on electronics bay. Replace the first prototype's two bolted track jaws with relieved clip bands joined by a rigid spine; preserve the removable electronics enclosure where possible. The existing metal clip in the photo uses two separated bands on the curved exterior of the track, so a flat two-jaw sandwich does not reproduce the requested attachment.

The user has confirmed 72 mm as the outside track span. Track depth/curvature and any external retention shoulders remain unmeasured. Do not put hooks into an assumed roller-channel location. Short, low-material U fit samples precede the full 65 mm clip. The first two-jaw prototype below is a historical record and is not the current push-on design.

## First prototype record

New STEP-first parametric assembly for the selected Raspberry Pi AI Camera and Zero 2 W. This replaces the earlier beam-mount direction for the current camera prototype. Keep all review artifacts local.

Units mm. Assembly +Z is vertical; +Y points from the fixed track toward the garage; +X runs across the track lip. Printed part generators use bed-facing local XY planes and +Z build height. Vendor boards are documented dimension-based envelopes, not exact CAD: step.parts returned no exact models. Manufacturer drawing PDFs and checksums are in vendor/.

The user reports an approximately 32 mm lip width and wants an approximately 65 mm adjustable clamp. For this review prototype, interpret 65 mm as the overall jaw width/height, with a 24 mm bite into the 32 mm exposed lip. Clarification is pending on whether 65 mm instead means an opening. Steel thickness and backside clearance remain unknown. The resulting clamp is a dimensioned fit prototype, not a verified fit to the actual track. Its source exposes all interface dimensions for revision.

Functional design: separate two-piece track clamp, detachable gusseted arm, screw-locked yaw fork, separate rear pitch hinge, ventilated 88 x 50 x 36 mm pod base and 3 mm cover. M4 clamp/arm hardware, M5 yaw/pitch pivots, M3 pod/hinge screws, M2 camera screws, M2.5 Pi mounting screws. Ordinary metal nuts/washers; no printed threads. Camera position adjustable before tightening; any change after training requires checking calibration.

Camera PCB 25 x 23.862, 1.12 thick; M2 holes on 21 x 12.5 pattern; optical axis is 0.1 mm above lower hole row, not board centre. Lid has an open 15.2 x 21 mm housing/lens window and mounting posts. Pi PCB 65 x 30; 58 x 23 mounting pattern. Component/plug envelopes and board thickness not specified in the Zero drawing are explicit assumptions. Reserve service openings for USB, HDMI, microSD and low-voltage GPIO wires. No integrated mains supply or relay PCB in this pod.

Validation: each printed part one valid closed positive solid; bed minimum Z=0; actual board-hole coordinates and lens opening; screw-axis/mating alignment; lid registration; PCB, connector and pan/tilt clearance; no unintended assembly overlap in checked poses; mandatory primary STEP snapshots; watertight exported STLs. This checks CAD geometry, not physical fit, strength, thermal performance, track clearance or reliable obstruction detection. No slicing, printing, hardware connection, motion, training or simulation is requested here.
