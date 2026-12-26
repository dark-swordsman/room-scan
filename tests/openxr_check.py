#!/usr/bin/env python3
"""The PC side against a real Monado: follows the STAGE offset, and the align way of wayvr_pin. Moves the STAGE space, so
only use it on a test runtime (XRT_COMPOSITOR_NULL=1 SIMULATED_ENABLE=1), never on the one you play on.
Usage, with XDG_RUNTIME_DIR of the test runtime: python3 -m tests.openxr_check LIBMONADO"""
import json, os, pathlib, subprocess as sp, sys, tempfile, time
from shared import pose
from shared.client import ask
from tests.test_shared import MONITOR, TOP, make_room, some_pose
if os.environ.get('XDG_RUNTIME_DIR') == f'/run/user/{os.getuid()}': sys.exit('this is your own session: use a test runtime')
def offset(*v): return json.loads(sp.run([sys.executable, '-m', 'shared.monado', sys.argv[1], *(('set', *map(str, v)) if v else ('get',))], cwd=TOP, capture_output=True, text=True, check=True).stdout or 'null')
def set_offset(p): offset(*p['position'], *p['orientation'])
def wait(f, what, secs=5):
    e = time.monotonic()+secs
    while not (r := f()):
        if time.monotonic() > e: raise SystemExit(f'FAILED: {what}')
        time.sleep(.05)
    print('ok:', what); return r
with tempfile.TemporaryDirectory() as d:
    sock = d+'/s'; os.environ['ROOM_REFERENCE_SOCKET'] = sock; make_room(d+'/room'); set_offset(pose.IDENTITY); ps = [sp.Popen([sys.executable, '-m', 'shared.server', '--room', d+'/room', '--openxr', sys.argv[1], '--height-offset', '.25'], cwd=TOP)]
    try:
        time.sleep(1); H = some_pose(True); up = dict(position=[0, .25, 0], orientation=[0, 0, 0, 1]); ask(op='found', pose=H, session='a', room='roomA'); ask(op='put', thing=MONITOR)
        def stage(): ask(op='headset', session='a'); return ask(op='get')['position']['spaces'].get('openxr_stage')
        near = lambda p: (lambda x: x and not pose.differs(x, p, 1, .1))(stage()); wait(lambda: near(pose.mul(up, H)), 'position in the PC space')
        for i in range(3): S = some_pose(True); set_offset(S); t = time.monotonic(); wait(lambda: near(pose.mul(pose.inverse(S), pose.mul(up, H))), f'follows a dragged space'); print(f'   after {time.monotonic()-t:.2f} s')
        ps.append(sp.Popen([sys.executable, '-m', 'shared.wayvr_pin', 'align', sys.argv[1]], cwd=TOP)); wait(lambda: near(pose.IDENTITY), 'align: the PC space is the room')
        S = some_pose(True); set_offset(S); time.sleep(1); print('ok: a drag afterwards is left alone' if not pose.differs(offset(), S, 1, .1) else 'FAILED: undid a drag')
        H = some_pose(True); ask(op='found', pose=H, session='a', room='roomA'); wait(lambda: near(pose.IDENTITY), 'align: again after the next find')
    finally:
        for p in ps: p.terminate(); p.wait()
        set_offset(pose.IDENTITY)
