# Attach the NexiGo to the platform

The screw goes **upward from below** the platform. It slides through the long
slot and threads into the socket on the bottom of the camera's folding base.
The camera rests on the broad flat top of the platform. No nut is needed at
the camera socket, and the platform slot itself is not threaded.

1. Leave the orange camera platform detached from the arm's M5 fork.
2. Put a spacer ring over the screw shaft, so it rests on the knob.
3. Feed the screw upward through the long central slot from the underside.
4. Put the camera on top, lining up its bottom threaded socket with the tip.
   Hold the camera in the desired orientation while turning only the knob.
5. Start gently by hand. The thread should advance smoothly. Stop if it binds,
   tilts, or stops while the camera is still loose. More screw length does not
   repair a binding thread or establish extra usable socket depth.
6. When the depth/fit is confirmed, the knob and spacer should bear against the
   underside, clamping the camera base against the platform. Finger-tighten only.
7. Then place the platform lug in the arm fork with its M5 shims/bolt and aim.

## Latest 14 mm screw: reach and knob clearance

`tripod_mount_b14.stl` is the latest requested length: **14 mm from the top of
the knob to the tip**, with the same two-dot thread fit and 12 x 4 mm knob.
It is separate from the earlier B10 option below.

The 6 mm platform consumes 6 mm of shaft length. With no spacer, B14 therefore
projects **8 mm above the camera seat**; a spacer or pad reduces that projection
by its thickness. This is available reach, not a measured or recommended depth
inside the camera. The socket entrance and usable depth have not been measured.
Do not force the tip to bottom out to make the camera tight; use a suitable
spacer or shorter screw when the socket accepts less than the exposed length.

`tripod_attachment_b14.step.py` shows the actual platform and B14 together,
without a camera or spacer so their relationship remains visible. The head
stays below the plate, beside the hinge lug. The latest 12 mm knob fits the
available space; the original 20 mm test-gauge knob does not. Install the
camera on the detached platform before bolting its hinge into the arm fork,
so there is room to turn the knob.

Local reach review:
http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=tripod_fit%2Ftripod_attachment_b14.step.py

## Earlier 10 mm printable prototype

`tripod_mount_b10.stl` retains the preferred **two-dot B fit**: 6.05 mm modeled
major diameter, 1.27 mm pitch, right hand. The stud is now **10 mm long measured
from the top of the knob** (previous gauge: 4 mm). The knob is 12 mm across and
4 mm thick, reduced from 20 mm so it clears the platform's hinge lug.

The extra length passes through the **6 mm platform**. It is not permission
to insert the full 10 mm into the camera. **Do not try this longer screw in the
bare camera socket without the platform/spacer stack.**

`tripod_spacers.stl` contains 1, 2 and 3 mm rings. Their small dimples identify
the thickness: one, two or three. Use one selected ring; they are alternative
spacers, not all required at once. They replace a separate washer in this stack.

For the **10 mm B10 screw**:

| Ring | Projection above 6 mm platform | Purpose |
| --- | ---: | --- |
| 3 mm | 1 mm, including tapered lead | Gentle thread-start probe only; does not establish support |
| 2 mm | 2 mm, including tapered lead | Short engagement trial shown in the assembled CAD |
| 1 mm | 3 mm, including tapered lead | Only after verifying the socket accepts that engagement |
| None | 4 mm | Not established safe by the user's current fit result |

The previous screw did not seat fully. Its reported gap does not establish
whether the stop was caused by thread binding, a recessed entrance or socket
depth. These parts let you test the assembly without pretending that depth is
known. If the shortest projection will not start, do not force it; inspect the
thread/entrance before using a thinner ring. A shorter projection does not by
itself establish adequate camera retention either.

If an extra pad/metal washer is added, subtract its thickness from the listed
projection. Use a metal 1/4-20 camera screw, with a verified safe length and
head size, for the final mounted camera. The printed screw is an unqualified
fit prototype; its strength, creep and vibration retention have not been tested.

## Print and review

Print the screw with its knob flat on the bed and shaft upward, at 100% scale.
Suggested fine layer height: 0.10–0.12 mm; use solid infill. Print rings flat,
at a layer height that divides their thickness, such as 0.10 or 0.20 mm. No
printer profile or sliced file is included; inspect the parts in your slicer.

The assembled/exploded review uses the actual current platform. It omits the
camera to expose the screw path and avoid drawing an invented socket depth.
Camera goes on its flat top, above the part labeled CAMERA_SITS_ON_TOP_Z0.

Review:
http://127.0.0.1:3245/C:/Users/roman/Documents/dev/hardware/garage-lock/cad?file=tripod_fit/tripod_attachment_exploded.step.py
