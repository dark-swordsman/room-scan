#!/usr/bin/env python3
"""Records what the VR server tracks: head, controllers, body trackers, buttons. Runs next to a game. Guide and format: docs/MOCAP.md
  start [options]      record in the background, until `stop`
  stop | status
  record [options]     the same in this terminal, until Ctrl+C
  live [options]       only pass it on to other programs, without a file
  info FILE            what is in a recording
  csv FILE OUT.csv [--raw]     a table: one row per moment, in room coordinates unless --raw"""
import argparse, csv, json, math, os, pathlib, select, shutil, signal, subprocess as sp, sys, threading, time
from . import pose
from .client import follow
from .server import HERE
from .vmc import Vmc
OUT = pathlib.Path('/data/Videos/Mocap'); UNIT = 'room-mocap'; FORMAT, VERSION = 'room-mocap', 1; SPARE = 2 << 30      # stop when less than this is free
def line(m): return json.dumps(m, separators=(',', ':'))+'\n'
def to_pose(a): return dict(position=a[:3], orientation=a[3:])
def in_room(room, a):
    """7 numbers of the PC's STAGE space -> room coordinates. room: the pose of the room in that space"""
    p = pose.mul(pose.inverse(room), to_pose(a)); return p['position']+p['orientation']
class Recording:
    """The file. Every line stands for itself, so a crash loses at most the last second"""
    def __init__(s, f, rate=None, hands=False, now=None, wall=None):
        s.f, s.t0, s.frames, s.devices, s.room, s.gap = f, time.monotonic_ns() if now is None else now, 0, {}, 'new', False
        f.write(line(dict(format=FORMAT, version=VERSION, started=wall or time.time(), rate=rate, hands=hands, space='openxr_stage', units='metres, y up, right handed, orientation x y z w')))
    def at(s, ns=None): return max(0., round(((time.monotonic_ns() if ns is None else ns)-s.t0)/1e9, 4))
    def set_room(s, room, why=None, ns=None):
        if room == s.room or room is not None and s.room not in (None, 'new') and not pose.differs(room, s.room): return
        s.room = room; s.f.write(line(dict(t=s.at(ns), room=room, **({'why': why} if why and not room else {}))))
    def add(s, m):
        """One line of the tracking source"""
        if 'devices' in m:
            if m['devices'] != s.devices: s.devices = m['devices']; s.f.write(line(dict(t=s.at(), devices=s.devices)))
        elif 'p' in m: s.gap = False; s.f.write(line(dict(m, t=s.at(m['t'])))); s.frames += 1
        elif 'end' in m: s.lost(m['end'])
    def lost(s, why):
        if not s.gap: s.gap = True; s.f.write(line(dict(t=s.at(), lost=why)))
    def end(s, why): s.f.write(line(dict(t=s.at(), end=why, frames=s.frames))); s.f.flush()
class Source:
    """shared.xr in a process of its own: a crash in the VR server's library ends a gap, not the recording"""
    def __init__(s, command): s.command, s.p, s.buf, s.again = command, None, b'', 0.
    def lines(s, wait=.5):
        """Lines that arrived, [] if none, None when tracking just stopped"""
        if s.p is None:
            if time.monotonic() < s.again: time.sleep(min(wait, .1)); return []
            s.p = sp.Popen(s.command, stdout=sp.PIPE, stderr=sp.DEVNULL, stdin=sp.DEVNULL, cwd=HERE); s.buf = b''
        if not select.select([s.p.stdout], [], [], wait)[0]: return []
        b = os.read(s.p.stdout.fileno(), 1 << 16)
        if not b: s.close(); s.again = time.monotonic()+2; return None
        *l, s.buf = (s.buf+b).split(b'\n'); out = []
        for x in l:
            try: m = json.loads(x)
            except ValueError: continue
            if isinstance(m, dict): out.append(m)
        return out
    def close(s):
        if s.p: s.p.kill(); s.p.wait(); s.p.stdout.close(); s.p = None
