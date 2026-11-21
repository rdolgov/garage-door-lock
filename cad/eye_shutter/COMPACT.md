# Compact screw-mounted shutter

## Current 29 mm opening with 60 mm downward jaws

If you already have the base, [print the four remaining parts on one plate](print/shutter-29mm-60mm-down-remaining-four.stl). The plate contains one sliding shutter flag, one front guide, one servo horn crank and one Waveshare board carrier. Use the supplied layout with automatic supports enabled. The crank lies flat with its countersinks facing up. The [ZIP of individual STLs](print/shutter-29mm-60mm-down-all-parts-no-cover.zip) also includes the base. [Part identification image](review/shutter-parts-identification.png)

The [printable base bracket](print/compact_stack_saddle_29mm_gap_60mm_down_30mm_depth.stl) has a **60 mm vertical drop** measured from the surface that seats on top of the eye to the lowest point of each jaw. The jaw depth is **30 mm front to back**. The straight inside gap is **29 mm** and the outside width is 33.8 mm. The servo screw plate brings the overall front-to-back depth to 32.1 mm. Each jaw has a beveled entry and a rounded root.

The fixed ST3215 case rests on two printed pads shaped to match its draft, with 98.0 mm² total contact in the assembled model. The four motor screws and carrier mounting holes use the original locations. [3D servo fit STEP](compact_stack_saddle_29mm_60mm_down_servo_fit.step) · [Dimensioned views](review/29mm-base-60mm-down.png) · [Fit measurements](reports/saddle_60mm_down_fit.json)

Print in the supplied rear-face-down orientation with automatic supports enabled under both jaw edges. The supported X2D PLA slice at 0.16 mm estimates 22.02 g and 50 min 48 s. The 29 mm gap is nominal. If the eye is 32 mm tall, the tips extend 28 mm below its bottom. Check that portion of the mount for obstructions.

### Assembly order for the uncovered unit

[Assembled 3D view](shutter_29mm_60down_assembled.step) · [Exploded 3D view](shutter_29mm_60down_exploded.step) · [Labeled views](review/shutter-29mm-assembly-guide.png) · [Follower cross-section](review/shutter-follower-stack.png)

Work with the servo unpowered and the bracket on the bench. In these views the shutter is halfway through its travel. The front is the side with the servo horn and the sliding flag.

1. Seat the ST3215 on the two pads with its metal horn facing the front. The rear disk fits into the round relief in the upright. Drive four 2 × 6 mm screws from behind the upright into the servo.
2. At the middle of the intended travel, fit the crank pointing horizontally to your right as you face the horn. Put one 0.8 mm shim at each of the four mounting holes between the metal horn and the printed crank. Install the four flush M3 × 5 countersunk screws from the front and retain the horn’s center screw. Check the available thread depth on your actual horn.
3. Screw the empty front guide onto the base with two 2.5 × 10 mm screws. The relieved rail goes on your right. Insert the flag from the top, narrow paddle down, with its horizontal slot offset to the right. Align the slot with the small hole at the crank tip.
4. Put the thin washer on the M2 × 8 pan-head screw, then the 3 mm OD × 4 mm sleeve. Feed the sleeve through the slot. The screw continues through the crank and into the M2 nut behind it. Hold the nut from the right and tighten against the sleeve. Verify the flag can slide around the sleeve. [Follower cross-section](review/shutter-follower-stack.png)
5. Fasten the carrier flange to the base’s upper tab with two M3 × 12 bolts from the rear and nuts on the front. Screw the board onto the four side-facing standoffs with four M2.5 × 5 screws. USB and barrel power face up. The two bus-servo sockets face sideways. The long jaws sit on either side of the eye when the completed unit is installed.

The views include the five printable parts, servo, populated board and assembly hardware. The exploded offsets show mating relationships. The USB-C socket is shown by its outer metal shell. The eye housing and loose cables are omitted for visibility.

## Previous 29 mm opening with 60 mm front-to-back grip

