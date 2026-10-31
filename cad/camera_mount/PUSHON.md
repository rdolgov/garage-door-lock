# 72 mm track push-on clip — fit prototype

**Superseded for the current fit print:** the user requested approximately 53 mm instead. Use [FIT53.md](FIT53.md) and the `fit53_*` samples; the 72 mm files below are the earlier version.

Confirmed input: **72 mm outside track width** and **65 mm clip length along the track**. The clip uses two outside-gripping zones and an integrated modular receiver. The electronics housing still comes off with two external M4 screws. The existing camera housing, cover and housing adapter are reused.

This is a first physical-fit design. The track's rolled cross-section, depth, paint, thickness and nearby roller/door/cable clearance have not been measured. A straight U cavity may not seat on the actual curved track. The external engagement depth is provisionally **24 mm**; it is a source parameter, not a measurement. There are no inward retaining hooks. Do not force a sample onto the track or let any part enter the roller channel.

## Start with the short samples

Each sample is only 12 mm long along the track, with the same contact cross-section as the full clip. Print in the supplied orientation with the U cross-section on the bed. Start with `fit72_loose.stl`. Use the same material and relevant print settings as the eventual full clip.

| Sample | Effective contact span | Difference relative to reported 72 mm track | Matching full clip |
| --- | ---: | ---: | --- |
| fit72_loose.stl | 72.0 mm | Nominal contact, before print variation | pushon_clip_loose.stl |
| fit72_standard.stl | 71.6 mm | 0.4 mm total nominal interference | pushon_clip.stl |
| fit72_tight.stl | 71.2 mm | 0.8 mm total nominal interference | pushon_clip_tight.stl |

All variants have a **72.4 mm hard cavity**, 2.4 mm spring walls, and rounded contact ribs that project 0.2 / 0.4 / 0.6 mm from each side. Tip lead-ins flare outward by 1 mm per side and are rounded. The samples compare access/contact fit; they do not establish the full clip's insertion force, vertical retention, vibration resistance or long-term grip.

If the loosest sample cannot seat easily on the external profile, stop and measure the actual cross-section before trying tighter variants. If a sample fits, print the corresponding full variant and verify it independently: the larger part has a differently supported upper grip zone. Friction alone has no rated holding force here.

## Full clip and housing

The full clip is **65 mm along the track**, with lower grip zone Z0..12 and upper tip zone Z53..65. The upper arms widen toward their roots with a 45-degree underside ramp. External root radii are 2.5 mm and do not narrow the 72.4 mm hard cavity. The 110 mm spine width accommodates the existing removable housing ears; it is not the track opening.

Full nominal print envelope is approximately **110 x 37.2 x 65 mm**. Sample envelope is approximately **82.2 x 29.1 x 12 mm**. The receiver's alignment key adds to the full part depth. The samples have no receiver and therefore use less material.

The receiver is fused into the spine and its obsolete four M3 mounting holes are omitted. No track-facing screws attach the receiver. Two blind M4 tip wells in the spine provide about 3 mm extra depth behind the normal screw tip and leave a 2 mm wall. Their axes are outboard of the reported 72 mm track width. Tether holes are also outboard; route any tether only to a suitable fixed support clear of moving components.

For one completed unit, use:

- One matching full clip variant.
- One `housing_adapter.stl`, permanently attached to the housing with the existing four low-profile M3 x8 screws/nuts.
- The existing `pod_base.stl` and `pod_lid.stl`.
- Two M4 nuts side-loaded into the clip receiver; two **M4 x12 screws with nominal 1 mm washers** attach the closed electronics module. See [MODULAR.md](MODULAR.md) for exact hardware envelopes and assembly order. Do not substitute longer screws without checking the stack.

## Printing and installation limits

Parts are modeled with intended bed minimum Z0. For the full clip, the U cross-section lies in the layer plane and the 65 mm track direction is vertical. The upper-arm ramp reduces a long unsupported start, but support-free printing is **not** claimed: in particular, inspect the receiver's lower forward ledge (about 7 mm projection), locator, horizontal holes and side nut-pocket roofs in the slicer. There is no validated printer profile or print job.

Full-clip preload, material creep, flexure strength, hot-garage behavior and actual retention need physical checks. Include physical track/roller/door clearance in the fit review before installing electronics. The model does not simulate the garage mechanism or certify a mounting load.

Changing the camera pose or its mounting position requires rechecking the view and scene calibration. The track clip is mechanical hardware only; it does not implement or validate the opener interlock.

## CAD, verification and local review

`pushon_parts.py` holds the measured 72 mm width, 65 mm length, provisional reach and grip variants. Individual `.step.py` sources generate STEP primary files and STL secondary fit exports. `pushon_assembly` is the standard variant with the existing housing. `pushon_separated` is a static separated-parts illustration; `fit72_review` compares the samples.

Geometry/fit reports are in `reports/`, primary CAD snapshots in `review/`. Numeric checks establish geometry and nominal clearances; they do not establish fit to the actual track. Drawing-based electronic reference envelopes remain documented in `vendor/`.

Local assembly: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/pushon_assembly.step.py

Local clip: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/pushon_clip.step.py

Local samples: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/fit72_review.step.py
