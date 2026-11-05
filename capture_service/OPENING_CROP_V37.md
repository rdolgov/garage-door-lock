# Training on a narrower garage opening

The original portrait frame is 720 × 1280. The two opening crops keep its full
height and use columns 144–704 or 144–648. The tighter crop removes 30% of
source pixels. It can clip some edge context, including part of a raised hatch
or a person's foot in fitting photos. The source archive retains full JPEGs.

The RTX 5090 trained four fresh single-view MobileNetV3-Small CNNs on the same
106 fitting photos. They used 18 photos for calibration and replayed 45
Open photos from whole held events. Each model uses the same crop and
aspect-preserving resize during training and ONNX inference. The 192 × 320
full and broad arms isolate the effect of trimming the sides at the same input
size. The 160 × 320 broad and 128 × 320 tight arms also reduce input size.

The independent edge guard was separately refitted for each crop using the
same fit events. It takes its features entirely from the cropped pixels. The
original-frame visibility and door-position checks stay in front of clearance.

| Configuration | Held clearance correct | Held obstacles missed | Relit obstacles missed | Clear warnings on lighting grid | Clear recognized in full review |
| --- | ---: | ---: | ---: | ---: | ---: |
| Installed model | 42/45 | 0/17 | 0/630 | 437/891 | 63/99 |
| Fresh full frame with fitted guard | 42/45 | 0/17 | 1/630 | 317/891 | 89/99 |
| Broad crop, same input size, with fitted guard | 41/45 | 1/17 | 5/630 | 278/891 | 91/99 |
| Broad crop, smaller input, with fitted guard | 41/45 | 1/17 | 5/630 | 260/891 | 92/99 |
| Tight crop, smaller input, with fitted guard | 42/45 | 0/17 | 0/630 | 274/891 | 91/99 |

The table uses the CNN cutoff of 0.5 and the guard cutoff from the minimum
original calibration obstacle score multiplied by 0.98 and capped at 0.3.
Each tighter-crop obstacle was warned in the consumed bank as well (158/158).
All previously accepted bank Clear IDs remained accepted. The chronological
replay confirmed all 14 steady Clear frames and withheld Clear on all eight
closing frames. The tight CNN without its guard missed four held obstructions.

Held full-detector accuracy was 89/108 for the tight crop, versus 90/108 for
the installed model. The clearance stage recognized the same number of held
Clear photos, but the set of recognized images differed. The 91/99
Clear result includes fitting and calibration photos. The historical
uncropped v36 clearance experiment scored 44/45 held, so a crop has yet to
improve held accuracy over that study.

The 128 × 320 CNN input has one third fewer pixels than the 192 × 320
single-view control. Median desktop CPU ONNX inference, including full JPEG
decoding and quality checks, went from 7.09 ms to 6.33 ms over the same 45
held originals, with three warmed repeats. This timing excludes the door and
edge guard stages and was measured on the desktop.

The tighter crop is a useful false-warning improvement on reused scenes. It
still fails full review checks, and its held full-detector score gives no
reason to replace the installed model. Exact scores, immutable plans, and a
contact sheet of fitting examples are under `review/crop-v37/`. The desktop
Models page lists **Opening crop comparison**.
