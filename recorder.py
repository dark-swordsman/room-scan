#!/usr/bin/env python3
"""PC side of the Record button in WiVRn Piano (Debug page). Waits for the button, records the headset's
screen while it is shown, and hands it to live.py. Runs as the user service room-scan-recorder.
--no-open: don't open the finished scan in Firefox."""
import json, pathlib, os, queue, re, shlex, shutil, signal, subprocess as sp, sys, threading, time
import boxes, share
from shared import client
HERE = pathlib.Path(__file__).resolve().parent; APP = 'org.meumeu.wivrn.pianobox'
status = 'ready'; serial = None; QUEST = os.environ.get('QUEST_SERIAL')
def log(*m): print(*m, flush=True)
def adb(*a, **k): return sp.run(['adb', '-s', serial, *a], capture_output=True, text=True, **k)
def find():
    """adb serial of the Quest: QUEST_SERIAL if set, otherwise the first Quest in the list, by address if there is one"""
    out = [l.split() for l in sp.run(['adb', 'devices', '-l'], capture_output=True, text=True, timeout=20).stdout.splitlines()[1:]]
    ok = [l[0] for l in out if l[1:2] == ['device'] and (l[0] == QUEST if QUEST else any(x.startswith('model:Quest') for x in l))]
    return min(ok, key=lambda x: not re.fullmatch(r'[\d.]+:\d+', x), default=None)
def tell(text):
    """Show a status in the headset. The app reads this property; the time in it shows we are alive."""
    global status
    status = text; log('status:', text); beat()
def beat():
    text = re.sub(r"[^\w .,:%-]", '', status)[:75]
    try: out = adb('shell', f'setprop debug.roomscan "$(date +%s) {text}"; setprop debug.roomscan.state "$(date +%s) {app.get("listening") and saved_room() or "-"} {found.get("pid") or "-"}"; setprop debug.roomscan.plan {plan_age()}; setprop debug.roomscan.screens "{screens_text()}"; echo "boot-$(cat /proc/sys/kernel/random/boot_id)"; pidof {APP}', timeout=8).stdout.split()
    except (sp.TimeoutExpired, TypeError): return
    if out: app['boot'] = out[0][5:13]; app['answer'] = time.monotonic(); app['pids'] = (app.get('pids', [])+[out[1] if len(out) > 1 else None])[-2:]; share.headset(run(out[1]) if len(out) > 1 else None, app.get('height'))
def saved_room():
    """Name of the saved room, None if there is none"""
    try: r = json.loads((HERE/'room/things.json').read_text())['scan']
    except (OSError, ValueError, KeyError): return None
    return r if isinstance(r, str) and re.fullmatch(r'[\w.-]{1,39}', r) else None
def run(pid): return f"{app.get('boot', '')}:{pid}"      # one run of the app: its coordinates hold until it closes
def heartbeat():
    while True:
        if serial: beat()
        time.sleep(5)

app = {}                                   # what the headset told us: boot id, height setting
found = {}                                 # last found position of the room, and the app run it belongs to
dropped = set()                            # recordings cancelled on the headset
busy = set()                               # recordings that are not finished yet
jumped = set()                             # recordings during which the headset moved its coordinates
last = {}                                  # last finished recording and the app run it came from
PY = HERE/'.venv/bin/python'
def no_memory(d):
    """Did the scanner or the video decoder run out of graphics memory?"""
    return any(re.search('out.?of.?memory', f.read_text(errors='replace'), re.I) for f in (d/'error.log', d/'ffmpeg.log') if f.exists())
