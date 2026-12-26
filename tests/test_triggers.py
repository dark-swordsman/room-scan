#!/usr/bin/env python3
"""Tests of the trigger zones. Actions run harmless stand-ins (sleep, a script in a temporary folder).
Usage: python3 -m unittest tests.test_triggers"""
import json, math, os, pathlib, random, re, stat, subprocess as sp, sys, tempfile, threading, time, unittest
from shared import actions, pose, things, zones
from shared.client import ask, connect
from shared.server import Room, Server
from tests.test_shared import TOP, make_room, near, some_pose
SPACE = some_pose(True); SEAT = things.check(dict(id='seat', type='zone', name='Seat', pose=some_pose(True), size=[1, 2, 1])); DESK = dict(id='box-desk', type='box', name='Desk', pose=some_pose(True), size=[1, 1, 1])
def state(status='known', at=1., zone=SEAT): return dict(position=dict(status=status, found_at=at, spaces=dict(openxr_stage=SPACE) if status == 'known' else {}), things=[zone, DESK])
def T(n, **k): return actions.check(dict(dict(zone='seat', event=f'e{n}'), **k), 'trigger') | dict(n=n)
class Engine(unittest.TestCase):
    def go(s, *t): s.e = zones.Engine([T(i, **k) for i, k in enumerate(t)]); s.t = 100.; s.st = state(); return s
    def at(s, x, secs, who=('head',), z=SEAT, **other):
        """x metres from the middle of the zone, None: not tracked. Returns what fired"""
        out = []
        for _ in range(round(secs*4)):
            s.t += .25; p = {w: v for w, v in ((w, None if v is None else pose.apply(SPACE, pose.apply(z['pose'], [v, 0, 0]))) for w, v in [*((w, x) for w in who), *other.items()]) if v}
            out += [(t['n'], ev) for t, _, ev, no in s.e.step(s.st, p, s.t) if not no]
        return out
    def test_enter_leave_stay(s):
        s.go(dict(when='enter'), dict(when='leave'), dict(when='stay', after=5)); s.assertEqual(s.at(3, 5), []); s.assertEqual(s.at(0, 3), [(0, 'enter')]); s.assertEqual(s.at(0, 60), [(2, 'stay')]); s.assertEqual(s.at(3, 5), [(1, 'leave')]); s.assertEqual(s.at(0, 60), [(0, 'enter'), (2, 'stay')])
    def test_already_inside_at_the_start(s): s.go(dict(when='enter'), dict(when='stay', after=2), dict(when='leave')); s.assertEqual(s.at(0, 60), []); s.assertEqual(s.at(3, 5), [(2, 'leave')]); s.assertEqual(s.at(0, 9), [(0, 'enter'), (1, 'stay')])
    def test_unknown_or_stale_position(s):
        s.go(dict(when='enter'), dict(when='leave'), dict(when='stay', after=3)); s.at(3, 5)
        for bad in ('stale', 'unknown'): s.st = state(bad); s.assertEqual(s.at(0, 30), [])
        s.st = None; s.assertEqual(s.at(0, 30), []); s.st = state(); s.assertEqual(s.at(0, 30), [], 'came in while it was unknown')
    def test_lost_while_inside(s):
        s.go(dict(when='enter'), dict(when='leave')); s.at(3, 5); s.at(0, 3); s.assertEqual(s.at(None, 5)+s.at(0, 5), [], 'short gap'); s.assertEqual(s.at(None, 60)+s.at(3, 60), [], 'left during a long gap'); s.assertEqual(s.at(0, 3), [(0, 'enter')])
    def test_new_find_moves_nobody(s): s.go(dict(when='enter'), dict(when='leave')); s.at(3, 5); s.st = state(at=2.); s.assertEqual(s.at(0, 9), []); s.st = state(at=3.); s.assertEqual(s.at(3, 9), [])
    def test_jitter_for_hours(s):
        s.go(dict(when='enter', cooldown=0), dict(when='leave', cooldown=0)); s.at(3, 5); r = random.Random(2); s.assertLessEqual(len([e for _ in range(20000) for e in s.at(.5+r.uniform(-.14, .14), .25)]), 1)
    def test_cooldown(s): s.go(dict(when='enter', cooldown=60)); s.at(3, 5); s.assertEqual([len(s.at(0, 2)+s.at(3, 2)) for _ in range(20)], [1]+[0]*14+[1]+[0]*4)
    def test_hands(s):
        s.go(dict(when='enter', who='hand'), dict(when='leave', who='hand'), dict(when='enter', who='left')); s.at(3, 5, ('left', 'right')); s.assertEqual(s.at(3, 3, ('left',), right=0), [(0, 'enter')]); s.assertEqual(s.at(0, 3, ('left', 'right')), [(2, 'enter')]); s.assertEqual(s.at(0, 3, ('left',), right=3), [])
        s.assertEqual(s.at(3, 5, ('right',)), [], 'the hand inside lost tracking: not known'); s.assertEqual(s.at(3, 3, ('left', 'right')), [(1, 'leave')])
        s.go(dict(when='enter', who='hand')); s.at(3, 5, ('right',)); s.assertEqual(s.at(0, 3, ('right',)), [(0, 'enter')], 'one controller is enough')
    def test_box_as_zone_and_changed_zone(s):
        s.go(dict(when='enter', zone='box-desk')); s.at(3, 5, z=DESK); s.assertEqual(s.at(0, 3, z=DESK), [(0, 'enter')])
        s.go(dict(when='enter')); s.at(1, 5); s.st = state(zone=dict(SEAT, size=[4, 2, 4])); s.assertEqual(s.at(1, 9), [], 'the zone grew around the person')
    def test_zone_from_points(s):
        for _ in range(50):
            p = some_pose(True); z = things.zone_around([pose.apply(p, v) for v in ([0, 0, 0], [2, 0, 0], [2, .1, 1])], extra=.2); s.assertTrue(near([z['size'][0], z['size'][2]], [2.4, 1.4])); c = things.check(dict(z, id='a', type='zone'))
            for v, inside in (([1, 0, .5], 1), ([-.15, 0, 0], 1), ([-.25, 0, 0], 0), ([1, 0, 1.25], 0)): s.assertEqual(zones.outside(c, pose.apply(p, v)) < 0, bool(inside))
