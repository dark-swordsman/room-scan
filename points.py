#!/usr/bin/env python3
"""Check points and hand adjustments, all in the saved room's coordinates. Kept in room/checks.jsonl.
Usage: points.py   prints how far each touched point is from its first touch, and whether the errors have a pattern"""
import json, sys, time, numpy as np
from find import ROOM, yawm
FILE = ROOM/'checks.jsonl'
def to_room(tr, p): return yawm(tr['turn'])@np.asarray(p, float)+np.asarray(tr['shift'])
def rows(): return [json.loads(l) for l in open(FILE)] if FILE.exists() else []
def add(**k):
    ROOM.mkdir(exist_ok=True)
    with open(FILE, 'a') as f: f.write(json.dumps(dict(time=time.strftime('%Y-%m-%d %H:%M:%S'), room=json.loads((ROOM/'things.json').read_text())['scan'], **k))+'\n')
def touch(tr, n, p, scan):
    """Store a touch; returns mm from the first touch of that point, or None if this is the first"""
    room = json.loads((ROOM/'things.json').read_text())['scan']; first = next((r for r in rows() if r.get('point') == n and r['room'] == room), None); q = to_room(tr, p); add(point=n, at=q.tolist(), scan=scan)
    return None if first is None else float(np.linalg.norm(q-first['at'])*1000)
def adjust(tr, v, scan):
    a, b = to_room(tr, v[:3]), to_room(tr, v[4:7]); add(adjust=(b-a).tolist(), turn=float(np.angle(np.exp(1j*(v[7]-v[3])))), scan=scan); return float(np.linalg.norm(b-a)*1000)
def moved(tr, yaw, d):
    """The saved room was moved by hand: turned by yaw, then shifted by d, in the headset's coordinates. Returns the corrected place of the room"""
    turn = tr['turn']-yaw; return dict(turn=float(turn), shift=(np.asarray(tr['shift'])-yawm(turn)@np.asarray(d, float)).tolist())
if __name__ == '__main__':
    R = rows(); P = {}
    for r in R:
        if 'point' in r: P.setdefault((r['room'], r['point']), []).append(r)
    for (room, n), l in sorted(P.items()): print(f'room {room} point {n}:', ', '.join(f"{np.round((np.array(x['at'])-l[0]['at'])*1000).astype(int).tolist()} mm" for x in l[1:]) or 'touched once')
    runs = {}
    for l in P.values():
        for x in l[1:]:
            if x['scan'] != l[0]['scan']: runs.setdefault((x['room'], x['scan'], l[0]['scan']), []).append((l[0]['at'], x['at']))
    for (room, scan, ref), l in runs.items():
        if len(l) < 3: continue
        a, b = (np.array(x) for x in zip(*l)); ma, mb = a.mean(0), b.mean(0); p, q = a-ma, b-mb; ang = np.arctan2((p[:, 2]*q[:, 0]-p[:, 0]*q[:, 2]).sum(), (p[:, 0]*q[:, 0]+p[:, 2]*q[:, 2]).sum()); t = p@yawm(ang).T; k = (t*q).sum()/(t*t).sum(); left = np.linalg.norm(q-k*t, axis=1)
        print(f'{scan} against {ref}, {len(l)} points: shift {np.round((mb-ma)*1000).astype(int).tolist()} mm, turn {np.degrees(ang):+.2f} deg, size {100*(k-1):+.2f}%, left after that {left.mean()*1000:.0f} mm')
    A = np.array([[*r['adjust'], r['turn']] for r in R if 'adjust' in r])
    if len(A): print(f'{len(A)} hand adjustments: average {np.round(A[:, :3].mean(0)*1000).astype(int).tolist()} mm, {np.degrees(A[:, 3].mean()):+.2f} deg; spread {np.round(A[:, :3].std(0)*1000).astype(int).tolist()} mm')