def live(d, p, pid, find, add=False):
    """Wait for live.py. It sends paint and the found box to the app itself"""
    try:
        out = p.stdout.read(); p.wait(timeout=60)
        try: (d/'result.log').write_text(out)
        except OSError as e: log('result not written:', e)
        if d in dropped: return
        q = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}; log(q)
        if not (q.get('ok') or q.get('found')) and no_memory(d): return tell('failed: the graphics memory is full. Close a game and record again')
        if not q: return tell('failed: see error.log')
        if q.get('error'): return tell('failed: '+q['error'])
        if d in jumped: return tell('failed: the headset moved its coordinates. Please do that again')
        if find:
            if not q['found']: return tell('failed: could not find the room. Is it saved, and are the lights on?')
            found.update(tr=q['transform'], pid=pid, scan=d.name); share_found(); return tell(f"room found: box moved {q['moved_m']*100:.0f} cm, looked {q['looked_s']:.1f} s, waited {q['waited_s']:.1f} s{'' if q.get('about_m') is None else f", to about {q['about_m']*100:.0f} cm"}")
        if not q['ok']: return tell(f"failed: only {q['used']} usable pictures")
        if add: return add_room(d, pid)
        last.update(d=d, pid=pid, saved=False); tell(f"recorded {q['seconds']:.0f} s: {q['painted_m2']:.0f} square metres painted, {q['details']:,} details{', the video could not be saved' if q.get('no_video') else ''}")
        if '--no-open' not in sys.argv: sp.Popen(['systemd-run', '--user', '--quiet', '--collect', '/usr/lib/firefox/firefox', '--new-tab', f'file://{d}/room-3d.html'], env={k: v for k, v in os.environ.items() if k != 'ELECTRON_RUN_AS_NODE'})
    except Exception as e: tell(f'failed: {e}')
    finally: busy.discard(d)
def share_found():
    """Pass the position on to other programs. The room is the one saved right now"""
    try: share.found(found['tr'], run(found['pid']), json.loads((HERE/'room/things.json').read_text())['scan'])
    except (OSError, ValueError, KeyError) as e: log('not shared:', e)
def in_room(l):
    """Position of the room for a touch or an adjustment, if it was found in this run of the app"""
    if found.get('pid') == l.split()[2]: return dict(found)
    if last.get('pid') == l.split()[2] and last.get('saved'): return dict(tr=dict(turn=0, shift=[0, 0, 0]), scan=last['d'].name)
def checks(l):
    f = in_room(l)
    if not f: return tell('failed: use Find my room first')
    r = sp.run([PY, '-c', "import sys, json, points; a = json.loads(sys.argv[1]); print(json.dumps(points.touch(a['tr'], a['n'], a['v'], a['scan']) if 'n' in a else points.adjust(a['tr'], a['v'], a['scan'])))",
        json.dumps(dict(tr=f['tr'], scan=f['scan'], **(dict(n=int(l.split('scanpoint ')[1].split()[0]), v=[float(x) for x in l.split('scanpoint ')[1].split()[1:4]]) if 'scanpoint ' in l else dict(v=[float(x) for x in l.split('scanadjust ')[1].split()[:8]]))))], cwd=HERE, capture_output=True, text=True, timeout=20)
    if r.returncode: log(r.stderr); return tell('failed: could not store that')
    v = json.loads(r.stdout); n = l.split('scanpoint ')[1].split()[0] if 'scanpoint ' in l else None
    tell(f'adjusted by {v:.0f} mm' if n is None else f'point {n}: saved' if v is None else f'point {n}: {v:.0f} mm from the first time')

def things(l):
    """The app tells its boxes, or asks for the rectangles other programs named"""
    try:
        if 'scanthings get ' in l: return give_rects(int(l.split('scanthings get ')[1].split()[0]))
        q = json.loads(l.split('scanthings ', 1)[1])
        if q['room'] == saved_room(): share.boxes(q['room'], boxes.to_things(q['boxes']))
    except (ValueError, KeyError, TypeError, IndexError) as e: log('boxes not shared:', e)
def zones(l):
    """Screen zones: where they are, and what the user wants to do with one (arrange, done, clear)"""
    try:
        if 'scanscreens ' in l: what, i = l.split('scanscreens ', 1)[1].split()[:2]; return share.screens(what, f'screens-{int(i)}')
        q = json.loads(l.split('scanzones ', 1)[1])
        if q['room'] == saved_room(): share.zones(q['room'], boxes.to_zones(q['zones']))
    except (ValueError, KeyError, TypeError, IndexError) as e: log('zones not shared:', e)
screens = {}                               # what shared.screens said last
def follow_screens():
    for m in client.follow(events=True):
        if m and m.get('event') == 'trigger' and m['name'] == 'screens-state':
            new = m.get('when', ''), m.get('zone', '-').removeprefix('screens-'); old = screens.get('is'); screens.update(at=time.time(), new=new)
            if new != old and serial and re.fullmatch(r'[a-z-]+ [\d-]+', ' '.join(new)): screens['is'] = new; tell_screens()
