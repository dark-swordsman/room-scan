#!/usr/bin/env python3
"""Works on the headset's screen while it arrives. Started by recorder.py; the app's log lines come in on stdin.
live.py find <folder> <adb serial> <ident>               find the saved room, stop when the match is sure
live.py scan <folder> <adb serial> <pictures/s> <size>   record a room until the app says stop, painting what is measured"""
import errno, json, os, pathlib, queue, socket, subprocess as sp, sys, threading, time, traceback
T0 = time.time(); import numpy as np
from core import W, H, FLIP, project, ray
import find, landmarks, output
from scipy.spatial import cKDTree
Q = 4; w, h = W//Q, H//Q                     # decoded at 1/4 size
CELLS = 20; BAR_X = .5; BAR_Y = .65; BAR_H = .035    # the frame number strip, in the app's picture coordinates (-1..1)
LEVELS = (1, 4, 10, 25)                             # pictures that measured a square, for each step in brightness
CELL = .06; PORT = 47600                            # paint: size of a square, and where the app connects. Same in scan_paint.h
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
def strip_mask(lens, fov):
    """1/4 size: True where neither eye has the black strip, or the meter above and below its numbers"""
    yy, xx = np.mgrid[:h, :w]; keep = np.ones((h, w), bool); l, r, u, d = np.tan(fov)
    for e, (a, b) in enumerate(((l, r), (-r, -l))):
        q = ray([*lens, e], (xx+.5)*Q-.5, (yy+.5)*Q-.5); z = np.maximum(q[..., 2], 1e-3); nx, ny = (q[..., 0]/z-a)/(b-a)*2-1, (-q[..., 1]/z-u)/(d-u)*2-1; keep &= ~((np.abs(nx) < .62)&(np.abs(ny-BAR_Y) < .13))
    return keep
GOOD, FINE = .05, .02                       # m, see landmarks.about: good enough to be taken, and nothing to gain by looking on, unless the app asks for more
def meter(line):
    """does the app show a meter, and at how many m should the search end by itself? '... find meter 10': at 1 cm"""
    v = line.split('scanrec start ')[1].split(); i = v.index('meter')+1 if 'meter' in v else 0
    return i > 0, min(max(int(v[i])/1000, .001), GOOD) if 0 < i < len(v) and v[i].isdigit() else FINE
def wanted(k):
    """is picture k of a search used? All of the first 120, then fewer: they add little, and every calculation needs all of them"""
    return k < 120 or (k < 360 and k % 2 == 0) or k % 4 == 0
