#!/usr/bin/env python3
"""Tests of guard.py with a made-up room. Usage: python3 -m unittest tests.test_guard (needs numpy and opencv)"""
import json, math, pathlib, socket, tempfile, threading, time, unittest
from unittest import mock
import numpy as np
import guard
FLOOR = .6                                        # as in a real saved room: 0 is not the floor
THINGS = dict(                                    # middle, size, turned by degrees; heights above the floor
    table=((1.2, .37, .2), (.8, .74, .6), 20), stool=((-.9, .1, .6), (.4, .2, .4), 0), shelf=((-1.75, .95, -.9), (.3, 1.9, .9), 0), lamp=((.1, 2.1, .9), (.3, .15, .3), 0))
def made_up(ceiling=True, noise=.008, seed=0):
    r = np.random.default_rng(seed); out = []
    for name, (c, s, a) in dict(THINGS, room=((0, 1.25, 0), (4, 2.5, 5), 0)).items():
        a = math.radians(a); M = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
        for ax in range(3):
            o = [i for i in range(3) if i != ax]
            for side in (-.5, .5):
                if name == 'room' and ax == 1 and side > 0 and not ceiling: continue
                p = r.uniform(-.5, .5, (int(s[o[0]]*s[o[1]]*3500), 3)); p[:, ax] = side; out.append((p*s)@M.T+c)
    p = np.concatenate(out); return p+r.normal(0, noise, p.shape)+[0, FLOOR, 0]
def unpacked(b):
    head, _, raw = b.partition(b'\n'); h = json.loads(head); a = np.frombuffer(raw, '<i2')/1000; assert len(a) == h['dots']*3+h['lines']*6; return h, a[:h['dots']*3].reshape(-1, 3), a[h['dots']*3:].reshape(-1, 6)
