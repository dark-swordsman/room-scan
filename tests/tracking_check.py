#!/usr/bin/env python3
"""Reads tracking next to a running app in the simulated headset of the WiVRn Piano fork (branch with tools/sim, built).
Everything runs in a sandbox of its own; the real VR setup is not touched.
Usage: <python with numpy> tests/tracking_check.py [PATH OF THE FORK]"""
import json, math, os, pathlib, re, subprocess as sp, sys, tempfile, threading, time
TOP = pathlib.Path(__file__).resolve().parent.parent; FORK = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '~/Projects/wivrn-piano-sim').expanduser()
sys.path[:0] = [str(FORK/'tools/sim'), str(TOP)]; import headset; headset.sandbox()
import numpy as np
from shared import mocap, pose, things
from shared.client import ask
from shared.server import Room, Server
bad = []
def check(ok, what): print('ok:' if ok else 'FAILED:', what, flush=True); ok or bad.append(what)
def until(f, secs=10):
    e = time.time()+secs
    while time.time() < e:
        if r := f(): return r
        time.sleep(.05)
def clients(): return re.findall(r'act: (\d)\s+disp: (\d)\s+foc: (\d).*pid: \d+\s+(.*)', sp.run([headset.OUT/'monado-build/src/xrt/targets/ctl/monado-ctl'], env=h.env, capture_output=True, text=True).stdout)
def app(): return [c[:3] for c in clients() if c[3].strip() == 'WiVRn']
def reader(): return [c[:3] for c in clients() if 'reader' in c[3]]
def spawn(*a): p = sp.Popen([sys.executable, '-m', *map(str, a)], cwd=TOP, env=h.env, stdout=open(d/(a[0]+'.log'), 'a'), stderr=sp.STDOUT); ps.append(p); return p
class Rec:
    def __init__(s): s.p = spawn('shared.mocap', 'record', '--folder', d/'out', '--rate', 90)
    def file(s): return max((d/'out').glob('*.jsonl'), default=None)
    def moments(s): f = s.file(); return [m for m in mocap.read(f) if 'raw' in m] if f and f.stat().st_size else []
    def stop(s): s.p.terminate(); s.p.wait(10); return s.moments()
