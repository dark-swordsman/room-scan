#!/usr/bin/env python3
"""Turn a recording from record.py into a 3D point cloud, on the GPU.
Usage: scan.py scans/<time> [--fps 10] [--scale 4] [--views 3] [--voxel 0.005]"""
import argparse, base64, json, pathlib, re, struct, subprocess as sp, time
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np, cupy as cp
from core import LENS0, W, H, Poses, Tracks, project, ray, summary
ap = argparse.ArgumentParser(); ap.add_argument('dir', type=pathlib.Path)
ap.add_argument('--fps', type=float, default=10); ap.add_argument('--scale', type=int, default=4)
ap.add_argument('--views', type=int, default=3); ap.add_argument('--voxel', type=float, default=.01)
ap.add_argument('--max-frames', type=int, default=0, help='0 = what fits in graphics memory'); ap.add_argument('--far', type=float, default=8, help='metres'); ap.add_argument('--tol', type=float, default=.015, help='how closely frames must agree on a distance'); ap.add_argument('--out', default=''); ap.add_argument('--fit-lens', action='store_true', help='measure the lens again instead of using lens.json'); ap.add_argument('--planes', type=int, default=0, help='distances to test per pixel; 0 = 512/scale'); ap.add_argument('--clock', type=float, help='known clock offset in ms: skips finding details'); ap.add_argument('--channel', choices=('gray', 'red'), default='gray', help='red ignores anything drawn in pure blue'); ap.add_argument('--part', type=float, nargs=2, metavar=('START', 'SECONDS'), help='use only this part of the recording'); ap.add_argument('--tracks-only', action='store_true'); a = ap.parse_args(); T0 = time.time()
say = lambda *m: print(f'[{time.time()-T0:5.1f}s]', *m, flush=True)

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
pt = (rows[:, 0] + rows[:, 1])/1e9; pose = Poses(pt, rows)
say(f'{len(ft)} of {n} video frames over {ft[-1]-ft[0]:.1f}s, {len(rows)} head positions; tracked {rows[:,2].mean():.0%}')

# ---- 2. frames, shrunk by averaging (this is also the denoiser)
if a.part: x = np.flatnonzero((ft >= ft[0]+a.part[0])&(ft < ft[0]+sum(a.part))); first += x[0]; ft = ft[x]
a.max_frames = a.max_frames or min(900, 40*a.scale**2)
if a.scale > 4 and a.clock is None: a.clock = json.loads((pathlib.Path(__file__).parent/'lens.json').read_text())['clock_ms']   # too small to find details
fps = min(a.fps, a.max_frames/(ft[-1]-ft[0]))
if fps < a.fps: say(f'using {fps:.1f} frames a second instead of {a.fps:g}, to stay under {a.max_frames} frames')
want = np.unique(np.searchsorted(ft, np.arange(ft[0], ft[-1], 1/fps)).clip(0, len(ft)-1)); s = a.scale; w, h = W//s, H//s
def either(x): return x[0] if len(x) == 1 else f'({either(x[:len(x)//2])}+{either(x[len(x)//2:])})'
sel = either([f'eq(n,{k+first})' for k in want])   # nested in halves: ffmpeg rejects a flat sum of over 100
buf = sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', a.dir/'video.mp4', '-vf', f"select='{sel}',{'format=gray' if a.channel == 'gray' else 'format=gbrp,extractplanes=r'},split[a][b];[a]crop={w*s}:{h*s}:0:0[x];[b]crop={w*s}:{h*s}:{W}:0[y];[x][y]hstack,scale={2*w}:{h}:flags=area", '-fps_mode', 'passthrough', '-frames:v', str(len(want)), '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
im = np.frombuffer(buf, 'u1').reshape(-1, h, 2*w); im = np.stack([im[:, :, :w], im[:, :, w:]], 1); N = len(im); tt = ft[want[:N]]
say(f'{N} frames at {w}x{h} per eye')
yy, xx = np.mgrid[:h, :w]; U, V = (xx+.5)*s-.5, (yy+.5)*s-.5
good = ((U-W/2)/(W/2*.86))**2 + ((V-H/2-60)/(H/2*.78))**2 < 1

