#!/usr/bin/env python3
"""Tests of the shared room service with made-up positions; no headset and no other packages needed.
Usage: python3 -m unittest tests.test_shared"""
import json, math, os, pathlib, random, re, shutil, signal, socket, stat, subprocess as sp, sys, tempfile, time, unittest
from shared import pose, things, wayvr_pin, zones
from shared.client import ask, connect
from shared.server import Room, SILENT
from share import pose_of
TOP = pathlib.Path(__file__).resolve().parent.parent; R = random.Random(1)
def near(a, b, e=1e-6): return math.dist(a, b) < e
def some_pose(yaw_only=False):
    q = [0, R.gauss(0, 1), 0, R.gauss(0, 1)] if yaw_only else [R.gauss(0, 1) for _ in range(4)]
    return dict(position=[R.uniform(-5, 5) for _ in range(3)], orientation=pose.unit(q))
def make_room(d, scan='roomA', piano=True):
    d = pathlib.Path(d); d.mkdir(exist_ok=True)
    (d/'things.json').write_text(json.dumps(dict(scan=scan, piano=dict(origin=[1, 1.5, -2], yaw=.4, width=.95, depth=.3) if piano else None)))
MONITOR = dict(id='monitor', type='rect', name='Monitor', pose=dict(position=[1, 1.2, -2], orientation=[0, 0, 0, 1]), size=[.6, .34])

class Poses(unittest.TestCase):
    def test_chain_and_inverse(s):
        for _ in range(200):
            a, b, v = some_pose(), some_pose(), [R.uniform(-3, 3) for _ in range(3)]
            s.assertTrue(near(pose.apply(pose.mul(a, b), v), pose.apply(a, pose.apply(b, v)))); s.assertTrue(near(pose.apply(pose.inverse(a), pose.apply(a, v)), v))
            s.assertFalse(pose.differs(dict(position=[0]*3, orientation=pose.from_axes(*pose.axes(a['orientation']))), dict(position=[0]*3, orientation=a['orientation'])))
    def test_same_as_the_recorder(s):
        """points.to_room() of room-scan: turn about y, then shift"""
        for _ in range(50):
            t, sh, p = R.uniform(-3, 3), [R.uniform(-9, 9) for _ in range(3)], [R.uniform(-3, 3) for _ in range(3)]; c, n = math.cos(t), math.sin(t)
            room = [c*p[0]+n*p[2]+sh[0], p[1]+sh[1], -n*p[0]+c*p[2]+sh[2]]; s.assertTrue(near(pose.apply(pose_of(dict(turn=t, shift=sh)), room), p))
    def test_bad_poses(s):
        for p in (None, {}, dict(position=[1, 2]), dict(position=[1, 2, math.nan]), dict(position=[1, 2, 3], orientation=[0, 0, 0, 0])): s.assertRaises(ValueError, pose.check, p)

class Things(unittest.TestCase):
    def test_corners(s):
        for _ in range(100):
            p, w, h = some_pose(), R.uniform(.2, 2), R.uniform(.2, 2); r = things.rect_from_corners(*(pose.apply(p, v) for v in ([-w/2, h/2, 0], [w/2, h/2, 0], [-w/2, -h/2, 0])))
            s.assertFalse(pose.differs(r['pose'], p)); s.assertTrue(near(r['size'], [w, h]))
        s.assertRaises(ValueError, things.rect_from_corners, [0, 0, 0], [1, 0, 0], [2, .1, 0])
    def test_piano(s):
        t = things.piano(dict(origin=[1, 1.5, -2], yaw=0, width=1, depth=.3)); s.assertTrue(near(pose.apply(t['pose'], [0, 0, 1]), [1, 2.5, -2.15])); s.assertTrue(near(pose.apply(t['pose'], [0, .15, 0]), [1, 1.5, -2.3])); s.assertTrue(near(pose.apply(t['pose'], [.5, 0, 0]), [1.5, 1.5, -2.15]))
    def test_checking(s):
        s.assertEqual(things.check(dict(MONITOR, colour='red'))['colour'], 'red')
        for k in (dict(id='../x'), dict(id='A b'), dict(type='blob'), dict(size=[1]), dict(size=[1, -1]), dict(size=[1, math.inf]), dict(pose=None)): s.assertRaises(ValueError, things.check, dict(MONITOR, **k))

