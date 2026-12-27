#!/usr/bin/env python3
"""Find the room by recognising details, the way SLAM systems do: remember what small spots look like and where they
are, then recognise them again. Usage: landmarks.py scans/<saved> scans/<new>...   (offline test)"""
import json, pathlib, struct, subprocess as sp, sys, time, re
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from core import W, H, Poses, project, ray
HERE = pathlib.Path(__file__).resolve().parent; S = 4; w, h = W//S, H//S; cv2.setNumThreads(1)
yy, xx = np.mgrid[:h, :w]; U, V = (xx+.5)*S-.5, (yy+.5)*S-.5; MASK = ((((U-W/2)/(W/2*.86))**2 + ((V-H/2-60)/(H/2*.78))**2 < 1)*255).astype('u1')
POOL = ThreadPoolExecutor(6)
def detect(g, n=1500):
    """spots in one eye's 1/4 size picture: full-size pixels and descriptors (RootSIFT)"""
    k, d = cv2.SIFT_create(n, contrastThreshold=.012).detectAndCompute(cv2.createCLAHE(3, (8, 8)).apply(cv2.GaussianBlur(g, (0, 0), .5)), MASK)
    if d is None: return np.zeros((0, 2)), np.zeros((0, 128), 'f4')
    return (np.array([x.pt for x in k])+.5)*S-.5, np.sqrt(d/np.maximum(d.sum(1, keepdims=True), 1e-9)).astype('f4')
def pairs(a, b, ratio=.8):
    """mutual best matches between two descriptor sets, clearly better than the second best"""
    if len(a) < 2 or len(b) < 2: return np.zeros((0, 2), int)
    if len(a)*len(b) > 2e8: return many_pairs(a, b, ratio)
    s = a@b.T; i = np.arange(len(a)); j = s.argmax(1); d1 = 2-2*s[i, j]; s2 = s.copy(); s2[i, j] = -1; d2 = 2-2*s2.max(1); ok = (s.argmax(0)[j] == i)&(d1 < ratio**2*d2); return np.c_[i[ok], j[ok]]
def many_pairs(a, b, ratio, block=2000):
    """the same for two whole recordings, a part at a time: all at once would need many GB"""
    j = np.zeros(len(a), int); s1, s2 = np.zeros((2, len(a)), 'f4'); best = np.full(len(b), -9, 'f4'); back = np.zeros(len(b), int)
    for k in range(0, len(a), block):
        s = a[k:k+block]@b.T; n = np.arange(len(s)); i = s.argmax(0); v = s[i, np.arange(len(b))]; new = v > best; best[new] = v[new]; back[new] = i[new]+k
        q = s.argmax(1); j[k:k+block] = q; s1[k:k+block] = s[n, q]; s[n, q] = -1; s2[k:k+block] = s.max(1)
    i = np.arange(len(a)); ok = (back[j] == i)&(2-2*s1 < ratio**2*(2-2*s2)); return np.c_[i[ok], j[ok]]
def triangulate(O, D, pi, n, keep):
    A = (np.eye(3)-D[:, :, None]*D[:, None])*keep[:, None, None]; M = np.zeros((n, 3, 3)); b = np.zeros((n, 3)); np.add.at(M, pi, A); np.add.at(b, pi, np.einsum('nij,nj->ni', A, O)); return np.linalg.solve(M+1e-9*np.eye(3), b[..., None])[..., 0]
