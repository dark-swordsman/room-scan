#!/usr/bin/env python3
"""After a recording: small corrections to all head positions and details together, so that every detail lands on the
pixels where it was seen (bundle adjustment, on the GPU). The headset's own tracking stays the starting point and is only bent, not replaced."""
import numpy as np, cupy as cp, cupyx, cupyx.scipy.linalg as sl
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from core import project
import landmarks
PIX = 3.                    # full-size pixels a sighting is normally off
STEP = (.0002, .0002)      # metres and radians the correction may change per picture (looser bent whole rooms: separate scans agreed less)
FREE = (.01, .006, .003)    # metres, turn about the vertical, tilt: how far a correction may go in total
def turns(w):
    a = cp.linalg.norm(w, axis=-1)[:, None, None]+1e-12; K = cp.zeros((len(w), 3, 3)); x, y, z = w.T/a[:, 0, 0]; K[:, 0, 1], K[:, 0, 2], K[:, 1, 0], K[:, 1, 2], K[:, 2, 0], K[:, 2, 1] = -z, y, z, -x, -y, x
    return cp.eye(3)+cp.sin(a)*K+(1-cp.cos(a))*(K@K)
def looks(spots, D, to, idx):
    """adds the descriptor of each sighting idx to row `to` of D, picture by picture: all of them at once would take gigabytes"""
    o = np.argsort(idx); i, to = idx[o], to[o]; cut = np.searchsorted(i, spots.off)
    for k, f in enumerate(spots.F): s = slice(cut[k], cut[k+1]); np.add.at(D, to[s], f[1][i[s]-spots.off[k]].astype('f4'))
def same_again(X, D, first, last, gate=.12, ratio=.8, like=.80):
    """details that are the same spot, seen at different times: close together, look alike, never in the same picture"""
    n = len(X); X, D, first, last = cp.asarray(X, cp.float32), cp.asarray(D, cp.float32), cp.asarray(first), cp.asarray(last); best = cp.full(n, -1); val = cp.zeros(n, cp.float32)
    for a in range(0, n, 2000):
        s = slice(a, a+2000); d2 = ((X[s]**2).sum(1)[:, None]+(X**2).sum(1)[None]-2*X[s]@X.T); near = d2 < gate**2; near[cp.arange(len(X[s])), cp.arange(a, a+len(X[s]))] = False
        q = cp.where(near, D[s]@D.T, -1); j = q.argmax(1); v = q[cp.arange(len(j)), j]; q[cp.arange(len(j)), j] = -1; v2 = q.max(1); apart = (first[s] > last[j])|(last[s] < first[j]); ok = apart&(v > like)&((v2 < 0)|(2-2*v < ratio**2*(2-2*v2))); best[s] = cp.where(ok, j, -1); val[s] = v
    b = best.get(); i = np.flatnonzero(b >= 0); i = i[b[b[i]] == i]; return np.c_[i, b[i]]
class Sightings:
    """tracks of the same detail over pictures. cam = 2*picture+eye"""
    def __init__(s, spots, min_seen=3, links=None):
        n = spots.off[-1]; m = np.concatenate(spots.M+([links] if links is not None and len(links) else [])); lab = connected_components(coo_matrix((np.ones(len(m)), m.T), (n, n)), directed=False)[1]
        cam = np.repeat(np.arange(len(spots.F)), np.diff(spots.off)); idx = np.flatnonzero(np.bincount(lab)[lab] >= min_seen); s.label = np.unique(lab[idx], return_inverse=True)[1]; s.idx = idx; s.cam = cam[idx]; s.uv = np.concatenate([f[0] for f in spots.F])[idx]; s.n = s.label.max()+1; s.spots = spots
