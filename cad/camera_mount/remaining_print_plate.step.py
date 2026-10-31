"""Two remaining mount parts laid out on the 256 mm X2D bed; mm, Z0 bases."""
from build123d import Compound, Pos
from nexigo_parts import make_arm, make_clip

ARM_BED_TRANSLATION = (83.5, 150.5, 0)
CLIP_BED_TRANSLATION = (128, 194.5, 0)


def gen_step():
    arm = Pos(*ARM_BED_TRANSLATION)*make_arm()
    arm.label = 'PRINT_1_SIDE_ARM_integrated_adapter_and_tilt_fork'
    clip = Pos(*CLIP_BED_TRANSLATION)*make_clip()
    clip.label = 'PRINT_1_FULL_50mm_RAIL_CLIP_integrated_receiver'
    return Compound(label='PRINT_LAYOUT_ONLY_two_remaining_camera_mount_parts',
                    children=[arm, clip])
