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

def answer(d, ident):
    """Find my room: match the short scan to the saved room and send the box's place to the app"""
    p = sp.run([HERE/'.venv/bin/python', HERE/'find.py', d], capture_output=True, text=True, timeout=60); (d/'find.log').write_text(p.stdout+p.stderr)
    if p.returncode: raise RuntimeError('matching failed, see find.log')
    q = json.loads(p.stdout); log(q)
    if not q['ok']: raise RuntimeError('not sure where this is. Look around more and try again')
    b = q.get('piano')
    if not b: raise RuntimeError('the saved room has no piano box')
    v = [ident, *(f'{x:.4f}' for x in (*b['origin'], b['yaw'], b['width'], b['depth']))]; adb('shell', f"setprop debug.roomscan.box '{' '.join(map(str, v))}'", timeout=10)
    return f"room found: box moved {q['moved_m']*100:.0f} cm, turned {abs(q['turn_deg']):.0f} degrees"

last = {}                                  # last finished recording and the app run it came from
def save_room(line, box):
    if not last or not (last['d']/'room.ply').exists(): return tell('failed: record the room first')
    if last['pid'] != line.split()[2]: return tell('failed: the app restarted since the last recording. Record again')
    (last['d']/'box-at-save.txt').write_text(box)
    p = sp.run([HERE/'.venv/bin/python', HERE/'find.py', 'save', last['d'], last['d']/'box-at-save.txt'], capture_output=True, text=True, timeout=30)
    tell('room saved' if p.returncode == 0 else 'failed: could not save the room'); log(p.stderr)

def process():
    while True:
        d, tmp, rec, secs, fps, pid = jobs.get(); T = time.time()
        try:
            rec.wait(timeout=secs+25)
            tell('copying the video')
            p = adb('pull', tmp, str(d/'video.mp4'), timeout=180); adb('shell', 'rm', '-f', tmp, timeout=20)
            if p.returncode: raise RuntimeError('could not copy the video')
            n = sum('scanpose ' in l for l in open(d/'poses.txt'))
            if n < secs*20: raise RuntimeError(f'only {n} head positions')
            tell('building the 3D scan'); t = time.time()
            with open(d/'scan.log', 'w') as f:
                p = sp.run(['nice', HERE/'.venv/bin/python', HERE/'scan.py', d, '--fps', str(fps[0]), '--scale', str(fps[1])], stdout=f, stderr=sp.STDOUT, timeout=600)
                if p.returncode == 0 and not fps[2]: sp.run(['nice', HERE/'.venv/bin/python', HERE/'check.py', d/'room.ply'], stdout=f, stderr=sp.STDOUT, timeout=120)
            text = (d/'scan.log').read_text(); log(text)
            if p.returncode: raise RuntimeError('scan failed, see scan.log')
            if fps[2]: tell('looking for the room'); tell(answer(d, fps[2])+f' ({time.time()-T:.0f} s)'); continue
            last.update(d=d, pid=pid)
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
                # starts during the countdown; scan.py cuts that part off by its time stamps
                rec = sp.Popen(['adb', '-s', serial, 'shell', f'screenrecord --size 3664x1920 --bit-rate 120000000 --time-limit {secs+4} {tmp}'], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
                if box: (d/'box.txt').write_text(box)
                cur = d, tmp, rec, secs, (fps, scale, ident), open(d/'poses.txt', 'w'); tell(f'look around for {secs} s' if ident else f'recording {secs} s')
            if 'scanroom save' in l: threading.Thread(target=save_room, args=(l, box), daemon=True).start()
            if cur:
                d, tmp, rec, secs, fps, f = cur
                if 'scanpose ' in l or 'scanrec ' in l: f.write(l)
                if 'scanrec stop' in l: f.close(); cur = None; jobs.put((d, tmp, rec, secs, fps, l.split()[2]))
                if 'scanrec cancel' in l:
                    f.close(); cur = None; adb('shell', 'pkill', '-INT', 'screenrecord', timeout=10); rec.wait(timeout=20); adb('shell', 'rm', '-f', tmp, timeout=10)
                    for x in ('poses.txt', 'box.txt'): (d/x).unlink(missing_ok=True)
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
