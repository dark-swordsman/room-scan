#!/usr/bin/env python3
"""Turn a recording from record.py into a 3D point cloud, on the GPU.
Usage: scan.py scans/<time> [--fps 10] [--scale 4] [--views 3] [--voxel 0.005]"""
import argparse, base64, json, pathlib, re, struct, subprocess as sp, time
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np, cupy as cp
W, H = 1832, 1920                      # one eye, full size
LENS0 = [1.185, -.011, -.866, -.035, -.064]  # focal, centre x, centre y, two fisheye terms (Quest 2)
ap = argparse.ArgumentParser(); ap.add_argument('dir', type=pathlib.Path)
ap.add_argument('--fps', type=float, default=10); ap.add_argument('--scale', type=int, default=4)
ap.add_argument('--views', type=int, default=3); ap.add_argument('--voxel', type=float, default=.005)
ap.add_argument('--out', default=''); a = ap.parse_args(); T0 = time.time()
say = lambda *m: print(f'[{time.time()-T0:5.1f}s]', *m, flush=True)

# ---- lens model, works for numpy and cupy
def project(xp, L, P):
    """camera space (x right, y down, z forward) -> full-size pixel; eye mirrors the centre offset"""
    f, cx, cy, k1, k2, e = L; r = xp.hypot(P[..., 0], P[..., 1]) + 1e-9; th = xp.arctan2(r, P[..., 2])
    d = 1000*f*th*(1 + k1*th**2 + k2*th**4)/r
    return d*P[..., 0] + W/2 + 100*cx*(1 - 2*e), d*P[..., 1] + H/2 + 100*cy
def ray(L, u, v):
    f, cx, cy, k1, k2, e = L; x = u - W/2 - 100*cx*(1 - 2*e); y = v - H/2 - 100*cy; rd = np.hypot(x, y) + 1e-9; th = rd/1000/f
    for _ in range(25): th = rd/1000/f/(1 + k1*th**2 + k2*th**4)
    return np.stack([np.sin(th)*x/rd, np.sin(th)*y/rd, np.cos(th)], -1)
FLIP = np.diag([1., -1., -1.])         # OpenXR camera axes -> image axes

# ---- 1. times and head positions, both on the headset's boot clock
raw = (a.dir/'video.mp4').read_bytes(); i = raw.find(b'#VV1NSC0PET1ME2#'); n, = struct.unpack('<I', raw[i+28:i+32])
ft = np.array(struct.unpack(f'<{n}Q', raw[i+32:i+32+8*n]))/1e9
rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()] for l in open(a.dir/'poses.txt') if 'scanpose ' in l])
win = re.search(r'scanrec start \d+ (\d+) (\d+)', (a.dir/'poses.txt').read_text())
if win:                                # Record button: leave out the countdown before and the menu after
    t0, t1 = (int(x)/1e9 for x in win.groups()); inside = np.flatnonzero((ft > t0+.15) & (ft < t1-.1))
    if len(inside) < 20: raise SystemExit(f'Only {len(inside)} video frames fall inside the recording')
    first = inside[0]; ft = ft[inside]
else: first = 0
pt = (rows[:, 0] + rows[:, 1])/1e9; o = np.argsort(pt); pt, rows = pt[o], rows[o]
say(f'{len(ft)} of {n} video frames over {ft[-1]-ft[0]:.1f}s, {len(rows)} head positions; tracked {rows[:,2].mean():.0%}')
def pose(t, e):
    """eye position and rotation (image axes -> room) at times t"""
    t = np.clip(t, pt[0], pt[-1]); j = np.clip(np.searchsorted(pt, t), 1, len(pt)-1); w = ((t - pt[j-1])/(pt[j] - pt[j-1]))[:, None]
    P = rows[:, 3+7*e:6+7*e]; Q = rows[:, 6+7*e:10+7*e]; q0, q1 = Q[j-1], Q[j]; q1 = q1*np.sign((q0*q1).sum(1, keepdims=True))
    q = q0*(1-w) + q1*w; x, y, z, s = (q/np.linalg.norm(q, axis=1, keepdims=True)).T
    R = np.stack([1-2*(y*y+z*z), 2*(x*y-z*s), 2*(x*z+y*s), 2*(x*y+z*s), 1-2*(x*x+z*z), 2*(y*z-x*s), 2*(x*z-y*s), 2*(y*z+x*s), 1-2*(x*x+y*y)], -1).reshape(-1, 3, 3)
    return P[j-1]*(1-w) + P[j]*w, R@FLIP

