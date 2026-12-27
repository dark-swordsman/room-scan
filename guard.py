#!/usr/bin/env python3
"""Works out where things are in the saved room, for the warnings in the headset: dots on surfaces, an outline of the floor plan,
and suggestions for boundaries. All in coordinates of the saved room. A help for moving around, not a safety system.
  guard.py serve <adb serial>    send it to the app once, then stop. Started by recorder.py
  guard.py picture <file.png>    the floor plan, to look at (shows the home: keep it private)
What it sends, on port 47601: one line of json, then dots (3 numbers each), then lines (6 numbers each), as 16 bit whole numbers in mm."""
import json, os, pathlib, socket, subprocess as sp, sys
import cv2, numpy as np
from match import load, thin
HERE = pathlib.Path(__file__).resolve().parent; ROOM = HERE/'room'; PORT = 47601; VERSION = 1
STEP = .04                                          # of the floor plan
MAX_DOTS, MAX_LINES, MAX_SUGGESTIONS = 40_000, 8_000, 24            # the same limits as in client/room_guard.h

def levels(p):
    """height of the floor and of the ceiling: the lowest and the highest level that covers a lot of the floor plan"""
    k = np.unique(np.floor(p/[.1, .03, .1]).astype(int), axis=0); y, n = np.unique(k[:, 1], return_counts=True); full = np.zeros(y.max()-y.min()+3, int); full[y-y.min()+1] = n; wide = np.convolve(full, [1, 1, 1], 'same'); area = len(np.unique(k[:, [0, 2]], axis=0))
    big = np.nonzero(wide > max(.12*area, .35*wide.max()))[0]; at = lambda i: (max(range(max(i-2, 0), min(i+3, len(wide))), key=lambda j: full[j])+y.min()-1+.5)*.03
    low = at(big[0]) if len(big) else float(np.percentile(p[:, 1], 1)); high = at(big[-1]) if len(big) else 0
    return float(low), float(high) if high-low > 1.8 else None         # None: the ceiling was not recorded
def storeys(p, floor, ceiling):
    """(floor, ceiling) of each storey, from below. An upper floor is a level with things standing on it, at least 2 m above the one below"""
    q = np.unique(np.floor(p/[.1, .03, .1]).astype(int), axis=0); area = len(np.unique(q[:, [0, 2]], axis=0)); y0 = q[:, 1].min(); full = np.convolve(np.bincount(q[:, 1]-y0), [1, 1, 1], 'same'); out = []; low = floor
    flat = np.array([n > .05*area and n > 2.5*np.median(full[max(i-15, 0):i+16]) for i, n in enumerate(full)])         # walls alone cover some of every height
    while True:
        up = None
        for i in range(max(int((low+2)/.03)-y0, 0), len(full)):
            if not flat[i] or full[i] < full[max(i-3, 0):i+4].max(): continue
            y = (i+y0+.5)*.03; on = np.unique(q[np.abs(q[:, 1]-i-y0) <= 1][:, [0, 2]]//2, axis=0); h = (q[:, 1]+.5)*.03-y; over = np.unique(np.c_[q[:, [0, 2]]//2, np.floor(h/.3).astype(int)][(h > .3)&(h < 1.8)], axis=0)
            c, n = np.unique(over[:, :2], axis=0, return_counts=True); tall = c[n >= 4]                      # walls and such, 1.2 m and more of them
            reach = {tuple(x) for x in tall}; m = sum(any((a+i_, b+j) in reach for i_ in (-1, 0, 1) for j in (-1, 0, 1)) for a, b in on)
            if m >= 25: up = y if up is None or y-up < .7 else up                # the ceiling below also has them above it: the floor is the higher one
        if up is None and not out: return [(low, ceiling)]
        k = [i for i in range(max(int((low+1.8)/.03)-y0, 0), min(int((up-.06)/.03)-y0 if up else len(full), len(full))) if flat[i]]
        if up is None: return out+[(low, float((max(k, key=lambda i: full[i])+y0+.5)*.03) if k else None)]
        out.append((low, float((max(k, key=lambda i: full[i])+y0+.5)*.03) if k else up-.05)); low = float(up)
def runs(b):
    """first and last+1 of each run of True"""
    d = np.diff(np.r_[0, b.astype(int), 0]); return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]))
