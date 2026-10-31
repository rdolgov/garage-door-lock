# Webcam screw fit test

The expected socket is **1/4-20 UNC, right-hand**, nominal diameter 6.35 mm,
pitch 1.27 mm. NexiGo specifies a 1/4-inch tripod interface for the N60; the
20-TPI pitch is the standard tripod assumption, pending your physical fit test.
The socket's usable depth is unknown.

## Files

| File | Identification | Printed major diameter |
| --- | --- | --- |
| `tripod_fit_a.stl` | One round dimple | 6.20 mm; try first |
| `tripod_fit_b.stl` | Two round dimples | 6.05 mm; more clearance |
| `tripod_fit_pair.stl` | Both independent parts | Same A and B |

Each has a 20 mm thumbhead, 4 mm head thickness and **4 mm exposed stud**,
including a 0.65 mm tapered start. A and B are slightly undersized printing
trials, not different thread standards. STEP files and editable Python sources
are included alongside the STL files.

## Print and check

1. Print with the large flat head on the bed and thread pointing up. PLA is
   suitable for this short fit experiment. Suggested starting settings: 0.12 mm
   layers, at least 4 walls, 100% infill, no supports. These settings have not
   been sliced or physically tested on your printer.
2. Use **100% scale**. Do not scale the model to tune fit: scaling also changes
   the thread pitch. Remove any stringing or burrs from the threads.
3. With the camera supported in your hand/on a soft surface, try A. Back-turn
   gently to find the thread start, then turn clockwise by fingertips only.
   It should advance smoothly. Stop immediately if it binds, tilts or bottoms
   out. Do not use a tool or force the head flush against the camera.
4. If A's thread is too tight, try B gently. If neither starts smoothly, stop:
   pitch, print quality and socket condition need checking. If it stops after
   several smooth turns, that may be the socket bottom, not a diameter problem.
5. Record which fits, how many smooth turns it makes and any gap under the
   head. A 1/4-20 thread advances 1.27 mm per full turn. This short trial may not
   measure the socket's full depth; a separate depth measurement is needed.

## Later attachment to the rail bracket

Use the same 1/4-20 interface in a camera platform on the existing modular
track clamp. A screw passes through the platform and engages this camera
socket. Final screw length = bracket/washer stack + verified safe engagement.
The 4 mm gauge stud will have less usable engagement if passed through a bracket.

Use a **metal 1/4-20 tripod screw** for the permanent attachment. These plastic
gauges have not been load-, heat-, creep- or vibration-tested. The camera
platform/bracket is not changed by this fit-gauge package.

## Verification

`reports/verified-dimensions.json` records saved-STEP dimensions, actual helical
pitch and handedness measured using line sections, closed-solid checks and
STEP/STL comparison. `reports/*-validate.json` contains CAD kernel validation.
`review/` contains snapshots of the actual generated CAD. This is static CAD
verification; printed fit and socket depth still require the hand check above.

Sources: [NexiGo N60 technical information](https://www.nexigo.com/pages/n60-technical-information),
[Nikon explanation of the standard tripod screw](https://www.nikonimgsupport.com/eu/BV_article?articleNo=000044686&configured=1&lang=en_GB).