class Config(unittest.TestCase):
    def setUp(s): s.d = tempfile.TemporaryDirectory(); s.addCleanup(s.d.cleanup); s.f = pathlib.Path(s.d.name)/'t.toml'; s.script = pathlib.Path(s.d.name)/'my script.sh'
    def load(s, t): s.f.write_text(t); s.f.chmod(0o600); return actions.load(s.f)
    def test_example(s):
        e = (TOP/'examples/triggers.toml').read_text(); c = s.load(e); s.assertEqual((c['enabled'], c['triggers']), (False, []))
        s.script.write_text('#!/bin/sh\n'); s.script.chmod(0o700); full = re.sub(r'(?m)^#(?! )', '', e).replace('"kcalc"', '"true"').replace('~/bin/piano-lights.sh', str(s.script)); c = s.load(full); s.assertEqual(len(c['triggers']), 6); s.assertEqual({k for t in c['triggers'] for k in actions.DO if k in t}, set(actions.DO))
    def test_mistakes(s):
        a = '[[trigger]]\nzone="a"\nwhen="enter"\n'
        for t, say in (('enabled = 1', 'true or false'), ('enable = true', 'unknown setting'), ('x =', 't.toml'), (a, 'exactly one'), (a+'event="x"\nswitch_set=1', 'exactly one'), (a+'switch_set=-1', 'number of a WayVR set'), (a+'start="ls -l"\nname="x"', 'is a list'), (a+'start=["ls"]', 'needs a name'), (a+'start=["no-such-program"]\nname="x"', 'cannot run'),
                (a+'script=["./x.sh"]', 'cannot run'), (a+'stop="x"', 'nothing here starts'), (a+'after=3\nevent="x"', '"after" belongs'), (a.replace('enter', 'stay')+'event="x"', '"after" belongs'), (a+'who="foot"\nevent="x"', 'who must be'), (a+'event="a b"', 'event is a word'), (a+'cooldown=-1\nevent="x"', 'number of seconds'), (a.replace('enter', 'in')+'event="x"', 'when must be'), ('[trigger]\nzone="a"', 'two brackets')):
            with s.subTest(t), s.assertRaisesRegex(actions.Bad, re.escape(say)): s.load(t)
        s.load(a+'event="x"'); s.f.chmod(0o622); s.assertRaisesRegex(actions.Bad, 'other users', actions.load, s.f); s.assertRaisesRegex(actions.Bad, 'No such file', actions.load, s.d.name+'/no')
