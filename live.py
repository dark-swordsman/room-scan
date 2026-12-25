#!/usr/bin/env python3
"""Find my room while looking around: decodes the headset's screen as it arrives, and stops when the match is sure.
Started by recorder.py. Usage: live.py <folder> <ident> <seconds> <adb serial>; the app's log lines come in on stdin."""
import json, pathlib, queue, subprocess as sp, sys, threading, time
T0 = time.time(); import numpy as np
from core import W, H, FLIP, project
import find, landmarks
Q = 4; w, h = W//Q, H//Q                     # decoded at 1/4 size
CELLS = 20; BAR_X = .5; BAR_Y = .65; BAR_H = .035    # the frame number strip, in the app's picture coordinates (-1..1)
AZ, EL, EL0, STEP = 24, 5, -60, 20                  # directions shown as done: 24 x 5 fields
def code(n):
    """12 bit frame number with a checksum, between fixed marks: must match the app's shader values"""
    n &= 4095; c = (n ^ n >> 4 ^ n >> 8 ^ 5) & 15; return 0b101 << 17 | n << 5 | c << 1 | 1
CODES = {code(n): n for n in range(4096)}
class Strip:
    """Reads the frame number drawn in blue near the bottom of the left eye"""
    def __init__(s, lens, fov):
        l, r, u, d = np.tan(fov); s.pts = []
        for dy in (0, -.03, .03):                    # small head movement can shift the strip
            for dx in np.arange(-6, 7)*.25*2*BAR_X/CELLS:
                x = (np.arange(CELLS)+.5)/CELLS*2*BAR_X-BAR_X+dx; nx = np.stack([x-.2*2*BAR_X/CELLS, x, x+.2*2*BAR_X/CELLS]); ny = np.full(nx.shape, BAR_Y+dy)
                P = np.stack([(nx+1)/2*(r-l)+l, -((ny+1)/2*(d-u)+u), np.ones(nx.shape)], -1); px, py = project(np, [*lens, 0], P); s.pts.append((np.clip((px/Q).astype(int), 0, w-1), np.clip((py/Q).astype(int), 0, h-1)))
        s.last = len(s.pts)//2
    def read(s, blue, red):
        for k in [s.last]+[k for k in range(len(s.pts)) if k != s.last]:
            x, y = s.pts[k]; v = (blue[y, x].astype(int)-red[y, x]).mean(0); lo, hi = v.min(), v.max()
            if hi-lo < 14: continue
            n = CODES.get(int(''.join('1' if q else '0' for q in v > (lo+hi)/2), 2))
            if n is not None: s.last = k; return n
        return None
def rows_to_pose(r):
    """eye positions and rotations (image axes -> room) of one scanpose line"""
    O, R = [], []
    for e in (0, 1):
        O.append(r[3+7*e:6+7*e]); x, y, z, c = r[6+7*e:10+7*e]/np.linalg.norm(r[6+7*e:10+7*e])
        R.append(np.array([[1-2*(y*y+z*z), 2*(x*y-z*c), 2*(x*z+y*c)], [2*(x*y+z*c), 1-2*(x*x+z*z), 2*(y*z-x*c)], [2*(x*z-y*c), 2*(y*z+x*c), 1-2*(x*x+y*y)]])@FLIP)
    return np.array(O), np.array(R)
class Cover:
    """Which directions are done: looked at for a while, or enough solid points in them"""
    def __init__(s): s.t = np.zeros((AZ, EL)); az, el = np.meshgrid(np.radians((np.arange(AZ)+.5)*360/AZ-180), np.radians(EL0+STEP*(np.arange(EL)+.5)), indexing='ij'); s.dir = np.stack([np.sin(az)*np.cos(el), np.sin(el), -np.cos(az)*np.cos(el)], -1)
    def look(s, R, dt, got): s.t += dt*(s.dir@R[:, 2] > np.cos(np.radians(32)))*(1 if got > 150 else .4)
    def hex(s): return f"{int(''.join('1' if b else '0' for b in (s.t > .5).ravel()), 2):0{AZ*EL//4}x}"
