#!/usr/bin/env python3
"""Compare the recorder's own result with the after-recording pass, on stored recordings of the same room.
  judge.py details <scan A> <scan B>      do two separate maps put the same detail in the same place?
  judge.py surfaces <scan A> <scan B>     do two separate clouds agree, and how thick are flat parts?
  judge.py find <saved scan> <scan>...    Find my room from 2 second glances: plain, dark, partly covered, furniture moved
  judge.py held <scan>...                 pixels between held-back sightings (10%) and where the map expects them
SCANS=<folder> sets where the recordings are. Copies and intermediate results go to work/ (several GB for long recordings).
All numbers compare recordings with each other. None is an error measured in the real room."""
import pathlib, pickle, sys, time; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from measure import *; import cupy as cp, landmarks as L, refine, surfaces, surface as sf
from after import Correction
cp.get_default_memory_pool().set_limit(size=4500*2**20)
def keep(name, tag, make):
    f = WORK/'maps'/f'{name}-{tag}.pkl'; f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists(): pickle.dump(make(), open(f, 'wb'))
    return pickle.load(open(f, 'rb'))
def now(name): return keep(name, 'now', lambda: spots_of(name).solve())
def refined(name):
    def make(): s = spots_of(name); r, M = refine.refine(s, LENS); return M, Correction(r, s.t)
    return keep(name, 'refined', make)
def details(x, y): print('  now    ', line(cross(now(x), now(y)))); print('  refined', line(cross(refined(x)[0], refined(y)[0])), flush=True)
def pieces(name, fix=None):
    d = sf.points(name); z = load(name); O, t = z['O'][:, 0], z['t']
    def chunks():
        for a in range(0, len(d['P']), 4000000): f = d['F'][a:a+4000000]; p, o = d['P'][a:a+4000000].astype(float), O[f]; p, o = fix(t[f], p, o) if fix else (p, o); yield p, o, d['C'][a:a+4000000]
    return d['cloud'], chunks
def surf(x, y):
    c0, (a, ax), (b, by) = cross(now(x), now(y)), pieces(x), pieces(y); (Mx, fx), (My, fy) = refined(x), refined(y); c1 = cross(Mx, My); W = sf.walls(surfaces.fuse(ax, .03, .12)[0]); at = sf.thin(a, .10); at = at[np.random.default_rng(2).choice(len(at), min(len(at), 4000), replace=False)]
    for nm, A, B, c in (('now', a, b, c0), ('fused', surfaces.fuse(ax)[0], surfaces.fuse(by)[0], c0), ('refined, fused', surfaces.fuse(pieces(x, fx)[1])[0], surfaces.fuse(pieces(y, fy)[1])[0], c1)): B = B@c['R'].T+c['t']; print(f'  {nm:16s}', sf.show(sf.compare(A, B, at))); print('     big walls    ', sf.show(sf.on_walls(A, B, W)), flush=True)
def held(name):
    def mask(S): r = np.random.default_rng(5).random(S.spots.off[-1])[S.idx]; c = np.bincount(S.label)[S.label]; return ~((r < .1)&(c >= 5))
    def off(s): u = s.use.get() < .5; return dict(zip(s.S.idx[u].tolist(), s.off().get()[u]))
    s = spots_of(name); a, b = off(refine.refine(s, LENS, loops=0, use=mask, solve=False)[0]), off(refine.refine(s, LENS, use=mask)[0]); k = sorted(set(a)&set(b)); a, b = (np.array([d[i] for i in k]) for d in (a, b)); print(f'  {name}: {len(k)} held back, median {np.median(a):.2f} -> {np.median(b):.2f} px, within 6 px {(a<6).mean():.0%} -> {(b<6).mean():.0%}', flush=True)
def shuffle(X, seed=4):
    """40% of the 80 cm squares of floor get everything on them pushed 20 to 60 cm"""
    r = np.random.default_rng(seed); k = tuple((np.floor(X[:, [0, 2]]/.8).astype(int)+500).T); on = (r.random((1000, 1000)) < .4)[k]; a = r.uniform(0, 6.28, (1000, 1000))[k]; d = r.uniform(.2, .6, (1000, 1000))[k]*on; Y = X.copy(); Y[:, 0] += d*np.cos(a); Y[:, 2] += d*np.sin(a); return Y
def cover(seed):
    r = np.random.default_rng(seed); m = np.zeros((480, 458), bool)
    while m[60:420, 40:420].mean() < .35: y, x = r.integers(40, 340), r.integers(20, 340); m[y:y+r.integers(60, 160), x:x+r.integers(60, 160)] = True
    return m
def dark(im, k): return np.clip(np.rint(im*.3+np.random.default_rng(k).normal(0, 3, im.shape)), 0, 255).astype('u1')
def find(saved, *others):
    maps = {'now': now(saved), 'refined': refined(saved)[0]}; res = {}
    for q in others:
        z = load(q); n = len(z['t']); full = collect(z, np.arange(n)).solve(); ref = {k: L.locate(A, full, LENS) for k, A in maps.items()}
        if not all(r and L.trusted(r[2]) for r in ref.values()): print('  not found with the whole recording:', q); continue
        for s in np.unique(np.linspace(0, n-20, min(8, max(1, n//20))).astype(int)):
            m = cover(s)
            for how, change in (('plain', None), ('dark', dark), ('35% covered', lambda im, k: np.where(m[None], 0, im).astype('u1'))):
                b = collect(z, np.arange(s, s+20), change).solve()
                for k, A in maps.items():
                    for h, B in ((how, A),)+((('furniture moved', dict(A, X=shuffle(A['X']))),) if how == 'plain' else ()):
                        t = time.time(); r = b and L.locate(B, b, LENS); t = time.time()-t; ok = bool(r) and L.trusted(r[2]); c = np.median(b['X'], 0) if b else np.zeros(3); res.setdefault((h, k), []).append((ok, np.linalg.norm(c@r[0].T+r[1]-c@ref[k][0].T-ref[k][1])*1000 if ok else np.nan, t, q))
    for (h, k), v in sorted(res.items()): e = np.array([x[1] for x in v if x[0]]); print(f"  {h:16s}{k:8s} {len(v)} glances of {len({x[3] for x in v})} recordings: sure {len(e)/len(v):.0%}, sure but over 10 cm off {(e > 100).sum()}, off median {np.median(e):.1f}, 90% {np.percentile(e, 90):.1f} mm, {np.median([x[2] for x in v]):.2f} s", flush=True)
if __name__ == '__main__':
    what, *a = sys.argv[1:]; print(what, *a)
    if what == 'held': [held(x) for x in a]
    else: dict(details=details, surfaces=surf, find=find)[what](*a)
