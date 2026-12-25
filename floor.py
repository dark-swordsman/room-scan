#!/usr/bin/env python3
"""Where is the floor in a scan, in the headset's own coordinates (0 = where the headset thinks it is)?
Usage: floor.py scans/<time>...   Also prints the eye height above it during the recording."""
import sys, numpy as np
from scipy.spatial import cKDTree
from match import load, thin
for d in sys.argv[1:]:
    p, _ = thin(load(d+'/room.ply'), .02); _, i = cKDTree(p).query(p, 20, workers=6); e = p[i]-p[i].mean(1, keepdims=True); w, V = np.linalg.eigh(np.einsum('nki,nkj->nij', e, e))
    flat = p[(np.abs(V[:, 1, 0]) > .93)&(w[:, 0] < .2*w[:, 1])]; h, b = np.histogram(flat[:, 1], np.arange(-2, 4, .02)); hs = h+np.roll(h, 1)+np.roll(h, -1); k = np.flatnonzero(hs > .35*hs.max())[0]   # lowest strong level
    y0 = b[k]+.01; f = flat[np.abs(flat[:, 1]-y0) < .06]
    for _ in range(15): X = np.c_[f[:, 0]-f[:, 0].mean(), f[:, 2]-f[:, 2].mean(), np.ones(len(f))]; c = np.linalg.lstsq(X, f[:, 1], rcond=None)[0]; r = f[:, 1]-X@c; f = f[np.abs(r) < max(.02, 2.5*r.std())]
    O = np.load(d+'/cameras.npz')['O'].mean(1); eye = np.median(O[:, 1])-c[2]
    print(f'{d}: floor at {c[2]*100:.1f} cm, tilt {np.degrees(np.arctan(np.hypot(*c[:2]))):.1f} deg, from {len(f)} points; eyes {eye*100:.0f} cm above it')
