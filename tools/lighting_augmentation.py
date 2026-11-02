"""Deterministic, bounded exposure and directional-light development variants."""
from io import BytesIO

import numpy as np
from PIL import Image, ImageEnhance


def garage_lighting_variants(image):
    image = image.convert('RGB')
    for factor in (.35, .55, 1.6):
        yield f'exposure_{factor}', ImageEnhance.Brightness(image).enhance(factor)
    pixels = np.asarray(image, dtype=np.float64)/255.
    for gamma in (.65, 1.6):
        yield f'gamma_{gamma}', Image.fromarray(np.uint8(np.clip(pixels**gamma*255., 0, 255)))
    height, width = pixels.shape[:2]
    x = np.linspace(0., 1., width)[None, :]
    y = np.linspace(0., 1., height)[:, None]
    fields = {'shadow_left': .35+.65*x, 'shadow_right': 1.-.65*x,
              'shadow_top': .4+.6*y, 'diagonal_light': .45+.65*(x+y)/2}
    for name, field in fields.items():
        changed = pixels*field[..., None]
        yield name, Image.fromarray(np.uint8(np.clip(changed*255., 0, 255)))
    changed = pixels*np.asarray([1.08, .9, .72])[None, None, :]
    yield 'warm_light', Image.fromarray(np.uint8(np.clip(changed*255., 0, 255)))


def encoded_lighting_variants(data):
    with Image.open(BytesIO(data)) as image:
        for name, changed in garage_lighting_variants(image):
            buffer = BytesIO();changed.save(buffer, 'JPEG', quality=93)
            yield name, buffer.getvalue()
