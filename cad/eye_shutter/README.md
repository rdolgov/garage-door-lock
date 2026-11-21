# Mechanical photo-eye shutter — concept A

For the **29 mm opening, 60 mm downward jaws and 30 mm front-to-back grip**, use the [base-only STL](print/compact_stack_saddle_29mm_gap_60mm_down_30mm_depth.stl) and [assembled servo fit view](compact_stack_saddle_29mm_60mm_down_servo_fit.step). Two printed seats support the underside of the servo case.

The current [screw-mounted assembly and hardware guide](COMPACT.md) includes a
removable cover for the servo and Waveshare board. Print the
[cover only](print/compact_stack_cover.stl) or the
[base and separate cover](print/compact_stack_base_and_cover.stl).
The remainder of this page documents the original concept.

Local CAD study, 2026-11-15. This fits the requested short mounting strip while
using the ST3215 and Waveshare Bus Servo Adapter (A) from the other project.
Housing dimensions and available space need confirmation before print release.

**32 mm eye update (2026-11-19).** Print the [32 mm servo saddle](print/servo_saddle_32mm.stl)
for a housing that measures 32 mm across the gripped faces. Its 32.4 mm opening
allows 0.2 mm per side, with bevelled tips and 30 mm of engagement front to back.
The lower jaws measure 37.2 mm outside to outside. The upper platform extends
18.8 mm past each side of the eye and accepts the existing adapter deck and flag.
The flag occupies 5.3–7.3 mm forward of the assumed lens face. Viewed straight
at the lens, it reaches 19.9 mm beyond the housing's left edge when raised.
Compare both clearances to the actual post. Print upright with support under the
platform and check fit and shutter travel by hand before powering the servo.
The assembly pictured below is the original 64 mm version.

![Blocked and clear positions](review/positions.png)

## Package and operation

- **Grip:** 30 mm front-to-back; approximately 12 mm down the housing sides.
- **Width:** 69.6 mm static frame; 70.7 mm including the flag in its open pose.
- **Depth:** 41.3 mm before plugs, wire exits and cable bends.
- **Height:** 60 mm above the assumed housing top; 92 mm including the 32 mm eye.
- **Flag:** 2 mm thick, 24 mm paddle, 36.1 mm pivot-to-lens reach, 65° travel.
- **Lens:** assumed centred, 18 mm diameter. Closed paddle has 3 mm radial
  coverage margin. Open flag clears the optical measurement cylinder by 16.56 mm.

The short saddle supports a servo on two narrow rails. Two removable nylon bands
through the four base slots retain the servo without modifying its case. Bands
and their buckles are not detailed CAD parts: route them around the case, away
from the moving horn, ports and upper deck. The deck is removable for access.

Four M3 screws secure the electronics deck to the outer posts. Four M2.5 screws
secure the board to 4 mm insulating standoffs on its documented 37 × 28 mm pattern.
The printed pilots are provisional; select screws and pilot sizes for the actual
printed material. The flag bolts to the existing metal horn's four holes on the
14 mm cross pattern using four 0.8 mm spacers; retain its metal spline and centre
screw. Measure horn thread depth before choosing screw length.

The saddle has 64.8 mm internal width around the assumed 64 mm body. Its side
clearance is intended for compliant adhesive liners; physical liner compression,
pull-off retention and any secondary retaining band are **not established**.
The real eye may have tapers, a mounting stud or LEDs needing relief. Do not
assume this rectangular reference envelope is the actual eye geometry, or that
the eye's original bracket can carry the added mass without losing alignment.

The green transparent block is a conservative **component-height reservation**,
not an accurate board model or enclosure. The official board footprint/pattern
is used; component height and connector clearance remain unverified. There is
no protective cover in this concept. USB/power plugs must face a free edge and
need additional space. Check the actual board revision before finalizing.

If 60 mm upper clearance is unavailable, mount the adapter beside the Pi and run
the three-wire servo cable to this attachment. This removes the top deck and its
reserved component volume, reducing the local added height to about 30.4 mm.

## Raspberry Pi connection

`Pi USB → USB data cable → Adapter (A), jumper B → 3-wire bus cable → ST3215`