def screens_text(): return f"{int(screens.get('at', 0))} {' '.join(screens.get('is', ('-', '-')))}"
def tell_screens():
    try: adb('shell', f"setprop debug.roomscan.screens '{screens_text()}'", timeout=8)
    except sp.TimeoutExpired: screens.pop('is', None)
def give_rects(number):
    try: r = boxes.from_rects(share.ask(op='get', timeout=3)['things'])[:8]
    except (OSError, ValueError) as e: log('no rectangles:', e); r = None
    say = [f"setprop debug.roomscan.thing.{i} {shlex.quote(' '.join([str(number), *(f'{round(x, 3)+0.:.3f}' for x in v), name]))}" for i, (name, v) in enumerate(r or [])]
    adb('shell', '; '.join([*say, f"setprop debug.roomscan.things '{number} {-1 if r is None else len(r)}'"]), timeout=8)

viewer = None
def view(l):
    """Show the saved room (scanview) or the check points (scanpoints): a program runs until the app closes the view"""
    global viewer
    if viewer: viewer.kill(); viewer.wait(); viewer = None
    if 'scanview stop' in l or 'scanpoints stop' in l: return tell('ready')
    if 'scanpoints start' in l: return view_points(in_room(l))
    f = in_room(l)
    if not f: return tell('failed: use Find my room first')
    tell('loading the saved room'); viewer = v = sp.Popen([PY, HERE/'view.py', serial, *(repr(float(x)) for x in (f['tr']['turn'], *f['tr']['shift']))], stdout=sp.PIPE, stderr=sp.STDOUT, text=True); n = v.stdout.readline().strip()
    if viewer is v: tell('saved room: '+n if 'details' in n else 'failed: could not show the room')
def view_points(f):
    global viewer
    if not f: return tell('use Find my room first: points can only be saved after that')
    viewer = v = sp.Popen([PY, HERE/'point_view.py', serial, *(repr(float(x)) for x in (f['tr']['turn'], *f['tr']['shift']))], stdout=sp.PIPE, stderr=sp.STDOUT, text=True); n = v.stdout.readline().strip()
    if viewer is v: tell(n+' saved so far' if 'points' in n else 'failed: could not show the points')
def shifted(l):
    """The room was moved by hand: use the corrected place from now on in this run of the app"""
    f = in_room(l); v = [float(x) for x in l.split('scanshift ')[1].split()[:4]]
    if not f: return
    r = sp.run([PY, '-c', "import sys, json, points; tr, y, d = json.loads(sys.argv[1]); points.add(shift=d, turn=y, scan=sys.argv[2]); print(json.dumps(points.moved(tr, y, d)))", json.dumps([f['tr'], v[0], v[1:]]), f['scan']], cwd=HERE, capture_output=True, text=True, timeout=20)
    if r.returncode: log(r.stderr); return tell('failed: could not store that')
    found.update(tr=json.loads(r.stdout), pid=l.split()[2], scan=f['scan']); share_found(); tell('room moved, the box moved with it')

guard = None
def send_plan():
    """The app asks for the floor plan (dots, outline, suggestions) for its warnings: guard.py sends it once and stops"""
    global guard
    if guard and guard.poll() is None: guard.kill(); guard.wait()          # its port must be free
    if not saved_room(): return log('no floor plan: no room is saved')
    guard = g = sp.Popen(['nice', PY, HERE/'guard.py', 'serve', serial], stdout=sp.DEVNULL, stderr=sp.PIPE, text=True); e = g.stderr.read(); log('floor plan:', 'sent' if g.wait() == 0 else 'stopped' if g.returncode < 0 else 'failed: '+e[-500:])

def save_room(line, box):
    if not last or not (last['d']/'room.ply').exists(): return tell('failed: record the room first')
    if last['pid'] != line.split()[2]: return tell('failed: the app restarted since the last recording. Record again')
    tell('saving the room, about half a minute'); (last['d']/'box-at-save.txt').write_text(box)
    p = sp.run(['nice', PY, HERE/'find.py', 'save', last['d'], last['d']/'box-at-save.txt'], capture_output=True, text=True, timeout=900)
    last['saved'] = p.returncode == 0
    if last['saved']: found.update(tr=dict(turn=0, shift=[0, 0, 0]), pid=last['pid'], scan=last['d'].name); share_found()      # the saved room is in today's coordinates
    n = re.search(r'scanroom save (\d+)', line)          # piano12 or later wants to know, for its other boxes
    if last['saved'] and n: adb('shell', f"setprop debug.roomscan.place '{n[1]} {last['d'].name} 0 0 0 0'", timeout=8)
    tell('room saved' if p.returncode == 0 else 'failed: could not save the room'); log(p.stderr)

