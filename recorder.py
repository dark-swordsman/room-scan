#!/usr/bin/env python3
"""PC side of the Record button in WiVRn Piano (Debug page). Waits for the button, records the headset's
screen, then builds the scan and opens it. Runs as the user service room-scan-recorder.
--no-open: don't open the finished scan in Firefox."""
import json, pathlib, os, queue, re, signal, subprocess as sp, sys, threading, time
HERE = pathlib.Path(__file__).resolve().parent; APP = 'org.meumeu.wivrn.pianobox'; TMP = '/data/local/tmp/room-scan-%s.mp4'
status = 'ready'; jobs = queue.Queue(); serial = None
def log(*m): print(*m, flush=True)
def adb(*a, **k): return sp.run(['adb', '-s', serial, *a], capture_output=True, text=True, **k)
def find():
    out = sp.run(['adb', 'devices'], capture_output=True, text=True, timeout=20).stdout
    return next((l.split()[0] for l in out.splitlines() if l.startswith('192.0.2.10:') and l.endswith('device')), None)
def tell(text):
    """Show a status in the headset. The app reads this property; the time in it shows we are alive."""
    global status
    status = text; log('status:', text); beat()
def beat():
    text = re.sub(r"[^\w .,:%-]", '', status)[:75]
    try: adb('shell', f'setprop debug.roomscan "$(date +%s) {text}"', timeout=8)
    except (sp.TimeoutExpired, TypeError): pass
def heartbeat():
    while True:
        if serial: beat()
        time.sleep(5)

found = {}                                 # last found position of the room, and the app run it belongs to
PY = HERE/'.venv/bin/python'
def live(d, p, pid):
    """Wait for live.py, which sends the box to the app itself"""
    try:
        out = p.stdout.read(); p.wait(timeout=20); q = json.loads(out.strip().splitlines()[-1]); log(q); (d/'find.log').write_text(out)
        if not q['found']: return tell('failed: could not find the room. Is it saved, and are the lights on?')
        found.update(tr=q['transform'], pid=pid, scan=d.name); tell(f"room found: box moved {q['moved_m']*100:.0f} cm, looked {q['looked_s']:.1f} s, waited {q['waited_s']:.1f} s")
    except Exception as e: tell(f'failed: {e}')
def in_room(l):
    """Position of the room for a touch or an adjustment, if it was found in this run of the app"""
    if found.get('pid') == l.split()[2]: return found
    if last.get('pid') == l.split()[2] and last.get('saved'): return dict(tr=dict(turn=0, shift=[0, 0, 0]), scan=last['d'].name)
def checks(l):
    f = in_room(l)
    if not f: return tell('failed: use Find my room first')
    r = sp.run([PY, '-c', "import sys, json, points; a = json.loads(sys.argv[1]); print(json.dumps(points.touch(a['tr'], a['n'], a['v'], a['scan']) if 'n' in a else points.adjust(a['tr'], a['v'], a['scan'])))",
        json.dumps(dict(tr=f['tr'], scan=f['scan'], **(dict(n=int(l.split('scanpoint ')[1].split()[0]), v=[float(x) for x in l.split('scanpoint ')[1].split()[1:4]]) if 'scanpoint ' in l else dict(v=[float(x) for x in l.split('scanadjust ')[1].split()[:8]]))))], cwd=HERE, capture_output=True, text=True, timeout=20)
    if r.returncode: log(r.stderr); return tell('failed: could not store that')
    v = json.loads(r.stdout); n = l.split('scanpoint ')[1].split()[0] if 'scanpoint ' in l else None
    tell(f'adjusted by {v:.0f} mm' if n is None else f'point {n}: saved' if v is None else f'point {n}: {v:.0f} mm from the first time')

last = {}                                  # last finished recording and the app run it came from
def save_room(line, box):
    if not last or not (last['d']/'room.ply').exists(): return tell('failed: record the room first')
    if last['pid'] != line.split()[2]: return tell('failed: the app restarted since the last recording. Record again')
    tell('saving the room, about half a minute'); (last['d']/'box-at-save.txt').write_text(box)
    p = sp.run(['nice', PY, HERE/'find.py', 'save', last['d'], last['d']/'box-at-save.txt'], capture_output=True, text=True, timeout=300)
    last['saved'] = p.returncode == 0; tell('room saved' if p.returncode == 0 else 'failed: could not save the room'); log(p.stderr)

