"""Depth from matching pictures, on the GPU. Used by scan.py (whole recordings) and live.py (while looking around)."""
import cupy as cp, numpy as np
from cupy.cuda import texture as tx
from core import W, H, ray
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
camt = np.dtype([('m', '<f4', 9), ('t', '<f4', 3), ('eye', '<f4'), ('pad', '<f4'), ('tex', '<u8')])
def visible(U, V): return ((U-W/2)/(W/2*.86))**2 + ((V-H/2-60)/(H/2*.78))**2 < 1
class Depth:
    """w, h: size of the shrunk picture of one eye; s: how many times it was shrunk"""
    def __init__(d, lens, s, far=8, planes=0):
        d.s, d.w, d.h = s, W//s, H//s; yy, xx = np.mgrid[:d.h, :d.w]; U, V = (xx+.5)*s-.5, (yy+.5)*s-.5; d.good = visible(U, V)
        d.G = cp.asarray(d.good); d.Gc = d.G.astype(cp.uint8); d.rays = cp.ascontiguousarray(cp.asarray(ray([*lens, 0], U, V), dtype=cp.float32)); d.lens = cp.asarray(lens, dtype=cp.float32)
        d.i0, d.i1, d.n = 1/far, 1/.28, planes or max(24, 512//s); d.chan = tx.ChannelFormatDescriptor(32, 0, 0, 0, cp.cuda.runtime.cudaChannelFormatKindFloat)
        d.kern = cp.RawKernel(KERNEL, 'sweep', options=(f'-DRAD={RAD}', f'-DN2={(2*RAD+1)**2}', f'-DROWS={ROWS}', '-DVMIN=.0006f', f'-DW2={W/2}f', f'-DH2={H/2}f'))
    def texture(d, g):
        arr = tx.CUDAarray(d.chan, d.w, d.h); arr.copy_from(g); r = cp.cuda.runtime
        return tx.TextureObject(tx.ResourceDescriptor(r.cudaResourceTypeArray, cuArr=arr), tx.TextureDescriptor([r.cudaAddressModeClamp]*2, r.cudaFilterModeLinear, r.cudaReadModeElementType))
    def sweep(d, g, O, R, src):
        """Distance per pixel (0 = unknown) for picture g (log brightness) seen from O, R; src: (O, R, eye, texture) of the others"""
        w, h = d.w, d.h; cam = np.zeros(len(src), camt)
        for z, (Os, Rs, e, t) in enumerate(src): cam[z] = ((Rs.T@R).ravel(), Rs.T@(O-Os), e, 0, t.ptr)
        camg = cp.asarray(np.frombuffer(cam.tobytes(), 'u1')); bi, bs, vA = (cp.empty((h, w), cp.float32) for _ in range(3))
        for row in range(0, h, ROWS):   # short GPU jobs, so VR is not held up
            d.kern(((w+15)//16, ROWS//8), (16, 8), (d.rays, cp.ascontiguousarray(g), d.Gc, d.lens, camg, np.int32(len(src)), np.int32(w), np.int32(h), np.float32(d.s), np.float32(d.i0), np.float32(d.i1), np.int32(d.n), np.int32(row), bi, bs, vA))
            cp.cuda.Stream.null.synchronize()
        st = (d.i1-d.i0)/(d.n-1); med = cp.sort(cp.stack([cp.roll(bi, (y, x), (0, 1)) for y in (-2, 0, 2) for x in (-2, 0, 2)]), 0)[4]
        return cp.where(d.G&(bs > .7)&(cp.abs(bi-med) < .05*med)&(bi > d.i0+st)&(bi < d.i1-st), 1/bi, 0)
