#!/usr/bin/env python3
"""Tests of the screen zones, with a stand-in for WayVR.
Usage: python3 -m unittest tests.test_screens"""
import json, math, pathlib, tempfile, unittest
import boxes
from shared import pose, screens, things
from tests.test_shared import some_pose
A, B = (dict(id=n, name=f'Screens {n}', enabled=True, x=x, y=0, z=.7, yaw=0, width=1.4, depth=1.4, above=2.2, below=0) for n, x in ((11, 0), (12, 5)))
def overlay(name, p, k=1.2): return dict(name=name, transform=[c*k for v in pose.axes(p['orientation']) for c in v]+p['position'], alpha=1., curvature=.1)
def near(s, a, b): s.assertFalse(pose.differs(a, b, 1, .1), (a, b))
class WayVR:
    """The room set as our WayVR has it (manager/room.rs)"""
    def __init__(s): s.present = s.visible = s.edit = False; s.over, s.head, s.log, s.up = {}, None, [], True
    def ask(s, c):
        if not s.up: raise OSError('gone')
        if c.startswith('room-set show'):
            s.log.append('show'); l = json.loads(c.split("'")[1]) if "'" in c else None
            if not s.present: s.present = s.visible = True; s.over = {o['name']: o for o in l} if l is not None else {n: overlay(n, pose.mul(dict(position=s.head, orientation=[0, 0, 0, 1]), pose.turned(.5*i, (i, 0, -1)))) for i, n in enumerate(('DP-1', 'DP-2'))}
            else: s.over.update({o['name']: o for o in l or [] if o['name'] in s.over})
            s.edit = '--edit' in c
        if c == 'room-set leave' and s.present: s.log.append('leave'); s.present = s.visible = s.edit = False; s.over = {}
        return dict(present=s.present, visible=s.visible, edit=s.edit, overlays=list(s.over.values()) if s.visible else []), s.head
