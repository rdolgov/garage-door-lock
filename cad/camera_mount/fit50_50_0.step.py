"""50.0 mm contact-opening coupon; XY profile, 12 mm along track in +Z."""
from pushon_parts import make_fit_sample

CONTACT_OPENING_MM = 50.0


def gen_step():
    # The 'loose' family has zero contact offset from track_width.
    part = make_fit_sample('loose', track_width=CONTACT_OPENING_MM)
    part.label = 'track_fit_coupon_50p0_mm_contact_opening'
    return part
