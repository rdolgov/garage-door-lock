# Garage beam printable hardware — prototype 1

This is a local mechanical fit prototype for the proposed supplemental garage beam project. It does not validate the electronics or make the door safety system certified. Door/jamb measurements and actual printer/filament identification are still pending.

Current direction: the user now prefers track-mounted additional sensors. The wall-base and FBM carrier files in this first set are earlier concepts. The preferred next version will use separate metal track clips plus printed adapters for the selected sensor and reflector; those adapters have not yet been modeled or physically verified. Preserve the original floor sensors and their clips. The newer Amazon SECO-LARM candidate is not a direct fit for the existing FBM carrier STL.

## Parts and quantities for TWO added beam heights

| File | Quantity | Purpose |
| --- | ---: | --- |
| wall_base.stl | 4 | Gusseted fixed-wood wall/jamb base |
| sensor_carrier.stl | 4 | Depth-adjustable carrier; two alternative M3 slot patterns for left/right use |
| controller_base.stl | 1 | Low-voltage controller box with six cable entries and internal tie points |
| controller_lid.stl | 1 | Matching lid, already exported flat outer face down for printing |
| cable_anchor.stl | As needed | Screw-fastened cable tie bridges along fixed cable routes |

The review scene illustrates ONE beam pair plus the controller, with deliberately shortened tabletop spacing. It is not a scaled garage installation or wiring harness. All four sensor mounts use the same two printed parts.

## Mounting and fit

Mount to the fixed wooden jamb/wall, not the door track, roller channel, moving panels, springs, or cables. The design assumes a suitable fixed wood surface; that assumption needs confirmation.

The two M4 carrier fasteners permit roughly 31.5 mm depth travel. Use metal M4 screws, washers and nuts; M4 x 16 mm is the initial hardware candidate for the combined 10 mm plastic stack, subject to washer/nut dimensions. Wall screw size and penetration must suit the actual substrate.

Sensors bolt into their own M3 threaded sleeves through the carrier's 4 mm plate. Sleeve depth is not documented: select screw length with the real sensors and washers so screws do not bottom out. Use only the slot pair that matches the sensor direction. No printed sensor threads.

FBM transmitter/receiver sleeve pitch is 25.4 mm. Their lens centers differ by 6.4 mm, so the receiver housing sits 6.4 mm lower than the transmitter. Both fit within the common slots. The final review pose balances their sleeve offsets at +/-3.2 mm within 12.6 mm available slot-center travel.

Check the entire swept door/strut/handle envelope before choosing the optical plane. An inward offset that clears the door can also miss a shallow protruding bumper; actual placement must satisfy both constraints. Keep optical apertures open and confirm independent beam detection with all emitters powered.

## Controller and cable organization

The body is 100 x 70 x 32 mm; mounting ears extend overall width to 120 mm. Closed height is 35 mm. Four M3 lid screws align with retained metal nuts in underside pockets (5.7 mm across flats, 2.6 mm deep); fit nuts before wall mounting. M3 x 35 mm is the initial lid-screw candidate, to verify against actual nuts and head style.

The assumed prototype board is 60 x 40 mm with 50 x 30 mm fixing centers. This is a placeholder board specification, not a claim that an arbitrary purchased PCB fits. Adapt the parametric standoffs to the actual board. Use suitable small board screws; board supports currently have 2.5 mm pilots.

Six 6.5 mm plain cable entries accommodate four sensor runs, the isolated OEM receiver-contact pair, and the external low-voltage supply lead. Add suitable bushings and tie cables to the internal bridges. Printed apertures are not weatherproof glands. Route cables along fixed jamb/header surfaces using the separate anchors and cable ties; exact route and lengths await the door measurements. Keep the mains adapter outside the printed enclosure.

## Print and installation status

All five part files are oriented with a bed-facing base at Z=0. The lid has been flipped so its registration lip prints upward. Small horizontal holes/tie bridges remain to assess in the slicer. No printer profile, slicing, print job, or material-specific strength/heat test has been performed.

Use a single wall base/carrier as a fit sample before printing four sets. Verify actual M3/M4 clearance, nut-pocket fit, cable bend allowance, screw access, adjustment stability and the complete moving-door clearance. Filament and printer settings remain to be chosen with the user; nominal CAD clearance is not a guaranteed printed fit.

## CAD and verification

STEP is the primary geometry; STL files are secondary fit-test exports. Vendor sensor STEP files and drawings, source URLs, and checksums are in vendor/. The sensor solids in the assemblies are the manufacturer's actual CAD, not hand-estimated blocks. step.parts supplied the reference relay STEP; it is not placed in the enclosure because the PCB layout is unresolved.

Eight primary models were generated and individually checked with CAD skill facts/planes/positioning and geometry validation. All printed parts are single closed positive-volume solids. Assembly checks found no substantive interference; sensor optical axes and M3 pitch align, the forward aperture probes clear the printed parts, and the lid has 0.25 mm nominal side clearance. A tiny approximately 0.000031 mm3 vendor-seat intersection is numerical contact tolerance, not a designed press fit.

Reports are in reports/ and saved CAD snapshots in review/. These checks establish geometric plausibility only. Real door placement, fasteners, cable harness, hot-garage material behavior and the automatic-stop circuit remain unvalidated physically.

Source entry points are *.step.py, with shared parameters in mount_parts.py and enclosure_parts.py. run_checks.py invokes the installed CAD skill inspectors. Requirements are recorded in ../requirements-cad.txt. Local CAD Viewer: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=kit_review.step.py .