def walls(q, tall):
    """long straight upright surfaces: ends (x, z) and how high. q: points above the floor, tall: height above the floor that a wall must reach"""
    out = []; left = q.copy(); rng = np.random.default_rng(0)
    for _ in range(14):
        if len(left) < 200: break
        # The heading of a wall shows as a sharp peak when all points are projected across it
        best = (0,)
        for a in np.arange(0, np.pi, np.radians(1.5)):
            d = left[:, 0]*np.cos(a)+left[:, 2]*np.sin(a); h = np.bincount(np.floor((d-d.min())/.05).astype(int)); i = h.argmax()
            if h[i] > best[0]: best = h[i], a, d.min()+(i+.5)*.05
        _, a, c = best; d = left[:, 0]*np.cos(a)+left[:, 2]*np.sin(a)
        for lim in (.08, .06, .05):                 # straighten it
            m = np.abs(d-c) < lim; g = left[m][:, [0, 2]]
            if len(g) < 50: break
            o = g.mean(0); w, V = np.linalg.eigh(np.cov((g-o).T)); n = V[:, 0]; a, c = np.arctan2(n[1], n[0]), o@n; d = left[:, 0]*np.cos(a)+left[:, 2]*np.sin(a)
        near = np.abs(d-c) < .07; w = left[near]; along = -w[:, 0]*np.sin(a)+w[:, 2]*np.cos(a); s0 = along.min(); i = np.floor((along-s0)/.1).astype(int); cells = np.zeros((i.max()+1, 40), bool); cells[i, np.clip((w[:, 1]/.1).astype(int), 0, 39)] = True
        up = (cells.sum(1) >= 5)&(np.where(cells.any(1), 39-cells[:, ::-1].argmax(1), 0)*.1 > tall); up = np.convolve(np.r_[False, False, False, up, False, False, False], np.ones(7), 'valid') > 2             # small gaps don't end a wall
        got = [(b, e) for b, e in runs(up) if e-b >= 8]
        for b, e in got:
            ends = [np.array([np.cos(a), np.sin(a)])*c+np.array([-np.sin(a), np.cos(a)])*(s0+x*.1) for x in (b, e)]; h = w[(i >= b)&(i < e), 1]; out.append((*ends, float(np.percentile(h, 98))))
        used = near.copy(); used[near] = [any(b <= x < e for b, e in got) for x in i] if got else True; left = left[~used]
    return once(out)
def once(W):
    """without walls that repeat a longer one: the two faces of a thin wall, or a blurred one"""
    out = []
    for a, b, h in sorted(W, key=lambda w: -np.linalg.norm(w[0]-w[1])):
        def same(o):
            u = o[1]-o[0]; L = np.linalg.norm(u); u = u/L; n = np.array([-u[1], u[0]]); s = sorted(((a-o[0])@u, (b-o[0])@u))
            return max(abs((a-o[0])@n), abs((b-o[0])@n)) < .2 and min(s[1], L)-max(s[0], 0) > .6*(s[1]-s[0])
        if not any(same(o) for o in out): out.append((a, b, h))
    return out
def plan(p, floor, ceiling):
    """the parts of a scan: points above the floor and below the ceiling, with heights above the floor"""
    q, n = thin(p, .04); q = q[n >= 2]; q = q-[0, floor, 0]; return q[(q[:, 1] > .08)&(q[:, 1] < (ceiling-floor-.12 if ceiling else 2.6))]
