#!/usr/bin/env python3
"""Tests of add.py with a made-up room and made-up details. Usage: .venv/bin/python -m unittest tests.test_add"""
import json, pathlib, shutil, tempfile, unittest
from unittest import mock
import numpy as np
import add, find, landmarks
from core import W, H, project
from tests.test_guard import made_up
LENS = json.loads((find.HERE/'lens.json').read_text())['lens']
def details(X, D, seed):
    """as landmarks.Spots.solve() gives them: each seen from three places, at the pixels where it is"""
    r = np.random.default_rng(seed); n = len(X); pi = np.repeat(np.arange(n), 3); O = X[pi]+r.normal(0, 1, (3*n, 3))*[1, .3, 1]+[0, 0, 2.5]; z = X[pi]-O; z /= np.linalg.norm(z, axis=1, keepdims=True); x = np.cross([0, -1., 0], z); x /= np.linalg.norm(x, axis=1, keepdims=True); R = np.stack([x, np.cross(z, x), z], 2)
    e = np.zeros(3*n, int); uv = np.stack(project(np, [*LENS, e], np.einsum('nji,nj->ni', R, X[pi]-O)), 1); return dict(X=X, D=D, seen=np.full(n, 3.), pi=pi, uv=uv, O=O, R=R, e=e, err=np.float64(1))
class Add(unittest.TestCase):
    def setUp(s):
        s.d = pathlib.Path(tempfile.mkdtemp()); s.addCleanup(shutil.rmtree, s.d); r = np.random.default_rng(5); s.room = made_up(); p = mock.patch.object(find, 'ROOM', s.d/'room'); p.start(); s.addCleanup(p.stop); (s.d/'room').mkdir(); (s.d/'one').mkdir()
        s.X = s.room[r.permutation(len(s.room))[:900]]; s.D = r.normal(0, 1, (900, 128)).astype('f4'); s.D /= np.linalg.norm(s.D, axis=1, keepdims=True); s.turn, s.shift = 2.1, np.array([3., .02, -1.5])         # new -> saved
        s.write('room', s.room[s.room[:, 2] < 1], details(s.X[:600], s.D[:600], 1)); (s.d/'room/things.json').write_text(json.dumps(dict(scan='first', piano=dict(origin=[1, 2, 3]))))
    def new(s, name, pts, k):
        """a recording in other coordinates"""
        M = landmarks.yawm(s.turn); back = lambda p: (p-s.shift)@M; s.write(name, back(pts), details(back(s.X[k]), s.D[k], 2)); return s.d/name
    def write(s, name, pts, spots): z = np.zeros(len(pts), add.KIND); z['p'] = pts; z['c'] = 90; add.write(s.d/name/'room.ply', z); np.savez(s.d/name/'spots.npz', **spots)
    def files(s): return {f: (s.d/'room'/f).read_bytes() for f in add.FILES}
    def test_more_of_the_room(s):
        before = s.files(); q = add.add(s.new('one', s.room[s.room[:, 2] > -.5], slice(300, 900))); s.assertTrue(q['ok'], q); s.assertEqual(q['by'], 'details'); s.assertLess(q['off_mm'], 25); s.assertGreater(q['new_m2'], 3)
        t = json.loads((s.d/'room/things.json').read_text()); s.assertEqual((t['scan'], t['piano'], t['added'][0]['scan']), ('first', dict(origin=[1, 2, 3]), 'one')); s.assertLess(np.abs(np.array([t['added'][0]['turn'], *t['added'][0]['shift']])-[2.1, *s.shift]).max(), .003)
        m = dict(np.load(s.d/'room/spots.npz')); s.assertEqual(len(m['X']), 900, 'each detail once'); s.assertLess(np.linalg.norm(m['X'][600:]-s.X[600:], axis=1).max(), .02); s.assertLess(m['pi'].max(), 900); s.assertLess(landmarks.reproj(LENS, m['X'][m['pi']], m['O'], m['R'], m['e'], m['uv']).max(), 6)
        p = add.load(s.d/'room/room.ply')['p']; s.assertGreater(p[:, 2].max(), 2.45); s.assertLess(np.abs(p-s.room.mean(0)).max(), 3.1)
        s.assertFalse(add.add(s.d/'one')['ok'], 'not twice'); s.assertTrue(add.undo()['ok']); s.assertEqual(s.files(), before); s.assertFalse(add.undo()['ok'])
    def test_somewhere_else(s):
        """nothing in common, such as only the upper floor: refused, unless Find my room said where it is"""
        before = s.files(); f = s.new('one', s.room+[0, 2.8, 0], slice(600, 900)); q = add.add(f); s.assertFalse(q['ok']); s.assertEqual(s.files(), before); s.assertFalse((s.d/'room/added').exists())
        q = add.add(f, [s.turn, *s.shift]); s.assertTrue(q['ok']); s.assertEqual(q['by'], 'place'); p = add.load(s.d/'room/room.ply')['p']; s.assertAlmostEqual(float(p[:, 1].max()), .6+2.5+2.8, delta=.05)
    def test_keeps_five(s):
        f = s.new('one', s.room, slice(0, 900))
        for k in range(7): shutil.copytree(f, s.d/f'n{k}'); s.assertTrue(add.add(s.d/f'n{k}')['ok'])
        s.assertEqual(len(list((s.d/'room/added').iterdir())), 5)
if __name__ == '__main__': unittest.main()
