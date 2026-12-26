#!/usr/bin/env python3
"""Trigger zones: notices when the head or a hand enters, leaves or stays in a zone, and does what the config file says.
Without `enabled = true` in that file it only logs. Guide: docs/TRIGGERS.md
  python3 -m shared.zones                         watch, until stopped
  python3 -m shared.zones test                    check the config file and say what each trigger would do
  python3 -m shared.zones test ZONE enter|leave|stay [--do]     only the triggers of one event; --do really does them, once"""
import argparse, json, math, os, queue, subprocess, sys, threading, time
from . import actions, pose, things
from .client import ask, follow
from .server import HERE
GAP = 10                                           # s without a position after which we start over: what happened meanwhile is not an event
def outside(zone, p):
    """How far a point in room coordinates is outside the zone, in metres. 0 or less is inside"""
    q = pose.apply(pose.inverse(zone['pose']), p); d = [abs(q[i])-zone['size'][i]/2 for i in range(3)]
    return max(d[0], d[2]) if zone['ignore_height'] else max(d)
class Zones:
    """enter: inside for enter_after seconds. leave: more than margin outside for leave_after seconds. In the margin nothing changes.
    quiet: at the start, after a gap and when a zone changes, being inside already is not an event"""
    def __init__(s, quiet=False): s.inside, s.since, s.zones, s.quiet, s.new = set(), {}, {}, quiet, set()
    def set(s, zones):
        new = {z['id']: z for z in zones}
        for i in set(s.zones) | set(new):
            if new.get(i) != s.zones.get(i): s.inside.discard(i); s.since.pop(i, None); s.new.add(i)
        s.zones = new; s.new &= set(new)
    def restart(s): s.inside.clear(); s.since.clear(); s.new = set(s.zones)
    def lost(s): s.since.clear()                      # position unknown: no event, and waiting starts again afterwards
    def step(s, head, now):
        """Position in room coordinates, or a list of them of which the innermost counts. None: unknown. Returns [(event, zone)]"""
        if head is None: s.lost(); return []
        out = []
        for i, z in s.zones.items():
            d = min(outside(z, p) for p in (head if isinstance(head[0], list) else [head]))
            if s.quiet and i in s.new:
                s.new.discard(i)
                if d <= z['margin']: s.inside.add(i); continue
            was = i in s.inside
            if not (d > z['margin'] if was else d <= 0): s.since.pop(i, None); continue
            if now-s.since.setdefault(i, now) >= z['leave_after' if was else 'enter_after']: s.since.pop(i); (s.inside.discard if was else s.inside.add)(i); out.append(('leave' if was else 'enter', z))
        return out
def usable(state):
    """Zones, and boxes used as zones, by id"""
    out = {}
    for t in state['things']:
        if t['type'] == 'zone': out[t['id']] = t
        if t['type'] == 'box': out[t['id']] = things.check(dict({k: t[k] for k in ('id', 'name', 'pose', 'size')}, type='zone'))
    return out
