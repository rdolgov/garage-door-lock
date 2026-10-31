# 50 mm fit-test coupon

The user reports that the previous 52 mm-region trial is too large and requests
a 50 mm fit test. This sample has a **50.0 mm opening between the gripping ribs**.

CAD brief: modify the existing fit-sample profile, in millimetres. Use the same
2.4 mm walls, rounded contact ribs, 24 mm engagement reach and 12 mm length along
the track. Hard cavity between the straight walls is 50.4 mm; the ribs reduce the
minimum opening to 50.0 mm. Expected outside bounds are 60.2 x 29.1 x 12 mm.
The U-shaped cross-section lies in XY, mouth toward +Y, with the flat face at Z0.

Print `fit50_50_0.stl` in the supplied orientation at **100% scale**. Use the same
filament/settings as the earlier samples for a useful comparison. The open,
constant-section coupon has no modeled overhead bridges. It is a dimensional
fit sample; grip force and long-term retention require physical evaluation.

Primary CAD: `fit50_50_0.step`, generated from `fit50_50_0.step.py` and the existing
`pushon_parts.py` helper. STL is a secondary export. Validation targets are one
valid positive solid, actual minimum contact gap 50.0 mm, expected bounds, bed
Z0, STEP/source agreement and a watertight STL. A saved STEP snapshot is reviewed.

Local review:
http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/fit50_50_0.step.py
