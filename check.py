#!/usr/bin/env python3
"""How flat is the biggest flat surface (such as the TV)? Usage: check.py room.ply..."""
import sys, numpy as np
for f in sys.argv[1:]:
    b = open(f, 'rb').read(); i = b.index(b'end_header\n')+11; p = np.frombuffer(b[i:], dtype=[('p', '<f4', 3), ('c', 'u1', 3)])['p'].astype(float); rng = np.random.default_rng(1); q = p[rng.choice(len(p), min(len(p), 20000), replace=False)]; best = (0,)
    for _ in range(600):
        a = q[rng.choice(len(q), 3, replace=False)]; n = np.cross(a[1]-a[0], a[2]-a[0]); l = np.linalg.norm(n)
        if l > 1e-3: n /= l; c = (np.abs((q-a[0])@n) < .01).sum(); best = max(best, (c, tuple(n), tuple(a[0])))
    d = (q-np.array(best[2]))@np.array(best[1]); m = q[np.abs(d) < .03]; e = m-m.mean(0); _, v = np.linalg.eigh(e.T@e); print(f, len(p), f'points; biggest plane {len(m)/len(q):.0%} of them, spread {np.std(e@v[:,0])*1000:.1f} mm, tilt from vertical {np.degrees(np.arcsin(abs(v[1,0]))):.0f} deg')
