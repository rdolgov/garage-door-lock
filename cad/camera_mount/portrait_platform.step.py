"""Only new print required for portrait camera mounting."""
from portrait_parts import make_portrait_platform


def gen_step():
    return make_portrait_platform()
