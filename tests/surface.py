"""How well do two finished point clouds of the same room agree, and how thick are their flat parts?"""
import numpy as np, pickle
from frames import LENS, WORK, load
from measure import moving
from scipy.spatial import cKDTree
def points(name, S=8, half=None):
    """every point the live recorder agrees on, with the picture that saw it: P, frame index, brightness, and the recorder's own finished cloud"""
    f = WORK/'points'/f'{name}-{S}{"" if half is None else "ab"[half]}.npz'
    if f.exists(): return dict(np.load(f))
    import live, cupy as cp
    z = load(name); n = len(z['t']); idx = np.arange(n) if half is None else np.arange(n)[:n//2] if half == 0 else np.arange(n)[n//2:]; idx = moving(z, idx); sc = live.Scene(LENS, S); sc.hide(z['keep']); merge = sc.merge; sc.merge = lambda *a: None; P, F, C = [], [], []; hold = []
    for k in idx:
        sc.add(np.ascontiguousarray(z['im'][k]), z['O'][k], z['R'][k])
        if len(sc.tex) > 400: sc.tex[len(sc.tex)-401] = None if False else sc.tex[len(sc.tex)-401]
        if sc.todo: x = sc.todo.pop(); y = x.get(); P.append(y[:, :3]); C.append(y[:, 3]); F.append(np.full(len(y), k, 'i4')); hold.append(x)
        if len(hold) >= 40: sc.todo = hold; merge(); hold = []; sc.todo = []
    sc.todo = hold; merge(); sc.merge = lambda *a: None; m, c = sc.finish(); r = dict(P=np.concatenate(P), F=np.concatenate(F), C=np.concatenate(C), cloud=m, col=c, idx=idx); f.parent.mkdir(exist_ok=True); np.savez(f, **r); return r
def thin(P, v=.02, seed=0):
    """one untouched point per cell: averaging here would hide the thickness"""
    P = P[np.random.default_rng(seed).permutation(len(P))]; return P[np.unique(np.floor(P/v).astype(np.int64), axis=0, return_index=True)[1]]
def planes(T, P, Q, r, k=48, least=10):
    """flat patch of P (tree T) around each Q: middle, normal, thickness, flatness; nan where there are too few points"""
    out = np.full((len(Q), 8), np.nan)
    for a in range(0, len(Q), 20000):
        q = Q[a:a+20000]; d, i = T.query(q, k=k, distance_upper_bound=r, workers=4); ok = np.isfinite(d); n = ok.sum(1); X = np.where(ok[..., None], P[np.minimum(i, len(P)-1)], 0); m = X.sum(1)/np.maximum(n, 1)[:, None]; Y = np.where(ok[..., None], X-m[:, None], 0); w, v = np.linalg.eigh(np.einsum('nki,nkj->nij', Y, Y)/np.maximum(n, 1)[:, None, None]); g = n >= least; out[a:a+20000][g] = np.c_[m, v[:, :, 0], np.sqrt(np.maximum(w[:, 0], 0)), w[:, 0]/np.maximum(w[:, 1], 1e-12)][g]
    return out
def compare(A, B, at, n=30000):
    """A, B: clouds in the same coordinates. at: fixed places where thickness is measured in A.
    miss: distance of A's points from B's local flat patch, mm; found: share of A's points that B has within 5 cm"""
    A, B = thin(A), thin(B); q = A[np.random.default_rng(1).choice(len(A), min(n, len(A)), replace=False)]; T = cKDTree(B); p = planes(T, B, q, .08); miss = np.abs(((q-p[:, :3])*p[:, 3:6]).sum(1)); miss = miss[np.isfinite(miss)&(p[:, 7] < .3)]*1000; found = (T.query(q, workers=4)[0] < .05).mean(); TA = cKDTree(A); t = planes(TA, A, at, .15, k=400, least=30); ok = np.isfinite(t[:, 6]); return dict(miss=np.median(miss), miss90=np.percentile(miss, 90), found=found, thick=np.median(t[ok, 6])*1000, kept=ok.mean(), cells=len(np.unique(np.floor(A/.05).astype(int), axis=0)))
def show(r): return f"miss {r['miss']:5.1f} (90%: {r['miss90']:5.1f}) mm  found {r['found']:.0%}  thickness {r['thick']:5.1f} mm at {r['kept']:.0%} of places  {r['cells']} cells"

def walls(cloud):
    """places on big flat walls, floor or ceiling, taken once from the recorder's own cloud"""
    import flat; P = thin(cloud, .04); return np.concatenate([P[J] for *_, J in flat.big(P, flat.normals(P))])
def on_walls(A, B, W, n=30000):
    """the same miss, only for points of A next to those places"""
    A = thin(A); A = A[cKDTree(W).query(A, distance_upper_bound=.06, workers=4)[0] < .06]; return compare(A, B, W[np.random.default_rng(3).choice(len(W), min(3000, len(W)), replace=False)], n)
