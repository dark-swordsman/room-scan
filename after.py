#!/usr/bin/env python3
"""The slow, careful pass after a recording: better detail positions for Find my room, thinner surfaces.
Usage: after.py scans/<time> [--out scans/<time>/refined] [--mirrors]
Writes a new folder (room.ply, room-3d.html, spots.npz, after.json) and never touches the original scan or the saved room.
Takes a few minutes for a long recording, up to about 5 GB of graphics memory. Run it when nobody is in VR."""
import argparse, json, pathlib, resource, time
T0 = time.time(); import numpy as np, cupy as cp
import landmarks, live, mirrors, output, recording, refine, surfaces
def details(z, idx):
    s = landmarks.Spots(recording.LENS); landmarks.MASK = landmarks.MASK*z['keep'].astype('u1')
    for k in idx:
        s.add(np.ascontiguousarray(z['im'][k]), z['O'][k], z['R'][k])
        for j in range(max(0, len(s.F)-10), max(0, len(s.F)-8)): s.F[j] = (s.F[j][0], s.F[j][1].astype('f2'))      # no longer compared with new pictures: half the memory
    return s
def measured(z, idx, size=8):
    """every point several pictures agree on: position, picture number, brightness. The same measuring as live.py"""
    sc = live.Scene(recording.LENS, size); sc.hide(z['keep']); sc.merge = lambda *a: None; P, F, C = [], [], []
    for k in idx:
        sc.add(np.ascontiguousarray(z['im'][k]), z['O'][k], z['R'][k])
        if sc.todo: x = sc.todo.pop().get(); P.append(x[:, :3]); C.append(x[:, 3]); F.append(np.full(len(x), k, 'i4'))
    return np.concatenate(P), np.concatenate(F), np.concatenate(C)
class Correction:
    """what the refinement changed in the head positions, for any time in the recording"""
    def __init__(s, solver, t): s.t = t; s.w, s.d, s.c = solver.w.get(), solver.d.get(), solver.c.get()
    def __call__(s, tt, *points):
        w, d, c = (np.stack([np.interp(tt, s.t, x[:, k]) for k in range(3)], 1) for x in (s.w, s.d, s.c)); return [x+np.cross(w, x-c)+np.cross(w, np.cross(w, x-c))/2+d for x in points]
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument('scan', type=pathlib.Path); ap.add_argument('--out', type=pathlib.Path); ap.add_argument('--mirrors', action='store_true', help='experimental: look for mirrors and leave out what was seen in them (one real mirror found so far, only part of its glass)'); a = ap.parse_args()
    cp.get_default_memory_pool().set_limit(size=4500*2**20); out = a.out or a.scan/'refined'
    if out.resolve() in (a.scan.resolve(), (recording.HERE/'room').resolve()): raise SystemExit('Pick another folder: the original stays as it is')
    out.mkdir(parents=True, exist_ok=True); say = lambda *m: print(f'[{time.time()-T0:5.1f}s]', *m, flush=True)
    z = recording.read(a.scan, stack=False); idx = recording.moving(z['O'], z['R']); half = idx[1::2] if len(idx) > 300 else idx; say(f"{len(z['t'])} pictures, {len(idx)} while moving")
    spots = details(z, half); glass = mirrors.find(refine.refine(spots, recording.LENS, loops=0, solve=False)[1]) if a.mirrors else []; solver, M = refine.refine(spots, recording.LENS, say); fix = Correction(solver, z['t'][half]); del solver, spots; cp.get_default_memory_pool().free_all_blocks()
    P, F, C = measured(z, idx); z['im'] = None; say(f'{len(P)} measured points'); cut = [0]
    def chunks(glass=glass):
        cut[0] = 0
        for i in range(0, len(P), 4000000):
            f = F[i:i+4000000]; p, o = fix(z['t'][f], P[i:i+4000000].astype(float), z['O'][f, 0]); b = np.zeros(len(p), bool)
            for m in glass: b |= mirrors.through(m, o, p)
            cut[0] += int(b.sum()); yield p[~b], o[~b], C[i:i+4000000][~b]
    for m in glass: mirrors.grow(m, lambda: chunks([]))
    M, bad = mirrors.clean(M, glass); a.mirrors and say(f"{len(glass)} mirror(s), {int(bad.sum())} details behind them left out"); m, col = surfaces.fuse(chunks)
    m = output.write(out, m, col, z['O'][idx].mean(1), a.scan/'box.txt', f'{len(idx)} frames, refined'); np.savez(out/'spots.npz', **{k: v for k, v in M.items() if k not in ('first', 'last', 'one')})
    r = dict(pictures=len(idx), points=len(m), details=len(M['X']), error_px=float(M['err']), mirrors=[dict(n=g['n'].tolist(), d=g['d'], glass_m2=g['m2'], pairs=g['pairs'], chance=g['chance']) for g in glass], points_behind_glass=cut[0], seconds=time.time()-T0, peak_gb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/2**20, peak_gpu_gb=cp.get_default_memory_pool().total_bytes()/2**30); (out/'after.json').write_text(json.dumps(r, indent=1)); say(json.dumps(r))
if __name__ == '__main__': main()