The [base-only STL](print/compact_stack_saddle_29mm_gap_60mm_grip.stl) has a **29.0 mm clear opening**, **60.0 mm long jaws** and a **33.8 mm outside clip width**. Both jaws start at the lens face and extend toward the rear of the eye. The straight gap is nominal, with no additional fit allowance. Each lower jaw has a beveled entry. The servo screw pattern, shutter guide and Waveshare carrier mount retain their original positions.

Two integral pads spaced 17.7 mm center to center match the opposing 0.8° slopes under the fixed ST3215 case. Their nominal bearing areas are 42 and 56 mm². The four original 2 × 6 mm mounting screws secure the motor against the upright. [Assembled servo and bracket STEP](compact_stack_saddle_29mm_servo_fit.step) · [Fit measurements](reports/long_saddle_fit.json)

Print the STL in its supplied rear-end-down orientation with automatic supports enabled. The supported 0.16 mm X2D PLA slice estimates 28.43 g and 1 h 12 min. Clean the jaw faces, the two servo seats and screw holes before trying the fit.

## Earlier 32.4 mm opening and 30 mm grip

![Cover fitted with the shutter up and down, and removed to show the hardware](review/servo-cover-fit.png)

## Removable servo and board cover

Print the [cover-only Bambu Studio project](../../print/eye-shutter-cover/eye-shutter-cover-X2D-PLA.3mf) or the [cover-only STL](print/compact_stack_cover.stl). The [two-piece base and cover STL](print/compact_stack_base_and_cover.stl) includes the current saddle and a separate cover. The [raised](compact_stack_covered.step) and [lowered](compact_stack_covered_down.step) STEP files show the full assembly.

The cover starts 7.7 mm above the top of the modeled 32 mm eye. The eye housing and lens remain exposed below it. The cover measures 35.6 mm across, 54.4 mm front to back and 95.3 mm high. Its top is 103 mm above the eye. The 37.2 mm clip is the widest rigid part, with 2.6 mm overhang on each side of a centered 32 mm eye. The covered assembly projects 16.4 mm in front of the modeled eye face. Allow 52 mm of straight pull travel in front of the installed cover for servicing, plus room for cables where they exit.

**Fit the spacers once.** Keep the carrier supported. Working one bolt at a time, replace each carrier nut with a 40 mm long, M3 female-to-female metal hex standoff, nominally 5.5 mm across flats. Each standoff points toward the lens side of the assembly and acts as the nut on an existing rear M3 × 12 carrier bolt. The bolt uses 5.2 mm of thread. Choose standoffs with at least 6 mm usable thread at each end. The screw-on servo plate, saddle and PCB carrier accept these parts as printed.

**Attach the cover from the front.** Slide it toward the servo along the standoffs. If the post or leads obstruct the straight approach, fit it first on the bench. Two M3 × 6 socket-head cap screws in the recessed front holes fasten it to the standoffs with 3.1 mm nominal thread engagement. For later service, undo only these two front screws and pull the cover toward you. The servo and board remain secured. USB and power pass through the open-ended top slot. The servo plugs and optional UART lead exit the open-ended side slot. Guide the actual cables through their openings. The cover is open at the rear and is intended as a mechanical guard.

**Print front face down** in the supplied orientation. The X2D project has a 0.4 mm nozzle, textured PEI plate, PLA Basic, 0.16 mm layers and normal automatic supports enabled. Bambu Studio estimates 30.32 g and 1 h 9 min. With the same settings, the prior skirted cover estimated 49.14 g and 1 h 39 min. Removing the skirt and rear bridge saves 38% of the estimated filament. The support toolpath was present and the slicer issued no warnings.

## Fit review

