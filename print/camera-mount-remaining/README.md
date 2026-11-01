# Remaining NexiGo mount prints — PLA

Open **camera-mount-remaining-X2D-PLA.3mf** in Bambu Studio as a project.
It contains the two remaining parts on one plate, at 100% scale:

| New part | Quantity | Includes |
| --- | ---: | --- |
| nexigo_clip50.stl | 1 | Full 50 mm rail clip and keyed receiver |
| nexigo_arm.stl | 1 | Removable side arm, matching adapter and tilt fork |

Reuse your already-printed camera platform and camera attachment. There is no
separate clip adapter or fork to print. The camera socket sits nominally 75 mm
past the end of the 110 mm back plate; the camera faces perpendicular to that
plate's long axis and can tilt down toward the door.

## Prepared print settings

- Bambu Lab X2D, 0.4 mm main nozzle; Bambu PLA Basic, as in the fit-print project.
- Textured PEI plate; 0.20 mm layers; 5 walls; 40% gyroid infill.
- Automatic tree supports, build plate only; automatic brim.
- Keep the supplied orientations: arm on its broad beam undersides, clip upright.
- Assign the same physical PLA spool you used for the successful fit prints.

Native Bambu Studio 02.08.02.61 sliced this exact project successfully, with no
reported slicer warnings: **4 h 19 min 39 s, approximately 148 g, 325 layers**.
These are slicer estimates. The optional `camera-mount-remaining-sliced.3mf`
contains the generated preview. The editable project above is the main file.

The corrected native 3MF uses shared vertex indices so its holes survive
slicing. Reopen the current project rather than reusing an older loaded copy.

Supports are required under the clip's receiver ledge; leave them enabled.
After printing, remove brim/supports and clean the key, nut pockets, M4 access
wells and M5 holes. Test the key fit by hand before tightening the bolts.

## Hardware to finish the assembly

| Location | Hardware |
| --- | --- |
| Arm to clip | 2 M4 x 12 mm bolts, 2 M4 nuts, 2 nominal 1 mm washers with OD at most 9 mm |
| Tilt joint | 1 M5 x 35 mm bolt, 1 M5 nyloc nut, 2 outside M5 washers (nominal 1 mm thick, 10 mm OD) |
| Inside tilt fork | 2 M5 shim washers, each 0.5 mm thick and 10 mm OD |
| Camera | Existing attachment whose engagement you have physically checked; final attachment should use a metal 1/4-20 screw of suitable length |

## Assembly order

1. Slide the two M4 nuts into the side openings of the rail clip's receiver.
   Mate the arm's recessed key to the clip's raised key. Put the small washers
   under the M4 bolt heads, insert through the large access wells and tighten
   gently into the captive nuts. Use the specified bolt length.
2. Keep the camera platform detached while fastening the camera. Feed its
   tripod screw **up through the central slot from underneath**, into the
   camera's bottom socket. The camera base rests on the broad flat top.
   A spacer/washer belongs between the screw head and the platform as needed.
3. The platform consumes 6 mm of screw length. The printed B14 prototype has
   14 mm above its knob, leaving 8 mm projection without a spacer; that is
   available reach, not an established socket depth. Stop if it binds or
   bottoms while the camera is loose. Use a suitable spacer/shorter screw
   rather than forcing it. The 12 mm knob fits beside the platform lug.
4. Put one 0.5 mm shim on each side of the platform lug and place it between
   the fork ears. Insert the M5 bolt through both ears and the lug. The two
   ordinary M5 washers go **outside** the fork, under the head and nyloc nut.
   Aim the camera down and tighten enough to hold the angle without crushing
   the plastic. Attach the platform to the fork after fitting its camera screw.
5. Fit the clip to the same stationary track face checked by your coupon.
   Check the full clip's grip before loading it. Route the USB cable through
   the platform's side slots for strain relief, with slack at the tilt joint.
   The clip's upper holes can take a secondary tether to a fixed support.
   Keep the entire assembly, cable and tether outside the roller channel and
   door travel.

The 50 mm coupon and platform fit are user-confirmed. The assembled arm's
physical stiffness, full-clip retention and long-term PLA creep still need
checking with the printed parts. This preparation has not started a print.

## Files and checks

The package includes separate STL files and primary STEP geometry for both
new parts, the print layout and the installed assembly. `cad_source/` contains
their Python generators and local dependencies (requires the CAD skill's
build123d/cadgen environment). Existing platform geometry appears in assembly
reviews only; it is not another item on the print plate.

Checks cover source/STEP/STL agreement, closed positive solids, the unchanged
50 mm clip interface, dock clearances, M4/M5 access, 12 static CAD poses and
native slicing. Reports and slice results are included. An isolated approximately
1 mm rim remains at an M4 driver-access well; its separate bolt seat is 4 mm
thick. No physical load test is implied by these geometry checks.

![Two parts to print](print-layout.png)

![Assembly with your existing platform in orange](assembled-mount.png)