Supply the adapter separately at the voltage matching the actual servo variant
(nominal 12 V for the regular ST3215, not its 7.4 V variant). Size the supply and
wiring for startup/stall demand; Waveshare lists 2.7 A stall current for the
regular servo at 12 V. USB provides communication; do not power the servo from
the Pi's 5 V pins. The existing Pi remains at its current location. No firmware,
GPIO, Pi service, servo calibration or physical hardware was changed here.

## Limits of the concept

WD822KD manual 114A4282 describes beam interruption inhibiting ordinary closing
and reversing during closing. It does not command opening from rest, and a
constant-pressure wall-button close can override a sensor fault. Keep both
original eyes connected and aligned. This prototype does not establish a
dependable safety function for the camera detector.

Black printed plastic is not automatically opaque to the sensor's infrared.
Use an opaque metal-backed paddle surface and verify interruption with the
stationary door/receiver indication before considering any operation. Software
angle feedback does not independently prove that the beam is blocked. An
unpowered ST3215 has no guaranteed return position: this model has no spring
return or physical state sensor. Neither physical grip nor power-failure
behavior has been tested.

## Files and local review

- Print STLs in millimetres: [32 mm servo saddle](print/servo_saddle_32mm.stl),
  [original 64 mm servo saddle](print/servo_saddle.stl),
  [adapter deck](print/adapter_deck.stl), [shutter flag](print/shutter_flag.stl).
  Print the saddle first for an unpowered fit check. Add supports beneath its
  wide underside. The deck and flag sit flat on the bed and can be sliced
  without supports. Each export is one watertight mesh.
- [Blocked STEP](shutter_closed.step), [clear STEP](shutter_open.step),
  [printed geometry layout STEP](parts_layout.step).
- Parametric source: [shutter_parts.py](shutter_parts.py); entry generators
  `shutter_closed.step.py`, `shutter_open.step.py`, `parts_layout.step.py`.
- [Blocked viewer](http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=eye_shutter/shutter_closed.step.py),
  [clear viewer](http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=eye_shutter/shutter_open.step.py),
  [parts viewer](http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=eye_shutter/parts_layout.step.py).

Generated all three STEP artifacts. CLI refs/facts/planes/positioning passed for
all three; CLI geometry validation passed with zero failures (19 solids in each
assembly, three solids in the printed-parts layout). Saved/reviewed four blocked
views, clear front view and parts isometric view. Targeted CLI frames verify
the shared pivot and 65° rotation; exact source checks verify the generated
joint poses, board pattern, 30 mm depth, closed coverage, open clearance and
zero flag/frame/deck intersection across 66 angular samples. Source checks also
verify no frame/servo or deck/servo volume intersection. Reports are in `reports/`.
Viewer launcher has a Windows port-probe false-positive; direct backend startup
on the verified free port succeeded and the model URL returned HTTP200.

The catalog servo includes a known invalid internal tangent microvoid. The
generator reconstructs that solid while preserving its exterior bounding box
to 0.00001 mm and adding less than 6.2 mm³ internally. The raw source remains
unaltered and SHA256 verified. This is the same repair used by the pumpkin
project, adapted to this project's build123d 0.10 runtime.

## Sources

- [Official ST3215 specifications](https://docs.waveshare.com/ST3215_Servo).
- [Adapter specifications](https://docs.waveshare.com/Bus_Servo_Adapter_A),
  [dimensioned board drawing](https://docs.waveshare.com/assets/images/Bus_Servo_Adapter(A)-size-2e8bbf801c081c64a4e747b394b34e6d.webp),
  [USB wiring](https://docs.waveshare.com/Bus_Servo_Adapter_A/Product-Wiring-Example).
- [Servo STEP provenance](https://www.step.parts/parts/waveshare_feetech_st3215_servo);
  catalog search receipts, checksum record and raw STEP in `vendor/`.
- [Chamberlain WD822KD manual](https://pdf.lowes.com/installationguides/012381082537_install.pdf),
  printed pages 29–30.

Final fit requires the housing's actual width/height/depth orientation, lens
centre/diameter, clear top and side space, rear mounting details and connector
exit space. A front and side photo with a ruler would resolve those uncertainties.
