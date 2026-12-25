#!/usr/bin/env python3
"""Make a stand-in for the headset's live stream from an old recording: draws the frame number strip
the way the app does, and some blue paint, and writes the log that goes with it. Usage: make.py scans/<time> <outdir> [bitrate] [find|scan]"""
import json, pathlib, struct, subprocess as sp, sys; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import cv2, numpy as np
from core import W, H, FLIP, Poses, ray
from live import BAR_H, BAR_X, BAR_Y, CELLS, code
src, out = map(pathlib.Path, sys.argv[1:3]); rate = sys.argv[3] if len(sys.argv) > 3 else '25M'; mode = sys.argv[4] if len(sys.argv) > 4 else 'find'; out.mkdir(parents=True, exist_ok=True); raw = (src/'video.mp4').read_bytes(); i = raw.find(b'#VV1NSC0PET1ME2#'); n, = struct.unpack('<I', raw[i+28:i+32]); ft = np.array(struct.unpack(f'<{n}Q', raw[i+32:i+32+8*n]))/1e9
lines = [l.rstrip('\n') for l in open(src/'poses.txt')]; P = [l for l in lines if 'scanpose ' in l]; rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()][:17] for l in P]); pt = (rows[:, 0]+rows[:, 1])/1e9; pose = Poses(pt, rows)
fov = [-.785, .70, .73, -.87]; L = json.loads((pathlib.Path(__file__).resolve().parent.parent/'lens.json').read_text())['lens']; w, h = W//4, H//4; yy, xx = np.mgrid[:h, :w]; l, r, u, d = np.tan(fov); eyes = []
for e in (0, 1):
    q = ray([*L, e], (xx+.5)*4-.5, (yy+.5)*4-.5); z = np.maximum(q[..., 2], 1e-3); tl, tr = (l, r) if e == 0 else (-r, -l); nx = (q[..., 0]/z-tl)/(tr-tl)*2-1; ny = (-q[..., 1]/z-u)/(d-u)*2-1; eyes.append((q, nx, ny, (np.abs(nx) < 1)&(np.abs(ny) < 1)))
idx = np.abs(pt[None]-(ft[:, None]+.014)).argmin(1)
dec = sp.Popen(['ffmpeg', '-v', 'error', '-i', src/'video.mp4', '-vf', f'scale={2*w}:{h}:flags=area,format=gbrp', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], stdout=sp.PIPE)
enc = sp.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gbrp', '-s', f'{2*w}x{h}', '-r', '45', '-i', '-', '-vf', 'scale=3664:1920:flags=bilinear,format=yuv420p', '-c:v', 'h264_nvenc', '-preset', 'p1', '-tune', 'ull', '-bf', '0', '-g', '900', '-b:v', rate, '-maxrate', rate, '-bufsize', rate, '-f', 'h264', out/'stream.h264'], stdin=sp.PIPE)
for k in range(n):
    f = np.frombuffer(dec.stdout.read(6*w*h), 'u1').reshape(3, h, 2*w).copy(); v = code(int(idx[k]))
    for e, (q, nx, ny, inside) in enumerate(eyes):
        part = f[:, :, e*w:(e+1)*w]; paint = inside&(q[..., 0]*(1 if k//60 % 2 else -1) > 0); part[1][paint] = np.minimum(255, part[1][paint].astype(int)+130)
        c = np.floor((nx+BAR_X)/(2*BAR_X)*CELLS).astype(int); near = inside&(np.abs(nx) < BAR_X+.03)&(np.abs(ny-BAR_Y) < .05); on = near&(np.abs(ny-BAR_Y) < BAR_H)&(c >= 0)&(c < CELLS); part[:, near] = 0; part[1][on] = 160*((v >> (CELLS-1-c[on])) & 1)
    enc.stdin.write(f.tobytes())
enc.stdin.close(); enc.wait(); t0 = pt[0]; pre = lines[0].split('I WiVRn')[0]+'I WiVRn : '
with open(out/'log.txt', 'w') as f:      # "<seconds> <line>"
    b = [l for l in lines if 'scanrec start' in l][0].split('scanrec start ')[1].split(); f.write(f'0 {pre}scanfov {" ".join(map(str, fov))}\n0 {pre}scanrec start {b[0]} {b[1]} {b[2] if mode == 'find' else int(float(b[1])+3.6e12)} 10 8 {mode}\n')
    for j, (l, t) in enumerate(zip(P, pt)): f.write(f'{t-t0:.4f} {l} {j}\n')
    f.write(f'{pt[-1]-t0:.4f} {pre}scanrec stop {int(pt[-1]*1e9)}\n')
(out/'info.json').write_text(json.dumps(dict(duration=float(ft[-1]-ft[0]), lead=float(ft[0]-t0))))
