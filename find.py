#!/usr/bin/env python3
"""The saved room, and where things in it are right now.
  find.py save scans/<time> [box.txt]   make this scan the saved room; the box must be from the same app session
  find.py scans/<time>                  find that scan in the saved room; prints the box in today's coordinates
The saved room is in room/ (private, not in git). The previous one is kept in room/old/."""
import json, pathlib, re, shutil, sys, time, numpy as np
from match import Saved, load, yawm
HERE = pathlib.Path(__file__).resolve().parent; ROOM = HERE/'room'
def read_box(f):
    v = [float(x) for x in re.findall(r'-?\d+\.\d+(?:e-?\d+)?', f.read_text().split('saved:')[1])]; return dict(origin=v[:3], yaw=v[3], width=v[4], depth=v[5])
def save(scan, box=None):
    scan = pathlib.Path(scan); box = pathlib.Path(box) if box else scan/'box.txt'; things = {'scan': scan.name, 'piano': read_box(box) if box.exists() else None}
    if (ROOM/'room.ply').exists():
        (ROOM/'old').mkdir(exist_ok=True)
        for x in ('room.ply', 'things.json', 'spots.npz'):
            if (ROOM/x).exists(): shutil.copy(ROOM/x, ROOM/'old'/x)
        shutil.rmtree(ROOM/'added', ignore_errors=True)      # the steps of add.py belong to the room that is replaced
    import landmarks; spots = dict(np.load(scan/'spots.npz')) if (scan/'spots.npz').exists() else landmarks.build(*landmarks.read(scan, 5), json.loads((HERE/'lens.json').read_text())['lens'])
    ROOM.mkdir(exist_ok=True); shutil.copy(scan/'room.ply', ROOM/'room.ply'); np.savez(ROOM/'spots.npz', **spots); (ROOM/'things.json').write_text(json.dumps(things, indent=1))
def locate(S, p, at, tries=4):
    """Match from several random turns. Returns the turn and shift (new -> saved) and how much to trust them; at: the place that matters"""
    rng = np.random.default_rng(1); out = []
    for k in range(tries):
        D, sh = yawm(rng.uniform(-np.pi, np.pi)), rng.uniform(-1, 1, 3); R, t, share, rms, sure = S.find(p@D.T+sh); R, t = R@D, R@sh+t; out.append((R, t, share, sure))
    a = np.array([np.arctan2(R[0, 2], R[0, 0]) for R, *_ in out]); a0 = np.angle(np.exp(1j*a).mean()); R = yawm(a0); mid = p.mean(0); t = np.median([Q@mid+u for Q, u, *_ in out], 0)-R@mid
    here = R.T@(at-t); spread = max(np.linalg.norm(Q@here+u-at) for Q, u, *_ in out)
    return R, t, dict(spread_mm=spread*1000, share=float(np.mean([o[2] for o in out])), sure=float(np.mean([o[3] for o in out])))
def find(scan):
    T = json.loads((ROOM/'things.json').read_text()); b = T['piano']; S = Saved(load(ROOM/'room.ply')); at = np.array(b['origin'] if b else [0., 0, 0]); R, t, q = locate(S, load(str(scan)+'/room.ply'), at); turn = np.arctan2(R[0, 2], R[0, 0])
    q['moved_m'] = float(np.linalg.norm(R.T@(at-t)-at)); q['turn_deg'] = float(np.degrees(turn))
    if b: q['piano'] = dict(origin=(R.T@(at-t)).tolist(), yaw=float((b['yaw']-turn+np.pi) % (2*np.pi)-np.pi), width=b['width'], depth=b['depth'])
    q['ok'] = q['spread_mm'] < 60 and q['sure'] > 1.3   # 1.3: in tests, everything above it was within 35 mm
    return q
if __name__ == '__main__':
    if sys.argv[1] == 'save': save(*sys.argv[2:])
    else: print(json.dumps(find(sys.argv[1])))
