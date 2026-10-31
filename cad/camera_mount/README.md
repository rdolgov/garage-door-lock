# Track-mounted AI Camera + Zero 2 W — fit prototype

Current fit-print revision: **53.0 / 52.6 / 52.2 mm gripping openings**. See [FIT53.md](FIT53.md) and the `fit53_*` files. The earlier 72 mm prototypes are superseded for this fit trial. Matching `clip53_*` full clips retain the modular electronics interface and 65 mm along-track length. Track depth/profile and physical grip still need fit checks. The two-jaw clamp below is a historical prototype record.

Local parametric CAD for the camera project. Seven printed assembly parts plus one small fit gauge. STEP is the editable primary geometry; individual STL files are secondary print-fit exports. No slicer profile, print job, hardware connection or electrical interface is included.

## Track dimensions and fit status

The user reported about 32 mm exposed lip width and asked for about a 65 mm adjustable clamp. This first model interprets 65 mm as **overall jaw width and height**, not a 65 mm opening around the complete C-track. A question about that interpretation remains pending.

Each jaw is 65 x 65 x 6 mm. It grips 24 mm into an accessible, flat **external** lip. Two M4 bolts sit outside that lip; no bolts go through the steel. The source assembly shows a nominal 3 mm jaw-face gap: an **unmeasured 2 mm sheet** plus two rubber pads each standing 0.5 mm proud of their recesses. Jaw spacing is adjusted with the bolts. Change `JAW_GAP` to match the actual steel and compressed pad stack for an updated review pose.

The rear jaw needs approximately **7 mm free space behind the exposed steel**, plus room for hardware and access. The illustration is a flat reference strip, not a model of the user's actual rolled C-track. If the accessible surface is curved, or a rear jaw would enter the roller channel, this clamp is not a fit: revise the jaws for measured geometry or use a separate compatible metal track clip and printed adapter. Preserve the original bottom sensor and its clip.

Check only against the fixed, exterior track lip at the intended camera height. Do not force the jaws onto the track, distort it, drill the track, or let hardware enter the roller/cable/door envelope. The captured gap of the fit gauge is nominal too; it is not a measurement of this track. A separate tether goes to a suitable **fixed support**, with no hanging loop near moving hardware.

## Printed files

Print one of each file in the following table after checking the clamp interface. Generator coordinates put the intended bed-facing surface at Z=0. Horizontal bolt holes and the enclosure's service openings still need slicer review; support-free printing is not claimed.

| STL | Purpose | Nominal size, mm |
| --- | --- | --- |
| front_jaw.stl | Front jaw with M4 arm attachment and captive nut pockets | 65 x 65 x 6 |
| rear_jaw.stl | Rear jaw, M4 clamp nut pockets | 65 x 65 x 6 |
| pan_arm.stl | Removable gusseted arm, rear face on bed | 36 x 46 x 46 |
| pan_tilt_fork.stl | M5 yaw and pitch pivots | 36 x 36 x 41 |
| rear_hinge.stl | Separate bolted pod hinge | 40 x 42 x 41 |
| pod_base.stl | Ventilated Pi enclosure with board standoffs | 88 x 50 x 36 |
| pod_lid.stl | Camera carrier, outer face on bed, posts upward | 88 x 50 x 7 print envelope |
| lip_fit_gauge.stl | Small nominal-gap fit gauge; closed end on bed | 15 x 18 x 65 |

Closed pod dimensions are 88 x 50 x 39 mm. The lens envelope projects about 0.98 mm beyond the front cover. Standard cable openings are not weatherproof glands. Material, layer orientation, creep, clamp preload and hot-garage behavior have not been physically evaluated. Final material/profile selection awaits the actual printer and filament.

## Initial hardware stack

These are assembly candidates, not a verified shopping order. Compare actual head, washer and nut dimensions and screw tips with the real printed parts before tightening. Do not use extra screw length that contacts a PCB.

