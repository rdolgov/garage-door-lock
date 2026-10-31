# 53 mm fit-print revision

The user found the earlier 72 mm size too large and requested around 53 mm, possibly slightly smaller for grip. **This revision treats 53 mm as the opening between the gripping arms**, not the outside length of the printed part. That interpretation is stated explicitly because the spoken dimension was called "long."

## Print a small sample first

| File | Contact opening | Matching full clip |
| --- | ---: | --- |
| fit53_53_0.stl | 53.0 mm | clip53_53_0.stl |
| fit53_52_6.stl | 52.6 mm | clip53_52_6.stl |
| fit53_52_2.stl | 52.2 mm | clip53_52_2.stl |

Start with **fit53_53_0.stl**. If it seats correctly but feels loose, try 52.6 mm, then 52.2 mm. If the shape will not seat, measure the cross-section before trying a tighter version; do not force it.

Each sample is **12 mm along the track** and approximately **63.2 x 29.1 x 12 mm overall**. The 53.4 mm hard cavity and rounded inner contact ribs produce the three effective openings. Walls are 2.4 mm. The **24 mm engagement reach remains provisional**; this revision changes the gripping width, not the unmeasured track profile/depth.

The samples are supplied with the U cross-section flat on the print bed at Z0. Use the intended final filament and relevant settings when comparing fit. No slicing or print job was started. Fit, insertion force and long-term retention require physical evaluation.

## Full CAD update

Three matching full clip STEP/STL variants are included. They retain **65 mm along-track length** and the existing modular housing interface. The full receiver/spine is 110 mm wide to accommodate the electronics mounting ears; that outside width is not the gripping opening.

Print a full clip only after selecting a sample. The full clip has a differently supported upper grip zone, so its actual grip still needs checking. Review supports for the lower receiver ledge, horizontal holes and nut pockets in the slicer. The samples are not load or retention tests.

The electronics housing, permanent housing adapter and two removable M4 screws use the existing modular design. See MODULAR.md for the screw stack. The focused fit-print bundle contains the revised clips, samples, primary STEP files, generators and verification reports; it does not require reprinting the electronics enclosure.

`pushon_parts.py` now accepts a track-width parameter. Existing 72 mm files remain the prior version; new filenames begin with `fit53_`, `clip53_` and `track53_` to distinguish them. The assembly preview uses the middle 52.6 mm contact variant.

Local sample review: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/fit53_review.step.py

Local revised assembly: http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/track53_assembly.step.py
