#!/usr/bin/env python3
"""Make a stand-in for the headset's live stream from an old recording: draws the blue frame number strip and glow
the way the app does, and writes the log that goes with it. Usage: make.py scans/<time> <outdir> [bitrate]"""
import json, pathlib, struct, subprocess as sp, sys; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import cv2, numpy as np
from core import W, H, FLIP, Poses, ray
from live import AZ, BAR_H, BAR_X, BAR_Y, CELLS, EL, EL0, STEP, code
src, out = map(pathlib.Path, sys.argv[1:3]); rate = sys.argv[3] if len(sys.argv) > 3 else '25M'; out.mkdir(parents=True, exist_ok=True); raw = (src/'video.mp4').read_bytes(); i = raw.find(b'#VV1NSC0PET1ME2#'); n, = struct.unpack('<I', raw[i+28:i+32]); ft = np.array(struct.unpack(f'<{n}Q', raw[i+32:i+32+8*n]))/1e9
lines = [l.rstrip('\n') for l in open(src/'poses.txt')]; P = [l for l in lines if 'scanpose ' in l]; rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()][:17] for l in P]); pt = (rows[:, 0]+rows[:, 1])/1e9; pose = Poses(pt, rows)
fov = [-.785, .70, .73, -.87]; L = json.loads((pathlib.Path(__file__).resolve().parent.parent/'lens.json').read_text())['lens']; w, h = W//4, H//4; yy, xx = np.mgrid[:h, :w]; l, r, u, d = np.tan(fov); eyes = []
for e in (0, 1):
    q = ray([*L, e], (xx+.5)*4-.5, (yy+.5)*4-.5); z = np.maximum(q[..., 2], 1e-3); tl, tr = (l, r) if e == 0 else (-r, -l); nx = (q[..., 0]/z-tl)/(tr-tl)*2-1; ny = (-q[..., 1]/z-u)/(d-u)*2-1; eyes.append((q, nx, ny, (np.abs(nx) < 1)&(np.abs(ny) < 1)))
idx = np.abs(pt[None]-(ft[:, None]+.014)).argmin(1)
enc = sp.Popen(['ffmpeg', '-v', 'error', '-y', '-i', src/'video.mp4', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{2*w}x{h}', '-r', '45', '-i', '-', '-filter_complex', f'[1:v]scale=3664:1920:flags=bilinear,format=gray,split[z][b];[z]geq=lum=0,split[z1][z2];[z1][b][z2]mergeplanes=0x001020:gbrp[o];[0:v]setpts=N/45/TB,format=gbrp[v];[v][o]blend=all_mode=addition:shortest=1,format=yuv420p', '-fps_mode', 'passthrough', '-c:v', 'h264_nvenc', '-preset', 'p1', '-tune', 'ull', '-bf', '0', '-g', '45', '-b:v', rate, '-maxrate', rate, '-bufsize', rate, '-f', 'h264', out/'stream.h264'], stdin=sp.PIPE)
for k in range(n):
    f = np.zeros((h, 2*w), 'u1'); j = idx[k]
    for e, (q, nx, ny, inside) in enumerate(eyes):
        O, R = pose(pt[[j]], e); D = q@R[0].T; az = (np.degrees(np.arctan2(D[..., 0], -D[..., 2]))+180)/(360/AZ); el = (np.degrees(np.arcsin(np.clip(D[..., 1], -1, 1)))-EL0)/STEP
        edge = (np.abs(az-np.rint(az)) < .06)|(np.abs(el-np.rint(el)) < .05); g = np.where((el > 0)&(el < EL), np.where(edge, 90, 40), 0); near = (np.abs(nx) < BAR_X+.05)&(np.abs(ny-BAR_Y) < 2*BAR_H); g = np.where(near, 0, g)
        c = np.floor((nx+BAR_X)/(2*BAR_X)*CELLS).astype(int); on = (np.abs(ny-BAR_Y) < BAR_H)&(c >= 0)&(c < CELLS); v = code(int(j)); g = np.where(on, 100*((v >> (CELLS-1-c.clip(0, CELLS-1))) & 1), g); f[:, e*w:(e+1)*w] = np.where(inside, g, 0)
    enc.stdin.write(f.tobytes())
enc.stdin.close(); enc.wait(); t0 = pt[0]; pre = lines[0].split('I WiVRn')[0]+'I WiVRn : '
with open(out/'log.txt', 'w') as f:      # "<seconds> <line>"
    b = [l for l in lines if 'scanrec start' in l][0].split('scanrec start ')[1].split(); f.write(f'0 {pre}scanfov {" ".join(map(str, fov))}\n0 {pre}scanrec start {b[0]} {b[1]} {b[2]} 10 8 find\n')
    for j, (l, t) in enumerate(zip(P, pt)): f.write(f'{t-t0:.4f} {l} {j}\n')
    f.write(f'{pt[-1]-t0:.4f} {pre}scanrec stop\n')
(out/'info.json').write_text(json.dumps(dict(duration=float(ft[-1]-ft[0]), lead=float(ft[0]-t0))))
