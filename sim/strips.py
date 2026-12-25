#!/usr/bin/env python3
"""Read the frame numbers back from a live recording, at full care. Usage: strips.py scans/<time>"""
import json, pathlib, subprocess as sp, sys, time; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import numpy as np
from live import Q, Strip, w, h
d = pathlib.Path(sys.argv[1]); txt = open(d/'poses.txt').read(); fov = [float(x) for x in txt.split('scanfov ')[1].split()[:4]]; rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()] for l in txt.splitlines() if 'scanpose ' in l]); s = Strip(json.load(open('lens.json'))['lens'], fov)
p = sp.Popen(['ffmpeg', '-nostdin', '-v', 'error', '-hwaccel', 'cuda', '-f', 'h264', '-i', d/'video.h264', '-vf', f'scale={2*w}:{h}:flags=area,format=gbrp', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], stdout=sp.PIPE); out = []; T = 0
while len(b := p.stdout.read(6*w*h)) == 6*w*h: f = np.frombuffer(b, 'u1').reshape(3, h, 2*w); t = time.time(); out.append(s.read(f[1][:, :w], f[2][:, :w])); T += time.time()-t
print(len(out), 'pictures', sum(x is not None for x in out), 'read;', f'{T/len(out)*1000:.1f} ms each; first read at', next((i for i, x in enumerate(out) if x is not None), None)); print([x for x in out[::12]])