class Solver:
    def __init__(s, sight, lens, use=None, free=FREE, step=STEP, pix=PIX, group=None):
        """use: which sightings may be used (others are held back for a test)"""
        s.S = sight; s.lens = [float(x) for x in lens]; s.O0, s.R0 = cp.asarray(np.array(sight.spots.O)), cp.asarray(np.array(sight.spots.R)); s.N = len(s.O0); s.c = s.O0.mean(1); s.cam = cp.asarray(sight.cam); s.k, s.e = s.cam//2, s.cam % 2; s.uv = cp.asarray(sight.uv); s.pi = cp.asarray(sight.label); s.n = sight.n
        s.use = cp.ones(len(s.pi)) if use is None else cp.asarray(use, float); s.free, s.step, s.pix = free, step, pix; s.w, s.d = cp.zeros((s.N, 3)), cp.zeros((s.N, 3)); s.seen_at = cp.concatenate([s.c[1:]-s.c[:-1]]); s.keep = s.use.copy(); s.X = s.place(s.keep)
    def cams(s, w=None, d=None):
        w = s.w if w is None else w; d = s.d if d is None else d; E = turns(w); return s.c[:, None]+cp.einsum('nij,nej->nei', E, s.O0-s.c[:, None])+d[:, None], cp.einsum('nij,nejk->neik', E, s.R0)
    def add(s, i, v, n): return cp.stack([cp.bincount(i, x, n) for x in v.reshape(len(v), -1).T], 1).reshape(n, *v.shape[1:])
    def place(s, keep):
        from core import ray
        O, R = s.cams(); D = cp.asarray(np.stack([ray([*s.lens, e], *s.S.uv.T) for e in (0, 1)])); D = cp.where(s.e[:, None] == 0, D[0], D[1]); D = cp.einsum('nij,nj->ni', R[s.k, s.e], D); A = (cp.eye(3)-D[:, :, None]*D[:, None])*keep[:, None, None]
        return cp.linalg.solve(s.add(s.pi, A, s.n)+1e-6*cp.eye(3), s.add(s.pi, cp.einsum('nij,nj->ni', A, O[s.k, s.e]), s.n)[..., None])[..., 0]
    def look(s, w, d, X):
        O, R = s.cams(w, d); return cp.einsum('nji,nj->ni', R[s.k, s.e], X[s.pi]-O[s.k, s.e])
    def pixels(s, p): return cp.stack(project(cp, [*s.lens, s.e], p), 1)
    def prior(s, w, d):
        """list of (row values, index a, index b or None, sigma) for the smoothness and the overall limits"""
        return (d[1:]-d[:-1])/s.sd[:, None], (w[1:]-w[:-1])/s.sw[:, None], d/s.free[0], w/cp.asarray([s.free[2], s.free[1], s.free[2]])
    def cost(s, w, d, X, sc):
        e = s.pixels(s.look(w, d, X))-s.uv; r2 = (e**2).sum(1); return (2*sc**2*(cp.sqrt(1+r2/sc**2)-1)*s.keep).sum()/s.pix**2+sum((x**2).sum() for x in s.prior(w, d)), e, r2
    def round(s, sc, iters=12):
        N, n = s.N, s.n; move = cp.linalg.norm(s.c[1:]-s.c[:-1], axis=1); s.sd = s.step[0]*(1+move/.05); s.sw = s.step[1]*(1+move/.05); lam = 1e-4; c, e, r2 = s.cost(s.w, s.d, s.X, sc)
        o = cp.argsort(s.pi); g = o[s.keep[o] > 0]; pg = s.pi[g]; cnt = cp.bincount(pg, minlength=n); start = cp.concatenate([cp.zeros(1, int), cp.cumsum(cnt)[:-1]])
        for it in range(iters):
            p = s.look(s.w, s.d, s.X); P0 = s.pixels(p); J = cp.stack([(s.pixels(p+1e-5*cp.eye(3)[k])-P0)/1e-5 for k in range(3)], 2); O, R = s.cams(); Jx = cp.einsum('nai,nji->naj', J, R[s.k, s.e]); y = s.X[s.pi]-s.c[s.k]-s.d[s.k]
            Jw = cp.cross(Jx, y[:, None], axis=2); Jw = Jw*1.                    # d/dw = Jx [y]x
            Jc = cp.concatenate([Jw, -Jx], 2); q = s.keep/cp.sqrt(1+r2/sc**2)/s.pix**2
            V = s.add(s.pi, cp.einsum('n,nai,naj->nij', q, Jx, Jx), n); bx = s.add(s.pi, cp.einsum('n,nai,na->ni', q, Jx, e), n); U = s.add(s.k, cp.einsum('n,nai,naj->nij', q, Jc, Jc), N); bc = s.add(s.k, cp.einsum('n,nai,na->ni', q, Jc, e), N); Wm = cp.einsum('n,nai,naj->nij', q, Jc, Jx)
            H = cp.zeros((6*N, 6*N)); i = cp.arange(N); 
            for a, (sig, val) in ((3, (s.sd, s.d)), (0, (s.sw, s.w))):
                u = 1/sig**2; df = (val[1:]-val[:-1])*u[:, None]; bc[1:, a:a+3] += df; bc[:-1, a:a+3] -= df
                for k in range(3): x = 6*i+a+k; H[x[1:], x[1:]] += u; H[x[:-1], x[:-1]] += u; H[x[1:], x[:-1]] -= u; H[x[:-1], x[1:]] -= u
            f = 1/cp.asarray([s.free[2], s.free[1], s.free[2], *[s.free[0]]*3])**2; bc += f*cp.concatenate([s.w, s.d], 1); H[cp.arange(6*N), cp.arange(6*N)] += cp.tile(f, N)
            for a in range(6):
                for b in range(6): H[6*i+a, 6*i+b] += U[:, a, b]
            for _ in range(6):
                Vi = cp.linalg.inv(V+lam*cp.einsum('nii->ni', V)[:, :, None]*cp.eye(3)+1e-3*cp.eye(3)); Y = cp.einsum('nij,njk->nik', Wm, Vi[s.pi]); S_ = H.copy(); S_[cp.arange(6*N), cp.arange(6*N)] *= 1+lam
                # every pair of sightings of the same detail ties two pictures together
                reps = cnt[pg]; ends = cp.cumsum(reps); at = 0; m = len(g)
                while at < m:
                    base = ends[at-1] if at else 0; to = max(int(cp.searchsorted(ends, base+400000, 'right')), at+1); r = reps[at:to]; a_ = cp.asarray(np.repeat(np.arange(at, to), r.get())); off = cp.arange(len(a_))-(ends[a_]-reps[a_]-base); b_ = start[pg[a_]]+off
                    B = -cp.einsum('nij,nkj->nik', Y[g[a_]], Wm[g[b_]]); ka, kb = 6*s.k[g[a_]], 6*s.k[g[b_]]
                    ix = (ka[:, None, None]+cp.arange(6)[None, :, None])*(6*N)+kb[:, None, None]+cp.arange(6)[None, None]; cupyx.scatter_add(S_.ravel(), ix.ravel(), B.ravel()); at = to; del B, ix, a_, b_, off, ka, kb
                rhs = bc-s.add(s.k, cp.einsum('nij,nj->ni', Y, bx[s.pi]), N); del Y; L = cp.linalg.cholesky(S_); del S_; cp.get_default_memory_pool().free_all_blocks(); z = sl.solve_triangular(L, -rhs.ravel(), lower=True); z = sl.solve_triangular(L.T, z, lower=False).reshape(N, 6); del L
                dx = -cp.einsum('nij,nj->ni', Vi, bx+s.add(s.pi, cp.einsum('nij,ni->nj', Wm, z[s.k]), n)); w2 = s.w+z[:, :3]; d2 = s.d+z[:, 3:]; X2 = s.X+dx; c2, e2, q2 = s.cost(w2, d2, X2, sc)
                if c2 < c: break
                lam *= 10
            else: return
            gain = float((c-c2)/c); s.w, s.d, s.X, e, r2, c, lam = w2, d2, X2, e2, q2, c2, max(lam/10, 1e-7)
            if gain < 1e-4: break
    def off(s): return cp.linalg.norm(s.pixels(s.look(s.w, s.d, s.X))-s.uv, axis=1)
    def map(s, min_seen=3):
        """the same form landmarks.Spots.solve gives"""
        spots = s.S.spots; pi, cam, uv = s.S.label, s.S.cam, s.S.uv; err = s.off().get(); keep = err < 6; seen = np.bincount(pi, keep, s.n); O, R = (x.get() for x in s.cams()); Oc, Rc = O[cam//2, cam % 2], R[cam//2, cam % 2]; X = s.X.get(); lo, hi = np.full((s.n, 3), 9e9), np.full((s.n, 3), -9e9); np.minimum.at(lo, pi[keep], Oc[keep]); np.maximum.at(hi, pi[keep], Oc[keep]); base = np.linalg.norm(hi-lo, axis=1); dist = np.linalg.norm(X-(lo+hi)/2, axis=1)
        ok = (seen >= min_seen)&(base > .05)&(dist/np.maximum(base, 1e-6) < 40)&(dist < 8); mp = np.full(s.n, -1); mp[ok] = np.arange(ok.sum()); z = keep&ok[pi]; pj = mp[pi[z]]; D = np.zeros((ok.sum(), 128), 'f4'); looks(spots, D, pj, s.S.idx[z]); D /= np.linalg.norm(D, axis=1, keepdims=True); f_, l_ = np.full(ok.sum(), 1 << 30), np.zeros(ok.sum(), int); np.minimum.at(f_, pj, cam[z]//2); np.maximum.at(l_, pj, cam[z]//2)
        one = np.full(ok.sum(), -1); one[pj] = s.S.idx[z]
        return dict(X=X[ok], D=D, seen=seen[ok], pi=pj, uv=uv[z], O=Oc[z], R=Rc[z], e=cam[z] % 2, err=np.array(np.median(err[z])), first=f_, last=l_, one=one)
def refine(spots, lens, note=lambda *a: None, loops=2, use=None, solve=True, **k):
    """Returns the solver (positions, corrections) and the map. use(sightings) -> which may be used"""
    links = np.zeros((0, 2), int)
    for r in range(loops+1):
        S = Sightings(spots, links=links); s2 = Solver(S, lens, use=use and use(S), **k)
        if r: s2.w, s2.d = s.w, s.d; s2.X = s2.place(s2.keep)
        s = s2
        for lim, sc in ((60 if r else 25, 8), (15, 4), (8, 3)):
            s.keep = s.use*(s.off() < lim); s.X = s.place(s.keep); s.keep = s.use*(s.off() < lim)
            if solve: s.round(sc)
        M = s.map(); note(f"round {r}: {len(M['X'])} details, {len(links)} links, error {M['err']:.2f} px, corrections up to {float(cp.linalg.norm(s.d, axis=1).max())*1000:.0f} mm, {np.degrees(float(cp.linalg.norm(s.w, axis=1).max())):.2f} deg")
        if r < loops: m = same_again(M['X'], M['D'], M['first'], M['last'], gate=.12 if r == 0 else .05); links = np.concatenate([links, M['one'][m]])
    return s, M
