"""Find mirrors: a mirror shows a flipped copy of the room behind the glass. Only a plane where many details behind it are the exact
mirror image of real details in front of it counts, so doorways and windows (a real room behind them, nothing flipped) are left alone."""
import numpy as np, cupy as cp
# OpenCV SIFT: 4x4 cells (row, column) of 8 directions. Flipping the picture left-right reverses one cell axis and the sense of turning.
_i = np.arange(128).reshape(4, 4, 8); FLIPPED = _i[::-1][:, :, (-np.arange(8)) % 8].ravel()
def flipped_pairs(D, X, ratio=.85, like=.8, table=FLIPPED):
    """(a, b): detail a looks like the mirror image of detail b"""
    D, n = cp.asarray(D, cp.float32), len(D); E = D[:, table]; back, top, J, ok = cp.full(n, -1), cp.full(n, -9, cp.float32), [], []
    for k in range(0, n, 2000):
        s = E[k:k+2000]@D.T; r = cp.arange(len(s)); s[r, r+k] = -1; v, w = s.max(0), s.argmax(0); up = v > top; top = cp.where(up, v, top); back = cp.where(up, w+k, back); j = s.argmax(1); d1 = s[r, j]; s[r, j] = -1; J.append(j); ok.append((d1 > like)&(2-2*d1 < ratio**2*(2-2*s.max(1))))
    J, ok = cp.concatenate(J), cp.concatenate(ok); i = cp.arange(n); ok &= back[J] == i; i, j = i[ok].get(), J[ok].get(); far = np.linalg.norm(X[i]-X[j], axis=1) > .3; return i[far], j[far]
def votes_for(M, a, b, tol, angle, table=None):
    P, Q = M['X'][a], M['X'][b]; v = P-Q; L = np.linalg.norm(v, axis=1); N = v/L[:, None]; mid = (P+Q)/2; k = np.flatnonzero(np.abs(N[:, 1]) < .1)
    if not len(k): return k, np.zeros((0, len(a)), bool), N, mid
    return k, (np.abs(N[k]@N.T) > np.cos(np.radians(angle)))&(np.abs(mid@N[k].T-(mid[k]*N[k]).sum(1)) < tol).T, N, mid
def find(M, tol=.05, angle=3, least=8, over=1.8, wide=.4):
    """M: map from landmarks or refine. Returns the mirrors found: plane (n towards the room, x@n = d on the glass) and the part of it that shows
    reflections. A plane counts when it has at least `least` flipped pairs, clearly more than unflipped look-alikes give by chance in the same map,
    and they are spread out (repeating patterns such as string lights and checked cloth give tight groups)."""
    X = M['X']; n_ = len(X); chance = 0
    same = np.arange(128)
    for table in (same, FLIPPED):
        a, b = flipped_pairs(M['D'], X, table=table); a, b = np.unique(np.c_[np.minimum(a, b), np.maximum(a, b)], axis=0).T if len(a) else (a, b)
        if table is same: k, on, *_ = votes_for(M, a, b, tol, angle); chance = int(on.sum(1).max()) if len(k) else 0
    O = np.zeros((n_, 3)); np.add.at(O, M['pi'], M['O']); O /= np.maximum(np.bincount(M['pi'], minlength=n_), 1)[:, None]; k, on, N, mid = votes_for(M, a, b, tol, angle); left = np.ones(len(a), bool); out = []
    while len(k) and left.any():
        votes = (on&left).sum(1); w = votes.argmax()
        if votes[w] < max(least, over*chance): break
        I = np.flatnonzero(on[w]&left); left[I] = False; n = N[k[w]]; n = (N[I]*np.sign(N[I]@n)[:, None]).mean(0); n[1] = 0; n /= np.linalg.norm(n); d = float(np.median(mid[I]@n))
        if np.median(np.r_[O[a[I]], O[b[I]]]@n) < d: n, d = -n, -d
        ghost = np.where(X[a[I]]@n < d, a[I], b[I]); real = np.where(ghost == a[I], b[I], a[I])
        if min(np.linalg.norm(X[g]-np.median(X[g], 0), axis=1).mean() for g in (ghost, real)) < wide/2 or len(np.unique(np.floor(X[ghost]/.15), axis=0)) < least*.6: continue
        # where the lines of sight to the reflections go through the glass
        m = np.isin(M['pi'], ghost); o, x = M['O'][m], X[M['pi'][m]]; f = (o@n-d)/np.maximum((o-x)@n, 1e-6); ok = (f > 0)&(f < 1); hit = (o+(x-o)*f[:, None])[ok]; side = np.cross([0, 1, 0], n); h = np.stack([hit@side, hit[:, 1]], 1)
        out.append(dict(n=n, d=d, side=side, lo=np.percentile(h, 2, axis=0)-.05, hi=np.percentile(h, 98, axis=0)+.05, pairs=len(I), chance=chance, ghost=ghost))
    return out
