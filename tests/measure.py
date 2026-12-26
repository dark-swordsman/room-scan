"""The fixed accuracy measures. All of them compare recordings with each other; none is a distance measured in the real room."""
import numpy as np, pickle, sys
from frames import LENS, WORK, load
import landmarks
from landmarks import Spots, yawm
def pairs(a, b, ratio=.8):
    """as landmarks.pairs, on the graphics card in pieces: two whole maps at once would need over 30 GB"""
    import cupy as cp
    if len(a) < 2 or len(b) < 2: return np.zeros((0, 2), int)
    A, B = cp.asarray(a, cp.float32), cp.asarray(b, cp.float32); j, ok, back, top = [], [], cp.full(len(b), -1), cp.full(len(b), -9, cp.float32)
    for k in range(0, len(a), 2000):
        s = A[k:k+2000]@B.T; r = cp.arange(len(s)); v, w = s.max(0), s.argmax(0); up = v > top; top = cp.where(up, v, top); back = cp.where(up, w+k, back); q = s.argmax(1); d1 = 2-2*s[r, q]; s[r, q] = -1; j.append(q); ok.append(d1 < ratio**2*(2-2*s.max(1)))
    j, ok = cp.concatenate(j), cp.concatenate(ok); i = cp.arange(len(a)); ok &= back[j] == i; return np.c_[i[ok].get(), j[ok].get()]
def locate(A, B):
    old = landmarks.pairs; landmarks.pairs = pairs
    try: return landmarks.locate(A, B, LENS)
    finally: landmarks.pairs = old
def moving(z, idx):
    """as live.py: pictures while holding still add nothing"""
    out = []; lo = lr = None
    for k in idx:
        O, R = z['O'][k, 0], z['R'][k, 0]
        if lo is not None and np.linalg.norm(O-lo) < .02 and lr[:, 2]@R[:, 2] > np.cos(np.radians(2)): continue
        lo, lr = O, R; out.append(k)
    return np.array(out)
def collect(z, idx, change=None):
    """the live recorder's details, from pictures idx. change(eye pictures, k) may darken or hide parts"""
    old = landmarks.MASK; landmarks.MASK = old*z['keep'].astype('u1'); s = Spots(LENS)
    try:
        for k in idx: im = np.ascontiguousarray(z['im'][k]); s.add(change(im, k) if change else im, z['O'][k], z['R'][k])
    finally: landmarks.MASK = old
    s.t = z['t'][idx]; return s
def spots_of(name, half=None):
    f = WORK/'spots'/f'{name}{"" if half is None else "ab"[half]}.pkl'
    if f.exists(): return pickle.load(open(f, 'rb'))
    z = load(name); n = len(z['t']); idx = np.arange(n) if half is None else np.arange(n)[:n//2] if half == 0 else np.arange(n)[n//2:]
    idx = moving(z, idx); long = len(z['t']) > 500; idx = idx[1::2] if long else idx; s = collect(z, idx); s.idx = idx; f.parent.mkdir(exist_ok=True); pickle.dump(s, open(f, 'wb')); return s
def fit3(P, Q, x0=None, sc=.05, iters=60):
    """robust turn about the vertical and shift, P -> Q"""
    if x0 is None: R, t = np.eye(3), np.zeros(3)
    else: R, t = x0
    for _ in range(iters):
        d = np.linalg.norm(P@R.T+t-Q, axis=1); w = 1/(1+(d/sc)**2)**2; cp, cq = (w@P)/w.sum(), (w@Q)/w.sum(); p, q = P-cp, Q-cq
        a = np.arctan2((w*(q[:, 0]*p[:, 2]-q[:, 2]*p[:, 0])).sum(), (w*(q[:, 0]*p[:, 0]+q[:, 2]*p[:, 2])).sum()); R = yawm(a); t = cq-R@cp
    return R, t
def spread(M):
    """how far apart (degrees) the places are that a detail was seen from: below about 10 its distance is a guess"""
    n = len(M['X']); lo, hi = np.full((n, 3), 9e9), np.full((n, 3), -9e9); np.minimum.at(lo, M['pi'], M['O']); np.maximum.at(hi, M['pi'], M['O']); return np.degrees(2*np.arctan2(np.linalg.norm(hi-lo, axis=1)/2, np.linalg.norm(M['X']-(lo+hi)/2, axis=1)))
def cross(A, B, gate=.3, angle=10):
    """Do two maps of the same room agree after one rigid move? Distances between the same detail in both (mm)"""
    q = locate(A, B)
    if not q or not landmarks.trusted(q[2]): return None
    m = pairs(B['D'], A['D'], .8); m = m[(spread(B)[m[:, 0]] > angle)&(spread(A)[m[:, 1]] > angle)]; P, Q = B['X'][m[:, 0]], A['X'][m[:, 1]]; near = np.linalg.norm(P@q[0].T+q[1]-Q, axis=1) < gate; P, Q = P[near], Q[near]; R, t = fit3(P, Q, q[:2]); d = np.linalg.norm(P@R.T+t-Q, axis=1)*1000
    return dict(n=len(d), median=np.median(d), p75=np.percentile(d, 75), p90=np.percentile(d, 90), in10=(d < 10).mean(), in20=(d < 20).mean(), R=R, t=t, P=P, Q=Q, d=d)
def line(c): return 'no match' if c is None else f"{c['n']:5d} pairs  median {c['median']:5.1f}  p75 {c['p75']:5.1f}  p90 {c['p90']:6.1f} mm  <10mm {c['in10']:.0%}  <20mm {c['in20']:.0%}  turn {np.degrees(np.arctan2(c['R'][0,2], c['R'][0,0])):+.2f}"