| Item | Checked result |
| --- | --- |
| Eye and moving flag | The cover clears the modeled eye by 7.7 mm and the moving shutter envelope by at least 1.4 mm. The revised flag travels 23.19 mm and clears the assumed 18 mm lens by 3.79 mm when raised. The centered, lowered paddle overlaps the lens by 1.4 mm per side. |
| Crank and guide | The previous crank touched the guide. The revised minimum gap is 0.70 mm through 55 nominal positions. The follower nut clears the servo by 0.64 mm and the screw tip by 1.20 mm. Four additional positions through 5° beyond each endpoint also cleared. |
| Slide | The 30 mm guide and moving parts stay inside the 32 mm eye width. Minimum flag-to-guide clearance is 0.20 mm and nominal sleeve-to-slot clearance is 0.25 mm per side. Clean supported surfaces and verify the flag travels freely by hand. |
| Controller and cables | The covered assembly uses the populated official STEP. The two servo sockets face sideways. Straight exit corridors based on the connector bodies clear the cover. The closest modeled PCB screw head clears a connector by 0.63 mm. Actual plug shells, cable bends and the post still need checking. [Waveshare CAD reference](https://docs.waveshare.com/Bus_Servo_Adapter_A/Resources-And-Documents) |
| Saddle retention | The slip saddle has a 32.4 mm opening around the nominal 32 mm eye and 30 mm of engagement. Its parallel jaws have no clamping screw or positive retention. The housing taper, resistance to cable pull and ability of the existing eye bracket to hold alignment need a physical check before use. |

The [cover fit check](reports/servo_cover_fit.json), [linkage measurements](reports/compact_32mm_fit.json) and [FDM mesh check](reports/servo_cover_print_dfm.json) record the numerical results. The eye is a rectangular 32 mm reference with a centered lens. The post and connected wire harness were not measured. Verify fit, lens alignment and clearance with the mechanism unpowered.

## Servo, board and linkage hardware

- Four 2 × 6 mm round-head screws secure the ST3215 through the 30 mm motor plate into its factory pilots. The pattern is 20.5 × 24.45 mm. The 3.4 mm screw lands leave 2.6 mm nominal engagement. Verify the actual screws and pilot depths on your servo. [Waveshare servo FAQ](https://docs.waveshare.com/ST3215_Servo/FAQ)
- Four M2.5 × 5 screws hold the Waveshare Adapter (A) on 4 mm standoffs at 37 × 28 mm centers. Choose heads at most 4.1 mm in diameter to match the fit check. Verify the screws pass through the board's nominal 2.5 mm holes. The carrier reaches 99.8 mm above the eye.
- Two 2.5 × 10 mm screws attach the front guide. Four flush M3 × 5 countersunk screws and 0.8 mm spacers attach the crank to the metal horn. Retain its center screw and verify the horn's available thread depth.
- Use the **revised guide, flag and crank together**. The follower uses an M2 × 8 pan-head screw, a 2.2 mm ID × 5 mm OD × 0.3 mm washer, a 3 mm OD × 4 mm long smooth sleeve with a bore clearing the M2 screw, and an M2 hex nut, 4 mm across flats and 1.6 mm thick. The guide projects 12.8 mm in front of the eye and the follower head reaches 13.2 mm.

| Printed part | File and orientation |
| --- | --- |
| Base with carrier bolt tab | [Stacked saddle STL](print/compact_stack_saddle.stl). Use the supplied orientation with supports around the jaws. |
| Waveshare carrier | [Carrier STL](print/compact_stack_adapter_carrier.stl). Preview supports at the rear flange. |
| Front guide | [Revised guide STL](print/compact_32mm_guide.stl). Support the rails and clean the sliding faces. |
| Flag | [Revised flag STL](print/compact_32mm_flag.stl). Print flat. |
| Horn crank | [Revised crank STL](print/compact_32mm_crank.stl). Print flat. |

The [uncovered stacked assembly, down](compact_stack_down.step) and [up](compact_stack_up.step) use a simplified board for a smaller file. The separate-board version uses the [motor-only saddle](print/compact_32mm_saddle.stl) and the same revised linkage. [Down STEP](compact_32mm_down.step) · [Up STEP](compact_32mm_up.step)