class Engine:
    """Decides which triggers fire. No clock, no input and no action of its own, so tests can run hours in a moment"""
    def __init__(s, triggers): s.triggers = triggers; s.who = {w: Zones(quiet=True) for w in {t['who'] for t in triggers}}; s.stay, s.done, s.seen, s.found, s.used = {}, {}, {}, None, {}
    def step(s, state, points, now):
        """state: of the room service or None. points: head, left, right in the PC's STAGE space. Returns [(trigger, zone, event, why not)]"""
        p = state and state['position']; space = p and p['status'] == 'known' and p['spaces'].get('openxr_stage')
        if state: z = usable(state); [e.set([z[i] for i in {t['zone'] for t in s.triggers if t['who'] == w} if i in z]) for w, e in s.who.items()]
        if space and p.get('found_at') != s.found: s.restart(); s.found = p.get('found_at')       # a new find moves the coordinates, not the person
        out = []
        for w, e in s.who.items():
            events = []
            at = s.places(w, points if space else {}, now)
            if at is None: e.step(None, now)
            else:
                if now-s.seen.get(w, -math.inf) > GAP: e.restart(); s.stay = {k: v for k, v in s.stay.items() if k[0] != w}
                s.seen[w] = now; events = e.step([pose.apply(pose.inverse(space), a) for a in at], now)
            for ev, z in events:
                if ev == 'enter': s.stay[w, z['id']] = (now, set())
                else: s.stay.pop((w, z['id']), None)
                out += [s.allow(t, z, ev, now) for t in s.triggers if (t['who'], t['zone'], t['when']) == (w, z['id'], ev)]
            for t in s.triggers:
                k = w, t['zone']
                if t['when'] == 'stay' and t['who'] == w and k in s.stay and t['zone'] in e.inside and s.seen.get(w) == now and t['n'] not in s.stay[k][1] and now-s.stay[k][0] >= t['after']:
                    s.stay[k][1].add(t['n']); out.append(s.allow(t, e.zones[t['zone']], 'stay', now))
        return out
    def places(s, w, points, now):
        """`hand` is both hands together, so changing hands is not an event. One that was there a moment ago and isn't now makes it unknown"""
        c = [points[h] for h in (('left', 'right') if w == 'hand' else (w,)) if points.get(h)]
        if w == 'hand':
            for h in ('left', 'right'):
                if points.get(h): s.used[h] = now
            if any(not points.get(h) and now-t < GAP for h, t in s.used.items()): return None
        return c or None
    def restart(s): [e.restart() for e in s.who.values()]; s.stay.clear()
    def allow(s, t, z, ev, now):
        last = s.done.get(t['n'])
        if last is not None and now-last < t['cooldown']: return t, z, ev, f"still in its cooldown of {t['cooldown']:g} s"
        s.done[t['n']] = now; return t, z, ev, None
def head(ctl):
    """Head position in the PC's STAGE space, or None"""
    try: v = json.loads(subprocess.run([ctl, 'input-state'], capture_output=True, text=True, timeout=2).stdout)['hmd_pos']; return v if any(v) else None
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired): return None
class Tracking:
    """Where head and hands are. From WayVR (head only), or straight from the VR server with shared.xr"""
    def __init__(s, kind, ctl, command=None): s.kind, s.ctl, s.command, s.now, s.src = kind, ctl, command or [sys.executable, '-m', 'shared.xr', 'stream', '--rate', '10'], ({}, 0.), None
    def points(s):
        if s.kind == 'wayvr': h = head(s.ctl); return {'head': h} if h else {}
        if s.src is None:
            from .mocap import Source
            s.src = Source(s.command); threading.Thread(target=s.read, args=(s.src,), daemon=True).start()
        p, t = s.now; return p if time.monotonic()-t < 1 else {}
    def read(s, src):
        while s.src is src:
            for m in src.lines() or []:
                if 'p' in m: s.now = {k: v[:3] for k, v in m['p'].items() if k in ('head', 'left', 'right') and k not in m.get('guess', [])}, time.monotonic()
        src.close()
    def rest(s): s.src = None; s.now = {}, 0.           # not needed while the room is unknown