# ---- 2. frames, shrunk by averaging (this is also the denoiser)
want = np.unique(np.searchsorted(ft, np.arange(ft[0], ft[-1], 1/a.fps)).clip(0, len(ft)-1)); s = a.scale; w, h = W//s, H//s
def either(x): return x[0] if len(x) == 1 else f'({either(x[:len(x)//2])}+{either(x[len(x)//2:])})'
sel = either([f'eq(n,{k+first})' for k in want])   # nested in halves: ffmpeg rejects a flat sum of over 100
buf = sp.run(['ffmpeg', '-v', 'error', '-i', a.dir/'video.mp4', '-vf', f"select='{sel}',format=gray,scale={2*w}:{h}:flags=area", '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
im = np.frombuffer(buf, 'u1').reshape(-1, h, 2*w); im = np.stack([im[:, :, :w], im[:, :, w:]], 1); N = len(im); tt = ft[want[:N]]
say(f'{N} frames at {w}x{h} per eye')
yy, xx = np.mgrid[:h, :w]; U, V = (xx+.5)*s-.5, (yy+.5)*s-.5
good = ((U-W/2)/(W/2*.86))**2 + ((V-H/2-60)/(H/2*.78))**2 < 1

# ---- 3. lens and clock offset, from matched details with the head positions held fixed
sift = lambda g: cv2.SIFT_create(2000, contrastThreshold=.012).detectAndCompute(cv2.createCLAHE(3, (8, 8)).apply(cv2.GaussianBlur(g, (0, 0), 2/s)), good.astype('u1')*255)
step = max(1, round(.2*a.fps)); starts = np.unique(np.linspace(0, max(0, N-1-3*step), 8).astype(int)); groups = [[g+k*step for k in range(4) if g+k*step < N] for g in starts]
need = sorted({k for g in groups for k in g})
with ThreadPoolExecutor(6) as ex: F = dict(zip([(k, e) for k in need for e in (0, 1)], ex.map(sift, [im[k, e] for k in need for e in (0, 1)])))
def match(p, q):
    (ka, da), (kb, db) = F[p], F[q]
    if da is None or db is None or min(len(ka), len(kb)) < 10: return []
    bf = cv2.BFMatcher(); back = {x.queryIdx: x.trainIdx for x in bf.match(db, da)}
    m = [(x.queryIdx, x.trainIdx) for x, y in bf.knnMatch(da, db, k=2) if x.distance < .75*y.distance and back[x.trainIdx] == x.queryIdx]
    if len(m) < 10: return []
    _, ok = cv2.findFundamentalMat(np.array([ka[x].pt for x, _ in m]), np.array([kb[y].pt for _, y in m]), cv2.USAC_MAGSAC, 6/s, .999, 3000)
    return [] if ok is None else [z for z, g in zip(m, ok.ravel()) if g]
par = {}
def find(x):
    while par.setdefault(x, x) != x: x = par[x]
    return x
jobs = [(c, (p, 0), (p, 1)) for c, g in enumerate(groups) for p in g] + [(c, (p, e), (q, e)) for c, g in enumerate(groups) for x, p in enumerate(g) for q in g[x+1:] for e in (0, 1)]
with ThreadPoolExecutor(6) as ex:
    for (c, p, q), m in zip(jobs, ex.map(lambda j: match(*j[1:]), jobs)):
        for x, y in m: par[find((c, *p, x))] = find((c, *q, y))
tr = {}
for x in list(par): tr.setdefault(find(x), []).append(x)
tr = [t for t in tr.values() if len(t) >= 4 and len({x[1:3] for x in t}) == len(t) and len({x[1] for x in t}) > 1]
k_, e_ = (np.array([x[z] for t in tr for x in t]) for z in (1, 2)); uv = np.array([F[x[1], x[2]][0][x[3]].pt for t in tr for x in t])*1.; uv = (uv+.5)*s-.5; pi = np.repeat(np.arange(len(tr)), [len(t) for t in tr]); NP = len(tr)
say(f'{NP} details tracked, {len(pi)} sightings')
def cams(dt):
    O, R = np.zeros((len(pi), 3)), np.zeros((len(pi), 3, 3))
    for e in (0, 1): m = e_ == e; O[m], R[m] = pose(tt[k_[m]]+dt, e)
    return O, R
def tri(th, keep):
    O, R = cams(th[5]); d = np.einsum('nij,nj->ni', R, ray([*th[:5], e_], *uv.T)); A = (np.eye(3)-d[:, :, None]*d[:, None])*keep[:, None, None]
    M = np.zeros((NP, 3, 3)); b = np.zeros((NP, 3)); np.add.at(M, pi, A); np.add.at(b, pi, np.einsum('nij,nj->ni', A, O)); return np.linalg.solve(M+1e-9*np.eye(3), b[..., None])[..., 0]
def resid(th, X):
    O, R = cams(th[5]); p = np.einsum('nji,nj->ni', R, X[pi]-O); return np.stack(project(np, [*th[:5], e_], p), 1)-uv
def fit(th, scale, iters, keep):
    X = tri(th, keep); lam = 1e-3; cost = lambda e: (2*scale**2*(np.sqrt(1+(e**2).sum(1)/scale**2)-1)*keep).sum(); e = resid(th, X); c = cost(e)
    for _ in range(iters):
        q = keep/np.sqrt(1+(e**2).sum(1)/scale**2); eps = 1e-5
        J = np.stack([(resid(th+eps*np.eye(6)[k], X)-e)/eps for k in range(6)], 2); G = np.stack([(resid(th, X+eps*np.eye(3)[k])-e)/eps for k in range(3)], 2)
        A = np.einsum('n,nai,naj->ij', q, J, J); g = np.einsum('n,nai,na->i', q, J, e); Vv = np.zeros((NP, 3, 3)); np.add.at(Vv, pi, np.einsum('n,nai,naj->nij', q, G, G)); gx = np.zeros((NP, 3)); np.add.at(gx, pi, np.einsum('n,nai,na->ni', q, G, e)); Wm = np.zeros((NP, 6, 3)); np.add.at(Wm, pi, np.einsum('n,nai,naj->nij', q, J, G))
        for _ in range(7):
            Vi = np.linalg.inv(Vv+lam*np.einsum('nii->ni', Vv)[:, :, None]*np.eye(3)+1e-6*np.eye(3)); Y = Wm@Vi
            d = -np.linalg.solve(A+lam*np.diag(np.diag(A))+1e-6*np.eye(6)-np.einsum('nij,nkj->ik', Y, Wm), g-np.einsum('nij,nj->i', Y, gx)); X2 = X-np.einsum('nij,nj->ni', Vi, gx+np.einsum('nij,i->nj', Wm, d)); e2 = resid(th+d, X2); c2 = cost(e2)
            if c2 < c: break
            lam *= 6
        else: break
        stop = (c-c2) < 1e-5*c; th, X, e, c, lam = th+d, X2, e2, c2, max(lam/6, 1e-8)
        if stop: break
    return th, np.linalg.norm(e, axis=1)
best = None
for dt0 in (-.05, 0., .05):
    th, l = fit(np.array([*LENS0, dt0]), 8, 25, np.ones(len(pi)))
    if best is None or np.median(l) < np.median(best[1]): best = th, l
th, l = best
for lim, sc in ((20, 4), (10, 2), (6, 2)): th, l = fit(th, sc, 25, (l < lim)*1.)
say(f'lens {np.round(th[:5],3).tolist()}, clock offset {th[5]*1000:.1f} ms; match error median {np.median(l):.2f}px, {(l<6).mean():.0%} within 6px (full-size pixels)')

# ---- 4. depth for every left-eye frame, by testing distances against the other eye and nearby frames
O, R = zip(*(pose(tt+th[5], e) for e in (0, 1))); O, R = np.stack(O, 1), np.stack(R, 1)
g = cp.asarray(im, dtype=cp.float32); g = cp.log1p(g); G = cp.asarray(good); rays = cp.asarray(ray([*th[:5], 0], U, V), dtype=cp.float32)
KERNEL = r"""
struct Cam { float m[9]; float t[3]; float eye; unsigned long long tex; };
__device__ float2 proj(float x, float y, float z, const float* L, float e) {
  float r = sqrtf(x*x+y*y)+1e-9f, th = atan2f(r, z), q = th*th, d = 1000.f*L[0]*th*(1.f+L[3]*q+L[4]*q*q)/r;
  return make_float2(d*x+W2+100.f*L[1]*(1.f-2.f*e), d*y+H2+100.f*L[2]);
}
extern "C" __global__ void sweep(const float* rays, const float* img, const unsigned char* good, const float* L, const Cam* cam, int ns, int w, int h, float s,
    float i0, float i1, int np, int row0, float* outq, float* outs, float* outv) {
  int px = blockIdx.x*blockDim.x+threadIdx.x, py = row0+blockIdx.y*blockDim.y+threadIdx.y;
  if (px >= w || py >= h || py >= row0+ROWS) return;
  int id = py*w+px; outs[id] = -1.f; outq[id] = i0; outv[id] = 0.f;
  if (!good[id] || px < RAD || py < RAD || px >= w-RAD || py >= h-RAD) return;
  float a[N2], ma = 0, va = 0; int n = 0;
  for (int y = -RAD; y <= RAD; y++) for (int x = -RAD; x <= RAD; x++) { a[n] = img[(py+y)*w+px+x]; ma += a[n++]; }
  ma /= N2; for (n = 0; n < N2; n++) { a[n] -= ma; va += a[n]*a[n]; }
  outv[id] = va/N2; if (va/N2 < VMIN) return;
  float step = (i1-i0)/(np-1), bq = i0, bs = -1.f;
  for (int k = 0; k < np+8; k++) {
    float q; if (k < np) q = i0+k*step; else { int r = (k-np)/2; q = bq+((k&1) ? 1.f : -1.f)*step/(2<<r); }
    float D = 1.f/q, sc[8]; int m = 0;
    for (int c = 0; c < ns; c++) {
      const Cam& C = cam[c]; float mb = 0, vb = 0, ab = 0; bool ok = true; n = 0;
      for (int y = -RAD; y <= RAD && ok; y++) for (int x = -RAD; x <= RAD; x++) {
        const float* r = rays+3*((py+y)*w+px+x); float X = r[0]*D, Y = r[1]*D, Z = r[2]*D;
        float zz = C.m[6]*X+C.m[7]*Y+C.m[8]*Z+C.t[2]; if (zz < .05f) { ok = false; break; }
        float2 uv = proj(C.m[0]*X+C.m[1]*Y+C.m[2]*Z+C.t[0], C.m[3]*X+C.m[4]*Y+C.m[5]*Z+C.t[1], zz, L, C.eye);
        float ex = (uv.x-W2)/(W2*.9f), ey = (uv.y-H2-40.f)/(H2*.84f); if (ex*ex+ey*ey > 1.f) { ok = false; break; }
        float b = tex2D<float>((cudaTextureObject_t)C.tex, (uv.x+.5f)/s, (uv.y+.5f)/s); mb += b; vb += b*b; ab += a[n++]*b;
      }
      float v = -1.f; if (ok) { vb -= mb*mb/N2; v = ab/sqrtf(fmaxf(va*vb, 1e-9f)); }
      int z = m++; while (z > 0 && sc[z-1] < v) { sc[z] = sc[z-1]; z--; } sc[z] = v;
    }
    int top = ns > 1 ? max(2, (ns+1)/2) : 1; float v = 0; for (int c = 0; c < top; c++) v += sc[c]; v /= top;
    if (v > bs) { bs = v; if (k < np) bq = q; else bq = q; }
  }
  outq[id] = bq; outs[id] = bs;
}
"""
RAD = 3; ROWS = 128
kern = cp.RawKernel(KERNEL, 'sweep', options=(f'-DRAD={RAD}', f'-DN2={(2*RAD+1)**2}', f'-DROWS={ROWS}', '-DVMIN=.0006f', f'-DW2={W/2}f', f'-DH2={H/2}f'))
from cupy.cuda import texture as tx
chan = tx.ChannelFormatDescriptor(32, 0, 0, 0, cp.cuda.runtime.cudaChannelFormatKindFloat); tex = {}
for k in range(N):
    for e in (0, 1):
        arr = tx.CUDAarray(chan, w, h); arr.copy_from(g[k, e]); A_ = cp.cuda.runtime
        tex[k, e] = tx.TextureObject(tx.ResourceDescriptor(A_.cudaResourceTypeArray, cuArr=arr), tx.TextureDescriptor([A_.cudaAddressModeClamp]*2, A_.cudaFilterModeLinear, A_.cudaReadModeElementType))
camt = np.dtype([('m', '<f4', 9), ('t', '<f4', 3), ('eye', '<f4'), ('pad', '<f4'), ('tex', '<u8')]); i0, i1, NP_ = 1/5, 1/.28, 128
lens = cp.asarray(th[:5], dtype=cp.float32); rays_c = cp.ascontiguousarray(rays); Gc = G.astype(cp.uint8); pts = []
for ref in range(N):
    base = np.linalg.norm(O[:, 0]-O[ref, 0], axis=1); ang = np.degrees(np.arccos(np.clip(R[:, 0, :, 2]@R[ref, 0, :, 2], -1, 1)))
    c = [k for k in np.argsort(np.abs(base-.14)) if .05 < base[k] < .35 and ang[k] < 25][:4]; src = [(ref, 1)]+[(k, 0) for k in c]
    cam = np.zeros(len(src), camt)
    for z, (k, e) in enumerate(src): cam[z] = ((R[k, e].T@R[ref, 0]).ravel(), R[k, e].T@(O[ref, 0]-O[k, e]), e, 0, tex[k, e].ptr)
    camg = cp.asarray(np.frombuffer(cam.tobytes(), 'u1')); bi, bs, vA = (cp.empty((h, w), cp.float32) for _ in range(3))
    for row in range(0, h, ROWS):   # short GPU jobs, so VR is not held up
        kern(((w+15)//16, ROWS//8), (16, 8), (rays_c, cp.ascontiguousarray(g[ref, 0]), Gc, lens, camg, np.int32(len(src)), np.int32(w), np.int32(h), np.float32(s), np.float32(i0), np.float32(i1), np.int32(NP_), np.int32(row), bi, bs, vA))
        cp.cuda.Stream.null.synchronize()
    st = (i1-i0)/(NP_-1); med = cp.sort(cp.stack([cp.roll(bi, (y, x), (0, 1)) for y in (-2, 0, 2) for x in (-2, 0, 2)]), 0)[4]
    ok = G&(bs > .7)&(cp.abs(bi-med) < .05*med)&(bi > i0+st)&(bi < i1-st)
    P = (rays*(1/bi)[..., None])[ok]@cp.asarray(R[ref, 0].T, dtype=cp.float32)+cp.asarray(O[ref, 0], dtype=cp.float32); pts.append((P, cp.asarray(im[ref, 0])[ok], cp.full(len(P), ref)))
P, C, I = (cp.concatenate(x) for x in zip(*pts)); cp.cuda.Stream.null.synchronize(); say(f'depth done: {len(P)} points')

# ---- 5. keep what several frames agree on
lo = P.min(0); q = cp.floor((P-lo)/a.voxel).astype(cp.int64); dim = q.max(0)+1; key = (q[:, 0]*dim[1]+q[:, 1])*dim[2]+q[:, 2]
u, inv_ = cp.unique(key, return_inverse=True); cnt = cp.bincount(inv_); fr = cp.bincount(cp.unique(inv_*4096+I)//4096, minlength=len(u))
m = cp.stack([cp.bincount(inv_, P[:, k]) for k in range(3)], 1)/cnt[:, None]; col = cp.bincount(inv_, C)/cnt; keep = fr >= a.views; m, col = m[keep].get(), col[keep].get()
if len(m) > 900000: z = np.random.default_rng(0).choice(len(m), 900000, replace=False); m, col = m[z], col[z]
col = np.clip(255*(col/255)**.55, 0, 255).astype('u1'); out = a.dir/a.out; out.mkdir(exist_ok=True, parents=True)
with open(out/'room.ply', 'wb') as f:
    f.write(f'ply\nformat binary_little_endian 1.0\nelement vertex {len(m)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n'.encode())
    z = np.empty(len(m), dtype=[('p', '<f4', 3), ('c', 'u1', 3)]); z['p'] = m; z['c'] = col[:, None]; f.write(z.tobytes())
mid = np.median(m, 0); keys = []
if (a.dir/'box.txt').exists():
    v = [float(x) for x in re.findall(r'-?\d+\.\d+(?:e-?\d+)?', (a.dir/'box.txt').read_text().split('saved:')[1])]; c_, y_, w_, d_ = np.array(v[:3]), v[3], v[4], v[5]; X_, Z_ = np.array([np.cos(y_), 0, -np.sin(y_)]), np.array([np.sin(y_), 0, np.cos(y_)])
    keys = [(c_+X_*w_/2*i-Z_*d_*j-mid).round(4).tolist() for i, j in ((-1, 0), (1, 0), (1, 1), (-1, 1), (-1, 0))]
b = lambda x: base64.b64encode(x.tobytes()).decode(); sc = min(8000, 32000/np.abs(m-mid).max())
html = (pathlib.Path(__file__).parent/'viewer.html').read_text().replace('8000', f'{sc:.3f}')
for k, v in {'@TITLE@': f'Room scan: {N} frames, {len(m):,} points', '@POS@': b(((m-mid)*sc).astype('<i2')), '@COL@': b(col), '@KEYS@': json.dumps(keys), '@CAMS@': json.dumps((O.mean(1)-mid).round(4).tolist())}.items(): html = html.replace(k, v)
(out/'room-3d.html').write_text(html); np.savez(out/'cameras.npz', O=O, R=R, lens=th, t=tt)
say(f'{len(m)} points kept, size {np.round(np.ptp(np.percentile(m,[2,98],axis=0),axis=0),2).tolist()} m -> {out/"room-3d.html"}')