def add_room(d, pid):
    """The recording belongs to the saved room: more of it, or in more detail. The coordinates of the room stay"""
    f = found.get('pid') == pid and found['tr']; tell('adding it to your room, up to a minute')
    p = sp.run(['nice', PY, HERE/'add.py', d, *(repr(float(x)) for x in ((f['turn'], *f['shift']) if f else ()))], capture_output=True, text=True, timeout=900); log(p.stdout, p.stderr); q = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else {}
    tell(f"added to your room: {q['new_m2']:.0f} square metres are new" if q.get('ok') else 'not added: '+q.get('why', 'see the log of the recorder'))
def undo_room():
    p = sp.run([PY, HERE/'add.py', 'undo'], capture_output=True, text=True, timeout=60); log(p.stdout, p.stderr); q = json.loads(p.stdout) if p.returncode == 0 else {}; tell('the last addition is out again' if q.get('ok') else 'failed: '+q.get('why', 'could not undo it'))
def plan_age():
    """Changes when the saved room does: the app then asks for the floor plan again. And how many recordings were added"""
    try: return f"'{int((HERE/'room/room.ply').stat().st_mtime)} {len(json.loads((HERE/'room/things.json').read_text()).get('added', []))}'"
    except (OSError, ValueError, AttributeError): return "'0 0'"

def close(cur):
    for f in (cur[2], cur[1].stdin):
        try: f.close()
        except OSError: pass
def put(cur, l):
    """a line for live.py, and for the recording's folder"""
    try: cur[2].write(l)
    except (OSError, ValueError): pass                    # disk full: the running scan does not need the file
    try: cur[1].stdin.write(l); cur[1].stdin.flush()
    except (OSError, ValueError): pass
ending = False
def stop(*_):
    """Only notes it. An exception from here could hit a queue in the middle of its locking, get lost there, and the recorder would run on"""
    global ending
    ending = True
def lines(lc):
    """The app's log lines, and None each second without one. Ends with the connection, also when it dies without a word"""
    q = queue.Queue(); end = object(); threading.Thread(target=lambda: ([q.put(l) for l in lc.stdout], q.put(end)), daemon=True).start(); app['answer'] = last = time.monotonic()
    while True:
        try: l = q.get(timeout=1)
        except queue.Empty: l = None
        if l is end or ending: return
        if l is not None: last = time.monotonic()
        elif time.monotonic()-max(last, app['answer']) > SILENT: return log('no answer from the headset any more')
        yield l
SILENT = 60                                # s without a line and without an answer: the connection is dead
def minutes_left(): return shutil.disk_usage(HERE).free/(MB_PER_SECOND*60e6)
MB_PER_SECOND = 5.5                        # of video, measured
def new_folder():
    name = time.strftime('%Y%m%d-%H%M%S')
    for n in range(1, 100):                               # two in one second: the second one gets -2
        d = HERE/'scans'/(name if n == 1 else f'{name}-{n}')
        try: d.mkdir(parents=True); return d
        except FileExistsError: pass
def moved(why): found.clear(); last.clear(); share.moved(why)
def catch_up():
    """The headset may have moved its coordinates while we were not connected. If that can't be read any more, the found place is not to be trusted"""
    if not app.get('stamp') or not (found or last or busy): return
    try: r = adb('logcat', '-d', '-T', app['stamp'], '-s', 'WiVRn:I', timeout=8); ok = r.returncode == 0
    except sp.TimeoutExpired: ok = False
    if ok and 'scanspace changed' not in r.stdout: return
    jumped.update(busy); moved("the headset's coordinates changed" if ok else 'the connection to the headset was lost for a while')
