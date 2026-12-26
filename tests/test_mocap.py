#!/usr/bin/env python3
"""Tests of the motion recorder with made-up tracking. The Blender test runs if $BLENDER, `blender` or Steam's is found.
Usage: python3 -m unittest tests.test_mocap"""
import argparse, csv, glob, io, json, math, os, pathlib, random, shutil, signal, socket, struct, subprocess as sp, sys, tempfile, time, unittest
from unittest import mock
from shared import mocap, pose, vmc
from tests.test_shared import TOP, near, some_pose
DEV = {'head': dict(name='Pretend headset', serial='1', kind='head'), 'left': dict(name='Pretend left', serial='2', kind='controller'), 'hips': dict(name='Pretend tracker "hips"', serial='3', kind='tracker')}
def flat(p): return [round(x, 5) for x in p['position']+p['orientation']]
def moment(t, devices=DEV): a = t*.7; return dict(t=int(t*1e9), p={k: flat(pose.turned(a+n, [math.sin(a+n), 1+n/3, math.cos(a)])) for n, k in enumerate(devices)}, i=dict(left=dict(trigger=round(abs(math.sin(a)), 3), stick=[round(math.sin(a), 3), .5], lower=int(t % 2 > 1))))
PRETEND = '''
import json, math, sys, time
sys.path.insert(0, %r)
from tests.test_mocap import DEV, moment
print(json.dumps(dict(devices=DEV)), flush=True); n = int(sys.argv[1])
for i in range(n): m = moment(i/100); m['t'] = time.monotonic_ns(); print(json.dumps(m), flush=True); time.sleep(.01)
print('not json'); print(json.dumps(dict(end='the VR server is closing')), flush=True)
''' % str(TOP)
def osc(b):
    """All messages of a bundle, as [address, arguments...]"""
    def text(b, i): e = b.index(b'\0', i); return b[i:e].decode(), (e//4+1)*4
    assert b[:8] == b'#bundle\0'; i, out = 16, []
    while i < len(b):
        n = struct.unpack_from('>i', b, i)[0]; m = b[i+4:i+4+n]; i += 4+n; a, k = text(m, 0); tags, k = text(m, k); r = [a]
        for t in tags[1:]:
            if t == 's': v, k = text(m, k)
            else: v = struct.unpack_from('>'+t, m, k)[0]; k += 4
            r.append(v)
        assert k == len(m); out.append(r)
    return out
class Tests(unittest.TestCase):
    def setUp(s): s.d = tempfile.TemporaryDirectory(); s.addCleanup(s.d.cleanup); s.dir = pathlib.Path(s.d.name)
    def options(s, **k): return argparse.Namespace(**{**dict(folder=str(s.dir), name='', rate=100, hands=False, vmc=None, space='raw', back_ms=50), **k})
    def record(s, secs, n=40, states=(), **k): end = time.time()+secs; (s.dir/'pretend.py').write_text(PRETEND); return mocap.run(s.options(**k), lambda: time.time() > end, [sys.executable, str(s.dir/'pretend.py'), str(n)], spare=k.pop('spare', 0), states=iter(states))
    def lines(s, f): return [json.loads(l) for l in pathlib.Path(f).read_text().splitlines()]
    def test_dropouts_and_restart(s):
        with mock.patch('builtins.print'): f = s.record(5)
        l = s.lines(f); s.assertEqual(l[0]['format'], 'room-mocap'); s.assertEqual(l[-1]['end'], 'stopped'); lost = [m for m in l if 'lost' in m]; s.assertGreaterEqual(len(lost), 2, 'tracking came back once and went again'); s.assertEqual(lost[0]['lost'], 'the VR server is closing'); s.assertEqual(sum('devices' in m for m in l), 1)
        n = sum('p' in m for m in l); s.assertEqual((n % 40, n >= 80), (0, True)); s.assertEqual(l[-1]['frames'], n); t = [m['t'] for m in l if 'p' in m]; s.assertEqual(t, sorted(t))
    def test_room_known_and_stale(s):
        r = some_pose(True); known = dict(position=dict(status='known', spaces=dict(openxr_stage=r))); stale = dict(position=dict(status='stale', reason='moved', spaces={}))
        def states():
            for m, w in ((None, .9), (known, .5), (stale, .5), (known, 9)): yield m; time.sleep(w)
        with mock.patch('builtins.print'): f = s.record(3, 500, states=states())
        m = [x for x in mocap.read(f) if 'raw' in x]; k = ''.join('.R'[x['room'] is not None] for x in m); s.assertRegex(k, r'^\.+R+\.+R+$')
        for x in m:
            if x['room']: s.assertTrue(near(pose.apply(r, x['room']['hips'][:3]), x['raw']['hips'][:3], 1e-4))
        s.assertIn('moved', [x.get('why') for x in s.lines(f)])
    def test_full_disk(s):
        real = shutil.disk_usage; t = time.time()
        def usage(p): u = real(p); return u._replace(free=10**6 if time.time()-t > 1.5 else 10**12)
        with mock.patch('builtins.print'), mock.patch('shutil.disk_usage', usage): f = s.record(20, 5000, spare=10**9)
        s.assertLess(time.time()-t, 6); s.assertEqual(s.lines(f)[-1]['end'], 'the disk is nearly full')
        with mock.patch('shutil.disk_usage', usage), s.assertRaises(OSError): s.record(5, spare=10**9)
    def test_ten_hours(s):
        class Sink(io.StringIO):
            n = 0; keep = []
            def write(s, t): s.n += len(t); s.keep = (s.keep+[t])[-3:]; return len(t)
        f = Sink(); t0 = 5*10**18//10**3; r = mocap.Recording(f, 60, now=t0); r.add(dict(devices=DEV)); p = moment(1)
        for i in range(0, 10*3600*60, 7): r.add(dict(p, t=t0+i*10**9//60))
        m = json.loads(f.keep[-1]); s.assertAlmostEqual(m['t'], 36000, delta=.2); s.assertEqual(m['p'], p['p']); print(f'\n  about {f.n*7/1e6/10:.0f} MB an hour at 60 a second with 3 devices')
    def test_cut_off_file_and_csv(s):
        f = s.dir/'a.jsonl'; o = open(f, 'w'); r = mocap.Recording(o, 50, now=0); r.add(dict(devices=DEV)); r.set_room(some_pose(True), ns=1)
        for i in range(100): r.add(moment(i/50))
        o.close(); f.write_bytes(f.read_bytes()[:-20]); s.assertEqual(sum('raw' in m for m in mocap.read(f)), 99)
        with mock.patch('builtins.print'): mocap.to_csv(f, s.dir/'a.csv'); mocap.info(f)
        rows = list(csv.DictReader(io.StringIO((s.dir/'a.csv').read_text()))); s.assertEqual(len(rows), 99); s.assertEqual(float(rows[60]['left.trigger']), moment(1.2)['i']['left']['trigger']); want = [m for m in mocap.read(f) if 'raw' in m][60]['room']['head'][0]; s.assertAlmostEqual(float(rows[60]['head.x']), want, 4)
    def test_vmc(s):
        s.assertRaises(ValueError, vmc.Vmc, '192.0.2.5:39539'); s.assertRaises(ValueError, vmc.Vmc, 'example.org:1'); r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.addCleanup(r.close); r.bind(('127.0.0.1', 0)); r.settimeout(2); v = vmc.Vmc(f'127.0.0.1:{r.getsockname()[1]}'); v.add(dict(devices=DEV), pose.IDENTITY); a = moment(1.5); room = some_pose(True); v.add(a, room); m = osc(r.recv(9999)); by = {x[1]: x for x in m if x[0].endswith('/Pos')}
        s.assertEqual({k: x[0] for k, x in by.items()}, dict(head='/VMC/Ext/Hmd/Pos', left='/VMC/Ext/Con/Pos', hips='/VMC/Ext/Tra/Pos')); w = mocap.in_room(room, a['p']['hips']); s.assertTrue(near(by['hips'][2:], [w[0], w[1], -w[2], -w[3], -w[4], w[5], w[6]], 1e-4)); con = {x[2]: x for x in m if x[0] == '/VMC/Ext/Con'}; s.assertEqual(con['lower'], ['/VMC/Ext/Con', 1, 'lower', 1, 0, 0, 1., 0., 0.]); s.assertAlmostEqual(con['trigger'][6], a['i']['left']['trigger'], 5)
        v.add(a, room); s.assertFalse([x for x in osc(r.recv(9999)) if x[0] == '/VMC/Ext/Con'], 'nothing changed'); v.add(a, None); s.assertEqual([x[:2] for x in osc(r.recv(9999))][0], ['/VMC/Ext/OK', 0])
        v.add(dict(p={f't{i}': [0., 0, 0, 0, 0, 0, 1] for i in range(60)}), pose.IDENTITY); n = 0
        while n < 60: b = r.recv(9999); s.assertLessEqual(len(b), 1400); n += sum(x[0].endswith('Pos') for x in osc(b))
        v.close()
    def test_stops_properly(s):
        """the real program, without a VR server: waits, and ends on a signal"""
        p = sp.Popen([sys.executable, '-m', 'shared.mocap', 'record', '--folder', s.dir, '--name', 'x'], cwd=TOP, env=dict(os.environ, XDG_RUNTIME_DIR=str(s.dir), ROOM_REFERENCE_SOCKET=str(s.dir/'no')), stdout=sp.PIPE, text=True); time.sleep(1.5); p.send_signal(signal.SIGTERM); o = p.communicate(timeout=5)[0]; s.assertEqual(p.returncode, 0); s.assertIn('no tracking right now', o); f, = s.dir.glob('*_x.jsonl'); s.assertEqual(s.lines(f)[-1]['end'], 'stopped')
    def test_blender(s):
        b = os.environ.get('BLENDER') or shutil.which('blender') or next(iter(glob.glob(os.path.expanduser('~/Games/steamapps/common/Blender/blender'))+glob.glob(os.path.expanduser('~/.local/share/Steam/steamapps/common/Blender/blender'))), None)
        if not b: s.skipTest('no Blender')
        for raw in (False, True):
            f = s.dir/f'{raw}.jsonl'; room = some_pose(True); want = []
            with open(f, 'w') as o:
                r = mocap.Recording(o, 48, now=0); r.add(dict(devices=DEV)); r.set_room(room, ns=0)
                for i in range(200):
                    m = moment(i/48); r.add(m)
                    if i % 40 == 3:
                        for k, v in m['p'].items(): q = v if raw else mocap.in_room(room, v); x, _, z = pose.axes(q[3:]); up = lambda v: [v[0], -v[2], v[1]]; want.append((i/48, k, dict(at=up(q[:3]), x=up(x), y=up([-c for c in z])), m['i']['left'] if k == 'left' else {}))
                r.end('stopped')
            (s.dir/'want').write_text(json.dumps(want)); p = sp.run([b, '--background', '--factory-startup', '--python-exit-code', '3', '--python', TOP/'tests/blender_check.py', '--', f, s.dir/'want', 'raw' if raw else 'room'], capture_output=True, text=True, timeout=100, env=dict(os.environ, HOME=str(s.dir))); l = [x for x in p.stdout.splitlines() if x.startswith('RESULT')]; s.assertTrue(l, p.stdout[-1500:]+p.stderr[-1500:]); s.assertLess(float(l[0].split()[1]), .003, l[0])
if __name__ == '__main__': unittest.main()
