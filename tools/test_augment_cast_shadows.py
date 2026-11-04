import hashlib
from io import BytesIO
import unittest

import numpy as np
from PIL import Image

from tools.augment_cast_shadows import (encoded_variants,localized_variants,
    validate_variant,source_variants,append_cache,MIN_ATTENUATION,MAX_REFLECTION)


class LocalizedLightingTests(unittest.TestCase):
    def image(self):
        yy,xx=np.indices((96,64))
        grid=((xx//8+yy//8)%2)*100+65
        return Image.fromarray(np.stack((grid,grid+10,grid+20),axis=2).astype(np.uint8))

    def test_four_deterministic_variants_preserve_original_and_pixel_geometry(self):
        source=self.image();before=np.asarray(source).copy()
        first=list(localized_variants(source,'source-sha'))
        second=list(localized_variants(source,'source-sha'))
        self.assertEqual(len(first),4)
        self.assertTrue(np.array_equal(np.asarray(source),before))
        for (name,a,spec),(other_name,b,other_spec) in zip(first,second):
            self.assertEqual(name,other_name);self.assertEqual(spec,other_spec)
            self.assertTrue(np.array_equal(a,b));self.assertEqual(a.size,source.size)
            self.assertTrue(spec['geometry_unchanged'])
            changed=np.asarray(a).astype(float);original=before.astype(float)
            if spec['kind']=='localized_cast_shadow':
                self.assertGreaterEqual(spec['minimum_attenuation'],MIN_ATTENUATION)
                # Each output pixel is a bounded scalar lighting change of the
                # corresponding source pixel, not a shifted or resized pattern.
                self.assertTrue(np.all(changed>=MIN_ATTENUATION*original-.5))
                self.assertTrue(np.all(changed<=original+.5))
            else:
                self.assertLessEqual(spec['strength'],MAX_REFLECTION)
                self.assertTrue(np.all(changed>=original-.5))
                self.assertTrue(np.all(changed<=original+MAX_REFLECTION*(255-original)+.5))

    def test_encoded_variants_keep_bytes_hash_and_geometry(self):
        buffer=BytesIO();self.image().save(buffer,'JPEG',quality=95)
        raw=buffer.getvalue();sha=hashlib.sha256(raw).hexdigest()
        first=list(encoded_variants(raw,sha));second=list(encoded_variants(raw,sha))
        self.assertEqual(raw,buffer.getvalue());self.assertEqual(sha,hashlib.sha256(raw).hexdigest())
        self.assertEqual([(a,b,c) for a,b,c in first],[(a,b,c) for a,b,c in second])
        for _,data,spec in first:
            with Image.open(BytesIO(data)) as decoded:self.assertEqual(decoded.size,(64,96))
            self.assertEqual(spec['source_dimensions'],[64,96])

    def test_overclipped_or_geometry_changed_fields_are_rejected(self):
        original=np.full((20,30,3),.4)
        with self.assertRaisesRegex(ValueError,'clipping'):validate_variant(original,np.ones_like(original))
        with self.assertRaisesRegex(ValueError,'dimensions'):validate_variant(original,np.zeros((30,20,3)))
        with self.assertRaises(ValueError):validate_variant(original,np.full_like(original,np.nan))

    def test_both_reviewed_labels_retained_and_cache_prefix_not_mutated(self):
        buffer=BytesIO();self.image().save(buffer,'JPEG',quality=95)
        raw=buffer.getvalue();sha=hashlib.sha256(raw).hexdigest();labels=[]
        for label,expected in (('clear',0),('blocked',1)):
            row={'id':sha,'door_state':'open','clearance':label}
            variants=list(source_variants(row,raw))
            self.assertEqual(len(variants),4)
            self.assertTrue(all(target==expected for _,_,_,target in variants))
            labels.extend(target for _,_,_,target in variants)
        x=np.arange(6,dtype=np.float64).reshape(2,3)
        y=np.array([0,1]);weights=np.array([4.,4.])
        before=[a.tobytes() for a in (x,y,weights)]
        xx,yy,ww=append_cache(x,y,weights,np.zeros((8,3)),labels)
        self.assertEqual([a.tobytes() for a in (x,y,weights)],before)
        np.testing.assert_array_equal(xx[:2],x)
        np.testing.assert_array_equal(yy,np.array([0,1,0,0,0,0,1,1,1,1]))
        np.testing.assert_array_equal(ww,np.array([4.,4.,.5,.5,.5,.5,.5,.5,.5,.5]))
        xx[0,0]=100.
        self.assertEqual(x[0,0],0.)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),sha)


if __name__=='__main__':unittest.main()
