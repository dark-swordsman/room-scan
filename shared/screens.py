#!/usr/bin/env python3
"""Screen zones: while your head is in one, WayVR shows the screens you arranged for it, at their places in the real room.
Outside, your normal WayVR sets are back. Zones are made and arranged in the headset (WiVRn Piano, page Room). Guide: docs/SCREENS.md
  python3 -m shared.screens [--wayvrctl FILE]     needs a WayVR with our room-set command"""
import argparse, json, math, pathlib, queue, re, subprocess, sys, threading, time
from . import pose
from .client import ask, follow
from .server import HERE, write
from .zones import Zones, usable
class Ctl:
    """One lasting connection to WayVR. After each command it asks for the input state, whose answer marks the end"""
    def __init__(s, program): s.program, s.p = program, None
    def ask(s, command, timeout=3.):
        """(state of the room set, head in STAGE space or None). OSError if WayVR does not answer"""
        if not s.p or s.p.poll() is not None:
            s.close(); s.p = subprocess.Popen([s.program, 'batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1); s.q = queue.Queue()
            def read(p, q):
                for l in p.stdout: q.put(l)
                q.put(None)
            threading.Thread(target=read, args=(s.p, s.q), daemon=True).start()
        try: s.p.stdin.write(command+'\ninput-state\n'); s.p.stdin.flush()
        except OSError: s.close(); raise
        out, end = None, time.monotonic()+timeout
        while True:
            try: l = s.q.get(timeout=max(0, end-time.monotonic()))
            except queue.Empty: l = None
            if l is None: s.close(); raise OSError('WayVR does not answer')
            try: m = json.loads(l)
            except ValueError: continue
            if 'hmd_pos' in m:
                if out is None: raise ValueError('this WayVR has no room-set command')
                return out, m['hmd_pos'] if any(m['hmd_pos']) else None
            if 'present' in m: out = m
    def close(s):
        if s.p:
            s.p.kill(); s.p.wait()
            for f in (s.p.stdin, s.p.stdout):
                try: f.close()
                except OSError: pass
            s.p = None
def to_room(space, o):
    """An overlay of WayVR (12 numbers: three axes, position) as a place in the room"""
    t = o['transform']; k = math.sqrt(pose.dot(t[:3], t[:3])); q = pose.from_axes(*(pose.unit(t[i:i+3]) for i in (0, 3, 6)))
    return dict(pose=pose.mul(pose.inverse(space), dict(position=t[9:], orientation=q)), scale=k, alpha=o['alpha'], curvature=o['curvature'])
def to_wayvr(space, name, w):
    p = pose.mul(space, w['pose']); return dict(name=name, transform=[round(c*w['scale'], 7) for v in pose.axes(p['orientation']) for c in v]+[round(x, 7) for x in p['position']], alpha=w['alpha'], curvature=w['curvature'])
def same(a, b): return a.keys() == b.keys() and all(not pose.differs(a[n]['pose'], b[n]['pose'], 2, .15) and all(abs(a[n][k]-b[n][k]) < .004 for k in ('scale', 'alpha', 'curvature')) for n in a)
class Layouts:
    """Which screens belong to a zone, and where. One file for each saved room"""
    def __init__(s, folder): s.folder, s.room, s.all = pathlib.Path(folder), None, {}
    def file(s): return s.folder/f'{pathlib.Path(s.room).name}.json'
    def use(s, room, headset=None):
        """headset: where the room before was, in the coordinates of the headset"""
        if room == s.room: return
        old, s.room, s.all = s.all, room, {}
        if not room: return
        if old and headset and not s.file().exists():       # a new scan was saved as the room: its coordinates are those of the headset in that run
            s.all = {z: {n: dict(w, pose=pose.mul(headset, w['pose'])) for n, w in l.items()} for z, l in old.items()}; return s.store()
        try:
            for z, l in json.loads(s.file().read_text())['zones'].items(): s.all[z] = {n: dict(pose=pose.check(w['pose']), **{k: float(w[k]) for k in ('scale', 'alpha', 'curvature')}) for n, w in l.items()}
        except FileNotFoundError: pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e: s.file().rename(s.file().with_suffix('.broken')); print('layout file is broken, kept as .broken:', e, flush=True)
    def put(s, zone, l): s.all[zone] = l; s.store()
    def forget(s, zone): s.all.pop(zone, None); s.store()
    def store(s): write(s.file(), dict(format='room-screens', version=1, room=s.room, zones=s.all))
class Screens:
    """One turn: where is the head, what should WayVR show. No clock of its own, so tests need no waiting"""
    REST = .6                                    # s a screen must rest before its new place is saved
    LOST = 3                                     # s after which an unknown position ends it
    def __init__(s, ctl, layouts, say=print): s.ctl, s.layouts, s.say = ctl, layouts, say; s.seen = Zones(); s.zone = s.arranging = s.dismissed = s.space = s.lost = None; s.at = {}; s.moved = None; s.edited = False; s.first = True; s.status = 'starting', None
    def request(s, what, zone):
        if what == 'arrange': s.arranging = zone; s.dismissed = None; s.say(f'arranging {zone}')
        elif what == 'done' and s.arranging: s.save_now = True; s.say('arranged')
        elif what == 'clear': s.layouts.forget(zone); s.zone = None; s.say(f'{zone}: starts again')
    save_now, headset = False, None
    def show(s, zone, edit):
        l = s.layouts.all.get(zone); c = 'room-set show'+(' --edit' if edit else '')
        return s.ctl.ask(c+(" '"+json.dumps([to_wayvr(s.space, n, w) for n, w in l.items()])+"'" if l else ''))
    def leave(s): s.zone, s.moved, s.edited = None, None, False; return s.ctl.ask('room-set leave')
    def turn(s, state, now):
        if state: s.layouts.use(state['room'] and state['room']['id'], s.headset); s.headset = state['position']['spaces'].get('headset_stage')
        try: now_there, head = s.ctl.ask('room-set get')
        except OSError: s.zone = s.dismissed = None; s.first = True; s.seen.restart(); s.status = 'no-wayvr', None; return
        if s.first:                              # from a run of ours that ended early
            s.first = False
            if now_there['present']: s.leave(); return
        p = state['position'] if state else dict(status='unknown', spaces={}); space = p['spaces'].get('openxr_stage')
        if space: s.lost = None
        # No contact with the headset app says nothing about the coordinates: the screens stay, and so does the way out
        elif state and s.space and p['status'] == 'stale' and p.get('reason') == 'no contact with the headset': space = s.space
        else:
            s.lost = now if s.lost is None else s.lost; s.status = 'no-position', None
            if now-s.lost > s.LOST:
                s.space = None; s.seen.restart()
                if now_there['present']: s.leave()
                s.zone = None
            return
        zones = {i: z for i, z in usable(state).items() if z.get('screens') and z.get('shown', True)}
        if s.arranging and s.arranging not in usable(state): s.say(f'{s.arranging} is gone'); s.arranging = None
        old, s.space = s.space, space
        jumped = old is not None and pose.differs(old, space, 1, .05)
        s.seen.set(list(zones.values())); s.seen.step(head and pose.apply(pose.inverse(space), head), now)
        inside = [i for i in zones if i in s.seen.inside]
        if s.dismissed not in inside: s.dismissed = None
        want = s.arranging or (s.zone if s.zone in inside else next((i for i in inside if s.layouts.all.get(i) and i != s.dismissed), None))
        if s.zone and not now_there['present'] and not s.arranging: s.dismissed, s.zone = s.zone, None; want = None      # ended from within WayVR: not again until the next visit
        if want != s.zone or want and not now_there['present']:
            if now_there['present']: s.leave()
            if want: s.show(want, bool(s.arranging)); s.zone, s.moved = want, None; s.at = dict(s.layouts.all.get(want, {}))
            s.say(f"screens of {want}" if want else 'normal WayVR'); s.save_now = s.save_now and bool(s.arranging)
        elif s.zone:
            edit = now_there['edit']; s.edited = not s.arranging and (s.edited or edit)      # WayVR's own edit mode counts as arranging, too
            if (s.arranging or s.edited) and now_there['visible']:
                s.keep({o['name']: to_room(old or space, o) for o in now_there['overlays']}, now, s.save_now or s.edited and not edit, bool(s.arranging) or edit); s.edited = s.edited and edit
            if s.save_now: s.arranging, s.save_now = None, False; s.show(s.zone, False)
            elif jumped and s.layouts.all.get(s.zone): s.show(s.zone, bool(s.arranging) or edit)
            elif s.arranging and not now_there['edit'] and now_there['visible']: s.show(s.zone, True) if s.layouts.all.get(s.zone) else None
        s.status = ('arranging', s.arranging) if s.arranging else ('inside', s.zone) if s.zone else ('outside', None)
    def keep(s, l, now, at_once, edit):
        """Save what the user arranged, once it rests"""
        old = s.layouts.all.get(s.zone, {})
        if same(l, old): s.moved = None; return
        if at_once: pass
        elif not s.moved or not same(l, s.moved[0]): s.moved = l, now; return
        elif now-s.moved[1] < s.REST: return
        fresh = l.keys()-old.keys(); s.layouts.put(s.zone, l); s.moved = None; s.say(f"{s.zone}: saved {', '.join(sorted(l)) or 'nothing'}")
        if fresh: s.show(s.zone, edit)           # from now on fixed in the room, also if WayVR had tied it to something else
def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('--wayvrctl', default='wayvrctl'); a.add_argument('--layouts', default=HERE/'room/screens'); o = a.parse_args()
    now, todo = {}, queue.Queue(); w = Screens(Ctl(o.wayvrctl), Layouts(o.layouts), lambda t: print(t, flush=True))
    def read():
        for m in follow(events=True):
            if m and m.get('event') == 'trigger':
                if m['name'] == 'screens' and re.fullmatch('arrange|done|clear', m.get('when', '')): todo.put((m['when'], m.get('zone')))
            elif m is None or 'position' in m: now['state'] = m
    threading.Thread(target=read, daemon=True).start(); told = None; at = 0
    try:
        while True:
            try:
                while not todo.empty(): w.request(*todo.get())
                w.turn(now.get('state'), time.monotonic())
            except ValueError as e: w.status = 'old-wayvr', None; print(e, flush=True); time.sleep(5)
            except OSError as e: print('WayVR:', e, flush=True)
            if w.status != told or time.monotonic()-at > 10:
                told, at = w.status, time.monotonic()
                try: ask(op='emit', event=dict(name='screens-state', when=told[0], **(dict(zone=told[1]) if told[1] else {})))
                except (OSError, ValueError): pass
            time.sleep(2 if w.status[0] == 'no-wayvr' else .2)
    finally:
        try: w.zone and w.leave()
        except (OSError, ValueError): pass
        w.ctl.close()
if __name__ == '__main__':
    import signal; signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    try: main()
    except KeyboardInterrupt: pass