class Actions(unittest.TestCase):
    """Real user services, with harmless programs"""
    def setUp(s): s.d = tempfile.TemporaryDirectory(); s.addCleanup(s.d.cleanup); s.name = f'test-{random.randrange(10**8)}'; s.addCleanup(sp.run, ['systemctl', '--user', 'stop', f'{actions.UNIT}{s.name}.service'], stderr=sp.DEVNULL)
    def test_start_and_stop(s):
        t = dict(n=1, who='head', start=['/usr/bin/sleep', '300'], name=s.name); z = dict(id='a', name='A'); stop = dict(n=2, who='head', stop=s.name)
        s.assertEqual([actions.perform(x, z, 'enter') for x in (stop, t, t, stop, stop)], ['was not running', 'started', 'already running', 'stopped', 'was not running'])
    def test_script_gets_details_and_no_shell(s):
        f, out = pathlib.Path(s.d.name)/'x y.sh', pathlib.Path(s.d.name)/'out'; f.write_text(f'#!/bin/sh\n{{ printf "%s|" "$@"; env | grep ^ROOM_ | sort; }} > "{out}.new"; mv "{out}.new" "{out}"\n'); f.chmod(0o700)
        actions.perform(dict(n=3, who='hand', script=[str(f), '$HOME', '%h; touch x', '*']), dict(id='a', name='My "zone"\n$HOME'), 'leave'); e = time.time()+10
        while not out.exists() and time.time() < e: time.sleep(.05)
        s.assertEqual(out.read_text(), '$HOME|%h; touch x|*|ROOM_EVENT=leave\nROOM_TRIGGER=3\nROOM_WHO=hand\nROOM_ZONE=a\nROOM_ZONE_NAME=My "zone"$HOME\n')
    def test_failures_are_told(s): s.assertRaises(OSError, actions.perform, dict(n=1, who='head', switch_set=1), dict(id='a'), 'enter', '/usr/bin/false')