# ---- 3. lens and clock offset, from matched details with the head positions held fixed
lf = pathlib.Path(__file__).parent/'lens.json'
if a.clock is not None: th = np.array([*json.loads(lf.read_text())['lens'], a.clock/1000])
else:
    sift = lambda g: cv2.SIFT_create(2000, contrastThreshold=.012).detectAndCompute(cv2.createCLAHE(3, (8, 8)).apply(cv2.GaussianBlur(g, (0, 0), 2/s)), good.astype('u1')*255)
    step = max(1, round(.2*fps)); starts = np.unique(np.linspace(0, max(0, N-1-3*step), 8).astype(int)); groups = [[g+k*step for k in range(4) if g+k*step < N] for g in starts]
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
    T = Tracks(pose, uv, e_, tt[k_], pi); a.part or T.save(a.dir/'tracks.npz'); 
    if a.tracks_only: raise SystemExit
    th, l = T.solve(json.loads(lf.read_text())['lens'] if lf.exists() and not a.fit_lens else None)
    say(summary(th, l))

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
camt = np.dtype([('m', '<f4', 9), ('t', '<f4', 3), ('eye', '<f4'), ('pad', '<f4'), ('tex', '<u8')]); i0, i1, NP_ = 1/a.far, 1/.28, a.planes or max(24, 512//s)
lens = cp.asarray(th[:5], dtype=cp.float32); rays_c = cp.ascontiguousarray(rays); Gc = G.astype(cp.uint8); Z = cp.zeros((N, h, w), cp.float32)   # Z: distance per pixel, 0 = unknown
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
    Z[ref] = cp.where(ok, 1/bi, 0)
cp.cuda.Stream.null.synchronize(); say(f'depth done: {int((Z > 0).sum())} points')

# ---- 5. keep what several frames agree on: look each point up in nearby frames and compare distances
Oc, Rc = cp.asarray(O[:, 0], dtype=cp.float32), cp.asarray(R[:, 0], dtype=cp.float32); Lc = [float(x) for x in th[:5]]; pts = []
for ref in range(N):
    base = np.linalg.norm(O[:, 0]-O[ref, 0], axis=1); ang = np.degrees(np.arccos(np.clip(R[:, 0, :, 2]@R[ref, 0, :, 2], -1, 1)))
    c = np.flatnonzero((ang < 35) & (base < .8) & (np.arange(N) != ref)); c = c[np.linspace(0, len(c)-1, min(len(c), 16)).astype(int)] if len(c) else c
    v, u = cp.nonzero(Z[ref]); z = Z[ref, v, u]; P = (rays[v, u]*z[:, None])@Rc[ref].T+Oc[ref]
    if len(c) < a.views-1 or not len(P): continue
    ci = cp.asarray(c); q = cp.einsum('nji,npj->npi', Rc[ci], P[None]-Oc[ci][:, None]); x, y = project(cp, [*Lc, 0], q)
    x, y = cp.rint((x+.5)/s-.5).astype(int), cp.rint((y+.5)/s-.5).astype(int); inn = (q[..., 2] > .05)&(x >= 0)&(x < w)&(y >= 0)&(y < h); x, y = x.clip(0, w-1), y.clip(0, h-1)
    other = Z[ci[:, None], y, x]; dist = cp.linalg.norm(q, axis=2); agree = inn&(other > 0)&(cp.abs(other-dist) < a.tol*dist)
    P2 = cp.einsum('npj,nij->npi', rays[y, x]*other[..., None], Rc[ci])+Oc[ci][:, None]; n = agree.sum(0); ok = n >= a.views-1
    pts.append(((P+(P2*agree[..., None]).sum(0))[ok]/(n[ok]+1)[:, None], cp.asarray(im[ref, 0])[v[ok], u[ok]], n[ok]+1.))
P, C, I = (cp.concatenate(x) for x in zip(*pts)); lo = P.min(0); q = cp.floor((P-lo)/a.voxel).astype(cp.int64); dim = q.max(0)+1; key = (q[:, 0]*dim[1]+q[:, 1])*dim[2]+q[:, 2]
u, inv_ = cp.unique(key, return_inverse=True); W_ = cp.bincount(inv_, I); keep = cp.bincount(inv_) >= 2
m = cp.stack([cp.bincount(inv_, P[:, k]*I) for k in range(3)], 1)/W_[:, None]; col = cp.bincount(inv_, C*I)/W_; m, col = m[keep].get(), col[keep].get()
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