with tempfile.TemporaryDirectory() as t:
    d = pathlib.Path(t); (d/'out').mkdir(); ps = []; h = headset.Headset('tracking-check'); server = None
    try:
        until(app); time.sleep(3); before = app(); lines = h.mark(); check(before == [('1', '1', '1')], 'the app has the focus')
        h.env['ROOM_REFERENCE_SOCKET'] = os.environ['ROOM_REFERENCE_SOCKET'] = str(d/'s'); (d/'room').mkdir(); (d/'room/things.json').write_text(json.dumps(dict(scan='a'))); R = pose.turned(.7, [.5, 0, 1]); room = Room(d/'room'); server = Server(room, str(d/'s')); threading.Thread(target=server.run, daemon=True).start(); room.stage = pose.IDENTITY
        def alive():
            while server: 
                try: ask(op='headset', session='r')
                except OSError: return
                time.sleep(2)
        ask(op='headset', session='r'); ask(op='found', pose=R, session='r', room='a'); threading.Thread(target=alive, daemon=True).start()
        r = Rec(); check(bool(until(lambda: len(r.moments()) > 20)), 'recording'); check(reader() == [('0', '0', '0')], 'the reader is in the background'); check(app() == before, 'the app keeps the focus while recording')
        h.right.trigger = .6; h.left.stick = [.2, -.7]; h.right.a = True
        T0 = time.monotonic(); h.move(1.5, head=[.4, 1.4, -.2], look=(40, 10), left=[-.4, .9, -.5], right=[.5, 1.3, -.4]); time.sleep(.4); m = r.moments()
        want = dict(head=[.4, 1.4, -.2], left=[-.4, .9, -.5], right=[.5, 1.3, -.4]); check(all(math.dist(m[-1]['raw'][k][:3], v) < .001 for k, v in want.items()), 'positions of head and hands, exact'); check(abs(np.dot(m[-1]['raw']['head'][3:], h.look)) > .9999, 'direction of the head')
        check(all(math.dist(pose.apply(R, m[-1]['room'][k][:3]), v) < .001 for k, v in want.items()), 'the same in room coordinates'); i = m[-1]['inputs']; check(abs(i['right']['trigger']-.6) < .01 and i['right']['lower'] == 1 and i['left']['stick'] == [.2, -.7] and i['left']['lower'] == 0, 'buttons, trigger and stick')
        x = [a['raw']['head'][0] for a in m]; k = [a for a in m if .02 < a['raw']['head'][0] < .38]; check(len(k) > 60 and max(abs(np.diff(x))) < .02, f'smooth movement, {len(k)} moments of it'); t_ = np.diff([a['t'] for a in m]); check(abs(np.median(t_)-1/90) < .001, f'90 a second (middle {1/np.median(t_):.0f}, longest gap {t_.max()*1000:.0f} ms)')
        real = type(h.left).pack; type(h.left).pack = lambda s: (lambda b: b[:104]+b'\1'+b[105:])(real(s)); time.sleep(.3)      # finger joints switched on
        q = sp.run([sys.executable, '-m', 'shared.xr', 'list'], cwd=TOP, env=h.env, capture_output=True, text=True); check(json.loads(q.stdout)['hands'] == [], 'finger joints are not asked for unless wanted')
        q = sp.run([sys.executable, '-m', 'shared.xr', 'list', '--hands'], cwd=TOP, env=h.env, capture_output=True, text=True); check(json.loads(q.stdout)['hands'] == ['left', 'right'], 'finger joints with --hands'); type(h.left).pack = real
        # zones, with positions straight from the VR server
        (d/'z.toml').write_text('enabled = true\n[[trigger]]\nzone="reach"\nwhen="enter"\nwho="right"\nevent="touched"\n'); (d/'z.toml').chmod(0o600); ask(op='put', thing=dict(id='reach', type='zone', size=[.3, .3, .3], pose=dict(position=pose.apply(pose.inverse(R), [1.2, 1, -.8])), ignore_height=False, enter_after=.3)); z = spawn('shared.zones', '--config', d/'z.toml', '--log', d/'zones.log'); time.sleep(3); log = lambda: (d/'zones.log').read_text(); check('touched' not in log(), 'no event yet'); h.move(.5, right=[1.2, 1, -.8]); check(bool(until(lambda: '"result": "sent"' in log())), 'a hand in a zone, without WayVR'); z.terminate()
        # the VR server goes away and comes back
        n = len(r.moments()); h.move(right=[.5, 1.3, -.4]); [p.terminate() for p in (h.app, h.monado)]; [p.wait(10) for p in (h.app, h.monado)]; time.sleep(4); check(r.p.poll() is None, 'recording survives the end of the VR server'); (h.dir/'runtime/monado_comp_ipc').unlink(missing_ok=True); h.monado = h._start('monado', [headset.OUT/'monado-build/src/xrt/targets/service/monado-service'], stdin=sp.PIPE); time.sleep(1); h._connect(); check(bool(until(lambda: len(r.moments()) > n+50, 20)), 'and goes on when it is back')
        ask(op='moved', reason='test'); time.sleep(1); m = r.stop(); check(m[-1]['room'] is None and m[-1]['raw'], 'an old room position is not used'); l = [json.loads(x) for x in r.file().read_text().splitlines()]; check(l[-1].get('end') == 'stopped' and any('lost' in x for x in l), 'gap and end are in the file')
    finally:
        s, server = server, None; s and s.close(); [p.kill() for p in ps]; h.closed = True; [p.terminate() for p in h.procs]; time.sleep(.5); [p.kill() for p in h.procs]
print('FAILED: '+', '.join(bad) if bad else 'all good'); sys.exit(bool(bad))
