# Camera mount vendor references

Reference research for Raspberry Pi AI Camera (Sony IMX500) and Raspberry Pi Zero 2 W. Retrieved 2026-10-30. Files in this folder are manufacturer documents, visual extracts, reference dimensions, and catalog search records. No vendor geometry was manufactured or substituted.

## Sources

- AI Camera product brief, physical specification on page 4: https://datasheets.raspberrypi.com/camera/ai-camera-product-brief.pdf
- AI Camera manufacturer portal: https://pip.raspberrypi.com/categories/1044-raspberry-pi-ai-camera
- Zero 2 W mechanical drawing: https://datasheets.raspberrypi.com/rpizero2/raspberry-pi-zero-2-w-mechanical-drawing.pdf
- Zero 2 W manufacturer portal: https://pip.raspberrypi.com/categories/584-raspberry-pi-zero-2-w
- Camera cable connection requirements: https://www.raspberrypi.com/documentation/accessories/camera-software.html#step-1-prepare
- Zero connector documentation and compatibility: https://www.raspberrypi.com/documentation/computers/zero.html
- Standard-Standard 200 mm camera cable drawing (not the Standard-Mini cable required for the Zero end): https://pip-assets.raspberrypi.com/categories/1044-raspberry-pi-ai-camera/documents/RP-008146-DS-1-standard-camera-cable-200mm-reference-drawing.pdf

File source URLs and SHA-256 digests are in `downloads.json`. Reference coordinates and explicit limits are in `dimensions.json`.

## Verified reference geometry

AI Camera: nominal 25 x 24 x 11.9 mm. Its physical drawing uses PCB width 25 mm and height 23.862 mm. In the lens-facing drawing with top-left origin, +X right and +Y down, four holes are (2,2), (23,2), (2,14.5), (23,14.5), diameter 2.2 mm. Derived pitch is 21 x 12.5 mm. The lens axis is (12.5,14.4), so the optical axis is offset 0.1 mm from the lower mounting-hole row. Front barrel reference diameter is 5.75 mm. Mounting land outer reference diameter is 4.75 mm.

Zero 2 W: 65 x 30 mm board, mounting centers 3.5 mm from adjacent edges, derived pitch 58 x 23 mm. At board-centered origin the holes are (+/-29,+/-11.5). The manufacturer drawing does not dimension their diameters or PCB thickness. Along the connector edge, mini-HDMI, USB OTG and micro-USB power centerlines are at X=12.4,41.4,54 mm from the left PCB edge. CSI exits the right short edge; exact center and connector projection are not specified in this drawing.

## Fit and keepout limits

The AI Camera brief states that its PCB outline and hole locations match Camera Module 3, but its total depth is greater. It also explicitly describes the drawing dimensions as approximate reference dimensions, subject to tolerance and change, unsuitable as production data. The published PDF cover contains a draft watermark.

No verified official STEP for either exact board was found in the reviewed manufacturer portal. Therefore a future CAD envelope must be labeled simplified, not vendor CAD. Neither document supplies a complete plug, latch-access or cable-bend keepout. Verify the physical camera, ribbon connectors, power plug shell, fitted GPIO header and cable route before final-fit fabrication. Maintain manual-focus access and an unvignetted view. The camera's field of view is 66.3 +/-3 degrees horizontal and 52.3 +/-3 degrees vertical. Do not fold or strain its ribbon; no numeric minimum bend radius was found.

The standard Zero 2 W has an unpopulated 40-pin header footprint. Header and USB plug heights depend on purchased parts; do not infer them from the bare-board outline. Leave the antenna region and ventilation open and mount on nonconductive supports at the mounting lands.

## step.parts search

The canonical API was reachable. Searches for `Raspberry Pi Zero 2 W`, `Raspberry Pi AI Camera` and `IMX500` returned zero matches. `Raspberry Pi Zero` returned only an analytically simplified mounting/cutout reference, not a vendor board model:

- ID: `raspberry_pi_zero_mounting_holes_cutter_reference`
- https://www.step.parts/parts/raspberry_pi_zero_mounting_holes_cutter_reference
- Catalog SHA-256: `b42cd019a665ff62647ccc47da7cca79ba303a4c997ee020b29e207d0f4268cc`

That reference was not downloaded or treated as exact board CAD. Individual query results are recorded in `catalog-search-*.json`. No STEP was created or downloaded in this task, so a CAD Viewer handoff or STEP snapshot does not apply. The source PDF drawings were rendered and inspected locally instead.

## Side profile interpretation

The enlarged side view is saved as `ai-camera-side-complete.png`. It dimensions the main PCB as 1.12 mm and the rear connector projection as 2.75 mm, with connector height 5.71 mm from the lower board edge; the bottom view dimensions its width as 19.61 mm. The front stack shows a 1 mm layer, a 6.98 mm optical-package depth and 3.875 mm housing depth. A conservative concept allowance is about 8 mm from main PCB front to lens tip; interpreting 6.98+1+1.12+2.75 gives 11.85 mm, consistent with the 11.9 mm nominal overall depth. Treat this stackup as an interpretation and verify physical parts; it is not a complete 3D keepout. A front housing cutout must accommodate the larger housing, not only the 5.75 mm front barrel.
