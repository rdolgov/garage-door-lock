# Portrait camera carrier v2 — open M5 hinge

Open **portrait-platform-v2-X2D-PLA.3mf** in Bambu Studio as a fresh project and print
**one portrait carrier**. Reuse the existing 50 mm rail clip, side arm and M5
tilt hardware. This carrier replaces the earlier flat camera platform.

V2 has a continuous **5.5 mm M5 bolt hole** through the rounded hinge lug and
the carrier behind it. The 3MF now stores a closed indexed mesh, preserving the
hole during slicing. An older project already open in Bambu Studio still has
the earlier geometry; open the explicitly named v2 file above.

- Bambu Lab X2D, 0.4 mm main nozzle, Bambu PLA Basic profile; use the same PLA
  spool as your successful fit prints.
- Textured PEI, 0.20 mm layers, five walls, 40% gyroid.
- Normal automatic supports from the build plate, plus automatic brim.
- Keep the supplied nonprinting cylindrical support blocker. It keeps support
  out of the M5 passage while supports remain under the surrounding lug.
- Support initial-layer expansion is 0 mm, and its initial-layer object gap
  is 3 mm. Open as a project to retain these settings and the 4.3 mm-radius
  blocker; importing only the STL will not include this support setup.
- Keep the supplied orientation and 100% scale. The camera seat face is on
  the bed, with the deck and hinge lug rising above it.

Native Bambu Studio slicing completed successfully with no reported warnings:
**1 h 0 min 18 s, approximately 31.3 g**. Supports remain beneath the annular
M5 lug; leave them enabled and remove the external supports and mating-face remnants.
The full part measures **60 × 49 × 47 mm**. Print time and material are estimates.

The separate STL and optional sliced-preview 3MF contain this same single part.
`project-qa.json`, `slice-qa.json` and `hinge-bore-toolpath-qa.json` record geometry,
profile, native slicing, G-code integrity and the open-hole checks. Actual model
and support toolpaths, including XY arcs and nominal extrusion-road widths,
leave the full-height **5 mm bolt column clear**. This check is of the saved
G-code; no physical print has been performed.

Follow the [portrait mount guide](../../cad/camera_mount/PORTRAIT.md) for the
camera screw, shims and M5 assembly order. Attach the camera with the carrier
detached, then fit it to the arm and aim. The camera is physically mounted on
its side; select 90° or 270° image rotation in the WebUI for an upright view.
The physical camera and full mount still need checking after printing.

No printer upload or print start has been performed.

![Single carrier on the print plate](bambu-preview.png)
