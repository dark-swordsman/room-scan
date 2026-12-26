#!/usr/bin/env python3
"""Tests of boxes.py. Usage: python3 -m unittest tests.test_boxes"""
import math, random, unittest
from boxes import from_rects, slug, to_things
from shared import things
from shared.pose import apply, inverse, mul, turned
R = random.Random(1); u = R.uniform
def corners(t): w, h = t['size'][:2]; return [apply(t['pose'], [a*w/2, b*h/2, 0]) for a in (-1, 1) for b in (-1, 1)]
def tilted(a): return dict(position=[0, 0, 0], orientation=[math.sin(a/2), 0, 0, math.cos(a/2)])
class Boxes(unittest.TestCase):
    def inside(s, t, v, slack=.002):
        x, y, z, yaw, w, d, above = v; into = inverse(turned(yaw, (x, y, z)))
        for c in corners(t): p = apply(into, c); s.assertTrue(abs(p[0]) < w/2+slack and -slack < p[1] < above+slack and -d-slack < p[2] < slack, (p, v))
    def test_rect_fits_in_its_box(s):
        for _ in range(300):
            tilt = R.choice([0, -math.pi/2, u(-1.5, 1.5)]); yaw = u(-3, 3); t = things.check(dict(id='m', name='M', type='rect', pose=mul(turned(yaw, [u(-3, 3) for _ in range(3)]), tilted(tilt)), size=[u(.2, 2), u(.2, 1)])); (n, v), = from_rects([t]); s.inside(t, v)
            s.assertAlmostEqual(math.remainder(v[3]-yaw, 2*math.pi), 0, 5); s.assertAlmostEqual(v[4], t['size'][0], 5)
    def test_turned_on_its_side(s):
        t = things.check(dict(id='m', name='M', type='rect', pose=dict(position=[1, 1, 1], orientation=[0, 0, math.sin(math.pi/4), math.cos(math.pi/4)]), size=[.6, .3])); (n, v), = from_rects([t]); s.inside(t, v); s.assertAlmostEqual(v[4], .3, 5); s.assertAlmostEqual(v[6], .6, 5)
    def test_things_are_valid(s):
        b = dict(enabled=1, one_sided=0, x=0, y=0, z=0, yaw=0, width=1, depth=.3, above=0, below=0, front=0, sides=0); t = to_things([dict(b, name=n) for n in ('Desk', 'desk', 'Küche', '机', 'x'*60)]); s.assertEqual(list(t)[:4], ['box-desk', 'box-desk-2', 'box-kuche', 'box-box']); [things.check(x) for x in t.values()]
    def test_names_and_length(s):
        t = things.check(dict(id='m', name="é"*40+"'$(x)", type='rect', pose=dict(position=[-99.123, -99.123, -99.123]), size=[9, 9])); (n, v), = from_rects([t]); text = ' '.join(['1234567890', *(f'{x:.3f}' for x in v), n]); s.assertLess(len(text.encode()), 92); s.assertNotIn("'", n)
        s.assertEqual(from_rects([dict(t, id='piano-keys'), dict(t, type='zone')]), [])
if __name__ == '__main__': unittest.main()