def follow():
    """Read the app's log until the connection drops"""
    lc = sp.Popen(['adb', '-s', serial, 'logcat', '-T', '1', '-s', 'WiVRn:I'], stdout=sp.PIPE, text=True, errors='replace')
    cur = None; box = ''; first = True; missed = 0; quiet = 0; app['listening'] = False
    def listening(): catch_up(); app['listening'] = True; beat()       # only now: the app may start to look for the saved room as soon as it hears of it
    try:
        for l in lines(lc):
            if cur and len(app.get('pids', [])) == 2 and cur[3] not in app['pids']:       # the app was closed or crashed: keep what there is
                put(cur, 'scanrec stop\n'); close(cur); cur = None; tell('the app was closed, finishing the scan')
            if l and re.match(r'\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} ', l) and not first: app['stamp'] = l[:18]
            if l is None:
                quiet += 1
                if quiet == 5 and not app['listening']: first = False; listening()      # connected, and the app has not said anything yet
                continue
            if first and not l.startswith('---'):
                first = False; listening()
                if 'scanrec' in l: continue                 # the last line from before we connected
            if 'scanbox ' in l: box = l
            if 'scanrec start ' in l:
                if cur: close(cur)
                missed = 0; app['pids'] = []; v = l.split('scanrec start ')[1].split(); find = v[5:6] == ['find']; add = v[5:6] == ['add']; d = new_folder(); busy.add(d)
                args = ['find', d, serial, str(int(v[1])//1000000)] if find else ['scan', d, serial, v[3], v[4]]
                p = sp.Popen([PY, HERE/'live.py', *args], stdin=sp.PIPE, stdout=sp.PIPE, stderr=open(d/'error.log', 'w'), text=True); threading.Thread(target=live, args=(d, p, l.split()[2], find, add), daemon=True).start()
                if box: (d/'box.txt').write_text(box)
                cur = d, p, open(d/'poses.txt', 'w'), l.split()[2]; m = minutes_left(); tell('look around' if find else 'recording until you press A' if m > 30 else f'recording until you press A, but the disk is full in {m:.0f} minutes')
            if 'scanspace changed' in l: cur and jumped.add(cur[0]); moved("the headset's coordinates changed")       # newer apps only
            if 'scanheight ' in l: app['height'] = float(l.split('scanheight ')[1].split()[0])      # newer apps only
            if 'scanpoint ' in l or 'scanadjust ' in l: threading.Thread(target=checks, args=(l,), daemon=True).start()
            if 'scanthings ' in l: threading.Thread(target=things, args=(l,), daemon=True).start()
            if 'scanzones ' in l or 'scanscreens ' in l: threading.Thread(target=zones, args=(l,), daemon=True).start()
            if 'scanview ' in l or 'scanpoints ' in l: threading.Thread(target=view, args=(l,), daemon=True).start()
            if 'scanguard start' in l: threading.Thread(target=send_plan, daemon=True).start()       # newer apps only
            if 'scanshift ' in l: threading.Thread(target=shifted, args=(l,), daemon=True).start()
            if 'scanroom undo' in l: threading.Thread(target=undo_room, daemon=True).start()
            if 'scanroom save' in l: threading.Thread(target=save_room, args=(l, box), daemon=True).start()
            if cur:
                d, p = cur[:2]
                if 'scanpose ' in l or 'scanrec ' in l or 'scanfov ' in l: put(cur, l)
                if 'scanrec stop' in l: close(cur); cur = None; missed = -10**6; status != 'look around' and p.poll() is None and tell('finishing the scan')       # missed: the app shows its number until the answer is there
                if 'scanrec cancel' in l:
                    dropped.add(d); close(cur); cur = None; p.wait(timeout=30); time.sleep(.5)
                    for x in ('poses.txt', 'box.txt', 'error.log', 'live.log', 'ffmpeg.log', 'result.log', 'video.h264'): (d/x).unlink(missing_ok=True)
                    d.rmdir(); tell('cancelled, nothing kept')
            elif 'scanpose ' in l:                          # it runs without us
                missed += 1; missed == 60 and tell('failed: the recorder on the PC was restarted. Stop, and record again')
    finally:
        lc.kill(); app['listening'] = False
        if cur: close(cur); tell('failed: lost the headset while recording')

if __name__ == '__main__':
    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=heartbeat, daemon=True).start()
    threading.Thread(target=follow_screens, daemon=True).start()
    while not ending:
        try:
            serial = find()
            if serial: log('connected to', serial); beat(); follow()
        except Exception as e: log('error:', e)
        for _ in range(20): ending or time.sleep(.25)