| Joint | Candidate hardware |
| --- | --- |
| Two track bolts | 2 x M4 x 25, 2 M4 nuts, flat washers |
| Arm to front jaw | 2 x M4 x 12, 2 captured M4 nuts, approximately 1 mm head washers |
| Yaw pivot | M5 x 20 bolt, nut, outside washers, nominal 0.4 mm friction shim |
| Pitch pivot | M5 x 35 bolt, nut, outside washers; nominal two 0.5 mm side shims within the 1.2 mm total side allowance |
| Hinge foot to pod | 4 x M3 x 10, 4 nuts inside the pod, thin head washers |
| Lid to pod | 4 x M3 x 40, 4 captured nuts, approximately 1 mm head washers |
| Pi board | 4 x M2.5 x 10, 4 captured nuts, approximately 0.5 mm head washers |
| Camera board | 4 x M2 x 10, 4 captured front nuts, thin PCB-side washers |

Metal hardware is not included as solids in the assembly. Local M4 head/driver clearance was checked with explicit envelopes; purchased fasteners and the other stacks remain to fit physically. Nut pockets: M4 7.3 mm across flats, M3 5.7 mm, M2.5 5.3 mm, M2 4.3 mm. Printed tolerances may need adjustment.

Assemble hinge foot and internal nuts before installing the Pi. Mount the camera to the inside of the lid with its optical axis in the window; the camera screw pattern is intentionally asymmetric vertically. Fit the flexible ribbon with a loose loop and verify no pinching when closing the cover. The full 200 mm ribbon route and cable bend limits are not modeled. Large GPIO plug housings may need a different lid or low-profile/soldered leads.

Secure power and signal cables to fixed supports with strain relief. USB/HDMI/microSD openings are based on board drawing centers and assumed plug-body clearances; actual connector shells need checking. The lid is removable without disturbing the clamp. Lock pan and tilt after establishing the view; changes to view require rechecking the trained scene calibration.

## Board provenance

Manufacturer drawing references and source checksums are in `vendor/README.md`. No exact board STEP was found in step.parts; green camera/Pi shapes and labeled dark component volumes are **dimension-based reference envelopes**, not vendor-accurate CAD.

- Camera: 25 x 23.862 mm PCB, M2 holes on 21 x 12.5 mm centers. Lens axis is 14.4 mm from the top edge, 0.1 mm above the lower hole row. Cover window 15.2 x 21 mm.
- Pi: 65 x 30 mm PCB, mounting pattern 58 x 23 mm, underside at Z8 mm. PCB thickness, component heights and plug bodies are explicit assumptions where the drawing gives no dimensions.

## Verification and limits

All eight individual print files and three review assemblies have geometry inspection reports and primary CAD snapshots in `reports/` and `review/`. Each printed part is a closed, valid, positive-volume single solid. Mesh checks and actual STEP/source bounds comparison are recorded separately.

Independent checks in `pod-fit.json` and `gimbal-fit.json` cover board support/hole patterns, lid registration (0.30 mm nominal side clearance), actual composed pivot alignment, and M4 bolt/driver access. Nine **discrete static geometry poses** were checked: yaw -20/0/+20 degrees crossed with pitch -15/0/+15 degrees. No unintended solid intersections were found in those poses. The yaw seat has 0.4 mm nominal shim space; the hinge has 0.6 mm clearance per side before shims. Two approximate Pi keepout volumes intentionally overlap one another.

This is not a continuous collision study, force/strength/thermal simulation, track installation check, or verification of obstruction detection. Hardware, ribbon, USB plugs and full garage-door geometry are not modeled. The actual track cross-section, steel thickness, rear clearance and clamp-size interpretation remain the required physical fit inputs.

## Source and review

`pod_parts.py` controls enclosure/boards/aiming parts; `track_parts.py` controls jaw size, bite and nominal gap; `camera_assemblies.py` controls source mates and static aiming poses. Entry points are the named `.step.py` files. `review_models.py` invokes the installed CAD inspector/export/snapshot tools. Requirements are in `../../requirements-cad.txt`.

Live local assembly: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/mount_assembly.step.py

Live local parts review: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/parts_review.step.py
