from assembly_guide import guide_assembly, parts_at_midstroke


def gen_step():
    return guide_assembly(parts_at_midstroke(), exploded=True)
