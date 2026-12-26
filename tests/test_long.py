#!/usr/bin/env python3
"""Long recordings, a full disk and a screen recording that stops. Needs no headset. Usage: .venv/bin/python -m unittest tests.test_long"""
import io, json, os, pathlib, queue, subprocess as sp, sys, tempfile, threading, time, unittest
import numpy as np
import live
R0 = np.stack([np.eye(3)]*2); rng = np.random.default_rng(1)
def turned(a): c, s = np.cos(a), np.sin(a); return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
class Long(unittest.TestCase):
    def test_redundant_pictures_go_first(s):
        O = [rng.normal(0, .02, 3) for _ in range(300)]+[np.array([1+.4*k, 0, 0]) for k in range(20)]; gone = live.redundant(O, [np.eye(3)]*320, 100); s.assertEqual(gone.sum(), 100); s.assertFalse(gone[300:].any())
        O = [np.zeros(3)]*2; s.assertEqual(live.redundant(O, [np.eye(3)]*2, 1).sum(), 1)
    def test_learned_pictures_are_limited(s):
        """half an hour of walking about in the same 3 x 3 m"""
        v = live.Views(); n = 0; T = 9000
        for k in range(T): a = k*.013; o = np.array([1.5*np.sin(a), 1.5+.1*np.sin(a*3.1), 1.5*np.cos(a*1.37)]); n += v.new(np.stack([o, o]), np.stack([turned(a*2.1)]*2))
        s.assertGreaterEqual(n, v.FREE); s.assertLessEqual(n, v.MOST)
    def stream(s, commands, folder):
        """live.Stream's reader of the screen, without the decoder"""
        x = live.Stream.__new__(live.Stream); x.note = lambda *m: None; x.closed = False; x.no_video = None; x.ended = threading.Event(); x.dec = sp.Popen(['cat'], stdin=sp.PIPE, stdout=sp.PIPE); left = list(commands); x.record = lambda: sp.Popen(left.pop(0) if left else ['sleep', '100'], stdout=sp.PIPE); x.rec = x.record(); x.keep = open(folder/'video.h264', 'wb'); return x
    def test_screen_recording_is_started_again(s):
        d = pathlib.Path(tempfile.mkdtemp()); x = s.stream([['echo', 'one'], ['echo', 'two']], d); t = threading.Thread(target=x.pump); t.start(); time.sleep(2.6); s.assertTrue(t.is_alive()); x.ended.set(); x.close(); t.join(5); s.assertFalse(t.is_alive()); s.assertEqual((d/'video.h264').read_text(), 'one\ntwo\n')
        for q in (x.rec.stdout, x.dec.stdout): q.close()
        x.rec.wait(); x.dec.wait()
    def test_an_error_ends_the_scanner(s):
        """it once waited for its other threads for ever, for example without graphics memory"""
        c = "import sys, runpy, threading, find, landmarks, tempfile\nd = tempfile.mkdtemp()\ndef bad(*a, **k): threading.Thread(target=threading.Event().wait).start(); raise MemoryError('pretend')\nlandmarks.Spots = bad\nimport subprocess as sp; sp.Popen = bad\nsys.argv = ['live.py', 'scan', d, 'x', '10', '8']; runpy.run_path('live.py', run_name='__main__')"
        r = sp.run([sys.executable, '-c', c], cwd=pathlib.Path(live.__file__).parent, capture_output=True, text=True, timeout=30); s.assertEqual(r.returncode, 1); s.assertIn('pretend', r.stderr)
    def test_full_disk(s):
        """the video stops, the recording doesn't"""
        d = pathlib.Path(tempfile.mkdtemp()); (d/'video.h264').symlink_to('/dev/full'); x = s.stream([['sh', '-c', 'head -c 300000 /dev/zero; sleep 1; echo end']], d); got = []; r = threading.Thread(target=lambda: got.append(x.dec.stdout.read())); r.start(); t = threading.Thread(target=x.pump); t.start(); time.sleep(1.5); x.ended.set(); t.join(5); s.assertFalse(t.is_alive()); r.join(5); s.assertEqual(len(got[0]), 300004); s.assertEqual(x.no_video, 'No space left on device'); x.close(); x.dec.stdout.close(); x.rec.stdout.close(); x.rec.wait(); x.dec.wait()
if __name__ == '__main__': unittest.main()
