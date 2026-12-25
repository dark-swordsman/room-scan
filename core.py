"""Shared by scan.py and lens.py: lens model, head poses, and the fit of lens and clock offset."""
import numpy as np
W, H = 1832, 1920                      # one eye, full size
LENS0 = [1.185, -.011, -.866, -.035, -.064]  # focal, centre x, centre y, two fisheye terms (Quest 2)
FLIP = np.diag([1., -1., -1.])         # OpenXR camera axes -> image axes
def project(xp, L, P):
    """camera space (x right, y down, z forward) -> full-size pixel; eye mirrors the centre offset"""
    f, cx, cy, k1, k2, e = L; r = xp.hypot(P[..., 0], P[..., 1]) + 1e-9; th = xp.arctan2(r, P[..., 2])
    d = 1000*f*th*(1 + k1*th**2 + k2*th**4)/r
    return d*P[..., 0] + W/2 + 100*cx*(1 - 2*e), d*P[..., 1] + H/2 + 100*cy
def ray(L, u, v):
    f, cx, cy, k1, k2, e = L; x = u - W/2 - 100*cx*(1 - 2*e); y = v - H/2 - 100*cy; rd = np.hypot(x, y) + 1e-9; th = rd/1000/f
    for _ in range(25): th = rd/1000/f/(1 + k1*th**2 + k2*th**4)
    return np.stack([np.sin(th)*x/rd, np.sin(th)*y/rd, np.cos(th)], -1)
class Poses:
    def __init__(s, pt, rows): o = np.argsort(pt); s.pt, s.rows = pt[o], rows[o]
    def __call__(s, t, e):
        """eye position and rotation (image axes -> room) at times t"""
        pt, rows = s.pt, s.rows; t = np.clip(t, pt[0], pt[-1]); j = np.clip(np.searchsorted(pt, t), 1, len(pt)-1); w = ((t - pt[j-1])/(pt[j] - pt[j-1]))[:, None]
        P = rows[:, 3+7*e:6+7*e]; Q = rows[:, 6+7*e:10+7*e]; q0, q1 = Q[j-1], Q[j]; q1 = q1*np.sign((q0*q1).sum(1, keepdims=True))
        q = q0*(1-w) + q1*w; x, y, z, c = (q/np.linalg.norm(q, axis=1, keepdims=True)).T
        R = np.stack([1-2*(y*y+z*z), 2*(x*y-z*c), 2*(x*z+y*c), 2*(x*y+z*c), 1-2*(x*x+z*z), 2*(y*z-x*c), 2*(x*z-y*c), 2*(y*z+x*c), 1-2*(x*x+y*y)], -1).reshape(-1, 3, 3)
        return P[j-1]*(1-w) + P[j]*w, R@FLIP
