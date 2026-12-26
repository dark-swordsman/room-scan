#!/usr/bin/env python3
"""Tests of the check points that are shown in the headset, with made-up numbers.
Usage: .venv/bin/python -m unittest tests.test_points"""
import json, os, pathlib, socket, subprocess as sp, sys, tempfile, time, unittest
import numpy as np
import points
from point_view import FIRST, cells
TOP = pathlib.Path(__file__).resolve().parent.parent; rng = np.random.default_rng(1)
class Points(unittest.TestCase):
    def test_back_in_the_headset(s):
        """What was touched must be drawn at the same place, through the place of the room"""
        for _ in range(50):
            tr = dict(turn=rng.uniform(-3, 3), shift=rng.uniform(-5, 5, 3).tolist()); P = rng.uniform(-3, 3, (4, 3)); t = [dict(point=n+1, room='r', at=points.to_room(tr, p).tolist()) for n, p in enumerate(P)]
            c = cells(tr['turn'], np.array(tr['shift']), 'r', t); s.assertLess(np.abs(c[:, :3]/1000-P).max(), .00051); s.assertEqual(c[:, 3].tolist(), [FIRST+4*n for n in (1, 2, 3, 4)])
    def test_only_the_first_touch_in_this_room(s):
        t = [dict(point=1, room='old', at=[9, 9, 9]), dict(adjust=[1, 2, 3], room='r'), dict(point=1, room='r', at=[1, 0, 0]), dict(point=1, room='r', at=[2, 0, 0])]
        s.assertEqual(cells(0, np.zeros(3), 'r', t).tolist(), [[1000, 0, 0, FIRST+4]]); s.assertEqual(len(cells(0, np.zeros(3), 'x', t)), 0)
    def test_over_the_socket(s):
        """The real program, in a copy with a made-up room: a new touch must arrive while it runs"""
        with socket.socket() as t:
            if t.connect_ex(('127.0.0.1', 47600)) == 0: s.skipTest('the recorder is using the port')
        d = pathlib.Path(tempfile.mkdtemp()); [(d/f.name).symlink_to(f) for f in TOP.glob('*.json')]; [(d/f.name).write_text(f.read_text()) for f in TOP.glob('*.py')]; (d/'room').mkdir(); (d/'room/things.json').write_text('{"scan": "r"}'); (d/'adb').write_text('#!/bin/sh\n'); (d/'adb').chmod(0o755)
        p = sp.Popen([sys.executable, 'point_view.py', 'x', '0', '0', '0', '0'], cwd=d, env=dict(os.environ, PATH=f"{d}:{os.environ['PATH']}"), stdout=sp.PIPE, text=True); s.addCleanup(p.stdout.close); s.addCleanup(p.wait); s.addCleanup(p.kill)
        s.assertEqual(p.stdout.readline().strip(), '0 points')
        with socket.create_connection(('127.0.0.1', 47600)) as c:
            c.settimeout(5); time.sleep(.5); (d/'room/checks.jsonl').write_text(json.dumps(dict(point=12, room='r', at=[.5, 1, -2]))+'\n'); s.assertEqual(np.frombuffer(c.recv(100), '<i2').tolist(), [500, 1000, -2000, FIRST+48])
if __name__ == '__main__': unittest.main()
