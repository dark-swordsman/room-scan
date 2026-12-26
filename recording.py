"""A stored recording as plain arrays. Both kinds: video.mp4 (times inside the file) and video.h264 (frame number drawn as a strip)."""
import json, pathlib, re, struct, subprocess as sp
import numpy as np
from core import H, W, Poses
from live import Strip, rows_to_pose, strip_mask
HERE = pathlib.Path(__file__).resolve().parent; h, w = H//4, W//4; LENS = json.loads((HERE/'lens.json').read_text())['lens']
def read(d, fps=10, stack=True):
    """im (n, eye, h, w) red at 1/4 size, t seconds, O (n, eye, 3), R (n, eye, 3, 3), keep: pixels without the number strip.
    stack=False leaves im a list, which needs half the memory while reading"""
    d = pathlib.Path(d); txt = (d/'poses.txt').read_text(); rows = np.array([[float(x) for x in l.split('scanpose ')[1].split()] for l in txt.splitlines() if 'scanpose ' in l]); t0, t1 = (int(x)/1e9 for x in re.search(r'scanrec start \d+ (\d+) (\d+)', txt).groups())
    if stop := re.search(r'scanrec stop (\d+)', txt): t1 = min(t1, int(stop[1])/1e9)
    mp4 = (d/'video.mp4').exists(); src = d/('video.mp4' if mp4 else 'video.h264'); dec = sp.Popen(['ffmpeg', '-nostdin', '-v', 'fatal', '-threads', '4', *([] if mp4 else ['-f', 'h264']), '-i', src, '-vf', f'scale={2*w}:{h}:flags=area,format=gbrp', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], stdout=sp.PIPE)
    if mp4:
        raw = src.read_bytes(); i = raw.find(b'#VV1NSC0PET1ME2#'); n, = struct.unpack('<I', raw[i+28:i+32]); ft = np.array(struct.unpack(f'<{n}Q', raw[i+32:i+32+8*n]))/1e9; pose = Poses((rows[:, 0]+rows[:, 1])/1e9, rows); keep = np.ones((h, w), bool)
    else: fov = [float(x) for x in re.search(r'scanfov (.*)', txt)[1].split()[:4]]; strip = Strip(LENS, fov); keep = strip_mask(LENS, fov); byid = {int(r[17]): r for r in rows}; now = int(rows[0, 17])
    im, T, O, R = [], [], [], []; last = 0; k = -1; unread = 0
    while len(b := dec.stdout.read(6*h*w)) == 6*h*w:
        k += 1; G, B, Rd = np.frombuffer(b, 'u1').reshape(3, h, 2*w)
        if mp4:
            if k >= n: break
            t = ft[k]
        else:
            q = strip.read(B[:, :w], Rd[:, :w])
            if q is None: unread += 1; continue
            c = now+((q-now) % 4096)
            if c not in byid or (T and c-now > 1500): continue
            now = c; t = (byid[c][0]+byid[c][1])/1e9
        if t < t0+.1 or t > t1-.05 or t-last < .93/fps: continue
        if mp4: x = [pose(np.array([t+.014]), e) for e in (0, 1)]; o, r = np.array([y[0][0] for y in x]), np.array([y[1][0] for y in x])
        else: o, r = rows_to_pose(byid[c])
        last = t; im.append(np.stack([Rd[:, :w], Rd[:, w:]])); T.append(t); O.append(o); R.append(r)
    dec.wait(); return dict(im=np.array(im) if stack else im, t=np.array(T), O=np.array(O), R=np.array(R), keep=keep, unread=np.array(unread))
def moving(O, R):
    """as live.py: pictures while holding still add nothing"""
    out = []; lo = lr = None
    for k in range(len(O)):
        o, r = O[k, 0], R[k, 0]
        if lo is not None and np.linalg.norm(o-lo) < .02 and lr[:, 2]@r[:, 2] > np.cos(np.radians(2)): continue
        lo, lr = o, r; out.append(k)
    return np.array(out)
