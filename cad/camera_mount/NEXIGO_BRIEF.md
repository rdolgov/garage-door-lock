# NexiGo socket mount — side-arm revision brief

Update the existing modular track mount for the user's NexiGo N60 USB webcam.
Use its bottom tripod socket, the latest 50.0 mm contact-opening rail clip, and
an arm extending 5–10 cm. Retain the detachable two-M4 dock. All dimensions mm.

## Parameters and datums

- Track +Z, width X; clip mouth +Y. The user's long-axis correction is interpreted
  as the 110 mm dock plate along X. The arm continues toward +X past its end;
  the camera looks perpendicular to X, toward +Y and downward.
- Full clip retains 65 mm length along the track, 50.0 mm rib contact opening,
  50.4 mm hard cavity and 2.4 mm arms. This is the full-length version of the
  last 50 mm coupon, not a claim that its grip has been physically confirmed.
- Existing receiver/adapter: 110 x 44 mm, 98 mm M4 spacing, unchanged key.
- Camera screw axis X=130 at slot centre: **75 mm beyond the plate's X=55 end**.
  Slot extremes give 69.3–80.7 mm beyond that end. Tilt does not change X.
- Nominal socket Y=-75 at 45 degrees; this garage-side setback keeps the
  illustrative camera behind the mounting face rather than leaning into the
  nominal door plane. This is not a measurement of the real door's swept path.
- Pitch axis parallel X at X=130, Y=-100.456, Z=32.5. Fork supported below axis.
- Camera platform 60 x 44 x 6, rounded corners. A 6.6 mm-wide x 18 mm overall
  slot along Y accepts a metal 1/4-20 tripod screw with a washer.
- Carrier pivot is 18 mm behind (X) and 18 mm below the central screw seat.
  That offset leaves the underside screw head and tool approach accessible.
- Default pitch 45 degrees, optical direction (0, cos(pitch), -sin(pitch)).
  Thus its optical axis is perpendicular to the long X axis at every checked pitch.
- Mechanical pitch checks at 0, 30, 45 and 60 degrees. A 1.2 mm fork/lug gap
  is occupied by two 0.5 mm shim washers, leaving 0.2 mm total free clearance.
- Two 12 mm-wide, 14 mm-high diagonal beams run from the root to the side fork.
  Their underside, lower backing and fork base share Z=9.5, translated to bed Z=0
  for printing. The root adapter's 110 x 44 interface and M4 holes stay fixed.
- The unchanged platform is yawed 90 degrees in the assembly; its M5 axis is
  therefore parallel X. The camera's 110 mm illustrative width lies along X,
  wholly beyond the plate end (at least 14.3 mm clearance over slot travel).
- Attach/tighten the camera with the platform removed, or at the level 0-degree
  service pose. The long straight driver approach need not clear the pedestal
  in the aimed 45/60-degree operating poses; document this assembly order.

## Outputs and validation

New helpers/generators `nexigo_parts.py`, `nexigo_clip50.step.py`,
`nexigo_arm.step.py`, `nexigo_platform.step.py`, `nexigo_assembly.step.py`,
`nexigo_camera_review.step.py`. Printed part generators are bed-oriented, with
assembly placement obtained from named source datums. STEP primary, STL print
exports secondary. Assembly uses AssemblyHelper relationships.

Check valid closed solids and watertight STL, 50 mm actual rail gap, bore/slot
sizes, dock/key fit, pitch coaxiality, 75 mm outreach, actual mating transforms,
pairwise interference at stated angles, hardware and screw/tool corridors, and
sample viewing rays. Review actual CAD snapshots including opposed isometrics,
profile/top and a view showing the illustrative webcam. No physical motion,
load simulation, printing or hardware connection is requested.

## Assumptions and component provenance

NexiGo confirms a 1/4-inch tripod socket, 30-degree built-in tilt and 360-degree
rotation. Neither socket depth, explicit 20 TPI nor external dimensions appear
in its technical page. Use expected standard 1/4-20 pending the existing fit
test. Final metal screw length must be selected from measured socket depth and
the platform/washer stack; no unknown socket depth is modeled as guaranteed.

The camera in the review is an **unmeasured illustrative envelope**, not a
manufacturer-dimensional N60 model: base 64 x 38 x 16, neck diameter16 x10,
head 110 x 30 x34, optical center 43 above the socket seat and 16 forward.
The platform fastens through the socket and does not require a fitted cradle.
Camera/cable and moving door clearance must be checked on the real installation.

step.parts searches: `NexiGo N60` and `Nexigo`: zero matches. `1/4-20 screw`:
38 matches, e.g. `asme_socket_head_cap_screw_1_4_20_l0p375in_simple`.
`M4 screw`:105; `M5 x 30`:9, including `iso4762_socket_head_cap_screw_m5x30`.
Use documented nominal hardware envelopes for collision checks, without
presenting them as imported catalog geometry or manufacturing screw threads.

Source: https://www.nexigo.com/pages/n60-technical-information
