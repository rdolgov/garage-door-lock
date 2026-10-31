# Longer two-dot mounting screw and attachment illustration

The user prefers the two-dot B thread fit and requests a longer screw plus
an explanation of attachment. The previous 4 mm bare fit screw did not seat
fully, and an answered gap measurement of 4 mm is ambiguous. Do not infer a
socket depth or claim that added length cures thread binding. No more size
questions are needed to produce this adjustable prototype and clear instructions.

Units mm, XY bed, +Z screw axis. Preserve old A/B gauges and their dimensions.
Reuse B's major diameter 6.05, pitch 1.27, right-hand profile and 0.65 mm tip lead.
New under-head stud length **10 mm**, head **12 mm diameter x 4 mm** with two
dimples at +/-4.2 mm, radius0.55. Reduced head fits the current mounting lug:
the old 20 mm head interferes. This is an unqualified plastic fit prototype.

Make three 12 OD x 6.6 ID spacer rings of 1/2/3 mm thickness. In the 6 mm
platform they give respectively 3/2/1 mm camera-side projection, including the
tip lead. The 3 mm ring is a start probe only, with very little full thread
exposed; it does not establish a supporting connection. No-spacer 4 mm
projection is not established safe by the user's existing fit result.

Illustrate the actual platform, 2 mm spacer and screw using source mating
datums, both assembled and exploded. Do not create a fictional socket depth
inside the illustrative camera. State camera goes on the platform's flat top;
screw comes upward from underside, slides through the slot and screws only
into the camera's female socket. Tighten before putting platform into arm fork.

Primary sources/outputs: `tripod_screw_parts.py`, `mount_screw_parts.py`, entry
generators `tripod_mount_b10.step.py`, `tripod_spacers.step.py`,
`tripod_attachment.step.py`, `tripod_attachment_exploded.step.py`; STEP primary,
STL for the screw and ring pack. The existing platform/side-arm source remains
unchanged. No slicing, printing, structural test or physical motion requested.

Validate: closed positive solids and watertight print meshes, actual 10 mm stud,
6.05 mm thread crest, unchanged1.27 pitch/RH, head12x4, spacers1/2/3, actual
projection2 mm with the 2 mm spacer in the 6 mm platform, slot clearances and
head/arm clearance at previously checked tilts/slot extremes. Review actual
CAD snapshots and return a live local Viewer link.
