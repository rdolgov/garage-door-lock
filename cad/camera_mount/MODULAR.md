# Replaceable clip / reusable electronics housing

The electronics housing is independent of track shape. One permanent housing adapter stays on the camera/Pi case. Each track clip gets an identical receiver. Remove **two external M4 screws** to transfer the complete housing between receivers without opening the lid or disturbing the circuit boards.

The latest requested fit trial is **53 mm or slightly smaller**, documented in [FIT53.md](FIT53.md); this supersedes the earlier 72 mm prototype. Matching full clips integrate this receiver directly, so a separate `clip_receiver` is unnecessary. Actual track depth/profile and physical retention remain unverified. The separate receiver below remains useful for other mounting variants.

## Print quantities

| File | Quantity | Role |
| --- | ---: | --- |
| pod_base.stl | 1 per electronics module | Existing 88 x 50 x 36 mm enclosure |
| pod_lid.stl | 1 per electronics module | Existing camera carrier/cover; closed case is 39 mm deep |
| housing_adapter.stl | 1 per electronics module | 110 x 44 x 4 mm plate, permanent case attachment |
| clip_receiver.stl | 1 per track clip | 110 x 44 x 7 mm receiver with alignment key and side-loaded M4 nuts |

The adapter and receiver print with their flat housing/back faces at Z0. The side-entry nut pockets include 7.3 mm-wide horizontal roofs; inspect bridging/support needs in the actual slicer. The receiver key adds 1.2 mm to its 7 mm plate. No slicing or print job was performed.

## Standard interface

- Four 3.4 mm M3 holes on a **30 x 30 mm square** attach the housing adapter permanently to the existing case. The receiver has the same pattern for attachment to a future clip's rigid spine. Do not put clip fasteners through its flexible bands.
- Two removable M4 axes are **98 mm apart**, at X +/-49, Y0. They sit outside the case's X +/-44 side faces, giving direct access while the case is closed.
- Receiver locator: **30 x 20 x 1.2 mm** rounded key. Housing-adapter pocket: **30.4 x 20.4 x 1.5 mm**. Nominal clearance is 0.2 mm per side and 0.3 mm behind the key.
- Receiver M4 nut pockets: **7.3 mm across flats**, 3.5 mm high, from Z1.5 to Z5.0. Slide nuts in from the outside edges. Hold them temporarily during the first screw insertion; the bolt captures them once installed. This is not a guaranteed friction retention fit for loose nuts.
- The two plates meet over their flat faces; the key provides location, not a press fit. Printed clearance still requires a fit check. Recheck the camera view after transferring the housing.

## Hardware and assembly order

1. Before fitting the Pi, permanently attach `housing_adapter` to the case with four **M3 x 8 low-profile/button-head screws** and M3 nuts inside the case. Screw heads sit in the adapter's hidden mating-face counterbores. The specified recess is 6.5 mm diameter x 2.0 mm deep: use a head envelope no larger than **6.2 mm diameter x 1.8 mm high**. A normal tall socket-cap head is not the intended stack. Nuts and screw ends must remain below the actual PCB underside/components.
2. Install the Pi, camera, ribbon and cover using the existing enclosure instructions. The known board geometry and housing did not change.
3. Attach each receiver to its track clip through the 30 mm-square M3 pattern, or fuse this receiver geometry into the eventual clip design. Receiver M3 head recesses are also 6.5 x 2.0 mm. Their heads oppose the housing-adapter heads when docked: both must remain recessed. Clip-side screw lengths await the actual spine thickness and nut/insert design.
4. Side-load two ordinary **M4 nuts, nominal 7.0 mm AF x 3.2 mm thick**, into the receiver. Mate the key and pocket. Fasten with two **M4 x 12 screws and nominal 1.0 mm-thick washers**. Keep washer OD at most 9 mm for the checked clearance. The nominal 12 mm grip stack ends at the receiver back face. Check actual printed dimensions and purchased screw/washer/nut dimensions before use.

The checked M3 housing stack has 2 mm nominal screw-tip-to-Pi-PCB clearance. Actual Pi underside components are not modeled. The M4 ears place the entire removable screw axes outside the case, preventing their tips from entering the enclosure. Oversized washers or bit holders can still obstruct access; the local check uses a 6 mm driver shaft. No force, preload or thread-life rating is claimed.

## CAD and review

Primary files: `housing_adapter.step`, `clip_receiver.step`, `modular_bay.step`, `modular_exploded.step`. Corresponding `.step.py` generators use `modular_parts.py` and the unchanged `pod_parts.py`. The exploded arrangement is a static illustration, not a simulation or a print layout. Hardware is represented by fit-test envelopes in reports, not purchased fastener CAD in the assembly.

Geometry/mesh/fit checks are in `reports/`; primary CAD snapshots are in `review/`. The electronics shapes remain manufacturer-drawing-based envelopes, with provenance in `vendor/`.

Local assembled view: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/modular_bay.step.py

Local exploded view: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/modular_exploded.step.py
