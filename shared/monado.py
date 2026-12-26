#!/usr/bin/env python3
"""Reads or sets the offset of the STAGE space of a running Monado or WiVRn server, through its libmonado.
Usage: python3 -m shared.monado LIBMONADO get|watch|set [x y z qx qy qz qw]
The library must come from the same version as the server. With the WiVRn Flatpak: .../files/lib/wivrn/libmonado_wivrn.so"""
import ctypes as C, json, sys, time
from . import pose
STAGE = 3
class Pose(C.Structure): _fields_ = [(k, C.c_float) for k in ('qx', 'qy', 'qz', 'qw', 'x', 'y', 'z')]
class Monado:
    def __init__(s, lib):
        s.lib = C.CDLL(lib); s.root = C.c_void_p(); s.lib.mnd_root_create.argtypes = [C.POINTER(C.c_void_p)]
        for f in ('get', 'set'): getattr(s.lib, f'mnd_root_{f}_reference_space_offset').argtypes = [C.c_void_p, C.c_int, C.POINTER(Pose)]
        s.ok(s.lib.mnd_root_create(C.byref(s.root)), 'connect')
    def ok(s, r, what):
        if r: raise OSError(f'could not {what}: libmonado error {r}')
    def get(s): p = Pose(); s.ok(s.lib.mnd_root_get_reference_space_offset(s.root, STAGE, C.byref(p)), 'read the offset'); return dict(position=[p.x, p.y, p.z], orientation=[p.qx, p.qy, p.qz, p.qw])
    def set(s, p): p = pose.check(p); s.ok(s.lib.mnd_root_set_reference_space_offset(s.root, STAGE, C.byref(Pose(*p['orientation'], *p['position']))), 'set the offset')
if __name__ == '__main__':
    m = Monado(sys.argv[1])
    if sys.argv[2] == 'set': v = list(map(float, sys.argv[3:])); m.set(dict(position=v[:3], orientation=v[3:]))
    elif sys.argv[2] == 'get': print(json.dumps(m.get()))
    else:
        old, t = None, 0
        while True:
            p = m.get()
            if pose.differs(p, old, .1, .01) or time.monotonic()-t > 5: print(json.dumps(p), flush=True); old, t = p, time.monotonic()
            time.sleep(.1)