def grid(q):
    """floor plan of what a person could bump into, seen from above"""
    q = q[q[:, 1] < 1.9]; lo = q[:, [0, 2]].min(0)-.4; k = np.floor((q[:, [0, 2]]-lo)/STEP).astype(int); g = np.zeros(k.max(0)+11, int); np.add.at(g, (k[:, 0], k[:, 1]), 1)
    b = ((g > 0)&(cv2.GaussianBlur(g.astype('f4'), (3, 3), 0) > .9)).astype('u1'); b = cv2.morphologyEx(b, cv2.MORPH_CLOSE, np.ones((5, 5), 'u1')); n, label, stats, _ = cv2.connectedComponentsWithStats(b, connectivity=8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA]*STEP**2 < .03: b[label == i] = 0           # specks
    return b, lo
def outline(b, lo):
    """edges of the floor plan as short pieces: (x, z, x, z)"""
    out = []; found, tree = cv2.findContours(b, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    for c, t in zip(found, tree[0] if tree is not None else []):
        if cv2.contourArea(c)*STEP**2 < (.5 if t[3] >= 0 else .02): continue      # holes: only those a person could stand in
        c = cv2.approxPolyDP(c, 1.3, True)[:, 0, ::-1]; c = (c+.5)*STEP+lo      # cv2 gives column, row
        for u, v in zip(c, np.roll(c, -1, 0)):
            n = max(1, int(np.ceil(np.linalg.norm(v-u)/.4)))
            for i in range(n): out.append((*(u+(v-u)*i/n), *(u+(v-u)*(i+1)/n)))
    return np.array(out).reshape(-1, 4)
def furniture(q, b, lo, wall):
    """things that stand in the room, as rectangles seen from above: middle, size, angle, height"""
    f = b.copy(); line = lambda e: tuple(int(x) for x in ((e-lo)/STEP).round()[::-1])
    for a, c, _ in wall: cv2.line(f, line(a), line(c), 0, 5)
    f = cv2.morphologyEx(f, cv2.MORPH_OPEN, np.ones((3, 3), 'u1')); n, label, stats, _ = cv2.connectedComponentsWithStats(f, connectivity=4); k = np.floor((q[:, [0, 2]]-lo)/STEP).astype(int); which = label[k[:, 0], k[:, 1]]; out = []
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]*STEP**2
        if not .06 < area < 8: continue
        c = np.argwhere(label == i).astype('f4'); (x, z), (w, d), a = cv2.minAreaRect(c); w, d = (w+1)*STEP, (d+1)*STEP; h = q[which == i, 1]
        if area < .6*w*d or min(w, d) < .12 or len(h) < 20: continue           # not a simple shape: a rectangle would block free floor
        out.append((np.array([x+.5, z+.5])*STEP+lo, (w, d), np.radians(a), float(min(np.percentile(h, 97), 2.2))))
    return sorted(out, key=lambda x: -x[1][0]*x[1][1])
def boxed(name, ends=None, rect=None, height=2.):
    """a boundary as the app keeps them: middle of the front edge, turned by yaw, on the floor. The box reaches from there to -z"""
    if ends: a, b = ends; m = (a+b)/2; x = (b-a)/np.linalg.norm(b-a); w, d = np.linalg.norm(b-a), .06; yaw = np.arctan2(-x[1], x[0]); back = np.array([-np.sin(yaw), -np.cos(yaw)]); at = m-back*d/2
    else: m, (w, d), a = rect; x = np.array([np.cos(a), np.sin(a)]); yaw = np.arctan2(-x[1], x[0]); back = np.array([-np.sin(yaw), -np.cos(yaw)]); at = m-back*d/2
    return dict(name=name, kind='wall' if ends else 'box', x=float(at[0]), z=float(at[1]), yaw=float(yaw), width=float(w), depth=float(d), height=float(height))