def process():
    while True:
        d, tmp, rec, secs, fps, pid = jobs.get(); T = time.time()
        try:
            rec.wait(timeout=30)
            tell('copying the video')
            p = adb('pull', tmp, str(d/'video.mp4'), timeout=180); adb('shell', 'rm', '-f', tmp, timeout=20)
            if p.returncode: raise RuntimeError('could not copy the video')
            n = sum('scanpose ' in l for l in open(d/'poses.txt'))
            if n < secs*20: raise RuntimeError(f'only {n} head positions')
            tell('building the 3D scan'); t = time.time()
            with open(d/'scan.log', 'w') as f:
                p = sp.run(['nice', HERE/'.venv/bin/python', HERE/'scan.py', d, '--fps', str(fps[0]), '--scale', str(fps[1])], stdout=f, stderr=sp.STDOUT, timeout=1200)
                if p.returncode == 0 and not fps[2]: sp.run(['nice', HERE/'.venv/bin/python', HERE/'check.py', d/'room.ply'], stdout=f, stderr=sp.STDOUT, timeout=120)
            text = (d/'scan.log').read_text(); log(text)
            if p.returncode: raise RuntimeError('scan failed, see scan.log')
            last.update(d=d, pid=pid, saved=False)
            pts = re.search(r'(\d+) points kept', text)[1]; err = re.search(r'error median ([\d.]+)px', text)
            tell(f'done in {time.time()-t:.0f} s: {int(pts):,} points' + (f', match error {err[1]} px' if err else ''))
            if '--no-open' not in sys.argv:
                env = {k: v for k, v in os.environ.items() if k != 'ELECTRON_RUN_AS_NODE'}
                sp.Popen(['systemd-run', '--user', '--quiet', '--collect', '/usr/lib/firefox/firefox', '--new-tab', f'file://{d}/room-3d.html'], env=env)
        except Exception as e: tell(f'failed: {e}')

def follow():
    """Read the app's log until the connection drops"""
    lc = sp.Popen(['adb', '-s', serial, 'logcat', '-T', '1', '-s', 'WiVRn:I'], stdout=sp.PIPE, text=True, errors='replace')
    cur = None; box = ''; first = True
    try:
        for l in lc.stdout:
            if first and 'scanrec' in l: first = False; continue      # the last line from before we connected
            first = first and l.startswith('---')
            if 'scanbox ' in l: box = l
            if 'scanrec start ' in l:
                v = l.split('scanrec start ')[1].split(); secs = int(v[0]); fps = min(60, max(5, int(v[3]))) if len(v) > 3 else 10; scale = min(8, max(2, int(v[4]))) if len(v) > 4 else 4; ident = int(v[1])//1000000 if v[5:6] == ['find'] else 0; name = time.strftime('%Y%m%d-%H%M%S'); d = HERE/'scans'/name; d.mkdir(parents=True); tmp = TMP % name
                if ident: rec = sp.Popen([PY, HERE/'live.py', d, str(ident), str(secs), serial], stdin=sp.PIPE, stdout=sp.PIPE, stderr=open(d/'error.log', 'w'), text=True); threading.Thread(target=live, args=(d, rec, l.split()[2]), daemon=True).start()
                # starts during the countdown; scan.py cuts that part off by its time stamps
                else: rec = sp.Popen(['adb', '-s', serial, 'shell', f'screenrecord --size 3664x1920 --bit-rate {120 if secs < 100 else 60}000000 --time-limit {secs+4 if secs < 170 else 0} {tmp}'], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
                if box: (d/'box.txt').write_text(box)
                cur = d, tmp, rec, secs, (fps, scale, ident), open(d/'poses.txt', 'w'); tell('look around' if ident else f'recording {secs} s' if secs < 300 else 'recording until you press A')
            if 'scanpoint ' in l or 'scanadjust ' in l: threading.Thread(target=checks, args=(l,), daemon=True).start()
            if 'scanroom save' in l: threading.Thread(target=save_room, args=(l, box), daemon=True).start()
            if cur:
                d, tmp, rec, secs, fps, f = cur
                if 'scanpose ' in l or 'scanrec ' in l or 'scanfov ' in l:
                    f.write(l)
                    if fps[2]:
                        try: rec.stdin.write(l); rec.stdin.flush()
                        except (BrokenPipeError, ValueError): pass
                if 'scanrec stop' in l and fps[2]: f.close(); cur = None; continue
                if 'scanrec stop' in l: time.sleep(.3); adb('shell', 'pkill', '-INT', 'screenrecord', timeout=10); f.close(); cur = None; jobs.put((d, tmp, rec, secs, fps, l.split()[2]))
                if 'scanrec cancel' in l:
                    f.close(); cur = None; adb('shell', 'pkill', '-INT', 'screenrecord', timeout=10); rec.kill() if fps[2] else rec.wait(timeout=20); adb('shell', 'rm', '-f', tmp, timeout=10)
                    for x in ('poses.txt', 'box.txt', 'error.log', 'live.log', 'video.h264'): (d/x).unlink(missing_ok=True)
                    d.rmdir(); tell('ready')
    finally:
        lc.kill()
        if cur: cur[5].close(); tell('failed: lost the headset while recording')

if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    threading.Thread(target=process, daemon=True).start(); threading.Thread(target=heartbeat, daemon=True).start()
    while True:
        try:
            serial = find()
            if serial: log('connected to', serial); beat(); follow()
        except Exception as e: log('error:', e)
        time.sleep(5)
