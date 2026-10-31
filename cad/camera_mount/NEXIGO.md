# NexiGo webcam side mount — revision 8

For the newer 90-degree portrait camera orientation, use the replacement
carrier in [PORTRAIT.md](PORTRAIT.md); the clip and side arm below are reused.

Three printed parts replace the earlier Pi/AI-camera housing mount. The full
rail clip uses the **50.0 mm opening from the latest fit coupon**, and the camera
mounts through the socket under its folding base. The existing two-M4 keyed dock
keeps the arm removable. The arm now continues **past the end of the long
110 mm back plate**, with the camera looking **perpendicular to that axis**.

## Print files and layout

| Print one each | Purpose | Supplied bed orientation |
| --- | --- | --- |
| `nexigo_clip50.stl` | 50.0 mm contact opening, 65 mm along track | Track axis vertical, original clip orientation |
| `nexigo_arm.stl` | Side arm and M5 pitch fork | Broad beam undersides on bed |
| `nexigo_platform.stl` | 60 x 44 x 6 mm camera platform | Broad camera seat on bed, hinge lug upward |

All meshes use mm and 100% scale. The arm's root plate is 110 x 44 mm to match
the existing dock; its print envelope is approximately 199 x 100.5 x 45 mm. Slot width is 6.6 mm
for a metal 1/4-20 camera screw; the 18 mm slot permits +/-5.7 mm travel along
the plate's long axis in the installed pose.

The socket is **75 mm past the right-hand end of the 110 mm back plate**:
plate end X=55, socket centre X=130. It is 130 mm from the centre of the plate.
The screw slot shifts this to 69.3–80.7 mm past the end. The printed arm/fork
reaches 89 mm past that end. This is a side extension along the plate's long X
axis, rather than a camera platform centred in front of the plate.

The default camera faces **+Y and 45 degrees downward**, perpendicular to X.
The M5 pivot is parallel X. The unchanged camera platform is rotated 90 degrees
in the assembly. Nominal socket Y=-75 sets it back into the garage; the arm's
furthest Y point is approximately 94.5 mm behind the root bearing face.
The illustrative camera head lies wholly past the plate end: 20 mm gap at the
centred screw, or at least 14.3 mm across slot travel. Its real dimensions remain
unmeasured, so those clearances describe the proxy rather than guaranteed fit.

The M5 joint provides the pitch adjustment. Static checks cover 0/30/45/60-degree
poses and slot extremes; these are **checked CAD poses, not hard mechanical stops**.
This is the right-side version when viewed along the plate's front. A left-side
extension would require a mirrored arm; do not try to obtain it by forcing the
clip onto a different track face. Keep the camera's own hinge available for small changes.

## Hardware

- 2 x M4 x 12 mm screws, 2 x M4 nuts in the existing side-loading receiver
  pockets, and 2 x nominal 1 mm washers, maximum 9 mm outside diameter.
- 1 x M5 x 35 mm bolt, 1 x M5 nyloc nut, and 2 x nominal 1 mm outside washers
  (10 mm OD). The fork's outside width is 24 mm.
- 2 x 0.5 mm M5 shim washers (10 mm OD) between the 14.8 mm carrier lug and
  16 mm fork gap. This leaves 0.2 mm total axial clearance before gentle clamping.
- 1 x **metal 1/4-20 tripod screw**, plus a washer approximately 12 mm OD and
  with a hole that actually clears its 6.35 mm shank. Screw/head OD <=12 mm.
  Select screw length from the measured socket depth; do not force it to bottom.

The platform takes 6 mm of screw length and a nominal washer another 1 mm.
For example, a 3/8-inch (9.525 mm) under-head screw would project 2.525 mm;
a 1/2-inch (12.7 mm) screw would project 5.7 mm. Additional washers/spacers
reduce that projection. These examples are length arithmetic, not a guarantee
that either engagement fits your camera. The user prefers the two-dot B printed
thread trial, but it did not seat fully; usable socket depth and the cause of
that stop remain unconfirmed. The longer B-fit prototype and spacer rings are
documented in `../tripod_fit/ATTACH_CAMERA.md`.

## Assembly

1. Check the 50 mm clip on the stationary track, without touching the roller
   channel or the door's travel. Verify grip before adding the camera and arm.
2. Insert the two M4 nuts from the receiver sides. Seat the arm's matching key
   pocket and fasten its root with the M4 screws/washers through the access wells.
3. **With the camera platform detached**, fasten the camera through its slot
   with the selected tripod screw/washer. A thin non-slip pad may be useful;
   include its thickness in the screw-length calculation. Keep the webcam's
   folding base supported on the platform and confirm it cannot rock or rotate.
4. Place one 0.5 mm shim on each side of the carrier lug, put it between the
   fork ears, and insert the M5 bolt along the back plate's long X direction.
   Outside washers go beneath the bolt head
   and nyloc nut. Aim down toward the door and tighten gently enough to hold it.
5. The level 0-degree pose also has a modeled straight driver approach. In the
   aimed 45/60-degree poses the pedestal can obstruct a long screwdriver, so
   return to level or remove the M5 bolt to service the camera screw.
6. Use the side slots/holes for USB cable strain relief, leaving slack at the
   pitch joint. Use a secondary cord from the clip's upper holes to a fixed
   support; keep the cord, cable and mount clear of the moving door and rollers.

## Printing and fit

The user confirmed the 50 mm fit coupon and camera platform fit and chose the
same PLA as those prints. The two remaining parts are prepared together in
`../../print/camera-mount-remaining/camera-mount-remaining-X2D-PLA.3mf`:
full clip plus side arm; reuse the platform. The receiver, adapter and fork are
integrated into those two parts. Native Bambu Studio slicing succeeded using
the X2D 0.4 mm/PLA Basic/textured PEI profile, 0.20 mm layers, five walls, 40%
gyroid, build-plate tree supports and automatic brim. Estimate: 4 h 19 min 48 s,
147.94 g. Complete assembly/printing instructions are in that folder's README.

Keep the arm on its broad beam undersides and the clip upright. The clip's
receiver ledge needs supports. Remove support remnants from the mating key,
nut pockets and horizontal bores before fitting hardware. Two unused blind
root bores have been removed from the arm, leaving solid backing; use the
platform slots and clip's upper tether holes for cable management.

No physical grip, print strength, vibration, heat/creep or friction-lock test has
been performed. This prototype is for a small webcam, with real track fit and
moving-door clearance confirmed during installation.

## CAD and review

`nexigo_assembly.step` contains the three printed parts in their installed pose.
`nexigo_camera_review.step` adds an **unmeasured illustrative webcam envelope**;
it is not a printable plate or a dimensionally accurate NexiGo model. The webcam
proxy is used to catch obvious packaging mistakes, not to establish real fit.

NexiGo specifies a 1/4-inch tripod interface. Expected 1/4-20 thread pitch and
usable socket depth still need the physical check; the model uses a clearance
slot rather than a printed camera attachment thread.

Source: https://www.nexigo.com/pages/n60-technical-information

Validation records: `reports/nexigo-geometry.json`, `reports/nexigo-exports.json`,
`reports/nexigo_*-validate.json`, and actual CAD PNGs under `review/`.
Checks cover closed positive solids, saved STEP/source and STL comparison,
actual clip gap/slot/bores, resolved mating frames, static interference,
nominal hardware envelopes and sampled rays. Camera, cable and socket details
remain subject to the real parts.

Local review:
http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=camera_mount/nexigo_camera_review.step.py