class Stream:
    """Pictures with the head position that belongs to each, as they come in"""
    def __init__(s, folder, serial, rate, bitrate, note):
        s.note, s.serial, s.gap = note, serial, 1e9/rate; s.lens = json.loads((find.HERE/'lens.json').read_text())['lens']; s.poses = {}; s.newest = 0; s.fov = []; s.window = [0, float('inf')]; s.meter, s.fine = False, FINE; s.ended = threading.Event(); s.cancelled = False
        s.out = queue.Queue(); s.seen = s.unread = s.late = s.behind = 0; s.begin_wall = None; threading.Thread(target=s.listen, daemon=True).start()
        s.closed = False; s.no_video = None; s.record = lambda: sp.Popen(['adb', '-s', serial, 'exec-out', f'screenrecord --output-format=h264 --size 3664x1920 --bit-rate {bitrate} --time-limit 0 -'], stdout=sp.PIPE, stderr=sp.DEVNULL); s.rec = s.record()
        # no '-fflags nobuffer': it drops the first picture, and the headset sends the next complete one only after 900
        s.dec = sp.Popen(['ffmpeg', '-v', 'error', '-flags', 'low_delay', '-probesize', '4096', '-analyzeduration', '0', '-hwaccel', 'cuda', '-f', 'h264', '-i', '-', '-vf', f'scale={2*w}:{h}:flags=area,format=gbrp', '-fps_mode', 'passthrough', '-flush_packets', '1', '-f', 'rawvideo', '-'], stdin=sp.PIPE, stdout=sp.PIPE, stderr=open(folder/'ffmpeg.log', 'w'))
        s.keep = open(folder/'video.h264', 'wb'); threading.Thread(target=s.pump, daemon=True).start(); threading.Thread(target=s.decode, daemon=True).start()
    def listen(s):
        for l in sys.stdin:
            try:
                if 'scanpose ' in l: r = np.array(l.split('scanpose ')[1].split(), float); s.poses[int(r[17])] = r; s.newest = int(r[17])
                elif 'scanfov ' in l: s.fov = [float(x) for x in l.split('scanfov ')[1].split()[:4]]
                elif 'scanrec start ' in l: s.meter, s.fine = meter(l); s.window = [int(x) for x in l.split('scanrec start ')[1].split()[1:3]]       # the end is only a limit, normally the app stops before
                elif 'scanrec stop' in l:
                    v = l.split('scanrec stop')[1].split()
                    if v: s.window[1] = min(s.window[1], int(v[0]))
                    break
                elif 'scanrec cancel' in l: s.cancelled = True; break
            except (ValueError, IndexError): pass
        s.ended.set()
    def pump(s):
        while True:
            while b := s.rec.stdout.read1(1 << 18):
                try: s.keep and s.keep.write(b)
                except OSError as e: s.note(f'the video is no longer saved: {e}'); s.no_video = str(e.strerror); s.keep = None      # the scan itself doesn't need it
                try: s.dec.stdin.write(b); s.dec.stdin.flush()
                except (BrokenPipeError, ValueError): break
            else:
                if not s.ended.wait(1) and not s.closed: s.note('the screen recording stopped, starting it again'); s.rec = s.record(); continue      # only the app ends a recording
            break
        try: s.keep and s.keep.close()
        except OSError as e: s.no_video = str(e.strerror)
        try: s.dec.stdin.close()
        except OSError: pass
    def pose(s, n):
        """head position for the 12 bit number in a picture; None if it can't belong to a picture arriving now"""
        for _ in range(10):
            k = s.newest-((s.newest-n) % 4096)
            if k in s.poses and s.newest-k < 1500: return s.poses[k]
            if (n-s.newest) % 4096 > 60: return None     # not simply a line that is still on its way
            time.sleep(.005)
        return None
    def decode(s):
        size = 3*h*2*w; strip = None; last = 0
        while len(b := s.dec.stdout.read(size)) == size:
            wall = time.time(); s.seen += 1
            if not s.fov: continue
            if strip is None: strip = Strip(s.lens, s.fov); s.mask = strip_mask(s.lens, s.fov); landmarks.MASK = landmarks.MASK*s.mask
            G, B, R = np.frombuffer(b, 'u1').reshape(3, h, 2*w); n = strip.read(B[:, :w], R[:, :w])
            if n is None: s.unread += 1; continue
            r = s.pose(n)
            if r is None: s.late += 1; continue
            t = r[0]+r[1]
            if t < s.window[0]: continue
            if t > s.window[1]: break
            s.begin_wall = s.begin_wall or wall; behind = s.out.qsize()
            if t <= last or t-last < s.gap*.93*(1 if behind < 8 else 2 if behind < 40 else 4): continue
            s.behind += behind >= 8; last = t; s.out.put((wall, t, R, *rows_to_pose(r)))
        s.out.put(None)
    def pictures(s):
        """(arrival, time, red picture, positions, rotations) until the app stops and everything is read"""
        idle = 0
        while True:
            try: x = s.out.get(timeout=.2)
            except queue.Empty:
                idle = idle+1 if s.ended.is_set() else 0
                if idle > 5: return       # stopped, and nothing has come in for a second
                continue
            if x is None: return
            yield x
    def close(s): s.closed = True; s.rec.kill(); s.dec.kill()
    def report(s, used, lag): s.note(f'{s.seen} pictures, {s.unread} without a readable number, {s.late} without a head position, {used} used, {s.behind} times behind; delay from arrival to done {np.median(lag)*1000 if lag else 0:.0f} ms')