def source_command(o): return [sys.executable, '-m', 'shared.xr', 'stream', '--rate', str(o.rate), '--back-ms', str(o.back_ms), *(['--hands'] if o.hands else [])]
def run(o, stop, command=None, spare=SPARE, states=None):
    """Until stop() is true or the disk is nearly full. Losing the headset or the room never ends it"""
    room = {'now': (None, 'the room service is not running')}
    def read():
        for m in states or follow():
            p = m and m['position']; r = p and p['spaces'].get('openxr_stage')
            room['now'] = (r, None) if r else (None, (p.get('reason') or 'no position in the PC space') if p else 'the room service is not running')
    threading.Thread(target=read, daemon=True).start(); time.sleep(.3); src, vmc, rec, f, path, why = Source(command or source_command(o)), Vmc(o.vmc) if o.vmc else None, None, None, None, 'stopped'
    try:
        if o.folder:
            d = pathlib.Path(o.folder); d.mkdir(parents=True, exist_ok=True); n = time.strftime('%Y-%m-%d_%H-%M-%S')+(f'_{o.name}' if o.name else ''); path = d/f'{n}.jsonl'
            if shutil.disk_usage(d).free < spare: raise OSError('the disk is nearly full')
            f = open(path, 'x'); rec = Recording(f, o.rate, o.hands); print('recording to', path, flush=True)
        checked = 0.
        while not stop():
            got = src.lines(); r, reason = room['now']
            if got is None: print('no tracking right now, waiting for it', flush=True); got = []; rec and rec.lost('no tracking')
            if rec: rec.set_room(r, reason)
            for m in got:
                if rec: rec.add(m)
                if vmc: vmc.add(m, r if o.space == 'room' else pose.IDENTITY)
            if f and time.monotonic()-checked > 1:
                checked = time.monotonic(); f.flush()
                if shutil.disk_usage(path.parent).free < spare: why = 'the disk is nearly full'; print(why, flush=True); break
    finally:
        src.close()
        if vmc: vmc.close()
        if rec:
            try: rec.end(why); print(f'{rec.frames} moments in {path}', flush=True)
            finally: f.close()
    return path
def read(path):
    """Yields every moment as dict(t, raw={device: 7 numbers}, room={device: 7 numbers} or None, inputs, hands, guess), and dict(t, lost=...) for gaps"""
    room = None
    with open(path) as f:
        h = json.loads(f.readline())
        if h.get('format') != FORMAT or h.get('version') != VERSION: raise ValueError('not a recording of this format')
        for l in f:
            if not l.endswith('\n'): break                     # cut off by a crash
            m = json.loads(l)
            if 'room' in m: room = m['room']
            if 'lost' in m: yield dict(t=m['t'], lost=m['lost'])
            if 'p' in m: yield dict(t=m['t'], raw=m['p'], room={k: in_room(room, v) for k, v in m['p'].items()} if room else None, inputs=m.get('i', {}), hands=m.get('h', {}), guess=m.get('guess', []))
def info(path):
    n = 0; first = last = None; kept, known, gaps, dev = {}, 0, 0, {}; end = 'not finished: it was cut off'
    with open(path) as f:
        for l in f:
            try: m = json.loads(l)
            except ValueError: break
            if 'devices' in m: dev |= m['devices']
            if 'end' in m: end = m['end']
    for m in read(path):
        if 'lost' in m: gaps += 1; continue
        n += 1; first = m['t'] if first is None else first; last = m['t']; known += m['room'] is not None
        for k in m['raw']: kept[k] = kept.get(k, 0)+1
    print(f"{n} moments over {(last or 0)-(first or 0):.1f} s, {gaps} gaps, room known in {100*known/max(n, 1):.0f}%, ended: {end}")
    for k, c in sorted(kept.items()): print(f"  {k}: {dev.get(k, {}).get('name', '?')}, tracked {100*c/n:.0f}%")