class Watch:
    """The program: config, tracking, log and actions around the engine"""
    def __init__(s, o): s.o, s.stamp, s.conf, s.engine, s.state = o, 'new', None, None, None; s.todo = queue.Queue(maxsize=20); threading.Thread(target=s.work, daemon=True).start(); threading.Thread(target=s.read, daemon=True).start()
    def read(s):
        for m in follow():
            if m is None or 'position' in m: s.state = m
    def log(s, **m):
        r = dict(time=time.strftime('%Y-%m-%d %H:%M:%S'), **m); print(json.dumps(r), flush=True)
        try:
            with open(s.o.log, 'a') as f: f.write(json.dumps(r)+'\n')
        except OSError as e: print('no log:', e, flush=True)
    def reload(s):
        """A changed file is read again. While it has a mistake nothing happens at all, rather than what it said before"""
        try: st = os.stat(s.o.config); stamp = st.st_mtime_ns, st.st_size, st.st_mode
        except OSError: stamp = None
        if stamp == s.stamp: return
        s.stamp = stamp
        try: s.conf = actions.load(s.o.config)
        except actions.Bad as e: s.conf = s.engine = None; return s.log(problem=str(e), doing='nothing until it is fixed')
        t = s.conf['triggers']; kind = s.conf['tracking']; kind = kind if kind != 'auto' else 'openxr' if any(x['who'] != 'head' for x in t) else 'wayvr'
        s.engine = Engine(t); s.track = Tracking(kind, s.o.wayvrctl); s.log(config='read', triggers=len(t), tracking=kind, mode='on' if s.conf['enabled'] else 'only logging')
    def work(s):
        """One action after another, away from the watching"""
        while True:
            t, z, ev, conf = s.todo.get()
            if conf is not s.conf: continue            # changed or broken meanwhile
            try: s.log(trigger=t['n'], did=actions.describe(t), result=actions.perform(t, z, ev, s.o.wayvrctl))
            except (OSError, ValueError, subprocess.SubprocessError) as e: s.log(trigger=t['n'], failed=actions.describe(t), error=str(e))
    def turn(s):
        s.reload()
        if not s.engine: return
        st = s.state; known = st and st['position']['status'] == 'known' and 'openxr_stage' in st['position']['spaces']
        if not known or not s.conf['triggers']: s.track.rest(); s.engine.step(st, {}, time.monotonic()); return
        points = s.track.points()
        if s.state is not st: return                   # the position changed while we were asking: take both again
        for t, z, ev, no in s.engine.step(st, points, time.monotonic()):
            s.log(event=ev, zone=z['id'], name=z['name'], who=t['who'], trigger=t['n'], **({'skipped': no} if no else {'doing' if s.conf['enabled'] else 'would_do': actions.describe(t)}))
            if s.conf['enabled'] and not no:
                try: s.todo.put_nowait((t, z, ev, s.conf))
                except queue.Full: s.log(trigger=t['n'], failed='too many actions are waiting')
def test(o):
    c = actions.load(o.config); print(f"{len(c['triggers'])} triggers, {'ON: actions are really done' if c['enabled'] else 'only logging. Set enabled = true to turn on'}")
    try: st = ask(op='get')
    except OSError: st = None; print('the room service is not running, so zones cannot be checked')
    z = usable(st) if st else {}; hit = 0
    for t in c['triggers']:
        if o.zone and (t['zone'], t['when']) != (o.zone, o.event): continue
        hit += 1; when = f"after {t['after']:g} s in" if t['when'] == 'stay' else f"on {t['when']} of"; print(f"{t['n']}. {t['who']}, {when} {t['zone']}: {actions.describe(t)}"+('' if not st or t['zone'] in z else '   <- NO ZONE OR BOX WITH THIS ID'))
        if o.do: print('   ', actions.perform(t, z.get(t['zone'], dict(id=t['zone'])), t['when'], o.wayvrctl))
    if o.zone and not hit: print('no trigger for that')
    if st and not o.zone: print('zones and boxes:', ', '.join(sorted(z)) or 'none'); p = st['position']; print('room position:', p['status'], '' if p['status'] == 'known' else f"({p.get('reason')})", '' if p['status'] != 'known' or 'openxr_stage' in p['spaces'] else '- but not in the PC space: the room service needs --openxr, see docs/SHARED-ROOM.md')
def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('what', nargs='?', choices=('watch', 'test'), default='watch'); a.add_argument('zone', nargs='?'); a.add_argument('event', nargs='?', choices=actions.WHEN)
    a.add_argument('--do', action='store_true'); a.add_argument('--config', default=actions.default()); a.add_argument('--log', default=HERE/'room/zones.log'); a.add_argument('--wayvrctl', default='wayvrctl'); o = a.parse_args()
    if o.what == 'test':
        if o.zone and not o.event or o.do and not o.zone: a.error('name a zone and enter, leave or stay')
        return test(o)
    w = Watch(o); print('watching', flush=True)
    while True: w.turn(); time.sleep(.25)
if __name__ == '__main__':
    try: main()
    except actions.Bad as e: sys.exit(f'failed: {e}')
    except (OSError, ValueError) as e: sys.exit(f'failed: {e}')
    except KeyboardInterrupt: pass