def eyes(red): return np.ascontiguousarray(np.stack([red[:, :w], red[:, w:]]))
PATIENCE = 8                                # seconds, for apps without a meter: after that any trusted match has to do
def enough(answers, looked, meter, asked, fine=FINE):
    """Stop by itself? Every new picture helps, and with a meter the user can take the match before that. asked: the user started the
    search. Nobody waits for a perfect one at the start of a stream"""
    if len(answers) < 2 or not all(landmarks.trusted(a[4]) for a in answers[-2:]) or np.linalg.norm(answers[-1][3]-answers[-2][3]) >= .02: return False
    off = landmarks.about(answers[-1][4])
    return off <= fine or (off <= GOOD and (not meter or (not asked and looked > 5))) or (not meter and looked > PATIENCE)
def do_find(folder, serial, ident, note, say):
    s = Stream(folder, serial, 8, 25_000_000, note); sh = sp.Popen(['adb', '-s', serial, 'shell'], stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL, text=True)
    things = json.loads((find.ROOM/'things.json').read_text()); box = things['piano']; at = np.array(box['origin'] if box else [0., 0, 0]); room = dict(np.load(find.ROOM/'spots.npz')); spots = landmarks.Spots(s.lens); note('ready')
    answers = []; job = None; result = None; lag = []; used = k = 0; first = None; el = 0; over = False
    def asked(): return s.window[1]-s.window[0] > 30e9                                     # the search at the start of a stream is shorter
    def tell_match(q):
        if over: return
        off = landmarks.about(q); sh.stdin.write(f"setprop debug.roomscan.match '{ident} {-1 if off is None else max(1, round(off*1000))}'\n"); sh.stdin.flush()
    def attempt(b, t):
        t1 = time.time(); b = b.solve(); q = b and landmarks.locate(room, b, s.lens)
        if not q: return note(f'nothing recognised after {t:.1f}s')
        here = q[0].T@(at-q[1]); answers.append((t, *q[:2], here, q[2])); tell_match(q[2]); note(f'match after {t:.1f}s of looking: {q[2]}, box at {np.round(here, 3).tolist()}, took {time.time()-t1:.2f}s')
    def copy(x): c = landmarks.Spots(s.lens); c.F, c.O, c.R, c.M, c.dirs, c.off = (list(y) for y in (x.F, x.O, x.R, x.M, x.dirs, x.off)); return c
    for wall, t, red, O, R in s.pictures():
        if first is None: first = t; note('looking started')
        el = (t-first)/1e9; k += 1
        if wanted(k-1): spots.add(eyes(red), O, R); used += 1; lag.append(time.time()-wall)
        if job is None or not job.is_alive():
            if enough(answers, el, s.meter, asked(), s.fine): result = answers[-1]; break
            if el > 1.2: job = threading.Thread(target=attempt, args=(copy(spots), el), daemon=True); job.start()
    if s.cancelled: return s.close()
    if result is None and answers and s.meter and landmarks.trusted(answers[-1][4]) and landmarks.about(answers[-1][4]) <= GOOD: result = answers[-1]      # what the user saw. The next calculation may take longer than the app waits
    if result is None and job: job.join()
    if result is None and enough(answers, el, s.meter, asked(), s.fine): result = answers[-1]
    if result is None and used > 3:                                                        # time is up: one last try with everything
        attempt(spots, el)
        result = next((a for a in reversed(answers) if landmarks.trusted(a[4]) and (a is answers[-1] or landmarks.about(a[4]) <= GOOD)), None)        # what the user took must not get lost
    s.report(used, lag)
    if result and box:
        el, R, shift, here, q = result; turn = np.arctan2(R[0, 2], R[0, 0]); yaw = float((box['yaw']-turn+np.pi) % (2*np.pi)-np.pi)
        place = R.T@(-np.asarray(shift))                     # of the room in the headset's coordinates, for the boxes that are not saved here
        tell_match(q); over = True                           # first: the app reads it when the box arrives. A calculation that still runs says nothing any more
        sh.stdin.write(f"setprop debug.roomscan.place '{ident} {things['scan']} {' '.join(f'{x:.5f}' for x in (-turn, *place))}'\n")
        sh.stdin.write(f"setprop debug.roomscan.box '{ident} {' '.join(f'{x:.4f}' for x in (*here, yaw, box['width'], box['depth']))}'\n"); sh.stdin.flush()
        say(found=True, about_m=landmarks.about(q), moved_m=float(np.linalg.norm(here-at)), turn_deg=float(np.degrees(turn)), match=q, looked_s=el, waited_s=time.time()-s.begin_wall-el, box=[*map(float, here), yaw], transform=dict(turn=float(turn), shift=shift.tolist()))
    else: say(found=False, pictures=s.seen, unreadable=s.unread, used=used, last=answers[-1][4] if answers else None)
    sh.stdin.close(); sh.wait(timeout=5); s.close()

