# Portrait camera carrier — revision 2, open M5 passage

Revision 2 has a **continuous 5.5 mm through-hole** on the tilt-bolt axis,
through the rounded hinge eyelet and the camera-seat plate behind it. The
earlier blind tip well and its 2.4 mm end wall have been removed. Use the
revised files together; the outside dimensions and existing fork fit are unchanged.

Print **one new carrier** using the
[Bambu PLA v2 project](../../print/camera-mount-portrait/portrait-platform-v2-X2D-PLA.3mf),
or the separate [portrait_platform.stl](portrait_platform.stl).
It replaces the horizontal camera platform. Keep the existing 50 mm rail clip,
side arm, M4 attachment and M5 tilt hardware; their geometry is unchanged.

This carrier holds the whole webcam on its side, rolling it 90 degrees around
the lens direction. The long camera body becomes vertical in the image plane,
while the lens still faces perpendicular to the long back plate and down
toward the door. The camera sits on the outboard side of the vertical seat;
its bottom threaded socket faces in toward the arm.

Physically turning the camera produces the taller field of view. In the
dashboard, select **Portrait · 90° clockwise** to orient new previews and saved
images. If your real camera's view is upside down, select 270° instead.

## Print

- PLA, matching the successful fit prints; 100% scale, millimetres.
- Supplied print bounds: **60 x 49 x 47 mm**, with the broad 60 x 44 mm
  camera-contact face on the bed at Z0. Keep that orientation.
- The portrait Bambu project uses 0.20 mm layers, five walls and 40% gyroid,
  with supports and brim. Use its current slice estimate in Bambu Studio.
- Supports are needed beneath the transverse hinge-lug projection. Remove them
  before fitting the lug between the existing fork ears. Clean the 5.5 mm
  hinge bore and camera slot. The M5 axis should be visibly open at both ends
  after removable support material is taken off.

The old two-part clip/arm project remains usable. It does not need another clip
or arm added for this portrait carrier.

## Hardware and assembly

Reuse the previous hardware stack:

- One M5 x 35 mm bolt, M5 nyloc nut, two nominal 1 mm outside washers
  (10 mm OD), and two 0.5 mm inside shim washers (10 mm OD).
- Camera tripod screw and any washer/spacer whose engagement you have checked
  with the real camera. The central seat is still **6 mm thick**, with the
  same 6.6 x 18 mm slot and room for a 12 mm head/knob.

1. Leave the carrier detached. Hold the camera's folding base against the
   broad vertical seat, on its outboard face. The camera's long body should
   stand vertically. Feed the tripod screw through the central slot from the
   open rear side of the seat and turn it into the camera socket. The long
   open trough behind the slot gives room for the knob and a driver.
2. Check that the camera base is supported and cannot rock or turn. The B14
   printed prototype has 14 mm above its knob; after the 6 mm seat it has
   8 mm of available reach before spacers. That is not a measured socket depth.
   Use the suitable spacer or a shorter, verified-length metal 1/4-20 screw
   instead of forcing a screw that binds or bottoms while the camera is loose.
3. Put one 0.5 mm shim on each side of the 14.8 mm hinge lug and place it
   between the existing 16 mm fork gap. Insert the M5 bolt from the inboard
   side, with an outside washer under its head. Put the second outside washer
   and nyloc nut on the outboard side. There is a 7 mm open gap beyond that
   fork ear for the washer/nut; hold the nut radially with an open-end wrench.
4. The M5 x 35 tip aligns with the through-hole in the vertical seat. There is
   no printed end cap or blind well. Keep the specified bolt length so its tip
   remains clear of the actual camera base.
5. Aim the lens down toward the doorway and tighten gently enough to retain
   the angle. Recheck clip retention and moving-door/roller clearance before
   adding the USB cable's strain relief and secondary tether.

The carrier shifts the socket 25 mm farther outboard than the old platform:
the socket is now nominally **100 mm past the 110 mm back plate's end**.
Tilting and the vertical slot move it in the viewing plane without changing
that nominal outboard position. Allow for the real camera body and USB cable
when checking the space available.

## CAD and checks

- [Printable carrier STEP](portrait_platform.step), with its
  [generator](portrait_platform.step.py) and [source](portrait_parts.py).
- [Installed printed-part assembly](portrait_assembly.step).
- [Orientation review with illustrative webcam](portrait_camera_review.step).

The existing webcam envelope is illustrative and unmeasured. It shows the roll
and nominal packaging; it does not establish the exact real camera clearance.
No physical strength, PLA creep or completed-mount retention test is implied.

`reports/portrait-geometry.json` records closed-solid/STEP/STL agreement,
the preserved M5 bearing geometry, 6 mm seat, 6.6 x 18 mm slot, full-length
empty M5 clearance passage, and twelve static poses (0/30/45/60 degrees, slot centred and at both
ends). Checks include printed parts, nominal M4/M5 and camera screw/washer
envelopes, the 12 mm tripod-driver corridor and camera roll/optical axes.

Saved multi-view CAD snapshots are under `review/portrait/`. Live local review:

http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount%2Fportrait_camera_review.step.py