class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(c): c.b = guard.packed(*guard.build(made_up(), 'r')); c.head, c.dots, c.lines = unpacked(c.b)
    def outline_near(s, x, z): a, b = s.lines[:, [0, 2]], s.lines[:, [3, 5]]; d = b-a; t = np.clip((((x, z)-a)*d).sum(1)/np.maximum((d*d).sum(1), 1e-9), 0, 1); return np.linalg.norm(a+d*t[:, None]-(x, z), axis=1).min()
    def test_levels(s):
        s.assertAlmostEqual(s.head['floor'], FLOOR, delta=.03); f, c = guard.levels(guard.thin(made_up(), .04)[0]); s.assertAlmostEqual(c-f, 2.5, delta=.05); f, c = guard.levels(guard.thin(made_up(False), .04)[0]); s.assertAlmostEqual(f, FLOOR, delta=.03); s.assertIsNone(c)
    def test_dots(s):
        h = s.dots[:, 1]-FLOOR; s.assertGreater(h.min(), .05); s.assertLess(h.max(), 2.42); s.assertGreater(len(h), 3000); s.assertLessEqual(len(h), guard.MAX_DOTS)
        for name in THINGS: c, size, _ = THINGS[name]; near = np.linalg.norm(s.dots[:, [0, 2]]-[c[0], c[2]], axis=1) < max(size)*.72; s.assertGreater((near&(abs(h-c[1]) < size[1]/2+.05)).sum(), 8, name)         # also low things and those overhead
        far = np.maximum(abs(s.dots[:, 0])-2, abs(s.dots[:, 2])-2.5).max(); s.assertLess(far, .08)
    def test_outline(s):
        for x, z in ((2, 1), (0, 2.5), (-2, 1.5), (-.9, .4), (-.7, .6)): s.assertLess(s.outline_near(x, z), .12, (x, z))      # walls, and the low stool
        s.assertGreater(s.outline_near(.1, .9), .4, 'nothing on the floor below the lamp'); s.assertGreater(s.outline_near(0, -1), .5); s.assertAlmostEqual(float(s.lines[:, 1].mean()), FLOOR+.03, delta=.03)
    def test_suggestions(s):
        S = s.head['suggestions']; walls = [x for x in S if x['kind'] == 'wall']; long = sorted(x['width'] for x in walls)[-4:]; s.assertGreaterEqual(len(walls), 4); s.assertLess(max(abs(np.array(long)-[4, 4, 5, 5])), .4, long); boxes = [x for x in S if x['kind'] == 'box']
        def middle(x): return x['x']-math.sin(x['yaw'])*x['depth']/2, x['z']-math.cos(x['yaw'])*x['depth']/2
        for name in ('table', 'stool'): c, size, a = THINGS[name]; m = [x for x in boxes if math.dist(middle(x), (c[0], c[2])) < .08]; s.assertEqual(len(m), 1, name); s.assertAlmostEqual(m[0]['height'], c[1]+size[1]/2, delta=.08); [(s.assertGreater(got, want-.03), s.assertLess(got, want+.12)) for got, want in zip(sorted((m[0]['width'], m[0]['depth'])), sorted((size[0], size[2])))]           # rather too large: the floor plan has steps of 4 cm
        table = [x for x in boxes if math.dist(middle(x), (1.2, .2)) < .08][0]; turned = math.degrees(table['yaw'])-20; s.assertLess(abs(math.remainder(turned, 90)), 6); s.assertFalse([x for x in boxes if math.dist(middle(x), (.1, .9)) < .4], 'the lamp is not furniture'); s.assertLess(len(S), 12)
    def test_two_floors(s):
        """another room above, smaller, with a stool; the stairs in between"""
        up = made_up(seed=4); up = up[(abs(up[:, 0]) < 2.1)&(up[:, 2] < .4)]+[0, 2.8, 0]; stairs = np.concatenate([np.random.default_rng(k).uniform((1.2, .28*k+FLOOR-.02, 2.2-.25*k), (1.9, .28*k+FLOOR+.02, 2.45-.25*k), (600, 3)) for k in range(1, 10)]); p = np.concatenate([made_up(), up, stairs])
        t = guard.thin(p, .04)[0]; f = guard.storeys(t, *guard.levels(t)); s.assertEqual(len(f), 2, f); s.assertLess(max(abs(np.array(f)-[[FLOOR, FLOOR+2.5], [FLOOR+2.8, FLOOR+5.3]]).ravel()), .08, f)
        h, d, l = unpacked(guard.packed(*guard.build(p, 'r'))); s.assertAlmostEqual(h['floor'], FLOOR, delta=.03); flat = (abs(d[:, 0]) < 1)&(abs(d[:, 2]) < .3)&(d[:, 1] > FLOOR+2.35)&(d[:, 1] < FLOOR+2.87); s.assertEqual(int(flat.sum()), 0, 'no dots on the floor to walk on')
        s.assertEqual({round(float(y), 1) for y in l[:, 1]}, {round(FLOOR+.03, 1), round(FLOOR+2.83, 1)}); high = [x for x in h['suggestions'] if 'y' in x]; s.assertTrue(high and all(abs(x['y']-FLOOR-2.8) < .06 for x in high)); s.assertTrue([x for x in h['suggestions'] if 'y' not in x])
        t = guard.thin(made_up(), .04)[0]; s.assertEqual(len(guard.storeys(t, *guard.levels(t))), 1)
    def test_poor_scans(s):
        r = np.random.default_rng(2)
        for p in (r.uniform(-1, 1, (3000, 3)), made_up()[:400], np.concatenate([made_up(), r.uniform(-30, 30, (300, 3))])): h, d, l = unpacked(guard.packed(*guard.build(p, 'r'))); s.assertTrue(np.isfinite(d).all() and np.isfinite(l).all()); s.assertLessEqual(len(h['suggestions']), guard.MAX_SUGGESTIONS)
    def test_serve(s):
        """sends once and stops; also stops when nobody comes"""
        with socket.create_server(('127.0.0.1', 0)) as x: port = x.getsockname()[1]
        with mock.patch.multiple(guard, data=lambda: s.b, PORT=port), mock.patch.object(guard.sp, 'run') as adb:
            t = threading.Thread(target=guard.serve, args=('serial', 5)); t.start(); got = b''
            for _ in range(100):
                try: c = socket.create_connection(('127.0.0.1', port)); break
                except OSError: time.sleep(.02)
            while x := c.recv(1 << 16): got += x
            c.close(); t.join(5); s.assertFalse(t.is_alive()); s.assertEqual(got, s.b); s.assertEqual(adb.call_args[0][0][:4], ['adb', '-s', 'serial', 'reverse']); T = time.time(); guard.serve('serial', .2); s.assertLess(time.time()-T, 2)
    def test_kept(s):
        """worked out once for a saved room, again for another one"""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(guard, 'ROOM', pathlib.Path(d)), mock.patch.object(guard, 'load', return_value=0), mock.patch.object(guard, 'build', side_effect=lambda p, r: (dict(room=r), [], [])) as b:
            f = pathlib.Path(d); (f/'room.ply').write_text('x'); (f/'things.json').write_text('{"scan": "one"}'); s.assertEqual(guard.data(), guard.data()); s.assertEqual(b.call_count, 1); (f/'things.json').write_text('{"scan": "two"}'); s.assertIn(b'two', guard.data()); s.assertEqual(b.call_count, 2)
if __name__ == '__main__': unittest.main()
