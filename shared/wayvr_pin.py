#!/usr/bin/env python3
"""PROTOTYPE. Puts WayVR windows on real things in the room. Three ways, see docs/SHARED-ROOM.md:
  live WAYVRCTL WINDOW=RECT...        while WayVR runs. Needs a WayVR with our small overlay-place patch
  file STATE.json5 WINDOW=RECT...     writes them into a copy of WayVR's saved layout (zz-saved-state.json5). WayVR reads it only when it starts
  align LIBMONADO                     moves the PC's STAGE space onto the room after each find, so windows WayVR saved as "Static" fit again
WINDOW is WayVR's name (DP-1), RECT the id of a rectangle. Windows keep their shape and fill the rectangle as far as that allows."""
import json, os, pathlib, subprocess, sys
from . import pose
from .client import ask, follow
LIVE = pathlib.Path(os.environ.get('XDG_CONFIG_HOME') or pathlib.Path.home()/'.config')/'wayvr'
def transform(space, rect, aspect=None, lift=.005):
    """WayVR's 12 numbers: x, y and z axis, then position. The axes are as long as the longer side of the window.
    lift: metres in front of the surface"""
    p = pose.mul(space, rect['pose']); w, h = rect['size']; x, y, z = pose.axes(p['orientation'])
    if aspect: w, h = min(w, h*aspect), min(h, w/aspect)
    k = max(w, h); return [round(c*k, 7) for v in (x, y, z) for c in v]+[round(p['position'][i]+z[i]*lift, 7) for i in range(3)]
def rects(state, pairs):
    by = {t['id']: t for t in state['things'] if t['type'] == 'rect'}; out = {}
    for a in pairs:
        w, r = a.split('=')
        if r in by: out[w] = by[r]
        else: print(f'no rectangle called {r}', file=sys.stderr)
    return out
def into_state(text, places):
    """WayVR's saved layout with the windows fixed in every set that has them. Hidden windows stay hidden"""
    d = json.loads(text)
    for s in d['sets']:
        for part in ('overlays', 'hidden_overlays'):
            for n, o in s[part].items():
                if n in places: o.update(positioning='Static', saved_transform=places[n], curvature=None, align_to_hmd=False)
    return json.dumps(d, indent=2)
def aligned(headset_stage, height, home=None):
    """STAGE offset that makes the PC's STAGE space equal to the room's coordinates, or to the pose `home` in the room"""
    p = pose.mul(dict(position=[0, height, 0], orientation=[0, 0, 0, 1]), headset_stage); return pose.mul(p, home) if home else p
def main(a):
    if a[0] == 'file':
        f = pathlib.Path(a[1])
        if LIVE.resolve() in f.resolve().parents: sys.exit("that is WayVR's own config: work on a copy")
        st = ask(op='get'); space = st['position']['spaces'].get('openxr_stage')
        if not space: sys.exit(f"no position: {st['position'].get('reason', 'no PC OpenXR session')}")
        f.write_text(into_state(f.read_text(), {w: transform(space, r) for w, r in rects(st, a[2:]).items()})); return print('written')
    done = None
    for st in follow():
        p = st['position'] if st else {}; space = p.get('spaces', {}).get('openxr_stage')
        if not space: continue                       # leave windows where they are; never place them by an old position
        if a[0] == 'live':
            new = {w: transform(space, r) for w, r in rects(st, a[2:]).items()}
            for w, t in new.items():
                if done and all(abs(x-y) < 1e-3 for x, y in zip(done.get(w, [9]*12), t)): continue
                r = subprocess.run([a[1], 'overlay-place', w, *map(str, t)], capture_output=True, text=True); print(w, 'placed' if r.returncode == 0 else 'failed: '+r.stderr.strip(), flush=True)
            done = new
        elif p['found_at'] != done:                  # once per find: after that the user may move the space by hand
            from .monado import Monado
            home = next((t['pose'] for t in st['things'] if t['id'] == 'home'), None); Monado(a[1]).set(aligned(p['spaces']['headset_stage'], p.get('assumed_height_offset', p.get('height_offset', 0)), home)); done = p['found_at']; print('STAGE aligned with the room', flush=True)
if __name__ == '__main__':
    if len(sys.argv) < 3 or sys.argv[1] not in ('live', 'file', 'align'): sys.exit(__doc__)
    try: main(sys.argv[1:])
    except KeyboardInterrupt: pass
