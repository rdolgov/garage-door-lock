# Portrait camera carrier — one PLA print

Open **portrait-platform-X2D-PLA.3mf** in Bambu Studio as a project and print
**one portrait carrier**. Reuse the existing 50 mm rail clip, side arm and M5
tilt hardware. This carrier replaces the earlier flat camera platform.

- Bambu Lab X2D, 0.4 mm main nozzle, Bambu PLA Basic profile; use the same PLA
  spool as your successful fit prints.
- Textured PEI, 0.20 mm layers, five walls, 40% gyroid.
- Automatic tree supports from the build plate, plus automatic brim.
- Keep the supplied orientation and 100% scale. The camera seat face is on
  the bed, with the deck and hinge lug rising above it.

Native Bambu Studio slicing completed successfully with no reported warnings:
**1 h 4 min 13 s, approximately 31.7 g**. Supports are generated beneath the
M5 lug; leave them enabled and remove remnants from the bore and mating faces.
The full part measures **60 × 49 × 47 mm**. Print time and material are estimates.

The separate STL and optional sliced-preview 3MF contain this same single part.
`project-qa.json`, `slice-qa.json` and `lug-support-qa.json` record geometry,
profile, native slicing, G-code integrity and support checks.

Follow the [portrait mount guide](../../cad/camera_mount/PORTRAIT.md) for the
camera screw, shims and M5 assembly order. Attach the camera with the carrier
detached, then fit it to the arm and aim. The camera is physically mounted on
its side; select 90° or 270° image rotation in the WebUI for an upright view.
The physical camera and full mount still need checking after printing.

No printer upload or print start has been performed.

![Single carrier on the print plate](bambu-preview.png)
