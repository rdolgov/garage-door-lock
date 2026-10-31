# Garage beam hardware — first mechanical prototype

Mounting preference update: the user prefers mounting additional sensors on the existing vertical track, like the original sensor. Preferred next iteration is additional metal track clips with small printed sensor/reflector adapters. The older 041A5266-1 / 041A5266-3 bracket family is the closest documented style; exact purchased clip and sensor mounting-plate geometry must be verified. Provide anti-rotation support and keep all hardware clear of the roller channel and the full door sweep. A fully printed alternative would use a measured, screw-tightened clamp, not an assumed reproduction of the metal spring clip. Existing wood-jamb models below remain an earlier fit prototype, not the chosen track-mounted design.

Design a coordinated, printable set for two added photoelectric beam heights: four identical adjustable wood-jamb mounts, a low-voltage controller enclosure with lid, and screw-fastened cable-tie anchors. Keep the original floor sensors. Do not fasten to, drill, or interfere with moving garage-door hardware.

Units are mm. Sources are the user's garage photos and AutomationDirect FBM drawings/STEP files in vendor/. Actual door dimensions, swept hardware clearance, wood-jamb geometry, filament, and printer identification remain unconfirmed. These are review and fit-test parts, not installation-approved safety hardware.

Mount coordinates: X across the doorway/along the optical axis; +Y into the garage from the mounting wall; +Z vertical. A fixed gusseted wall base supports a separately adjustable sensor carrier. M4 fasteners lock depth adjustment; two vertical M3 slots fit the documented 25.4 mm sleeve pitch. The same carrier serves both sensors; RX body sits 6.4 mm below TX for a level beam. The optical plane and wall screw positions are parameters, not assumptions about the photographed track dimensions.

Sensor body is 20 depth x 11 width x 32.4 height; threaded M3 sleeves lie 2.9 from the rear edge and 25.4 apart. Actual vendor STEP models are used for review. Sensor sleeve engagement depth is unspecified; confirm screw length against actual hardware. No printed sensor threads.

Wall base: 54 x 70 mm face, 5 mm thickness, two 4.5 x 12 mm vertical screw slots, gusseted 65 mm shelf. Carrier: 40 x 30 x 5 mm foot with M4 clearance holes and 64 mm upright. Sensor slots 3.4 x 16 mm permit 12.6 mm vertical travel. Carrier depth adjusts approximately 30.25–61.75 mm from wall plane; lens plane offset needs actual-door review.

Enclosure: separate base and lid, 100 x 70 mm body, 32 mm base height plus 3 mm lid. Low-voltage cables only. A 60 x 40 mm prototype board envelope and 50 x 30 mm fixing pitch are provisional. No ingress, fire, structural, or functional safety rating is claimed.

Outputs: named build123d .step.py generators, STEP primary files, STL secondary fit-test parts, source-placed review assembly, validation reports, local snapshots and local CAD Viewer links. No hosted review and no printer connection or motion.

Validation: each primary part positive-volume, closed, one solid; assembly counts/placements and no unintended intersections; M3 pitch/slot dimensions; M4 slot travel; enclosure/lid screw alignment. Review primary STEP snapshots before delivery. Confirm physical fit and material behavior before installation.
