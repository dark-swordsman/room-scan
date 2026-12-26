"""Sharper surfaces after a recording: every measured point votes for how far the space around it is from the surface (TSDF), and the
surface is where the votes change sign. Averages across the many pictures instead of keeping a thick cloud."""
import numpy as np, cupy as cp, cupyx
def fuse(chunks, voxel=.02, reach=.06, least=3., far=6.):
    """chunks: function giving (points, eye position per point, brightness) pieces, called twice. Returns points and brightness"""
    lo, hi = [], []
    for P, *_ in chunks(): lo.append(np.percentile(P, .05, axis=0)); hi.append(np.percentile(P, 99.95, axis=0))
    lo = np.min(lo, 0)-.1; hi = np.max(hi, 0)+.1; mid = (lo+hi)/2; half = np.minimum((hi-lo)/2, [9., 2.5, 9.]); lo, hi = mid-half, mid+half; dim = np.ceil((hi-lo)/voxel).astype(int); size = int(np.prod(dim)); D, Wt = cp.zeros(size, cp.float32), cp.zeros(size, cp.float32); B = cp.zeros(size, cp.float32); L = cp.asarray(lo, cp.float32); dm = cp.asarray(dim); steps = cp.arange(-reach, reach+1e-6, voxel*.7, dtype=cp.float32)
    for P, O, c in chunks():
        P, O, c = (cp.asarray(x, cp.float32) for x in (P, O, c)); r = P-O; z = cp.linalg.norm(r, axis=1); g = z < far; P, r, z, c = P[g], r[g]/z[g][:, None], z[g], c[g]; w0 = 1/cp.maximum(z, .5)**2
        for a in range(0, len(P), 400000):
            s = slice(a, a+400000); q = P[s][:, None]+r[s][:, None]*steps[None, :, None]; i = cp.floor((q-L)/voxel).astype(cp.int32); ok = ((i >= 0)&(i < dm)).all(2); cen = (i+.5)*voxel+L; sd = -((cen-P[s][:, None])*r[s][:, None]).sum(2); key = ((i[..., 0]*dim[1]+i[..., 1])*dim[2]+i[..., 2]); w = cp.broadcast_to(w0[s][:, None], key.shape)[ok]; k = key[ok]
            cupyx.scatter_add(D, k, w*sd[ok]); cupyx.scatter_add(Wt, k, w); cupyx.scatter_add(B, k, w*cp.broadcast_to(c[s][:, None], key.shape)[ok])
    del_ = Wt < least/4; D = cp.where(del_, cp.nan, D/cp.maximum(Wt, 1e-9)).reshape(*dim); B = (B/cp.maximum(Wt, 1e-9)).reshape(*dim); Wt = Wt.reshape(*dim); out, col = [], []
    for ax in range(3):
        a, b = [slice(None)]*3, [slice(None)]*3; a[ax], b[ax] = slice(None, -1), slice(1, None); a, b = tuple(a), tuple(b); u, v = D[a], D[b]; cross = (u*v < 0)&(cp.abs(u-v) < 1.8*voxel)&(cp.abs(u-v) > .3*voxel); i = cp.stack(cp.nonzero(cross), 1); f = u[cross]/(u[cross]-v[cross]); p = (i+.5)*voxel+L; p[:, ax] += f*voxel; out.append(p); col.append((B[a][cross]+B[b][cross])/2)
    P, c = cp.concatenate(out), cp.concatenate(col); k = cp.floor((P-L)/voxel).astype(cp.int64); k = (k[:, 0]*dim[1]+k[:, 1])*dim[2]+k[:, 2]; _, j, n = cp.unique(k, return_inverse=True, return_counts=True); return cp.stack([cp.bincount(j, P[:, a])/n for a in range(3)], 1).get(), (cp.bincount(j, c)/n).get()
