#!/usr/bin/env python3
"""Line up a new scan with a saved one, without a starting guess.
Usage: match.py saved/room.ply new/room.ply [--blind N]
--blind N: turn and move the new scan by a random amount N times first; if both recordings share the same
headset coordinates, the printed miss is the real error."""
import argparse, time, numpy as np, cupy as cp
from scipy.spatial import cKDTree
def load(f):
    b = open(f, 'rb').read(); i = b.index(b'end_header\n')+11; return np.frombuffer(b[i:], dtype=[('p', '<f4', 3), ('c', 'u1', 3)])['p'].astype(float)
def thin(p, v):
    k = np.floor(p/v).astype(np.int64); _, i, n = np.unique(k, axis=0, return_inverse=True, return_counts=True); i = i.ravel(); return np.stack([np.bincount(i, p[:, c]) for c in range(3)], 1)/n[:, None], n
def yawm(a): c, s = np.cos(a), np.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
def coarse(A, B, v=.08, steps=120):
    """Count overlapping cells for every turn and every shift at once (FFT); the best count wins"""
    n = np.array([192, 64, 192]); ca, cb = np.median(A, 0), np.median(B, 0); shape = tuple(int(x) for x in n)
    def grid(p):
        k = cp.rint(cp.asarray(p)/v).astype(int)+cp.asarray(n//2); k = k[((k >= 0)&(k < cp.asarray(n))).all(1)]; g = cp.zeros(shape, cp.float32); g[k[:, 0], k[:, 1], k[:, 2]] = 1; return g
    g = grid(A-ca); g = sum(cp.roll(g, d, a)*w for a in range(3) for d, w in ((-1, .5), (1, .5)))/3+g; g = g-g.mean(); FA = cp.fft.rfftn(g); out = []
    for a in np.arange(steps)*2*np.pi/steps:
        gb = grid((B-cb)@yawm(a).T); c = cp.fft.irfftn(FA*cp.conj(cp.fft.rfftn(gb)), shape)/cp.sqrt(gb.sum()); i = int(c.argmax()); k = np.array(np.unravel_index(i, shape)); k = np.where(k > n//2, k-n, k); out.append((float(c.ravel()[i]), a, k*v))
    out.sort(key=lambda x: -x[0]); s, a, t = out[0]
    rival = next(x for x in out if abs((x[1]-a+np.pi) % (2*np.pi)-np.pi) > .3 or np.linalg.norm(x[2]-t) > .5)
    return yawm(a), ca+t-yawm(a)@cb, s/rival[0]
def refine(A, nA, tree, B, R, t):
    """Slide the scans together along the surfaces (point-to-plane ICP); only turning about the vertical and shifting"""
    for lim in [.25]*6+[.12]*8+[.06]*10+[.04]*12:
        q = B@R.T+t; d, j = tree.query(q, distance_upper_bound=lim, workers=6); m = np.isfinite(d); q, a, n = q[m], A[j[m]], nA[j[m]]
        r = ((a-q)*n).sum(1); w = 1/(1+(r/(lim/4))**2); c = q.mean(0); u = q-c; J = np.c_[u[:, 2]*n[:, 0]-u[:, 0]*n[:, 2], n]
        x = np.linalg.solve((J*w[:, None]).T@J+1e-6*np.eye(4), (J*w[:, None]).T@r); D = yawm(x[0]); R, t = D@R, D@(t-c)+c+x[1:]
    return R, t, m.mean(), np.sqrt((w*r*r).sum()/w.sum())
class Saved:
    def __init__(s, p):
        s.c, _ = thin(p, .08); s.p, _ = thin(p, .025); s.tree = cKDTree(s.p); _, i = s.tree.query(s.p, 16, workers=6); e = s.p[i]-s.p[i].mean(1, keepdims=True); w, V = np.linalg.eigh(np.einsum('nki,nkj->nij', e, e)); ok = w[:, 0] < .15*w[:, 1]; s.f, s.n = s.p[ok], V[ok][:, :, 0]; s.tree = cKDTree(s.f)
    def find(s, p):
        c, _ = thin(p, .08); f, _ = thin(p, .025); f = f[np.random.default_rng(0).permutation(len(f))[:25000]]; R, t, sure = coarse(s.c, c); return *refine(s.f, s.n, s.tree, f, R, t), sure
if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('saved'); ap.add_argument('new'); ap.add_argument('--blind', type=int, default=0); a = ap.parse_args()
    A, B = load(a.saved), load(a.new); T = time.time(); S = Saved(A); t1 = time.time()-T; S.find(B); rng = np.random.default_rng(7); mid = np.median(B, 0)
    for k in range(max(1, a.blind)):
        ang = rng.uniform(-np.pi, np.pi) if a.blind else 0; D, sh = yawm(ang), rng.uniform(-2, 2, 3) if a.blind else np.zeros(3)
        T = time.time(); R, t, share, rms, sure = S.find(B@D.T+sh); dt = time.time()-T; Rt, tt = R@D, R@sh+t; miss = Rt@mid+tt-mid; yaw = np.degrees(np.arctan2(Rt[0, 2], Rt[0, 0]))
        print((f'planted {np.degrees(ang):+4.0f} deg, {np.round(sh, 2)} m; ' if a.blind else '')+f'left over: {np.linalg.norm(miss)*1000:.0f} mm {np.round(miss*1000).astype(int).tolist()}, {yaw:+.2f} deg | {share:.0%} of points paired, {rms*1000:.1f} mm apart, best guess {sure:.2f}x the runner-up, {dt:.1f} s')
    print(f'preparing the saved scan took {t1:.1f} s')
