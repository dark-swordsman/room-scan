#!/usr/bin/env python3
"""Tests of how well the room lines up: the estimate, and when Find my room stops by itself. With made-up numbers.
Usage: .venv/bin/python -m unittest tests.test_match"""
import unittest
import numpy as np
import landmarks, live
def answer(spread, at=(0, 0, 0), agree=200, rival=10): return 1., np.eye(3), np.zeros(3), np.array(at, float), dict(agree=agree, rival=rival, spread=spread)
class Match(unittest.TestCase):
    def test_not_trusted_is_not_known(s): s.assertIsNone(landmarks.about(answer(.001, agree=20)[4])); s.assertIsNone(landmarks.about(answer(.001, rival=190)[4])); s.assertAlmostEqual(landmarks.about(answer(.01)[4]), .03)
    def test_spread(s):
        """Noisier and fewer spots, or spots in one direction only, must give a larger number"""
        rng = np.random.default_rng(1)
        def spread(n, noise, width=3.):
            P = np.c_[rng.uniform(-width, width, n), rng.uniform(0, 2, n), rng.uniform(-3, 3, n)]; e = rng.normal(0, noise, (n, 2)); at = np.array([0, 1.5, 0])
            def res(x):                                                      # pixels, for two directions of each spot
                c, k = np.cos(x[0]), np.sin(x[0]); d = P@np.array([[c, 0, k], [0, 1, 0], [-k, 0, c]]).T+x[1:]-P; return 300*np.stack([d[:, 0]+d[:, 1]*.3, d[:, 2]+d[:, 1]*.3], 1)/2+e
            return landmarks.spread(res, np.zeros(4), at, n)
        s.assertLess(spread(400, .5), spread(400, 2)); s.assertLess(spread(400, 1), spread(40, 1)); s.assertTrue(0 < spread(400, 1) < .05)
    def test_stops_by_itself(s):
        E = lambda spread, looked=3, meter=True, asked=True, **k: bool(live.enough([answer(spread, **k), answer(spread)], looked, meter, asked))
        s.assertTrue(E(.006)); s.assertFalse(E(.012, 30))                    # to 1.8 cm; at 3.6 cm the user decides
        s.assertFalse(E(.012, 3, asked=False)); s.assertTrue(E(.012, 6, asked=False)); s.assertFalse(E(.02, 15, asked=False))
        s.assertTrue(E(.012, meter=False)); s.assertFalse(E(.03, meter=False)); s.assertTrue(E(.03, 9, meter=False))       # apps from before the meter
        s.assertFalse(E(.006, at=(.03, 0, 0))); s.assertFalse(E(.006, agree=20)); s.assertFalse(live.enough([answer(.001)], 9, True, True))    # must agree with the one before
    def test_finer(s):
        """the app says at how many mm the search ends"""
        L = lambda t: live.meter(f'x scanrec start 60 1 2 10 8 {t}\n')
        s.assertEqual([L('find'), L('find meter'), L('find meter 10'), L('find meter 5'), L('find meter 900'), L('find meter x')], [(False, .02), (True, .02), (True, .01), (True, .005), (True, .05), (True, .02)])
        E = lambda spread, fine: bool(live.enough([answer(spread), answer(spread)], 30, True, True, fine))
        s.assertTrue(E(.0033, .01)); s.assertFalse(E(.004, .01)); s.assertFalse(E(.0033, .005)); s.assertTrue(E(.0016, .005))
    def test_long_searches_stay_small(s): n = [sum(map(live.wanted, range(k*8))) for k in (15, 30, 60)]; s.assertEqual(n, [120, 180, 270])
if __name__ == '__main__': unittest.main()