class Tracks:
    """Sightings of details: pixel uv, eye e, frame time t, detail number pi"""
    def __init__(s, pose, uv, e, t, pi): s.pose, s.uv, s.e, s.t, s.pi, s.n = pose, uv, e, t, pi, pi.max()+1
    def cams(s, dt):
        O, R = np.zeros((len(s.pi), 3)), np.zeros((len(s.pi), 3, 3))
        for e in (0, 1): m = s.e == e; O[m], R[m] = s.pose(s.t[m]+dt, e)
        return O, R
    def tri(s, th, keep):
        O, R = s.cams(th[5]); d = np.einsum('nij,nj->ni', R, ray([*th[:5], s.e], *s.uv.T)); A = (np.eye(3)-d[:, :, None]*d[:, None])*keep[:, None, None]
        M = np.zeros((s.n, 3, 3)); b = np.zeros((s.n, 3)); np.add.at(M, s.pi, A); np.add.at(b, s.pi, np.einsum('nij,nj->ni', A, O)); return np.linalg.solve(M+1e-9*np.eye(3), b[..., None])[..., 0]
    def resid(s, th, X, C=None):
        O, R = C or s.cams(th[5]); return np.stack(project(np, [*th[:5], s.e], np.einsum('nji,nj->ni', R, X[s.pi]-O)), 1)-s.uv
    def fit(s, th, scale, iters, keep, free=(1,)*6):
        """Levenberg-Marquardt over lens + clock offset (th) and all detail positions; free picks what may change"""
        pi, n, resid, free = s.pi, s.n, s.resid, np.array(free, float)
        X = s.tri(th, keep); lam = 1e-3; cost = lambda e: (2*scale**2*(np.sqrt(1+(e**2).sum(1)/scale**2)-1)*keep).sum(); e = resid(th, X); c = cost(e)
        for _ in range(iters):
            q = keep/np.sqrt(1+(e**2).sum(1)/scale**2); eps = 1e-5; C = s.cams(th[5])
            J = np.stack([(resid(th+eps*np.eye(6)[k], X)-e)/eps if free[k] else 0*e for k in range(6)], 2); G = np.stack([(resid(th, X+eps*np.eye(3)[k], C)-e)/eps for k in range(3)], 2)
            A = np.einsum('n,nai,naj->ij', q, J, J); g = np.einsum('n,nai,na->i', q, J, e); Vv = np.zeros((n, 3, 3)); np.add.at(Vv, pi, np.einsum('n,nai,naj->nij', q, G, G)); gx = np.zeros((n, 3)); np.add.at(gx, pi, np.einsum('n,nai,na->ni', q, G, e)); Wm = np.zeros((n, 6, 3)); np.add.at(Wm, pi, np.einsum('n,nai,naj->nij', q, J, G))
            for _ in range(7):
                Vi = np.linalg.inv(Vv+lam*np.einsum('nii->ni', Vv)[:, :, None]*np.eye(3)+1e-6*np.eye(3)); Y = Wm@Vi
                d = -np.linalg.solve(A+lam*np.diag(np.diag(A))+1e-6*np.eye(6)-np.einsum('nij,nkj->ik', Y, Wm), g-np.einsum('nij,nj->i', Y, gx))*free; X2 = X-np.einsum('nij,nj->ni', Vi, gx+np.einsum('nij,i->nj', Wm, d)); e2 = resid(th+d, X2); c2 = cost(e2)
                if c2 < c: break
                lam *= 6
            else: break
            stop = (c-c2) < 1e-5*c; th, X, e, c, lam = th+d, X2, e2, c2, max(lam/6, 1e-8)
            if stop: break
        return th, np.linalg.norm(e, axis=1)
    def solve(s, lens=None):
        if lens is not None:           # known lens: only the clock offset is left
            free = (0,)*5+(1,); th, l = s.fit(np.array([*lens, .014]), 8, 25, np.ones(len(s.pi)), free)
        else:
            free = (1,)*6; th, l = min((s.fit(np.array([*LENS0, d]), 8, 25, np.ones(len(s.pi))) for d in (-.05, 0., .05)), key=lambda x: np.median(x[1]))
        for lim, sc in ((20, 4), (10, 2), (6, 2)): th, l = s.fit(th, sc, 25, (l < lim)*1., free)
        return th, l
    def save(s, f): np.savez(f, uv=s.uv, e=s.e, t=s.t, pi=s.pi, pt=s.pose.pt, rows=s.pose.rows)
    @staticmethod
    def load(files):
        """Join several recordings; each is moved to its own stretch of time"""
        z = [np.load(f) for f in files]; at = [1000.*i-x['pt'][0] for i, x in enumerate(z)]; off = np.cumsum([0]+[x['pi'].max()+1 for x in z])
        cat = np.concatenate; pose = Poses(cat([x['pt']+a for x, a in zip(z, at)]), cat([x['rows'] for x in z]))
        return Tracks(pose, cat([x['uv'] for x in z]), cat([x['e'] for x in z]), cat([x['t']+a for x, a in zip(z, at)]), cat([x['pi']+o for x, o in zip(z, off)]))
def summary(th, l): return f'lens {np.round(th[:5],3).tolist()}, clock offset {th[5]*1000:.1f} ms; match error median {np.median(l):.2f}px, {(l<6).mean():.0%} within 6px (full-size pixels)'
