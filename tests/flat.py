"""Large flat walls, floor and ceiling. Used by the tests to find walls. Pulling points onto them (snap) was tried and dropped, see docs/DEVLOG.md."""
import numpy as np
from scipy.spatial import cKDTree
def normals(P, r=.2, k=120):
    n = np.zeros((len(P), 3)); T = cKDTree(P)
    for a in range(0, len(P), 20000):
        d, i = T.query(P[a:a+20000], k=k, distance_upper_bound=r, workers=4); ok = np.isfinite(d); c = ok.sum(1); X = np.where(ok[..., None], P[np.minimum(i, len(P)-1)], 0); m = X.sum(1)/np.maximum(c, 1)[:, None]; Y = np.where(ok[..., None], X-m[:, None], 0); w, v = np.linalg.eigh(np.einsum('nki,nkj->nij', Y, Y)); g = (c >= 8)&(w[:, 0] < .35*w[:, 1]); n[a:a+20000][g] = v[g, :, 0]
    return n
def big(P, N, near=.035, turn=25, area=1.5, tries=400, most=25, seed=0):
    """planes that stand upright or lie flat and cover at least `area` m2 (10 cm squares); returns (n, d, points on it)"""
    rng = np.random.default_rng(seed); left = np.abs(N).sum(1) > 0; up = np.abs(N[:, 1]); left &= (up < .26)|(up > .966); out = []
    while len(out) < most and left.sum() > 200:
        I = np.flatnonzero(left); best = (0,)
        for s in rng.choice(I, min(tries, len(I)), replace=False):
            n = N[s].copy(); n = np.array([0, 1., 0]) if abs(n[1]) > .9 else n*[1, 0, 1]; n /= np.linalg.norm(n); on = (np.abs((P[I]-P[s])@n) < near)&(np.abs(N[I]@n) > np.cos(np.radians(turn))); best = max(best, (int(on.sum()), tuple(n), float(P[s]@n)))
        n, d = np.array(best[1]), best[2]
        for _ in range(4):
            on = (np.abs(P[I]@n-d) < near)&(np.abs(N[I]@n) > np.cos(np.radians(turn))); X = P[I[on]]; m = X.mean(0); w, v = np.linalg.eigh((X-m).T@(X-m)); q = v[:, 0]
            if abs(q@n) < .99: break
            n, d = q, float(m@q)
        J = I[on]; side = np.cross(n, [0, 1, 0] if abs(n[1]) < .9 else [1, 0, 0]); uv = np.c_[P[J]@side, P[J]@np.cross(n, side)]; cells = len(np.unique(np.floor(uv/.1), axis=0)); 
        if cells*.01 < area: break
        left[J] = False; out.append((n, d, J))
    return out
def snap(P, near=.04):
    k = np.unique(np.floor(P/.04).astype(np.int64), axis=0, return_index=True)[1]; S = P[k]; pl = [(n, d, k[J]) for n, d, J in big(S, normals(S))]; Q = P.copy()
    for n, d, J in pl:
        T = cKDTree(P[J]); c = np.flatnonzero(np.abs(P@n-d) < near); c = c[T.query(P[c], distance_upper_bound=.12, workers=4)[0] < .12]; Q[c] -= ((P[c]@n)-d)[:, None]*n
    return Q, pl