class Spots:
    """Collects spots picture by picture. solve() places them in 3D"""
    def __init__(s, lens): s.lens, s.F, s.O, s.R, s.M, s.dirs, s.off = lens, [], [], [], [], [], [0]
    def add(s, im, O, R, found=None):
        """im: both eyes at 1/4 size; O, R: position and rotation of each eye"""
        k = len(s.O); s.O.append(O); s.R.append(R)
        for e, f in enumerate(found or POOL.map(detect, im)): s.F.append(f); s.off.append(s.off[-1]+len(f[0])); s.dirs.append(ray([*s.lens, e], *f[0].T)@R[e].T)
        def job(j):
            a, b = j; m = pairs(s.F[a][1], s.F[b][1])
            if not len(m): return m
            t = s.O[b//2][b%2]-s.O[a//2][a%2]; bl = np.linalg.norm(t); da, db = s.dirs[a][m[:, 0]], s.dirs[b][m[:, 1]]
            if bl > .02: n = np.cross(da, t/bl); n /= np.maximum(np.linalg.norm(n, axis=1), .05)[:, None]; m = m[np.abs((n*db).sum(1)) < .012]   # both must see it along lines that meet
            return m+[s.off[a], s.off[b]]
        s.M += [m for m in POOL.map(job, [(2*k, 2*k+1)]+[(2*q+e, 2*k+e) for q in (k-1, k-2, k-4) if q >= 0 for e in (0, 1)]) if len(m)]
    def solve(s, min_seen=3):
        if not s.M: return None
        n = s.off[-1]; m = np.concatenate(s.M); pi = connected_components(coo_matrix((np.ones(len(m)), m.T), (n, n)), directed=False)[1]
        uv = np.concatenate([f[0] for f in s.F]); cam = np.repeat(np.arange(len(s.F)), np.diff(s.off)); e = cam % 2; Oa, Ra = np.array(s.O), np.array(s.R); cnt = np.bincount(pi); idx = np.flatnonzero(cnt[pi] >= min_seen)
        if not len(idx): return None
        ids, pi = np.unique(pi[idx], return_inverse=True); n = len(ids); Oc, Rc, uv, e, dirs = Oa[cam[idx]//2, e[idx]], Ra[cam[idx]//2, e[idx]], uv[idx], e[idx], np.concatenate(s.dirs)[idx]; keep = np.ones(len(pi))
        for lim in (25, 10, 6): X = triangulate(Oc, dirs, pi, n, keep); err = reproj(s.lens, X[pi], Oc, Rc, e, uv); keep = (err < lim)*1.
        g = keep > 0; seen = np.bincount(pi, keep, n); lo, hi = np.full((n, 3), 9e9), np.full((n, 3), -9e9); np.minimum.at(lo, pi[g], Oc[g]); np.maximum.at(hi, pi[g], Oc[g]); base = np.linalg.norm(hi-lo, axis=1); dist = np.linalg.norm(X-(lo+hi)/2, axis=1)
        ok = (seen >= min_seen)&(base > .05)&(dist/np.maximum(base, 1e-6) < 40)&(dist < 8)
        if ok.sum() < 6: return None
        mp = np.full(n, -1); mp[ok] = np.arange(ok.sum()); z = g&ok[pi]; pi = mp[pi[z]]; D = np.zeros((ok.sum(), 128), 'f4'); row = idx[z]; off = np.array(s.off); at = np.searchsorted(row, off); [np.add.at(D, pi[a:b], f[1][row[a:b]-o]) for f, o, a, b in zip(s.F, off, at, at[1:]) if b > a]; D /= np.linalg.norm(D, axis=1, keepdims=True)
        return dict(X=X[ok], D=D, seen=seen[ok], pi=pi, uv=uv[z], O=Oc[z], R=Rc[z], e=e[z], err=np.array(np.median(err[z])))
def build(im, O, R, lens):
    s = Spots(lens); found = list(POOL.map(detect, im.reshape(-1, h, w)))
    for k in range(len(im)): s.add(im[k], O[k], R[k], found[2*k:2*k+2])
    return s.solve()
def trusted(q): return q['agree'] >= 40 and q['agree'] > 1.5*q['rival']
def about(q):
    """How far off the match may be, in m, for what is up to 2 m around the head; None when it is not to be trusted. The spread of
    the fit, times 3: with that, 61 pieces of recordings shown as under 3 cm were at most 3.6 cm off, the others up to 6.3 cm"""
    return 3*q['spread'] if trusted(q) else None
def reproj(lens, X, O, R, e, uv): return np.linalg.norm(np.stack(project(np, [*lens, e], np.einsum('nji,nj->ni', R, X-O)), 1)-uv, axis=1)
def yawm(a): c, s = np.cos(a), np.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
def locate(A, B, lens, tol=.10):
    """Turn and shift (new -> saved) from recognised spots. Returns R, t, quality; None when too little is recognised"""
    m = pairs(B['D'], A['D'], .85)
    if len(m) < 6: return None
    if len(m) > 3000: m = m[np.sort(np.random.default_rng(0).permutation(len(m))[:3000])]        # whole recordings: plenty
    P, Q = B['X'][m[:, 0]], A['X'][m[:, 1]]; rng = np.random.default_rng(0); n = len(m); i, j = rng.integers(n, size=(2, 4000)); dp, dq = P[j]-P[i], Q[j]-Q[i]; lp, lq = np.hypot(dp[:, 0], dp[:, 2]), np.hypot(dq[:, 0], dq[:, 2]); ok = (lp > .3)&(np.abs(lp-lq) < .1)&(np.abs(dp[:, 1]-dq[:, 1]) < .1); i, j, dp, dq = i[ok], j[ok], dp[ok], dq[ok]
    if not len(i): return None
    a = np.arctan2(dq[:, 0], dq[:, 2])-np.arctan2(dp[:, 0], dp[:, 2]); c, s = np.cos(a), np.sin(a); turn = lambda p: np.stack([c[:, None]*p[:, 0]+s[:, None]*p[:, 2], np.broadcast_to(p[:, 1], (len(c), len(p))), -s[:, None]*p[:, 0]+c[:, None]*p[:, 2]], -1)
    TP = turn(P); k = np.arange(len(i)); t = (Q[i]+Q[j]-TP[k, i]-TP[k, j])/2; inl = np.linalg.norm(TP+t[:, None]-Q, axis=2) < tol; votes = inl.sum(1); b = votes.argmax(); a, t = a[b], t[b]; inl = inl[b]
    away = np.abs(np.angle(np.exp(1j*(np.arctan2(s, c)-a)))) > .2; rival = votes[away].max() if away.any() else 0
    # refine: the saved places must land on the pixels where the new pictures show them, and the other way round
    sets = []
    for M, N_, col in ((A, B, 0), (B, A, 1)):
        mp = np.full(len(N_['X']), -1); mp[m[inl, col]] = m[inl, 1-col]; q = mp[N_['pi']]; z = q >= 0; sets.append((M['X'][q[z]], N_['O'][z], N_['R'][z], N_['e'][z], N_['uv'][z]))
    def res(x):
        Rm, tt = yawm(x[0]), x[1:]; r = []
        for d, (X, O, R, e, uv) in enumerate(sets): Y = (X-tt)@Rm if d == 0 else X@Rm.T+tt; r.append(np.stack(project(np, [*lens, e], np.einsum('nji,nj->ni', R, Y-O)), 1)-uv)
        return np.concatenate(r)
    x = np.r_[a, t]
    for sc in (20, 10, 5, 5, 3, 3, 3):
        r = res(x); g = 1/(1+(r**2).sum(1)/sc**2)**2; J = np.stack([(res(x+1e-5*np.eye(4)[k])-r)/1e-5 for k in range(4)], 2); x = x-np.linalg.solve(np.einsum('n,nai,naj->ij', g, J, J)+1e-6*np.eye(4), np.einsum('n,nai,na->i', g, J, r))
    e = np.linalg.norm(res(x), axis=1); return yawm(x[0]), x[1:], dict(matches=n, agree=int(inl.sum()), rival=int(rival), err=float(np.median(e)), spread=spread(res, x, B['O'].mean(0), int(inl.sum())))
def spread(res, x, at, spots):
    """How much the answer could still move with other spots of the same quality, in m, for what is up to 2 m around the head"""
    r = res(x); g = 1/(1+(r**2).sum(1)/9)**2; J = np.stack([(res(x+1e-5*np.eye(4)[k])-r)/1e-5 for k in range(4)], 2); H = np.einsum('n,nai,naj->ij', g, J, J)
    C = np.linalg.pinv(H)*(np.minimum((r**2).sum(1), 900).mean()/2)*len(r)/max(spots, 1); out = []          # every spot counts once, however often it was seen
    for d in ((2, 0), (-2, 0), (0, 2), (0, -2)):
        q = at+np.array([d[0], 0, d[1]]); c, s = np.cos(x[0]), np.sin(x[0]); K = np.c_[[-s*q[0]+c*q[2], 0, -c*q[0]-s*q[2]], np.eye(3)]; out.append(np.sqrt(max(np.trace(K@C@K.T), 0)))
    return float(np.mean(out))
def read(d, fps=10, part=None):
    """pictures and head positions of a recording"""
    d = pathlib.Path(d); raw = (d/'video.mp4').read_bytes(); i = raw.find(b'#VV1NSC0PET1ME2#'); n, = struct.unpack('<I', raw[i+28:i+32]); ft = np.array(struct.unpack(f'<{n}Q', raw[i+32:i+32+8*n]))/1e9; txt = (d/'poses.txt').read_text(); rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()][:17] for l in txt.splitlines() if 'scanpose ' in l]); b = re.search(r'scanrec start \d+ (\d+) (\d+)', txt); t0, t1 = (int(x)/1e9 for x in b.groups())
    if stop := re.search(r'scanrec stop (\d+)', txt): t1 = min(t1, int(stop[1])/1e9)
    if part: t0 += part[0]; t1 = t0+part[1]
    ok = np.flatnonzero((ft > t0+.1)&(ft < t1-.05)); want = ok[np.unique(np.searchsorted(ft[ok], np.arange(ft[ok[0]], ft[ok[-1]], 1/fps)).clip(0, len(ok)-1))]
    def either(x): return x[0] if len(x) == 1 else f'({either(x[:len(x)//2])}+{either(x[len(x)//2:])})'
    buf = sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', d/'video.mp4', '-vf', f"select='{either([f'eq(n,{k})' for k in want])}',format=gray,scale={2*w}:{h}:flags=area", '-fps_mode', 'passthrough', '-frames:v', str(len(want)), '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    im = np.frombuffer(buf, 'u1').reshape(-1, h, 2*w); im = np.stack([im[:, :, :w], im[:, :, w:]], 1); pose = Poses((rows[:, 0]+rows[:, 1])/1e9, rows); O, R = zip(*(pose(ft[want]+.014, e) for e in (0, 1))); return im, np.stack(O, 1), np.stack(R, 1)