class State(unittest.TestCase):
    def setUp(s): s.d = pathlib.Path(tempfile.mkdtemp()); make_room(s.d); s.addCleanup(shutil.rmtree, s.d); s.r = Room(s.d)
    def find(s, r=None, now=0., session='b:1', p=None, room='roomA'): (r or s.r).handle(dict(op='found', pose=p or some_pose(True), session=session, room=room), now)
    def status(s, now=0., r=None): return (r or s.r).state(now)['position']['status']
    def test_unknown_until_found(s):
        p = s.r.state(0)['position']; s.assertEqual((p['status'], p['spaces']), ('unknown', {})); s.assertNotIn('last_spaces', p); s.find(); s.assertEqual(s.status(), 'known')
    def test_silence_makes_it_stale_and_contact_brings_it_back(s):
        s.find(); s.assertEqual(s.status(SILENT-1), 'known'); s.assertEqual(s.status(SILENT+1), 'stale'); p = s.r.state(SILENT+1)['position']; s.assertEqual(p['spaces'], {}); s.assertIn('headset_stage', p['last_spaces'])
        s.r.handle(dict(op='headset', session='b:1'), 100); s.assertEqual(s.status(101), 'known')
    def test_app_restart(s):
        s.find()
        for x in ('b:2', None, 'c:1'): s.r.handle(dict(op='headset', session=x), 1); s.assertEqual(s.status(1), 'stale')
        s.find(now=2, session='c:1'); s.assertEqual(s.status(2), 'known')
    def test_jump_of_the_headset(s):
        s.find(); s.r.handle(dict(op='moved', reason='boundary redrawn'), 1); s.r.handle(dict(op='headset', session='b:1'), 2); p = s.r.state(2)['position']; s.assertEqual((p['status'], p['reason']), ('stale', 'boundary redrawn'))
        r = Room(s.d); r.handle(dict(op='headset', session='b:1'), 3); s.assertEqual(s.status(3, r), 'stale', 'a restart must not forget the jump'); s.find(now=4); s.assertEqual(s.status(4), 'known')
    def test_service_restart(s):
        p = some_pose(True); s.find(p=p); s.r.handle(dict(op='put', thing=MONITOR), 0); r = Room(s.d); s.assertEqual(s.status(0, r), 'stale', 'nothing heard from the headset yet'); r.handle(dict(op='headset', session='b:1'), 1); s.assertEqual(s.status(1, r), 'known'); s.assertFalse(pose.differs(r.state(1)['position']['spaces']['headset_stage'], p)); s.assertIn('monitor', [t['id'] for t in r.state(1)['things']])
        r = Room(s.d); r.handle(dict(op='headset', session='b:9'), 1); s.assertEqual(s.status(1, r), 'stale')
    def test_other_room(s):
        s.r.handle(dict(op='put', thing=MONITOR), 0); s.find(); make_room(s.d, 'roomB'); s.assertRaises(ValueError, s.find, room='roomA'); s.assertEqual(s.status(), 'unknown'); s.assertEqual([t['id'] for t in s.r.state(0)['things']], ['piano-keys'])
        s.assertRaises(ValueError, s.r.handle, dict(op='put', thing=MONITOR, room='roomA'), 0); make_room(s.d, 'roomA'); s.find(); s.assertIn('monitor', [t['id'] for t in s.r.state(0)['things']])
    def test_pc_space(s):
        """height setting, and a stage that the user dragged: a point stays on the same real spot"""
        for _ in range(50):
            H, S, h, v = some_pose(True), some_pose(True), R.uniform(-1, 1), [R.uniform(-3, 3) for _ in range(3)]; s.find(p=H); s.r.stage = S; s.r.handle(dict(op='headset', session='b:1', height_offset=h), 0); x = s.r.state(0)['position']
            real = pose.apply(H, v); real[1] += h; s.assertTrue(near(pose.apply(S, pose.apply(x['spaces']['openxr_stage'], v)), real)); s.assertEqual(x['height_offset'], h)
        s.r.stage = None; s.assertNotIn('openxr_stage', s.r.state(0)['position']['spaces'])
    def test_seq_only_on_change(s):
        s.assertTrue(s.r.changed(0)); s.assertIsNone(s.r.changed(1)); s.find(now=2); a = s.r.changed(2); s.assertEqual(a['seq'], 2); s.assertIsNone(s.r.changed(3)); s.assertEqual(s.r.changed(60)['position']['status'], 'stale')
    def test_broken_files(s):
        (s.d/'position.json').write_text('{'); s.r.handle(dict(op='put', thing=MONITOR), 0); s.r.file().write_text('[1'); r = Room(s.d); s.assertEqual(s.status(0, r), 'unknown'); s.assertTrue(s.r.file().with_suffix('.broken').exists())
        (s.d/'things.json').unlink(); r = Room(s.d); s.assertEqual(r.state(0)['room'], None); s.assertRaises(ValueError, r.handle, dict(op='put', thing=MONITOR), 0)

