#!/usr/bin/env python3
"""Flat surfaces in a scan: the floor height in the headset's coordinates (0 = where the headset thinks the
floor is), and how thick and how complete the floor and walls are. Usage: floor.py scans/<time>..."""
import sys, numpy as np
from match import load, thin
rng = np.random.default_rng(0)
def plane(p, up, tol=.04, tries=3000, tilt=5):
    """Biggest plane that is level (up) or upright, by trying random triples"""
    best = (0,); q = p[rng.permutation(len(p))[:15000]]
    for _ in range(tries):
        a = q[rng.integers(len(q), size=3)]; n = np.cross(a[1]-a[0], a[2]-a[0]); l = np.linalg.norm(n)
        if l < .05: continue
        n /= l; s = abs(n[1])
        if (s < np.cos(np.radians(tilt))) if up else (s > np.sin(np.radians(tilt))): continue
        c = (np.abs((q-a[0])@n) < tol).sum()
        if c > best[0]: best = c, n, a[0]
    n, o = best[1:]; near = np.abs((p-o)@n) < .12
    for _ in range(8): f = p[near]; o = f.mean(0); n = np.linalg.eigh((f-o).T@(f-o))[1][:, 0]; r = (p-o)@n; near = np.abs(r) < .06
    return n*np.sign(n[1]) if up else n, o, near
def report(p, n, o, near):
    f = p[near]; r = (f-o)@n; u = np.linalg.svd(n[None])[2][1:]; g = np.unique(np.floor((f-o)@u.T/.1).astype(int), axis=0); lo, hi = np.percentile((f-o)@u.T, [2, 98], axis=0); area = np.prod(hi-lo)
    return f'middle half of points within {np.subtract(*np.percentile(r, [75, 25]))*500:.0f} mm, covers {len(g)*.01:.1f} of {area:.1f} m2, {len(f)} points'
if __name__ == '__main__':
    for d in sys.argv[1:]:
        p, _ = thin(load(d+'/room.ply'), .02); O = np.load(d+'/cameras.npz')['O'].mean(1); low = p[p[:, 1] < np.median(O[:, 1])-1.2]; n, o, near = plane(low, True); c = np.median(O, 0); y = o[1]-(n[0]*(c[0]-o[0])+n[2]*(c[2]-o[2]))/n[1]
        print(f'{d}\n  floor at {y*100:+.1f} cm, tilt {np.degrees(np.arccos(n[1])):.1f} deg, eyes {100*(c[1]-y):.0f} cm above it; {report(low, n, o, near)}'); q = p[p[:, 1] > y+.3]
        for k in range(3): n, o, near = plane(q, False); print(f'  upright {k+1}: {report(q, n, o, near)}'); q = q[~near]