class Paint:
    """Sends the squares to paint to the app, which connects through adb reverse"""
    def __init__(p, serial):
        p.all = []; p.have = {}; p.lock = threading.Lock(); p.sock = socket.create_server(('127.0.0.1', PORT)); sp.run(['adb', '-s', serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}'], stdout=sp.DEVNULL); threading.Thread(target=p.serve, daemon=True).start()
    def serve(p):
        while True:
            c, _ = p.sock.accept(); sent = 0
            try:
                while True:
                    with p.lock: new = p.all[sent:]; sent = len(p.all)
                    if new: c.sendall(np.array(new, '<i2').tobytes())
                    time.sleep(.05)
            except OSError: c.close()                    # it will connect again and get everything from the start
    def add(p, pts, eye):
        """pts: measured points seen from eye. One layer of paint: nothing directly in front of or behind existing paint"""
        k, i, n = np.unique(np.floor(pts/CELL).astype(int), axis=0, return_inverse=True, return_counts=True); i = i.ravel(); mean = np.stack([np.bincount(i, pts[:, c]) for c in range(3)], 1)/n[:, None]; ok = n >= 3; new = []
        ray_ = mean-eye; ray_ /= np.linalg.norm(ray_, axis=1, keepdims=True); steps = np.floor((mean[:, None]+ray_[:, None]*(np.array([-2, -1, 1, 2])*CELL)[None, :, None])/CELL).astype(int)
        for q in np.flatnonzero(ok):
            a = tuple(k[q].tolist())
            if a not in p.have: a = next((x for x in map(tuple, steps[q].tolist()) if x in p.have), a)
            n_ = p.have[a] = p.have.get(a, 0)+1
            if n_ in LEVELS: new.append((*(round((x+.5)*CELL*100) for x in a), LEVELS.index(n_)))      # sent again when it gets better
        with p.lock: p.all += new
def redundant(O, R, n):
    """The n pictures of a recording that others replace best, by position and direction. Never two that only replace each other"""
    P = np.c_[np.array(O)/.10, np.array(R)[:, :, 2]/np.radians(8)]; d, j = cKDTree(P).query(P, 2, workers=4); gone = np.zeros(len(P), bool)
    for k in np.argsort(d[:, 1]):
        if gone.sum() == n: break
        if not gone[j[k, 1]] and not gone[k]: gone[k] = True
    return gone
class Views:
    """Where pictures were taken from: is a new one worth learning details from? A long recording must fit in memory"""
    FREE, MOST = 1500, 3000                      # up to FREE everything is learned: 5 minutes. MOST needs about 3 GB
    def __init__(s): s.O, s.D = [], []
    def new(s, O, R):
        if len(s.O) >= s.MOST or len(s.O) >= s.FREE and ((np.linalg.norm(np.array(s.O)-O[0], axis=1) < .12)&(np.array(s.D)@R[0][:, 2] > np.cos(np.radians(12)))).any(): return False
        s.O.append(O[0]); s.D.append(R[0][:, 2]); return True
class Scene:
    """Depth of every picture, and the points that several pictures agree on"""
    def __init__(s, lens, S):
        import cupy; from depth import Depth
        global cp; cp = cupy; s.S = S; s.keep = 2000 if S >= 8 else 600; s.d = Depth(lens, S); s.lens = [float(x) for x in lens]; s.O, s.R, s.tex, s.Z = [], [], [], []; s.key = s.sum = None; s.todo = []
    def hide(s, keep): k = s.S//Q; d = s.d; g = keep[:d.h*k, :d.w*k].reshape(d.h, k, d.w, k).all((1, 3)); d.G = d.G&cp.asarray(g); d.Gc = d.G.astype(cp.uint8)
    def add(s, im, O, R):
        d, S = s.d, s.S; k = S//Q; im = im.reshape(2, h//k, k, w//k, k).mean((2, 4)) if k > 1 else im; im = cp.asarray(im, dtype=cp.float32); g = cp.log1p(im); tex = [d.texture(g[e]) for e in (0, 1)]; src = [(O[1], R[1], 1, tex[1])]; pts = np.zeros((0, 3)); c = []
        if s.O:
            base = np.linalg.norm(np.array(s.O)-O[0], axis=1); ang = np.degrees(np.arccos(np.clip(np.array(s.R)[:, :, 2]@R[0][:, 2], -1, 1))); src += [(s.O[k], s.R[k], 0, s.tex[k]) for k in [k for k in np.argsort(np.abs(base-.14))[:200] if .05 < base[k] < .35 and ang[k] < 25][:4]]
            c = np.flatnonzero((ang < 35)&(base < .8)); c = c[np.linspace(0, len(c)-1, min(len(c), 12)).astype(int)] if len(c) else c
        Z = d.sweep(g[0], O[0], R[0], src); v, u = cp.nonzero(Z)
        if len(c) >= 2 and len(v):
            z = Z[v, u]; Rc, Oc = (cp.asarray(np.array([x[k] for k in c]), dtype=cp.float32) for x in (s.R, s.O)); P = (d.rays[v, u]*z[:, None])@cp.asarray(R[0].T, dtype=cp.float32)+cp.asarray(O[0], dtype=cp.float32)
            q = cp.einsum('nji,npj->npi', Rc, P[None]-Oc[:, None]); x, y = project(cp, [*s.lens, 0], q); x, y = cp.rint((x+.5)/S-.5).astype(int), cp.rint((y+.5)/S-.5).astype(int)
            inn = (q[..., 2] > .05)&(x >= 0)&(x < d.w)&(y >= 0)&(y < d.h); x, y = x.clip(0, d.w-1), y.clip(0, d.h-1); other = cp.stack([s.Z[k] for k in c])[cp.arange(len(c))[:, None], y, x]; dist = cp.linalg.norm(q, axis=2)
            agree = inn&(other > 0)&(cp.abs(other-dist) < .015*dist); P2 = cp.einsum('npj,nij->npi', d.rays[y, x]*other[..., None], Rc)+Oc[:, None]; n = agree.sum(0); ok = n >= 2; P = (P+(P2*agree[..., None]).sum(0))[ok]/(n[ok]+1)[:, None]
            s.todo.append(cp.concatenate([P, im[0][v[ok], u[ok]][:, None], (n[ok]+1.)[:, None]], 1).astype(cp.float32)); pts = P.get().astype(float)
            if len(s.todo) >= 40: s.merge()
        s.O.append(O[0]); s.R.append(R[0]); s.tex.append(tex[0]); s.Z.append(Z)
        if len(s.O) >= s.keep: gone = redundant(s.O, s.R, s.keep//4); s.O, s.R, s.tex, s.Z = ([x for x, g in zip(l, gone) if not g] for l in (s.O, s.R, s.tex, s.Z))
        return pts
    def merge(s, voxel=.01):
        """keep one averaged point per cubic centimetre, so long recordings fit in memory"""
        if not s.todo: return
        x = cp.concatenate(s.todo); s.todo = []; i = cp.floor(x[:, :3]/voxel).astype(cp.int64)+(1 << 20); key = (i[:, 0] << 42)|(i[:, 1] << 21)|i[:, 2]; wt = x[:, 4]; v = cp.concatenate([x[:, :4]*wt[:, None], wt[:, None], cp.ones((len(x), 1), cp.float32)], 1).astype(cp.float64)
        if s.key is not None: key, v = cp.concatenate([s.key, key]), cp.concatenate([s.sum, v])
        s.key, j = cp.unique(key, return_inverse=True); s.sum = cp.stack([cp.bincount(j, v[:, c], len(s.key)) for c in range(6)], 1)
        if len(s.key) > 6_000_000: k = s.sum[:, 5] >= 2; s.key, s.sum = s.key[k], s.sum[k]      # a huge scan: forget what was only seen once
        del x, key, v, j, i, wt; cp.get_default_memory_pool().free_all_blocks()                 # or each merge leaves its blocks behind, and they never fit the next one
    def finish(s): s.merge(); k = s.sum[s.sum[:, 5] >= 2]; return (k[:, :3]/k[:, 4:5]).get(), (k[:, 3]/k[:, 4]).get()
def do_scan(folder, serial, rate, size, note, say):
    s = Stream(folder, serial, min(15, max(5, rate)), 40_000_000, note); paint = Paint(serial); scene = Scene(s.lens, 4 if size <= 4 else 8); spots = landmarks.Spots(s.lens); note('ready'); todo = queue.Queue(); lag = []; cams = []; first = None; views = Views()
    def learn():                          # details for Find my room, on the CPU; may lag behind the paint
        while (x := todo.get()) is not None: spots.add(*x)
    job = threading.Thread(target=learn); job.start(); lastO = lastR = None
    for wall, t, red, O, R in s.pictures():
        if first is None: first = t; note('recording started')
        if lastO is not None and np.linalg.norm(O[0]-lastO) < .02 and lastR[:, 2]@R[0][:, 2] > np.cos(np.radians(2)): continue    # holding still adds nothing
        lastO, lastR = O[0], R[0]; im = eyes(red); scene.hide(s.mask) if not cams else None; pts = scene.add(im, O, R); lag.append(time.time()-wall); cams.append(O.mean(0))
        if len(pts): paint.add(pts, O[0])
        if len(cams) % 2 == 0 and todo.qsize() < 300 and views.new(O, R): todo.put((im, O, R))       # half of the pictures are plenty for details
        if len(cams) % 50 == 0: note(f'{(t-first)/1e9:.0f}s: {len(cams)} pictures, {len(paint.have)} squares painted ({len(paint.have)*CELL**2:.1f} m2), details {todo.qsize()} behind')
    s.close(); todo.put(None)
    if s.cancelled: return
    if len(cams) < 10: s.report(len(cams), lag); say(ok=False, pictures=s.seen, unreadable=s.unread, used=len(cams)); return
    m, col = scene.finish(); m = output.write(folder, m, col, np.array(cams), folder/'box.txt', f'{len(cams)} frames'); note(f'{len(m)} points written'); job.join(); found = spots.solve(); s.report(len(cams), lag)
    if found: np.savez(folder/'spots.npz', **found); note(f"{len(found['X'])} details, error {found['err']:.1f} px")
    say(ok=True, seconds=(t-first)/1e9, frames=len(cams), points=len(m), painted_m2=len(paint.have)*CELL**2, details=len(found['X']) if found else 0, error_px=float(found['err']) if found else None, finish_s=time.time()-wall, **(dict(no_video=s.no_video) if s.no_video else {}))
if __name__ == '__main__':
    mode, folder, serial, *rest = sys.argv[1:]; folder = pathlib.Path(folder); log = open(folder/'live.log', 'w'); say = lambda **k: print(json.dumps(k), flush=True)
    def note(*m):
        try: print(f'[{time.time()-T0:6.2f}s]', *m, file=log, flush=True)
        except OSError: pass                             # disk full: go on without the log
    try:
        if mode == 'find': do_find(folder, serial, int(rest[0]), note, say)
        else: do_scan(folder, serial, int(rest[0]), int(rest[1]), note, say)
    except OSError as e:
        if e.errno != errno.ENOSPC: raise
        say(ok=False, found=False, used=0, error='the disk is full'); os._exit(1)
    except Exception: traceback.print_exc(); sys.stderr.flush(); os._exit(1)       # not just raise: threads that still wait would keep us here for ever