def build(p, room):
    t = thin(p, .04)[0]; floor, ceiling = levels(t); all_ = storeys(t, floor, ceiling); D, N = thin(p, .08); dots, lines, s = [], [], []
    for k, (low, high) in enumerate(all_):
        q = plan(p, low, high)
        if k and len(q) < 200: continue
        b, lo = grid(q); W = walls(q, 1.3); F = furniture(q, b, lo, W); d = D[(N >= 3)&(D[:, 1] > low+.08)&(D[:, 1] < (high-.12 if high else low+2.6))]; dots.append(d[np.random.default_rng(0).permutation(len(d))[:MAX_DOTS//len(all_)]])
        l = outline(b, lo)[:MAX_LINES//len(all_)]; y = np.full(len(l), low+.03); lines.append(np.c_[l[:, 0], y, l[:, 1], l[:, 2], y, l[:, 3]]); on = f' on floor {k+1}' if k else ''; y = dict(y=low) if k else {}; most = MAX_SUGGESTIONS//len(all_)
        w = [dict(boxed(f'Wall {i+1}{on}', ends=x[:2], height=max(x[2], 2.)), **y) for i, x in enumerate(W)][:most//2]; s += w+[dict(boxed(f'Furniture {i+1}{on}', rect=f[:3], height=f[3]), **y) for i, f in enumerate(F)][:most-len(w)]
    d, l = np.concatenate(dots), np.concatenate(lines)
    return dict(version=VERSION, room=room, floor=round(floor, 4), dots=len(d), lines=len(l), suggestions=[{k: round(v, 4) if isinstance(v, float) else v for k, v in x.items()} for x in s]), d, l
def packed(head, d, l):
    mm = lambda a: np.clip(np.rint(np.asarray(a)*1000), -32767, 32767).astype('<i2').tobytes(); return json.dumps(head, separators=(',', ':')).encode()+b'\n'+mm(d)+mm(l)
def data():
    """for the saved room; worked out once and kept next to it"""
    room = json.loads((ROOM/'things.json').read_text())['scan']; f = ROOM/'guard.bin'; src = ROOM/'room.ply'; name = f'{VERSION} {room} {src.stat().st_mtime_ns} {pathlib.Path(__file__).stat().st_mtime_ns}\n'.encode()
    if f.exists() and (b := f.read_bytes()).startswith(name): return b[len(name):]
    b = packed(*build(load(src), room)); t = f.with_suffix('.new'); t.write_bytes(name+b); t.replace(f); return b
def picture(b, name):
    head, _, raw = b.partition(b'\n'); head = json.loads(head); a = np.frombuffer(raw, '<i2')/1000; d = a[:head['dots']*3].reshape(-1, 3); l = a[head['dots']*3:].reshape(-1, 6); lo = d[:, [0, 2]].min(0)-.3; k = 90; hi = d[:, [0, 2]].max(0)+.3; im = np.zeros((*(np.ceil((hi-lo)*k).astype(int)[::-1]), 3), 'u1'); at = lambda x, z: (int((x-lo[0])*k), int((z-lo[1])*k))
    for x, y, z in d: cv2.circle(im, at(x, z), 1, (60, 60, 160), -1)
    for x, _, z, u, _, v in l: cv2.line(im, at(x, z), at(u, v), (230, 230, 120), 1, cv2.LINE_AA)
    for s in head['suggestions']:
        c, n = np.cos(s['yaw']), np.sin(s['yaw']); P = [at(s['x']+x*c+z*n, s['z']-x*n+z*c) for x, z in ((-s['width']/2, 0), (s['width']/2, 0), (s['width']/2, -s['depth']), (-s['width']/2, -s['depth']))]; cv2.polylines(im, [np.array(P)], True, (80, 220, 80) if s['kind'] == 'box' else (60, 160, 255), 2, cv2.LINE_AA); cv2.putText(im, f"{s['name']} {s['height']:.1f}m", P[0], 0, .42, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.imwrite(name, im)
def serve(serial, wait=60.):
    b = data()
    with socket.create_server(('127.0.0.1', PORT)) as server:
        server.settimeout(wait); sp.run(['adb', '-s', serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}'], stdout=sp.DEVNULL); print('ready', len(b), flush=True)
        try: c, _ = server.accept()
        except TimeoutError: return
        with c:
            c.settimeout(20)
            try: c.sendall(b); c.shutdown(socket.SHUT_WR); c.recv(1)            # until the app has it all
            except OSError: pass
if __name__ == '__main__':
    if sys.argv[1] == 'serve': serve(sys.argv[2])
    else: picture(data(), sys.argv[2])
