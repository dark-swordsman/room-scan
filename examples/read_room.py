#!/usr/bin/env python3
"""Smallest possible reader of the shared room: prints where every thing is in the PC's OpenXR STAGE space, on each change.
Copy it into your own project; it needs nothing from this one."""
import json, os, socket
def place(p, v):
    """Room coordinates -> the space of pose p"""
    x, y, z, w = p['orientation']; a, b, c = v; t = 2*(y*c-z*b), 2*(z*a-x*c), 2*(x*b-y*a)
    return [round(q, 3) for q in (a+w*t[0]+y*t[2]-z*t[1]+p['position'][0], b+w*t[1]+z*t[0]-x*t[2]+p['position'][1], c+w*t[2]+x*t[1]-y*t[0]+p['position'][2])]
s = socket.socket(socket.AF_UNIX); s.connect(os.environ.get('ROOM_REFERENCE_SOCKET') or os.environ['XDG_RUNTIME_DIR']+'/room-reference.sock')
s.sendall(b'{"op": "subscribe"}\n')
for line in s.makefile():
    m = json.loads(line); p = m['position']; room = p['spaces'].get('openxr_stage')
    if not room: print('position', p['status'], '-', p.get('reason', 'no PC OpenXR session'), flush=True); continue   # never use an old position
    for t in m['things']: print(t['name'], t['type'], place(room, t['pose']['position']), flush=True)