if __name__ == '__main__':
    lens = json.loads((HERE/'lens.json').read_text())['lens']; T = time.time(); A = build(*read(sys.argv[1], 5), lens); print(f'saved: {len(A["X"])} spots, error {A["err"]:.1f} px, {time.time()-T:.1f} s'); at = np.array(json.loads((HERE/'room/things.json').read_text())['piano']['origin'])
    rng = np.random.default_rng(3); fake = dict(A, X=A['X'][rng.permutation(len(A['X']))]); show = lambda q: f"{q[2]['agree']}/{q[2]['rival']}{'' if trusted(q[2]) else ' refused'}"
    for d in sys.argv[2:]:
        im, O, R = read(d, 5); T = time.time(); B = build(im, O, R, lens); t1 = time.time(); q = locate(A, B, lens); t2 = time.time(); here = q[0].T@(at-q[1]); print(f'{d}: {len(B["X"])} spots | piano at {np.round(here, 3).tolist()}, yaw {np.degrees(np.arctan2(q[0][0,2], q[0][0,0])):+.2f} | {q[2]} | build {t1-T:.1f}s, find {t2-t1:.2f}s')
        out, bad = [], []
        for a in np.arange(0, len(im)/5-2.9, 2.5):
            s = slice(int(a*5), int(a*5)+15); b = build(im[s], O[s], R[s], lens); q = b and locate(A, b, lens); out.append('none' if not q else f'{np.linalg.norm(q[0]@here+q[1]-at)*1000:.0f}mm({show(q)})'); q = b and locate(fake, b, lens); bad.append('none' if not q else show(q))
        print('   3 s pieces, off from the full one:', ' '.join(out)); print('   same pieces against a scrambled room:', ' '.join(bad))
