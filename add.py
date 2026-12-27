#!/usr/bin/env python3
"""Adds a recording to the saved room: another floor, or more detail somewhere. The saved coordinates stay, and so does everything that was placed in them.
  add.py scans/<time> [turn x y z]    add it. The recording should show a part of the saved room, or it must be known where it is:
                                      the turn and shift of Find my room in the same run of the app
  add.py undo                         take the last one out again
Before each step the room is kept in room/added/ (private, not in git), the last 5."""
import json, os, pathlib, shutil, sys, time, numpy as np
from scipy.spatial import cKDTree
import find, landmarks
FILES = ('room.ply', 'spots.npz', 'things.json'); KEEP = 5; MOST = 4_000_000
KIND = [('p', '<f4', 3), ('c', 'u1', 3)]
def load(f): b = pathlib.Path(f).read_bytes(); return np.frombuffer(b[b.index(b'end_header\n')+11:], dtype=KIND)
def write(f, z):
    with open(f, 'wb') as o: o.write(f'ply\nformat binary_little_endian 1.0\nelement vertex {len(z)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n'.encode()); o.write(z.tobytes())
def points(a, b, R, t, voxel=.01):
    """both scans in the coordinates of a, one averaged point per cubic centimetre"""
    p = np.concatenate([a['p'].astype(float), b['p'].astype(float)@R.T+t]); c = np.concatenate([a['c'][:, 0], b['c'][:, 0]]).astype(float); i = np.floor(p/voxel).astype(np.int64)+(1 << 20); _, j, n = np.unique((i[:, 0] << 42)|(i[:, 1] << 21)|i[:, 2], return_inverse=True, return_counts=True); j = j.ravel()
    z = np.empty(len(n), KIND); z['p'] = np.stack([np.bincount(j, p[:, k]) for k in range(3)], 1)/n[:, None]; z['c'] = np.rint(np.bincount(j, c)/n)[:, None]
    return z if len(z) <= MOST else z[np.sort(np.random.default_rng(0).permutation(len(z))[:MOST])]
def spots(A, B, R, t):
    """Details of both. One that the saved room has already stays as it is: twice the same would make both look ambiguous"""
    X = B['X']@R.T+t; near = cKDTree(A['X']).query(X, 6, distance_upper_bound=.06, workers=6)[1]; there = near < len(A['X']); D = A['D'][np.where(there, near, 0)]; known = ((np.einsum('nkd,nd->nk', D, B['D']) > .8)&there).any(1)
    new = np.cumsum(~known)-1; o = ~known[B['pi']]
    return dict(X=np.r_[A['X'], X[~known]], D=np.r_[A['D'], B['D'][~known]], seen=np.r_[A['seen'], B['seen'][~known]], pi=np.r_[A['pi'], new[B['pi'][o]]+len(A['X'])], uv=np.r_[A['uv'], B['uv'][o]], O=np.r_[A['O'], B['O'][o]@R.T+t], R=np.r_[A['R'], np.einsum('ij,njk->nik', R, B['R'][o])], e=np.r_[A['e'], B['e'][o]], err=A['err']), int((~known).sum())
def fits(a, b, R, t):
    """How well the surfaces lie on each other where both were measured: median distance in mm, and the area in m2 that is new"""
    from match import thin
    p, n = thin(a['p'].astype(float), .03); q, m = thin(b['p'].astype(float)@R.T+t, .03); q = q[m >= 2]; d = cKDTree(p).query(q, distance_upper_bound=.3, workers=6)[0]; both = d < .1; far = np.unique(np.floor(q[d > .15]/.06).astype(int), axis=0)
    return float(np.median(d[both])*1000) if both.any() else None, float(both.mean()), len(far)*.06**2
def keep():
    d = find.ROOM/'added'; d.mkdir(exist_ok=True); old = sorted(x for x in d.iterdir() if x.is_dir()); new = d/f'{time.time_ns()}'; new.mkdir()
    for f in FILES: shutil.copy2(find.ROOM/f, new/f)
    for x in old[:max(0, len(old)+1-KEEP)]: shutil.rmtree(x)
def add(scan, place=None):
    scan = pathlib.Path(scan); A, B = dict(np.load(find.ROOM/'spots.npz')), dict(np.load(scan/'spots.npz')); lens = json.loads((find.HERE/'lens.json').read_text())['lens']; things = json.loads((find.ROOM/'things.json').read_text())
    if scan.name in (things['scan'], *(x['scan'] for x in things.get('added', []))): return dict(ok=False, why='it is in there already')
    q = landmarks.locate(A, B, lens)
    sure = bool(q) and landmarks.trusted(q[2])
    if not sure and place is None: return dict(ok=False, why='too little of the saved room is in it. Find my room first, or start in a part that is saved', match=q and q[2])
    R, t = q[:2] if sure else (landmarks.yawm(place[0]), np.array(place[1:])); match = q and q[2]; a, b = load(find.ROOM/'room.ply'), load(scan/'room.ply'); off, share, area = fits(a, b, R, t); m, n = spots(A, B, R, t); z = points(a, b, R, t); keep()
    things.setdefault('added', []).append(dict(scan=scan.name, turn=float(np.arctan2(R[0, 2], R[0, 0])), shift=[float(x) for x in t]))
    write(find.ROOM/'room.ply.new', z); np.savez(find.ROOM/'new.spots.npz', **m); (find.ROOM/'things.json.new').write_text(json.dumps(things, indent=1))
    for x, y in (('new.spots.npz', 'spots.npz'), ('room.ply.new', 'room.ply'), ('things.json.new', 'things.json')): os.replace(find.ROOM/x, find.ROOM/y)
    return dict(ok=True, by='details' if sure else 'place', match=match, off_mm=off, overlap=share, new_m2=area, new_details=n, points=len(z))
def undo():
    d = find.ROOM/'added'; old = sorted(x for x in d.iterdir() if x.is_dir()) if d.exists() else []
    if not old: return dict(ok=False, why='nothing was added')
    for f in FILES: os.replace(old[-1]/f, find.ROOM/f)
    os.utime(find.ROOM/'room.ply'); shutil.rmtree(old[-1]); return dict(ok=True)      # a new time: the floor plan has to be worked out again
if __name__ == '__main__':
    print(json.dumps(undo() if sys.argv[1] == 'undo' else add(sys.argv[1], [float(x) for x in sys.argv[2:6]] or None)))