CELL = .05
def crossing(m, O, P, xp=np):
    """where the line from O to P goes through the plane: along, height, and whether it does with P at least 5 cm behind"""
    n, side = xp.asarray(m['n']), xp.asarray(m['side']); a, b = O@n-m['d'], P@n-m['d']; f = a/xp.maximum(a-b, 1e-6); H = O+(P-O)*f[..., None]; return H@side, H[..., 1], (a > 0)&(b < -.05), b
def through(m, O, P):
    """True for points P that were seen (from O) through the glass of mirror m"""
    u, v, ok, _ = crossing(m, O, P)
    if 'open' not in m: lo, hi = m['lo'], m['hi']; return ok&(u > lo[0])&(u < hi[0])&(v > lo[1])&(v < hi[1])
    i, j = np.floor((u-m['at'][0])/CELL).astype(int), np.floor((v-m['at'][1])/CELL).astype(int); s = m['open'].shape; ok &= (i >= 0)&(j >= 0)&(i < s[0])&(j < s[1]); r = np.zeros(len(P), bool); r[ok] = m['open'][i[ok], j[ok]]; return r
def grow(m, chunks, most=1., share=.7, least=20):
    """The reflections that were recognised cover only part of the glass. Extend over neighbouring squares of the plane that lines of
    sight also pass through; the frame and the wall around it stop them, so this ends at the edge of the mirror."""
    from scipy.ndimage import label
    mid = (m['lo']+m['hi'])/2; at = mid-most; k = int(2*most/CELL); beyond, met = np.zeros((k, k)), np.zeros((k, k))
    for P, O, *_ in chunks():
        u, v, _, b = crossing(m, O, P); a = O@m['n']-m['d']; i, j = np.floor((u-at[0])/CELL).astype(int), np.floor((v-at[1])/CELL).astype(int); g = (a > .2)&(b < .1)&(i >= 0)&(j >= 0)&(i < k)&(j < k); np.add.at(met, (i[g], j[g]), 1); g &= b < -.15; np.add.at(beyond, (i[g], j[g]), 1)
    c = lambda x, d: np.clip(np.floor((x-at)/CELL).astype(int)+d, 0, k); a, b = c(m['lo'], 0), c(m['hi'], 1); seed = np.zeros((k, k), bool); seed[a[0]:b[0], a[1]:b[1]] = True; ok = ((met >= least)&(beyond > share*met))|seed; lab = label(ok)[0]; m['open'] = np.isin(lab, np.unique(lab[seed])); m['at'] = at; m['m2'] = float(m['open'].sum()*CELL**2); return m
def clean(M, mirrors):
    """the map without details that were mostly seen through a mirror"""
    bad = np.zeros(len(M['X']), bool)
    for m in mirrors: t = through(m, M['O'], M['X'][M['pi']]); bad |= np.bincount(M['pi'], t, len(bad)) > .5*np.bincount(M['pi'], minlength=len(bad))
    mp = np.where(bad, -1, np.cumsum(~bad)-1); z = ~bad[M['pi']]; r = dict(M)
    for k in ('X', 'D', 'seen', 'first', 'last', 'one'):
        if k in M: r[k] = M[k][~bad]
    for k in ('uv', 'O', 'R', 'e'): r[k] = M[k][z]
    r['pi'] = mp[M['pi'][z]]; return r, bad