class Whole(unittest.TestCase):
    """The program itself, with a real room service and a pretend WayVR"""
    def setUp(s):
        s.d = tempfile.TemporaryDirectory(); s.addCleanup(s.d.cleanup); d = s.dir = pathlib.Path(s.d.name); make_room(d/'room'); s.sock = str(d/'s'); s.room = Room(d/'room'); s.server = Server(s.room, s.sock); threading.Thread(target=s.server.run, daemon=True).start(); s.addCleanup(s.server.close); s.room.stage = pose.IDENTITY
        s.ctl = d/'wayvrctl'; s.ctl.write_text(f'#!{sys.executable}\nimport json, sys\nd = {str(d)!r}\nif sys.argv[1] == "batch":\n    open(d+"/sent", "a").write(sys.stdin.readline())\nprint(json.dumps(dict(hmd_pos=json.load(open(d+"/head")))))\n'); s.ctl.chmod(0o700); s.head(9)
        s.conf = d/'t.toml'; ask(s.sock, op='found', pose=pose.IDENTITY, session='a', room='roomA'); ask(s.sock, op='put', thing=dict(id='seat', type='zone', pose=dict(position=[0, 1, 0]), size=[1, 2, 1], enter_after=.3, leave_after=.3, on_enter='touch /tmp/evil', start=['touch', '/tmp/evil']))
    def head(s, x): (s.dir/'h').write_text(json.dumps([x, 1.6, 0])); os.replace(s.dir/'h', s.dir/'head')
    def write(s, enabled, more=''): t = s.dir/'n'; t.write_text(f'enabled = {enabled}\n[[trigger]]\nzone="seat"\nwhen="enter"\nswitch_set=2\ncooldown=0\n[[trigger]]\nzone="seat"\nwhen="leave"\nevent="stood-up"\ncooldown=0\n{more}'); t.chmod(0o600); os.replace(t, s.conf)
    def start(s): p = sp.Popen([sys.executable, '-m', 'shared.zones', '--config', s.conf, '--log', s.dir/'log', '--wayvrctl', s.ctl], cwd=TOP, env=dict(os.environ, ROOM_REFERENCE_SOCKET=s.sock), stdout=sp.PIPE, text=True); s.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close())); return p
    def log(s): return [json.loads(l) for l in (s.dir/'log').read_text().splitlines()] if (s.dir/'log').exists() else []
    def until(s, f, secs=8):
        e = time.time()+secs
        while time.time() < e:
            ask(s.sock, op='headset', session='a')
            if f(): return True
            time.sleep(.05)
        s.fail(f'waited in vain; log: {s.log()}')
    def sent(s): return (s.dir/'sent').read_text() if (s.dir/'sent').exists() else ''
    def test_all(s):
        s.write('false'); s.start(); s.until(s.log); s.assertEqual(s.log()[0]['mode'], 'only logging'); time.sleep(.8); s.head(0); s.until(lambda: any('would_do' in l for l in s.log())); time.sleep(.5); s.assertEqual(s.sent(), '', 'dry run sent something')
        s.write('true'); s.until(lambda: s.log()[-1].get('mode') == 'on'); time.sleep(1.5); s.assertEqual(s.sent(), '', 'already inside when switched on')
        with connect(s.sock) as c, c.makefile('rb') as f, connect(s.sock) as c2, c2.makefile('rb') as f2:
            c.sendall(b'{"op": "subscribe", "events": true}\n'); c2.sendall(b'{"op": "subscribe"}\n'); f.readline(); f2.readline(); s.head(9); s.until(lambda: any(l.get('result') == 'sent' for l in s.log())); m = json.loads(f.readline())
            while m['event'] != 'trigger': m = json.loads(f.readline())
            s.assertEqual((m['name'], m['zone'], m['when'], m['who']), ('stood-up', 'seat', 'leave', 'head')); c2.settimeout(.3)
            try: s.assertNotIn(b'trigger', f2.readline())
            except TimeoutError: pass
        s.head(0); s.until(lambda: s.sent() == 'switch-set 2\n')
        s.head(9); s.until(lambda: sum(l.get('result') == 'sent' for l in s.log()) == 2); s.write('true', 'nonsense'); s.until(lambda: 'problem' in s.log()[-1]); s.head(0); time.sleep(1.5); s.assertEqual(s.sent(), 'switch-set 2\n', 'acted with a broken file')
        s.head(9); s.write('true'); s.until(lambda: 'mode' in s.log()[-1]); time.sleep(1); ask(s.sock, op='moved', reason='test'); s.head(0); time.sleep(1.5); s.assertEqual(s.sent(), 'switch-set 2\n', 'acted on a stale position')
        s.assertFalse(os.path.exists('/tmp/evil'))
    def test_events_are_checked(s):
        for e in (None, 3, {}, dict(name='a b'), dict(name='x'*70)): s.assertRaises(ValueError, ask, s.sock, op='emit', event=e)
    def test_command(s):
        s.write('false'); r = sp.run([sys.executable, '-m', 'shared.zones', 'test', '--config', s.conf], cwd=TOP, env=dict(os.environ, ROOM_REFERENCE_SOCKET=s.sock), capture_output=True, text=True); s.assertEqual(r.returncode, 0, r.stderr); s.assertIn('switch WayVR to set 2', r.stdout); s.assertNotIn('NO ZONE', r.stdout); s.assertEqual(s.sent(), '')
        r = sp.run([sys.executable, '-m', 'shared.zones', 'test', 'seat', 'enter', '--do', '--config', s.conf, '--wayvrctl', s.ctl], cwd=TOP, env=dict(os.environ, ROOM_REFERENCE_SOCKET=s.sock), capture_output=True, text=True); s.assertEqual((r.returncode, s.sent()), (0, 'switch-set 2\n'), r.stderr)
if __name__ == '__main__': unittest.main()