def main(folder, ident, secs, serial):
    folder = pathlib.Path(folder); say = lambda **k: print(json.dumps(k), flush=True); log = open(folder/'live.log', 'w'); note = lambda *m: print(f'[{time.time()-T0:5.2f}s]', *m, file=log, flush=True)
    lens = json.loads((find.HERE/'lens.json').read_text())['lens']; poses = {}; fov = []; ended = threading.Event(); window = [0, float('inf')]
    sh = sp.Popen(['adb', '-s', serial, 'shell'], stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL, text=True)
    def prop(name, value): sh.stdin.write(f"setprop {name} '{value}'\n"); sh.stdin.flush()
    def listen():
        for l in sys.stdin:
            try:
                if 'scanpose ' in l: r = np.array(l.split('scanpose ')[1].split(), float); poses[int(r[17])&4095] = r
                elif 'scanfov ' in l: fov[:] = [float(x) for x in l.split('scanfov ')[1].split()[:4]]
                elif 'scanrec start ' in l: window[:] = [int(x) for x in l.split('scanrec start ')[1].split()[1:3]]
                elif 'scanrec stop' in l or 'scanrec cancel' in l: break
            except (ValueError, IndexError): pass
        ended.set()
    threading.Thread(target=listen, daemon=True).start()
    rec = sp.Popen(['adb', '-s', serial, 'exec-out', f'screenrecord --output-format=h264 --size 3664x1920 --bit-rate 25000000 --time-limit {secs+5} -'], stdout=sp.PIPE, stderr=sp.DEVNULL)
    dec = sp.Popen(['ffmpeg', '-v', 'error', '-fflags', 'nobuffer', '-flags', 'low_delay', '-probesize', '4096', '-analyzeduration', '0', '-hwaccel', 'cuda', '-f', 'h264', '-i', '-', '-vf', f'scale={2*w}:{h}:flags=area,format=gbrp', '-fps_mode', 'passthrough', '-flush_packets', '1', '-f', 'rawvideo', '-'], stdin=sp.PIPE, stdout=sp.PIPE, stderr=log)
    def pump():
        with open(folder/'video.h264', 'wb') as keep:
            while b := rec.stdout.read1(1 << 18):
                keep.write(b)
                try: dec.stdin.write(b); dec.stdin.flush()
                except (BrokenPipeError, ValueError): break
        try: dec.stdin.close()
        except OSError: pass
    threading.Thread(target=pump, daemon=True).start()
    frames = queue.Queue(maxsize=90)
    def decode():
        n = 3*h*2*w
        while len(b := dec.stdout.read(n)) == n:
            try: frames.put((time.time(), np.frombuffer(b, 'u1').reshape(3, h, 2*w)), timeout=1)
            except queue.Full: pass
        frames.put(None)
    threading.Thread(target=decode, daemon=True).start()
    things = json.loads((find.ROOM/'things.json').read_text()); box = things['piano']; at = np.array(box['origin'] if box else [0., 0, 0]); room = dict(np.load(find.ROOM/'spots.npz')); spots = landmarks.Spots(lens); note('ready')
    cover = Cover(); strip = None; used = seen = unread = late = 0; last = first = None; answers = []; job = None; result = None; lag = []; sent = 0; begin_wall = None; el = 0
    def attempt(b, t):
        t1 = time.time(); b = b.solve(); q = b and landmarks.locate(room, b, lens)
        if not q: return note(f'nothing recognised after {t:.1f}s')
        here = q[0].T@(at-q[1]); answers.append((t, *q[:2], here, q[2])); note(f'match after {t:.1f}s of looking: {q[2]}, box at {np.round(here, 3).tolist()}, took {time.time()-t1:.2f}s')
    def good(): return len(answers) >= 2 and all(landmarks.trusted(a[4]) for a in answers[-2:]) and np.linalg.norm(answers[-1][3]-answers[-2][3]) < .02
    def copy(s): c = landmarks.Spots(lens); c.F, c.O, c.R, c.M, c.dirs, c.off = (list(x) for x in (s.F, s.O, s.R, s.M, s.dirs, s.off)); return c
    while True:
        try: item = frames.get(timeout=.2)
        except queue.Empty:
            if ended.is_set(): break
            continue
        if item is None: break
        seen += 1; wall, f = item
        if ended.is_set() and frames.qsize() == 0: break
        if not fov: continue
        strip = strip or Strip(lens, fov); G, B, Rd = f; n = strip.read(B[:, :w], Rd[:, :w])
        if n is None: unread += 1; continue
        for _ in range(20):
            if n in poses: break
            time.sleep(.005)
        r = poses.get(n)
        if r is None: late += 1; continue
        t = r[0]+r[1]
        if t < window[0] or t > window[1]: continue
        first = first or t
        if begin_wall is None: begin_wall = time.time(); note('looking started')
        if last and (t-last < 120e6 or (frames.qsize() > 8 and t-last < 300e6)): continue       # up to 8 pictures a second, fewer when behind
        dt = min(.3, (t-last)/1e9) if last else .12; last = t; O, R = rows_to_pose(r); spots.add(np.ascontiguousarray(np.stack([Rd[:, :w], Rd[:, w:]])), O, R); used += 1; lag.append(time.time()-wall)
        cover.look(R[0], dt, len(spots.F[-2][0])); el = (t-first)/1e9
        if time.time()-sent > .25: prop('debug.roomscan.live', f'{ident} {cover.hex()}'); sent = time.time()
        if job is None or not job.is_alive():
            if good(): result = answers[-1]; break
            if el > 1.2: job = threading.Thread(target=attempt, args=(copy(spots), el)); job.start()
    if job: job.join()
    if result is None and good(): result = answers[-1]
    if result is None and used > 3:                                                        # time is up: one last try with everything
        attempt(spots, el)
        if answers and landmarks.trusted(answers[-1][4]): result = answers[-1]
    note(f'{seen} pictures, {unread} without a readable number, {late} without a head position, {used} used; delay from arrival to done {np.median(lag)*1000 if lag else 0:.0f} ms')
    if result and box:
        el, R, sh_, here, q = result; turn = np.arctan2(R[0, 2], R[0, 0]); yaw = float((box['yaw']-turn+np.pi) % (2*np.pi)-np.pi)
        prop('debug.roomscan.box', f"{ident} {' '.join(f'{x:.4f}' for x in (*here, yaw, box['width'], box['depth']))}")
        say(found=True, moved_m=float(np.linalg.norm(here-at)), turn_deg=float(np.degrees(turn)), match=q, looked_s=el, waited_s=time.time()-begin_wall-el, box=[*map(float, here), yaw], transform=dict(turn=float(turn), shift=sh_.tolist()))
    else: say(found=False, pictures=seen, unreadable=unread, used=used, last=answers[-1][4] if answers else None)
    sh.stdin.close(); sh.wait(timeout=5); rec.kill(); dec.kill()
if __name__ == '__main__': main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
