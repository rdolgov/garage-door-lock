# Portrait NexiGo carrier

- Task: one new replacement camera carrier and two source-mated review assemblies;
  keep the proven 50 mm clip, removable 75 mm arm and their print projects intact.
- Units mm. Reuse the existing carrier-local coordinates: lens forward +X,
  hinge axis parallel Y at (-18, 0, -18), 14.8 mm lug, 5.5 mm M5 bore.
- Roll the camera +90 degrees about its forward optical X axis. Long camera
  body Y becomes carrier Z; lens direction is unchanged. Socket seat is moved
  to Y=-25 so the camera sits outboard of the fork; seat body occupies Y=-25..-19.
- New vertical camera seat is the existing 60 x 44 x 6 plate and 6.6 x 18 slot,
  rotated with its camera, plus a 60 x 47 x 6 horizontal support and two 4 mm
  gussets. Preserve the M5 interface exactly, including its shim/washer stack.
- Nominal socket now lies 100 mm past the 110 mm back plate end (existing
  platform: 75 mm). Keep the aim perpendicular to the long back plate and down.
- Print the broad camera seat face on the bed; this needs support at the
  transverse hinge lug. Same PLA as user-confirmed fit prints; 100% scale.
- Use the existing illustrative, unmeasured camera proxy only for orientation
  and packaging review. It is not a dimensional reproduction of the NexiGo.
- Preserve 6 mm camera screw seat thickness and at least 13 mm diameter knob
  space behind the central slot. Camera attaches with carrier detached.
- Preserve the complete M5 x 35 hardware stack: 7 mm space beyond the fork's
  outboard face holds its washer/nut; a 6 mm diameter blind tip well leaves
  2.4 mm of camera-seat wall. M5 nut is held radially with an open-end wrench.
- New paths: portrait_parts.py, portrait_platform.step.py,
  portrait_assembly.step.py, portrait_camera_review.step.py and corresponding
  STEP/STL exports. No old generator or print project is overwritten.
- Validate closed positive geometry, exact inherited lug/bore, slot/seat
  thickness, 12 mm knob and driver clearance, static assembly collisions at
  0/30/45/60 degrees, camera optical/roll axes, source/STEP/STL agreement and
  mandatory opposed/top/front snapshots.
