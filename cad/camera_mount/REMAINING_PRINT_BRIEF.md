# Remaining NexiGo camera mount prints

- Task: inspection and print preparation of the accepted mount; no change to
  the already-tested rail opening or camera platform.
- User confirmed the 50 mm rail fit coupon and camera platform fit. Reuse the
  platform and its camera attachment. Print only one full rail clip and one
  removable side arm with its integrated tilt fork.
- Units: mm, 100% scale. Clip: 50.0 mm contact opening, 50.4 mm hard cavity,
  65 mm along track, 110 mm back plate. Arm: camera socket nominally 75 mm
  past the back plate end, looking perpendicular to its long axis and down.
- Adapters are integrated: receiver in the clip, keyed adapter and fork in
  the arm. No separate receiver, housing adapter, M3 hardware or AI-camera
  enclosure is required.
- Primary print-layout generator: `remaining_print_plate.step.py`. It calls
  the live authored `make_clip()` and `make_arm()` functions. Original part
  geometry and functional assembly joints remain unchanged.
- Print coordinates: arm translated (83.5, 150.5, 0); clip translated
  (128, 194.5, 0). Both keep their authored print orientations with bases on Z0.
  Expected combined bounds: X 28.5..227.5, Y 38.044..218.5, Z 0..65.
- User chose the same PLA as the fit prints. Prepare the real Bambu X2D
  0.4 mm profile, PLA Basic, textured PEI, 0.20 mm process, five walls,
  40% gyroid, brim and build-plate supports. Keep the clip upright; support
  its lower receiver ledge and inspect pocket accessibility in the slice.
- Validation: current source/STEP/STL consistency and positive closed solids;
  50 mm grip, keyed dock and M5 pivot alignment; exact unscaled two-object
  3MF geometry and placement; FDM thickness/overhang measurements; actual
  Bambu slice review. No upload, printer motion or print start is requested.
- Hardware: two M4 x 12 bolts, two M4 nuts and two small M4 washers; one
  M5 x 35 bolt, nyloc nut, two outside M5 washers and two 0.5 mm inside shims.
  Reuse the camera platform and its verified camera screw/length. The B14
  printed screw remains a fit prototype; its length does not establish
  usable camera socket depth.
