#!/usr/bin/env python3
"""Trigger zones: notices when the head enters or leaves a zone. It ONLY LOGS what it would do; nothing is started.
Usage: python3 -m shared.zones [--log FILE] [--wayvrctl PROGRAM]     the head position comes from WayVR, twice a second"""
import argparse, json, subprocess, sys, threading, time
from . import pose
from .client import follow
from .server import HERE
def outside(zone, p):
    """How far a point in room coordinates is outside the zone, in metres. 0 or less is inside"""
    q = pose.apply(pose.inverse(zone['pose']), p); d = [abs(q[i])-zone['size'][i]/2 for i in range(3)]
    return max(d[0], d[2]) if zone['ignore_height'] else max(d)
class Zones:
    """enter: inside for enter_after seconds. leave: more than margin outside for leave_after seconds. In the margin nothing changes"""
    def __init__(s): s.inside, s.since, s.zones = set(), {}, {}
    def set(s, zones):
        new = {z['id']: z for z in zones}
        for i in list(s.inside | set(s.since)):
            if new.get(i) != s.zones.get(i): s.inside.discard(i); s.since.pop(i, None)
        s.zones = new
    def lost(s): s.since.clear()                      # position unknown: no event, and waiting starts again afterwards
    def step(s, head, now):
        """Head position in room coordinates (None: unknown). Returns [(event, zone)]"""
        if head is None: s.lost(); return []
        out = []
        for i, z in s.zones.items():
            d, was = outside(z, head), i in s.inside
            if not (d > z['margin'] if was else d <= 0): s.since.pop(i, None); continue
            if now-s.since.setdefault(i, now) >= z['leave_after' if was else 'enter_after']: s.since.pop(i); (s.inside.discard if was else s.inside.add)(i); out.append(('leave' if was else 'enter', z))
        return out
def head(ctl):
    """Head position in the PC's STAGE space, or None"""
    try: v = json.loads(subprocess.run([ctl, 'input-state'], capture_output=True, text=True, timeout=2).stdout)['hmd_pos']; return v if any(v) else None
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired): return None
def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('--log', default=HERE/'room/zones.log'); a.add_argument('--wayvrctl', default='wayvrctl'); o = a.parse_args(); now = {}
    def read():
        for m in follow(): now['state'] = m
    threading.Thread(target=read, daemon=True).start(); Z = Zones(); print('watching', flush=True)
    while True:
        time.sleep(.5); m = now.get('state'); space = m and m['position']['spaces'].get('openxr_stage')
        if m: Z.set([t for t in m['things'] if t['type'] == 'zone'])
        h = head(o.wayvrctl) if space and Z.zones else None
        for e, z in Z.step(pose.apply(pose.inverse(space), h) if h else None, time.monotonic()):
            r = dict(time=time.strftime('%Y-%m-%d %H:%M:%S'), event=e, zone=z['id'], name=z['name'], would_do=z.get(f'on_{e}'))
            print(json.dumps(r), flush=True)
            with open(o.log, 'a') as f: f.write(json.dumps(r)+'\n')
if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: pass
