#!/usr/bin/env python3
"""Talk to the room service. As a library: ask(op=...), follow(). As a command: python3 -m shared.client
  status                              the current state
  watch                               every change, one line each
  rect ID NAME A B C                  rectangle (monitor, picture) from three touched check points: top left, top right, bottom left
  point ID NAME N                     a point from a touched check point
  zone ID NAME N WIDTH DEPTH          a zone on the floor around a touched check point, 2.5 m high
  zone-around ID NAME A B [C...]      a zone around touched check points, 0.2 m larger, 2.5 m high. The side A-B sets its direction
  zone-box ID NAME BOX [EXTRA]        a zone the size of a box, EXTRA metres larger on each side. (A trigger can also use the box itself)
  events                              events of trigger zones, one line each
  put FILE                            add or replace a thing, from a JSON file
  remove ID"""
import json, pathlib, socket, sys, time
from . import things
from .server import HERE, socket_path
def connect(path=None, timeout=5): c = socket.socket(socket.AF_UNIX); c.settimeout(timeout); c.connect(path or socket_path()); return c
def ask(path=None, timeout=5, **m):
    with connect(path, timeout) as c, c.makefile('rb') as f:
        c.sendall((json.dumps(m)+'\n').encode()); r = json.loads(f.readline() or b'{"ok": false, "error": "no answer"}')
    if not r['ok']: raise ValueError(r['error'])
    return r
def follow(path=None, wait=2, events=False):
    """Every new state, for ever, and with `events` also those of trigger zones (event: trigger). None whenever the service is not there: treat that as position unknown"""
    while True:
        try:
            with connect(path) as c, c.makefile('rb') as f:
                c.settimeout(None); c.sendall((json.dumps(dict(op='subscribe', events=events))+'\n').encode())
                while l := f.readline(): yield json.loads(l)
        except OSError: pass
        yield None; time.sleep(wait)
def touched(n, room, folder=HERE/'room'):
    """Last touch of a check point, in room coordinates"""
    r = [q for q in map(json.loads, open(pathlib.Path(folder)/'checks.jsonl')) if q.get('point') == int(n) and q['room'] == room]
    if not r: raise ValueError(f'point {n} has not been touched in this room')
    return r[-1]['at']
def main(a):
    if not a or a[0] in ('-h', '--help'): return print(__doc__)
    if a[0] == 'status': return print(json.dumps(ask(op='get'), indent=1))
    if a[0] == 'watch':
        for s in follow(): print(json.dumps(s), flush=True)
    if a[0] == 'events':
        for s in follow(events=True):
            if s and s['event'] == 'trigger': print(json.dumps(s), flush=True)
    if a[0] == 'remove': ask(op='remove', id=a[1]); return print('removed')
    if a[0] == 'put': return ask(op='put', thing=json.load(open(a[1]))) and print('saved')
    st = ask(op='get')
    if not st['room']: raise ValueError('no room is saved')
    room = st['room']['id']; t = dict(id=a[1], name=a[2], type='zone' if a[0].startswith('zone-') else a[0])
    if a[0] == 'zone-box':
        b = next((x for x in st['things'] if x['id'] == a[3] and x['type'] == 'box'), None)
        if not b: raise ValueError(f'no box called {a[3]}. There are: '+(', '.join(x['id'] for x in st['things'] if x['type'] == 'box') or 'none'))
        t.update(pose=b['pose'], size=[x+2*float(a[4] if len(a) > 4 else 0) for x in b['size']]); ask(op='put', room=room, thing=t); return print('saved')
    at = [touched(n, room) for n in (a[3:6] if a[0] == 'rect' else a[3:] if a[0] == 'zone-around' else a[3:4])]
    if a[0] == 'rect': t.update(things.rect_from_corners(*at))
    elif a[0] == 'point': t.update(pose=dict(position=at[0]))
    elif a[0] == 'zone-around': t.update(things.zone_around(at))
    elif a[0] == 'zone': t.update(pose=dict(position=at[0]), size=[float(a[4]), 2.5, float(a[5])])
    else: raise ValueError(f'unknown command {a[0]}')
    ask(op='put', room=room, thing=t); print('saved')
if __name__ == '__main__':
    try: main(sys.argv[1:])
    except (OSError, ValueError, IndexError) as e: sys.exit(f'failed: {e}')
    except KeyboardInterrupt: pass