class Zone(unittest.TestCase):
    def setUp(s): s.z = zones.Zones(); s.zone = things.check(dict(id='seat', type='zone', pose=some_pose(True), size=[1, 2, 1])); s.z.set([s.zone]); s.t = 0
    def at(s, x, secs=.1, y=0):
        out = []
        for _ in range(round(secs*10)): s.t += .1; out += [e for e, _ in s.z.step(None if x is None else pose.apply(s.zone['pose'], [x, y, 0]), s.t)]
        return out
    def test_enter_and_leave(s): s.assertEqual(s.at(2, 1), []); s.assertEqual(s.at(.4, .8), []); s.assertEqual(s.at(.4, 1), ['enter']); s.assertEqual(s.at(.6, 5), [], 'in the margin'); s.assertEqual(s.at(.7, 2), ['leave'])
    def test_walking_through(s): s.assertEqual(s.at(0, .7)+s.at(2, 1)+s.at(0, .7)+s.at(2, 1), [])
    def test_flicker_at_the_edge(s): s.at(0, 2); s.assertEqual([e for i in range(100) for e in s.at(.5+(-1)**i*.1)], []); s.assertEqual([e for _ in range(20) for e in s.at(1, .3)+s.at(0, .1)], [])
    def test_unknown_position(s): s.at(0, 2); s.assertEqual(s.at(None, 60), []); s.assertEqual(s.at(0, 5), []); s.assertEqual(s.at(3, .3)+s.at(None, 5)+s.at(3, .3), []); s.assertEqual(s.at(3, 1), ['leave'])
    def test_height(s): s.assertEqual(s.at(0, 2, y=9), ['enter']); s.z.set([dict(s.zone, ignore_height=False)]); s.assertEqual(s.at(0, 2, y=9), []); s.assertEqual(s.at(0, 2), ['enter'])
    def test_moved_zone_starts_over(s): s.at(0, 2); s.z.set([dict(s.zone, size=[3, 2, 3])]); s.assertEqual(s.at(0, 2), ['enter'])