class Zones(unittest.TestCase):
    def setUp(s):
        t = tempfile.TemporaryDirectory(); s.addCleanup(t.cleanup); s.dir = pathlib.Path(t.name); s.v, s.t, s.space = WayVR(), 100., some_pose(True); s.zones = boxes.to_zones([A, B]); s.room = 'r1'; s.status = 'known', None; s.new()
    def new(s): s.w = screens.Screens(s.v, screens.Layouts(s.dir), lambda m: None)
    def go(s, x, secs=3.):
        """The head is x metres from the middle of zone A, and zone B is at 5"""
        for _ in range(round(secs*5)):
            s.t += .2; s.v.head = pose.apply(s.space, [x, 1.5, 0]); p = dict(status=s.status[0], spaces=dict(openxr_stage=s.space, headset_stage=s.space) if s.status[0] == 'known' else {}, reason=s.status[1]); s.w.turn(dict(room=dict(id=s.room), position=p, things=[things.check(z) for z in s.zones.values()]), s.t)
        return s.w.status
    def arrange(s, zone='screens-11', x=0):
        s.go(x); s.w.request('arrange', zone); s.go(x); s.place = some_pose(); s.move('DP-1', s.place); s.go(x); s.w.request('done', zone); s.go(x)
    def move(s, n, p): s.v.over[n] = overlay(n, pose.mul(s.space, p))
    def at(s, n): return screens.to_room(s.space, s.v.over[n])['pose']
    def test_nothing_without_an_arrangement(s): s.assertEqual(s.go(0)[0], 'outside'); s.assertEqual(s.v.log, [])
    def test_arrange_then_in_and_out(s):
        s.arrange(); s.assertFalse(s.v.edit); s.assertEqual(s.w.status, ('inside', 'screens-11')); s.assertEqual(s.go(3)[0], 'outside'); s.assertFalse(s.v.present); s.go(0); s.assertTrue(s.v.present); near(s, s.at('DP-1'), s.place); s.go(5); s.assertFalse(s.v.present, 'zone B has no screens')
        s.new(); s.v.present = False; s.go(0); near(s, s.at('DP-1'), s.place)
    def test_edge_does_not_flicker(s): s.arrange(); s.v.log.clear(); [s.go(x, .4) for _ in range(20) for x in (.65, .85)]; s.assertEqual(s.v.log, [])
    def test_two_zones(s):
        s.arrange(); a = s.place; s.arrange('screens-12', 5); b = s.place; s.go(0); near(s, s.at('DP-1'), a); s.go(5); near(s, s.at('DP-1'), b)
    def test_arranging_from_outside_and_switching_one_off(s):
        s.go(3); s.w.request('arrange', 'screens-11'); s.go(3); s.assertTrue(s.v.edit); del s.v.over['DP-2']; s.go(3); s.w.request('done', 'screens-11'); s.go(3); s.assertFalse(s.v.present, 'not inside'); s.go(0); s.assertEqual(list(s.v.over), ['DP-1'])
    def test_last_change_right_before_done(s): s.arrange(); s.w.request('arrange', 'screens-11'); s.go(0, .6); p = some_pose(); s.move('DP-1', p); s.w.request('done', 'x'); s.go(0, .4); s.go(3); s.go(0); near(s, s.at('DP-1'), p)
    def test_edit_mode_of_wayvr(s):
        s.arrange(); p = some_pose(); s.move('DP-1', p); s.go(0); s.go(3); s.go(0); near(s, s.at('DP-1'), s.place)       # moved without it: only for now
        s.v.edit = True; s.go(0, .4); s.move('DP-1', p); s.move('whisper', p); s.v.edit = False; s.go(0, .4); s.assertFalse(s.v.edit); s.go(3); s.go(0); near(s, s.at('DP-1'), p); near(s, s.at('whisper'), p)
        s.v.edit = True; q = some_pose(); s.move('DP-1', q); s.go(0); s.assertTrue(s.v.edit, 'it does not end by itself'); s.go(3); s.go(0); near(s, s.at('DP-1'), q)       # walked out while editing
    def test_edit_mode_hidden_and_found_again(s):
        s.arrange(); s.v.edit = True; s.go(0, .4); p = some_pose(); s.move('DP-1', p); s.v.visible = False; s.v.edit = False; s.go(0); s.v.visible = True; s.go(0); near(s, s.w.layouts.all['screens-11']['DP-1']['pose'], p)
        s.v.edit = True; s.go(0); s.space = some_pose(True); s.go(0); s.assertTrue(s.v.edit); near(s, s.at('DP-1'), p)
    def test_room_found_elsewhere(s): s.arrange(); s.space = some_pose(True); s.go(0); near(s, s.at('DP-1'), s.place)
    def test_found_again_while_arranging(s):
        s.arrange(); s.w.request('arrange', 'screens-11'); s.go(0); s.space = some_pose(True); s.go(0); s.w.request('done', 'x'); s.go(0); near(s, s.at('DP-1'), s.place)
    def test_position_lost(s):
        s.arrange(); s.status = 'stale', 'no contact with the headset'; s.go(0, 30); s.assertTrue(s.v.present, 'the screens stay'); s.go(3); s.assertFalse(s.v.present, 'and it still notices the way out')
        s.status = 'known', None; s.go(0); s.assertTrue(s.v.present); s.status = 'stale', "the headset's coordinates changed"; s.go(0, 1); s.assertTrue(s.v.present); s.go(0, 5); s.assertFalse(s.v.present)
    def test_wayvr_restarts(s): s.arrange(); s.v.up = False; s.assertEqual(s.go(0)[0], 'no-wayvr'); s.v = s.w.ctl = WayVR(); s.go(0); near(s, s.at('DP-1'), s.place)
    def test_we_restart(s): s.arrange(); s.new(); s.go(3); s.assertFalse(s.v.present, 'nothing is left over')
    def test_user_hides_them(s): s.arrange(); s.v.visible = False; s.v.log.clear(); s.go(0, 9); s.assertEqual(s.v.log, [], 'not forced back'); s.assertIn('DP-1', s.w.layouts.all['screens-11']); s.go(3); s.go(0); s.assertTrue(s.v.visible)
    def test_ended_in_wayvr(s): s.arrange(); s.v.present = s.v.visible = False; s.v.log.clear(); s.go(0, 9); s.assertEqual(s.v.log, []); s.go(3); s.go(0); s.assertTrue(s.v.present)
    def test_switched_off_and_removed(s): s.arrange(); s.zones['screens-11']['shown'] = False; s.go(0); s.assertFalse(s.v.present); s.zones['screens-11']['shown'] = True; s.go(0); s.assertTrue(s.v.present); del s.zones['screens-11']; s.go(0); s.assertFalse(s.v.present)
    def test_removed_while_arranging(s): s.go(0); s.w.request('arrange', 'screens-11'); s.go(0); del s.zones['screens-11']; s.go(0); s.assertFalse(s.v.present); s.assertEqual(s.w.status[0], 'outside')
    def test_clear(s): s.arrange(); s.w.request('arrange', 'screens-11'); s.go(0); s.w.request('clear', 'screens-11'); s.go(0); s.assertEqual(sorted(s.v.over), ['DP-1', 'DP-2']); s.assertGreater(math.dist(s.at('DP-1')['position'], s.place['position']), .01)
    def test_other_room_and_broken_file(s):
        s.arrange(); f = s.dir/'r1.json'; s.assertEqual(f.stat().st_mode & 0o77, 0); f.write_text('{"zones": 5}'); s.new(); s.go(0); s.assertTrue(f.with_suffix('.broken').exists())
    def test_new_scan_of_the_same_room(s):
        """Saved from a recording of this run: from now on the coordinates of the headset are those of the room. The app moves its zones, we move the screens"""
        s.arrange(); old = s.space; was = pose.mul(old, s.place); s.zones = {i: dict(z, pose=pose.mul(old, z['pose'])) for i, z in s.zones.items()}; s.room = 'r2'; s.space = pose.IDENTITY
        for x in (0, 0): s.t += .2; s.v.head = pose.apply(old, [0, 1.5, 0]); s.w.turn(dict(room=dict(id='r2'), position=dict(status='known', spaces=dict(openxr_stage=pose.IDENTITY, headset_stage=pose.IDENTITY)), things=[things.check(z) for z in s.zones.values()]), s.t)
        near(s, s.w.layouts.all['screens-11']['DP-1']['pose'], was)
    def test_zone_of_the_app(s):
        z = things.check(s.zones['screens-11']); from shared.zones import outside; s.assertLess(outside(z, [0, 1.6, 0]), 0); s.assertGreater(outside(z, [0, 4.4, 0]), 1, 'upstairs is another place'); s.assertGreater(outside(z, [0, 1.6, .9]), .1)
if __name__ == '__main__': unittest.main()