def to_csv(path, out, raw=False):
    from .xr import INPUTS, VEC
    rows = [m for m in read(path) if 'raw' in m]; dev = sorted({k for m in rows for k in m['raw']}); ins = [(h, n) for h in ('left', 'right') for n in INPUTS if any(n in m['inputs'].get(h, {}) for m in rows)]
    with open(out, 'w', newline='') as f:
        w = csv.writer(f); head = ['t']+[f'{d}.{a}' for d in dev for a in ('x', 'y', 'z', 'qx', 'qy', 'qz', 'qw')]
        for h, n in ins: head += [f'{h}.{n}.x', f'{h}.{n}.y'] if INPUTS[n][0] == VEC else [f'{h}.{n}']
        w.writerow(head)
        for m in rows:
            p = m['raw'] if raw else m['room'] or {}; r = [m['t']]
            for d in dev: r += [round(x, 5) for x in p[d]] if d in p else ['']*7
            for h, n in ins: v = m['inputs'].get(h, {}).get(n); r += (v or ['', '']) if INPUTS[n][0] == VEC else ['' if v is None else v]
            w.writerow(r)
    print(len(rows), 'rows')
def active(): return sp.run(['systemctl', '--user', 'is-active', '--quiet', UNIT]).returncode == 0
def main(argv):
    a = argparse.ArgumentParser(prog='python3 -m shared.mocap', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('what', choices=('start', 'stop', 'status', 'record', 'live', 'info', 'csv')); a.add_argument('files', nargs='*')
    a.add_argument('--rate', type=float, default=60, help='moments per second (60)'); a.add_argument('--hands', action='store_true', help='also finger joints; the headset then has to track hands'); a.add_argument('--back-ms', type=float, default=50, help='how far behind now to read, so positions are measured and not predicted (50)')
    a.add_argument('--vmc', nargs='?', const='127.0.0.1:39539', help='also send VMC (OSC) to a program on this PC'); a.add_argument('--space', choices=('raw', 'room'), default='raw', help='coordinates for --vmc'); a.add_argument('--folder', default=str(OUT)); a.add_argument('--name', default='', help='added to the file name'); a.add_argument('--raw', action='store_true'); o = a.parse_args(argv)
    if not 1 <= o.rate <= 200: a.error('--rate: 1 to 200')
    if o.name and not all(c.isalnum() or c in '-_' for c in o.name): a.error('--name: letters, digits, - and _')
    if o.what == 'info': return info(o.files[0])
    if o.what == 'csv': return to_csv(o.files[0], o.files[1], o.raw)
    if o.what == 'stop': return print('was not recording') if not active() else (sp.run(['systemctl', '--user', 'stop', UNIT], check=True), print(sp.run(['journalctl', '--user', '-u', UNIT, '-n', '3', '-o', 'cat', '--no-pager'], capture_output=True, text=True).stdout.strip()))[0] and None
    if o.what == 'status': return print('recording' if active() else 'not recording')
    if o.what == 'start':
        if active(): sys.exit('already recording')
        args = argv[:]; args[args.index('start')] = 'record'
        return sp.run(['systemd-run', '--user', '--quiet', '--collect', f'--unit={UNIT}', f'--working-directory={HERE}', '--', sys.executable, '-m', 'shared.mocap', *args], check=True) and print('recording, until: python3 -m shared.mocap stop')
    if o.what == 'live': o.folder = None; o.vmc = o.vmc or '127.0.0.1:39539'
    done = threading.Event()
    for g in (signal.SIGTERM, signal.SIGINT): signal.signal(g, lambda *_: done.set())
    run(o, done.is_set)
if __name__ == '__main__':
    try: main(sys.argv[1:])
    except (OSError, ValueError, IndexError, sp.CalledProcessError) as e: sys.exit(f'failed: {e}')