class Pins(unittest.TestCase):
    def test_transform(s):
        for _ in range(50):
            sp_, r = some_pose(True), things.check(dict(MONITOR, pose=some_pose())); t = wayvr_pin.transform(sp_, r, lift=0); corner = [sum(t[3*a+i]*k for a, k in ((0, .5), (1, .34/.6/2)))+t[9+i] for i in range(3)]; s.assertTrue(near(corner, pose.apply(sp_, pose.apply(r['pose'], [.3, .17, 0])), 1e-5))
    def test_fit(s): f = lambda a: math.dist(wayvr_pin.transform(pose.IDENTITY, things.check(MONITOR), a)[:3], [0]*3); s.assertAlmostEqual(f(2), .6, 5); s.assertAlmostEqual(f(1), .34, 5); s.assertAlmostEqual(f(.5), .34, 5)
    def test_layout_file(s):
        o = dict(alpha=1, positioning='Anchored', curvature=.1, saved_transform=None, align_to_hmd=True); d = dict(sets=[dict(name='', overlays={'DP-1': dict(o), 'kbd': dict(o)}, hidden_overlays={'DP-1': dict(o)})], last_set=0); n = json.loads(wayvr_pin.into_state(json.dumps(d), {'DP-1': [1]*12}))
        s.assertEqual(n['sets'][0]['overlays']['kbd'], o); s.assertEqual([n['sets'][0][k]['DP-1']['positioning'] for k in ('overlays', 'hidden_overlays')], ['Static']*2)
    def test_align(s):
        """after aligning, the PC's stage is the room, or the chosen home"""
        for home in (None, some_pose(True)):
            H, h = some_pose(True), .3; S = wayvr_pin.aligned(H, h, home); x = pose.mul(pose.inverse(S), pose.mul(dict(position=[0, h, 0], orientation=[0, 0, 0, 1]), H)); s.assertFalse(pose.differs(pose.mul(x, home or pose.IDENTITY), pose.IDENTITY))

class Service(unittest.TestCase):
    """The real program, over its socket"""
    def setUp(s):
        s.d = pathlib.Path(tempfile.mkdtemp()); s.addCleanup(shutil.rmtree, s.d); s.sock = str(s.d/'s.sock'); make_room(s.d/'room'); s.p = None; s.addCleanup(lambda: s.stop()); s.start()
    def start(s): s.p = sp.Popen([sys.executable, '-m', 'shared.server', '--room', s.d/'room', '--socket', s.sock], cwd=TOP, stdout=sp.PIPE, stderr=sp.STDOUT, text=True); s.assertIn('ready', s.p.stdout.readline())
    def stop(s, sig=signal.SIGTERM):
        if s.p and s.p.poll() is None: s.p.send_signal(sig); s.p.wait(5)
        if s.p: s.p.stdout.close()
    def ask(s, **m): return ask(s.sock, **m)
    def test_whole_life(s):
        s.assertEqual(stat.S_IMODE(os.stat(s.sock).st_mode), 0o600); c = connect(s.sock); f = c.makefile(); s.addCleanup(c.close); s.addCleanup(f.close); c.sendall(b'{"op":"subscribe"}\n'); s.assertEqual(json.loads(f.readline())['position']['status'], 'unknown')
        s.ask(op='found', pose=some_pose(True), session='b:1', room='roomA'); m = json.loads(f.readline()); s.assertEqual((m['event'], m['position']['status']), ('state', 'known')); s.ask(op='put', thing=MONITOR); s.assertEqual(len(json.loads(f.readline())['things']), 2); s.assertEqual(stat.S_IMODE(os.stat(s.d/'room/shared/roomA.json').st_mode), 0o600)
        s.ask(op='headset', session='b:2'); s.assertEqual(json.loads(f.readline())['position']['status'], 'stale'); s.stop(signal.SIGKILL); s.start(); m = s.ask(op='get'); s.assertEqual((m['position']['status'], len(m['things'])), ('stale', 2)); s.ask(op='headset', session='b:1'); s.assertEqual(s.ask(op='get')['position']['status'], 'known'); s.stop(); s.assertFalse(os.path.exists(s.sock))
    def test_bad_requests(s):
        with connect(s.sock) as c, c.makefile() as f:
            for l in ('{', '[]', '{}', '{"op":"put"}', '{"op":"put","thing":{"id":"x"}}', '{"op":"remove","id":"no"}', '{"op":"found","pose":{},"session":"a","room":"roomA"}', '{"op":"found","pose":{"position":[0,0,0]},"session":null,"room":"roomA"}', '{"op":"remove","id":[]}'): c.sendall((l+'\n').encode()); r = json.loads(f.readline()); s.assertFalse(r['ok'], l); s.assertTrue(r['error'])
            c.sendall(b'{"op":"get"}\n'); s.assertTrue(json.loads(f.readline())['ok'])
    def test_only_one(s): r = sp.run([sys.executable, '-m', 'shared.server', '--room', s.d/'room', '--socket', s.sock], cwd=TOP, capture_output=True, text=True, timeout=5); s.assertNotEqual(r.returncode, 0); s.assertTrue(s.ask(op='get')['ok'])
    def test_slow_reader_does_not_block(s):
        slow = connect(s.sock); s.addCleanup(slow.close); slow.sendall(b'{"op":"subscribe"}\n'); t = time.monotonic()
        for i in range(600): s.ask(op='put', thing=dict(MONITOR, name='x'*200+str(i)))
        s.assertLess(time.monotonic()-t, 20); s.assertTrue(s.ask(op='get')['ok'])
    def test_example(s):
        s.ask(op='put', thing=MONITOR); p = sp.Popen([sys.executable, 'examples/read_room.py'], cwd=TOP, env=dict(os.environ, ROOM_REFERENCE_SOCKET=s.sock), stdout=sp.PIPE, text=True); s.addCleanup(p.stdout.close); s.addCleanup(p.wait); s.addCleanup(p.kill); time.sleep(.3); p.kill(); s.assertIn('position unknown', p.stdout.read())

FAKE_ADB = r'''#!/usr/bin/env python3
import os, sys, time, pathlib
d = pathlib.Path(os.environ['FAKE']); a = sys.argv[1:]
if a[0] == 'devices': print('List of devices attached\n1.2.3.4:5555 device product:x model:Quest_2 device:x')
elif 'logcat' in a:
    if '-d' in a:
        if (d/'gone').exists(): sys.exit(1)
        print(*[x for x in (d/'log').read_text().splitlines() if x[:18] >= a[a.index('-T')+1]], sep='\n'); sys.exit()
    print('--- x', flush=True); n = len((d/'log').read_text().splitlines())-1        # -T 1
    while not (d/'gone').exists():
        l = (d/'log').read_text().splitlines()
        for x in l[n:]: print(x, flush=True)
        n = len(l); time.sleep(.05)
elif 'shell' in a:
    if (d/'gone').exists(): sys.exit(1)
    with open(d/'said', 'a') as f: f.write(' '.join(a[a.index('shell')+1:])+'\n')
    print('boot-0123456789'); print((d/'pid').read_text())
'''
class Recorder(unittest.TestCase):
    """recorder.py with a pretend headset, speaking piano11's log lines"""
    def start(s):
        d = pathlib.Path(tempfile.mkdtemp()); s.addCleanup(shutil.rmtree, d); w = d/'app'; w.mkdir(); [shutil.copy(TOP/f, w) for f in ('recorder.py', 'share.py', 'boxes.py')]; shutil.copytree(TOP/'shared', w/'shared'); make_room(w/'room')
        (w/'.venv/bin').mkdir(parents=True); (w/'.venv/bin/python').symlink_to(sys.executable); (w/'live.py').write_text('import sys, json\nfor l in sys.stdin:\n    if "stop" in l: break\nprint(json.dumps(dict(found=True, moved_m=1, looked_s=1, waited_s=1, transform=dict(turn=.5, shift=[1, 0, 2]))))\n')
        (d/'adb').write_text(FAKE_ADB); (d/'adb').chmod(0o755); (d/'pid').write_text('77'); (d/'log').write_text('an old line\n'); sock = str(d/'s'); env = dict(os.environ, PATH=f"{d}:{os.environ['PATH']}", FAKE=str(d), ROOM_REFERENCE_SOCKET=sock); env.pop('QUEST_SERIAL', None)
        def line(t, pid=77):
            with open(d/'log', 'a') as f: f.write(f'{time.strftime("%m-%d %H:%M:%S")}.{int(time.time()%1*1000):03d} {pid} 99 I WiVRn   : {t}\n')
        def wait(want, secs=15):
            e = time.monotonic()+secs
            while (p := ask(sock, op='get')['position'])['status'] != want: s.assertLess(time.monotonic(), e, f'still {p}'); time.sleep(.1)
            return p
        ps = [sp.Popen([sys.executable, '-m', 'shared.server', '--room', w/'room', '--socket', sock], cwd=TOP, stdout=sp.DEVNULL)]; s.addCleanup(lambda: [(p.terminate(), p.wait(timeout=20)) for p in ps[::-1]]); time.sleep(.5)
        ps.append(sp.Popen([sys.executable, 'recorder.py', '--no-open'], cwd=w, env=env, stdout=open(d/'out', 'w'), stderr=sp.STDOUT)); s.recorder = ps[1]; e = time.monotonic()+30; [(s.assertLess(time.monotonic(), e, 'the recorder does not start'), time.sleep(.05)) for _ in iter(lambda: (d/'said').exists() and ' roomA -' in (d/'said').read_text(), True)]; wait('unknown'); return d, w, sock, line, wait      # it says so once it listens
    def test_state_for_the_app(s):
        """The app only searches on its own when this says that a room is saved and not found yet"""
        d, w, sock, line, wait = s.start()
        def told(want, secs=8):
            e = time.monotonic()+secs
            while (got := (re.findall(r'debug.roomscan.state "[^"]*\) ([^"]*)"', (d/'said').read_text()) or [''])[-1]) != want: s.assertLess(time.monotonic(), e, got); time.sleep(.1)
        told('roomA -'); s.assertIn(') - -"', (d/'said').read_text().split('roomA')[0], 'told before anybody was listening')
        line('scanrec start 20 1000000 2000000 10 8 find'); line('scanrec stop'); told('roomA 77'); line('scanspace changed nopose 0 0 0 0 0 0 1'); told('roomA -')
        line('scanrec start 20 1000000 2000000 10 8 find'); time.sleep(1.2); line('scanspace changed nopose 0 0 0 0 0 0 1'); line('scanrec stop'); time.sleep(1); s.assertIn('moved its coordinates', (d/'out').read_text()); told('roomA -'); s.assertEqual(ask(sock, op='get')['position']['status'], 'stale')
        (w/'room/things.json').unlink(); told('- -'); s.assertNotIn('Traceback', (d/'out').read_text())
    def test_add_to_the_room(s):
        """a recording that is added to the saved room: with the found place, then undone; never the recording that Save as my room uses"""
        d, w, sock, line, wait = s.start(); out = lambda: (d/'out').read_text()
        def told(what, secs=10):
            e = time.monotonic()+secs
            while what not in out(): s.assertLess(time.monotonic(), e, out()[-900:]); time.sleep(.1)
        (w/'add.py').write_text('import sys, json\nprint(json.dumps(dict(ok=True, new_m2=12.4) if len(sys.argv) in (2, 6) else dict(ok=False, why="arguments")), file=open("added", "a")); open("args", "a").write(" ".join(sys.argv[1:])+"\\n")\nprint(json.dumps(dict(ok=True, new_m2=12.4)))\n')
        (w/'live.py').write_text('import sys, json\nfor l in sys.stdin:\n    if "stop" in l: break\nprint(json.dumps(dict(found=True, moved_m=1, looked_s=1, waited_s=1, transform=dict(turn=.5, shift=[1, 0, 2])) if sys.argv[1] == "find" else dict(ok=True, seconds=9, frames=50, points=99, painted_m2=20, details=1000)))\n')
        line('scanrec start 60 1000000 2000000 30 4 add'); line('scanrec stop'); told('added to your room: 12 square metres are new'); args = lambda: [l.split()[1:] for l in (w/'args').read_text().splitlines()]; s.assertEqual(args(), [[]], 'the place is not known')
        line('scanrec start 60 1000000 2000000 30 4 find'); line('scanrec stop'); told('room found'); line('scanrec start 60 1000000 2000000 30 4 add'); time.sleep(1.2); line('scanrec stop'); e = time.monotonic()+10
        while len(args()) < 2: s.assertLess(time.monotonic(), e, out()[-900:]); time.sleep(.1)
        s.assertEqual([float(x) for x in args()[1]], [.5, 1, 0, 2]); line('scanroom undo'); told('the last addition is out again'); s.assertEqual((w/'args').read_text().splitlines()[2], 'undo'); line('scanroom save 5'); told('record the room first'); s.assertIn("debug.roomscan.plan '0 0'", (d/'said').read_text()); s.assertNotIn('Traceback', out())
    def test_find_reaches_the_service(s):
        d, w, sock, line, wait = s.start()
        line('scanrec start 60 1000000 2000000 30 0.5 find'); line('scanrec stop'); p = wait('known'); s.assertFalse(pose.differs(p['spaces']['headset_stage'], pose_of(dict(turn=.5, shift=[1, 0, 2]))))
        (d/'pid').write_text('78'); s.assertIn('restarted', wait('stale')['reason']); line('scanrec start 60 1000000 2000000 30 0.5 find', 78); time.sleep(1.2); line('scanrec stop', 78); wait('known')
        line('scanheight 0.25', 78); line('scanspace changed', 78); s.assertIn('coordinates changed', wait('stale')['reason']); (d/'pid').write_text(''); time.sleep(5.5); s.assertEqual(wait('stale')['status'], 'stale'); s.assertNotIn('Traceback', (d/'out').read_text())
    def test_stops_when_asked(s):
        """also while it is busy with lines, which once swallowed the signal"""
        for _ in range(3): d, w, sock, line, wait = s.start(); [line('scanpose 1') for _ in range(300)]; time.sleep(random.random()/5); s.recorder.terminate(); s.assertEqual(s.recorder.wait(timeout=10), 0); s.assertNotIn('error', (d/'out').read_text())
    def test_two_starts_in_one_second(s):
        d, w, sock, line, wait = s.start(); [line(f'scanrec {x}') for _ in range(3) for x in ('start 60 1000000 2000000 30 0.5 find', 'stop')]; wait('known'); time.sleep(1); t = (d/'out').read_text()
        s.assertEqual((t.count('room found'), t.count('connected to'), len(list((w/'scans').glob('*')))), (3, 1, 3), t)
    def test_changes_while_the_connection_is_lost(s):
        """A change of the coordinates counts when the recorder is back; without one the place of the room is still good"""
        d, w, sock, line, wait = s.start(); line('scanrec start 60 1000000 2000000 30 0.5 find'); line('scanrec stop'); wait('known')
        def drop(*lines): (d/'gone').write_text(''); time.sleep(1.5); [line(x) for x in lines]; n = (d/'out').read_text().count('connected to'); (d/'gone').unlink(); e = time.monotonic()+15; [(s.assertLess(time.monotonic(), e), time.sleep(.1)) for _ in iter(lambda: (d/'out').read_text().count('connected to') > n, True)]; time.sleep(2)
        drop('something', 'else'); wait('known'); drop('scanspace changed nopose 0 0 0 0 0 0 1', 'something'); s.assertIn('coordinates changed', wait('stale')['reason']); s.assertNotIn('Traceback', (d/'out').read_text())
    def test_boxes_of_the_app(s):
        """Boxes appear in the service and disappear again; a thing of another program stays; rectangles go to the app"""
        d, w, sock, line, wait = s.start(); mine = lambda: {t['id']: t for t in ask(sock, op='get')['things'] if t['id'] != 'piano-keys'}
        def until(f):
            e = time.monotonic()+8
            while not f(): s.assertLess(time.monotonic(), e, mine()); time.sleep(.1)
        b = dict(name='Desk', enabled=True, one_sided=False, piano=False, x=1, y=.7, z=-2, yaw=math.pi/2, width=1, depth=.5, above=.3, below=.1, front=.1, sides=0); tell = lambda *b, room='roomA': line('scanthings '+json.dumps(dict(room=room, boxes=b)))
        ask(sock, op='put', thing=dict(id='box-door', name="Bob's door; reboot", type='rect', pose=dict(position=[0, 1, -3]), size=[.8, 2]))
        tell(b, dict(b, name='Door')); until(lambda: 'box-desk' in mine()); t = mine()['box-desk']; time.sleep(.3)
        [s.assertAlmostEqual(x, y) for x, y in zip(t['pose']['position']+t['size'], [.8, .8, -2, 1, .4, .6])]; s.assertEqual(mine()['box-door']['type'], 'rect')      # its back is towards -x
        tell(dict(b, name='Shelf'), room='roomB'); time.sleep(.6); s.assertNotIn('box-shelf', mine()); tell(dict(b, name='Shelf')); until(lambda: set(mine()) == {'box-shelf', 'box-door'})
        line('scanthings {"broken'); line('scanthings get 1234567890'); until(lambda: 'roomscan.things' in (d/'said').read_text()); said = (d/'said').read_text()
        s.assertIn("setprop debug.roomscan.thing.0 '1234567890 0.000 0.000 -2.980 0.000 0.800 0.040 2.000 Bobs door reboot'", said); s.assertIn("debug.roomscan.things '1234567890 1'", said); s.assertNotIn('Traceback', (d/'out').read_text())
    def test_a_recording_ends_with_the_app_or_the_user(s):
        """Silence does not end a recording, a closed app does, and what was recorded is kept"""
        d, w, sock, line, wait = s.start(); out = lambda: (d/'out').read_text()
        (w/'live.py').write_text('import sys, json\nn = 0\nfor l in sys.stdin:\n    n += "scanpose" in l\n    if "stop" in l: break\nprint(json.dumps(dict(ok=True, seconds=n, painted_m2=1, details=2, used=n)))\n')
        def until(text, secs=20):
            e = time.monotonic()+secs
            while text not in out(): s.assertLess(time.monotonic(), e, out()); time.sleep(.1)
        line('scanrec start 1800 1000000 2000000 10 8 scan'); [line('scanpose 1') for _ in range(3)]; until('recording until'); time.sleep(12); s.assertNotIn('finishing', out()); line('scanpose 1'); time.sleep(.5); (d/'pid').write_text(''); until('the app was closed'); until('recorded 4 s')
        s.assertEqual(len((next((w/'scans').glob('*'))/'poses.txt').read_text().splitlines()), 6)
        (d/'pid').write_text('78'); time.sleep(1.1); line('scanrec start 1800 1000000 2000000 10 8 scan', 78); line('scanpose 1', 78); time.sleep(1); (d/'gone').write_text(''); until('lost the headset'); until('recorded 1 s'); s.assertNotIn('Traceback', out())
    def test_scanner_without_graphics_memory(s):
        """The headset hears the reason at once, and pressing A later doesn't replace it"""
        d, w, sock, line, wait = s.start(); (w/'live.py').write_text('import sys\nprint("cupy.cuda.memory.OutOfMemoryError: Out of memory allocating 15 bytes", file=sys.stderr); sys.exit(1)\n'); line('scanrec start 1800 1000000 2000000 10 8 scan'); line('scanpose 1'); time.sleep(2); line('scanrec stop'); time.sleep(1)
        t = (d/'out').read_text(); s.assertIn('graphics memory is full', t.splitlines()[-1], t)
    def test_recorder_started_during_a_recording(s):
        d, w, sock, line, wait = s.start(); [line('scanpose 1') for _ in range(70)]; time.sleep(1); s.assertIn('was restarted. Stop, and record again', (d/'out').read_text())
if __name__ == '__main__': unittest.main()
