#!/usr/bin/env python3
"""Holds where the room is right now and the named things in it, for any program on this PC of the same user.
Usage: python3 -m shared.server [--room FOLDER] [--socket FILE] [--openxr LIBMONADO] [--height-offset METRES]
Format and messages: docs/ROOM-FORMAT.md. Standard library only."""
import argparse, json, os, pathlib, re, signal, socket, stat, subprocess, sys, threading, time
from . import pose, things
HERE = pathlib.Path(__file__).resolve().parent.parent
FORMAT, VERSION = 'room-reference', 1
SILENT = 20      # s without a sign of life of the headset before the position counts as stale
def socket_path(): return os.environ.get('ROOM_REFERENCE_SOCKET') or os.path.join(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}', 'room-reference.sock')
def write(f, data):
    """All or nothing, and only readable by the user"""
    f.parent.mkdir(parents=True, exist_ok=True); t = f.with_name(f.name+'.new'); fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as o: json.dump(data, o, indent=1); o.flush(); os.fsync(o.fileno())
    os.replace(t, f)
class Room:
    """The state. Every change goes through a method; `now` is passed in so tests need no waiting"""
    def __init__(s, folder, height_offset=0.):
        s.folder = pathlib.Path(folder); s.height = float(height_offset); s.reported = False
        s.found = None; s.session = None; s.seen = None; s.lost = None; s.stage = None; s.seq = 0; s.things = {}; s.room = None; s.last = None
        f = s.folder/'position.json'
        try: s.found = json.loads(f.read_text()); s.found['pose'] = pose.check(s.found['pose']); s.found['session'], s.found['room']
        except (OSError, ValueError, KeyError, TypeError): s.found = None
        if s.found: s.lost = s.found.get('lost')
        s.reload()
    def reload(s):
        """The saved room decides which coordinates we speak. Its things are in a file of their own, so another room never inherits them"""
        try: saved = json.loads((s.folder/'things.json').read_text())
        except (OSError, ValueError): saved = {}
        room = saved.get('scan'); s.room, s.auto = room, {}
        if saved.get('piano'): p = things.piano(saved['piano']); s.auto = {p['id']: p}
        s.things = {}
        if room:
            try: s.things = {t['id']: t for t in map(things.check, json.loads(s.file().read_text())['things'])}
            except FileNotFoundError: pass
            except (ValueError, KeyError, TypeError) as e: s.file().rename(s.file().with_suffix('.broken')); print('things file is broken, kept as .broken:', e, flush=True)
    def file(s): return s.folder/'shared'/f'{pathlib.Path(s.room).name}.json'
    def store(s): write(s.file(), dict(format=FORMAT, version=VERSION, room=dict(id=s.room), things=list(s.things.values())))
    def status(s, now):
        f = s.found
        if not s.room: return 'unknown', 'no room is saved'
        if not f or f['room'] != s.room: return 'unknown', 'the room has not been found yet'
        if s.lost: return 'stale', s.lost
        if s.seen is None or now-s.seen > SILENT: return 'stale', 'no contact with the headset'
        if s.session != f['session']: return 'stale', 'the headset app was closed or restarted'
        return 'known', None
    def spaces(s):
        h = s.found['pose']; out = dict(headset_stage=h)
        if s.stage: out['openxr_stage'] = pose.mul(pose.inverse(s.stage), pose.mul(dict(position=[0, s.height, 0], orientation=[0, 0, 0, 1]), h))
        return out
    def state(s, now):
        st, why = s.status(now); p = dict(status=st, spaces=s.spaces() if st == 'known' else {})
        if why: p['reason'] = why
        if st != 'unknown': p['found_at'] = s.found['at']
        if st == 'stale': p['last_spaces'] = dict(headset_stage=s.found['pose'])
        if st == 'known': p['height_offset' if s.reported else 'assumed_height_offset'] = s.height
        return dict(format=FORMAT, version=VERSION, seq=s.seq, room=dict(id=s.room) if s.room else None, position=p, things=[*{**s.auto, **s.things}.values()])
    def changed(s, now):
        """The state with a new number if it differs from the last one, otherwise None"""
        a = s.state(now); a.pop('seq')
        if a == s.last: return None
        s.last = a; s.seq += 1; return s.state(now)
    def handle(s, m, now):
        """One request. Raises ValueError or KeyError for a bad one"""
        op = m.get('op')
        if op in ('get', 'subscribe'): return
        if op == 'put':
            t = things.check(m['thing'])
            if not s.room: raise ValueError('no room is saved')
            if m.get('room', s.room) != s.room: raise ValueError('that is another room')
            if t['id'] in s.auto: raise ValueError(f"{t['id']} comes from room-scan, use another id")
            s.things[t['id']] = t; return s.store()
        if op == 'remove':
            if m['id'] not in s.things: raise ValueError('no such thing')
            del s.things[m['id']]; return s.store()
        if op == 'found':                            # from the scanner: the room was found, or moved by hand
            if not isinstance(m.get('session'), str) or not m['session']: raise ValueError('session is missing')
            p = pose.check(m['pose']); s.reload()
            if m['room'] != s.room: raise ValueError('that is not the saved room')
            s.found = dict(pose=p, session=m['session'], room=m['room'], at=time.time()); s.lost = None; s.session, s.seen = m['session'], now; return write(s.folder/'position.json', s.found)
        if op == 'headset':                          # sign of life: which run of the headset app is open, null for none
            s.session, s.seen = m.get('session'), now
            if m.get('height_offset') is not None: s.height, s.reported = float(m['height_offset']), True
            return
        if op == 'moved':                            # the headset's coordinates jumped: the position is wrong until the next find
            if s.found and not s.lost: s.lost = str(m.get('reason') or "the headset's coordinates changed")[:200]; s.found['lost'] = s.lost; write(s.folder/'position.json', s.found)
            return
        if op == 'reload': return s.reload()
        raise ValueError(f'unknown op {op!r}')
class Server:
    def __init__(s, room, path):
        s.room, s.path, s.lock, s.subs, s.end = room, path, threading.RLock(), {}, threading.Event()
        if os.path.exists(path):
            if not stat.S_ISSOCK(os.stat(path).st_mode): raise SystemExit(f'{path} exists and is not a socket')
            t = socket.socket(socket.AF_UNIX); t.settimeout(1)
            try: t.connect(path)
            except OSError: os.unlink(path)          # left over from a run that crashed
            else: raise SystemExit('already running')
            finally: t.close()
        old = os.umask(0o177); s.sock = socket.socket(socket.AF_UNIX)
        try: s.sock.bind(path)
        finally: os.umask(old)
        s.sock.listen(16); room.changed(time.monotonic())
    def run(s):
        threading.Thread(target=s.tick, daemon=True).start()
        while not s.end.is_set():
            try: c, _ = s.sock.accept()
            except OSError: break
            c.settimeout(None); threading.Thread(target=s.client, args=(c,), daemon=True).start()
    def tick(s):
        while not s.end.wait(.5): s.publish()
    def publish(s):
        with s.lock:
            m = s.room.changed(time.monotonic())
            if m:
                for c in list(s.subs): s.send(c, dict(event='state', **m))
    def emit(s, e):
        """Pass an event of a trigger zone on to subscribers that asked for events. The service itself never acts on one"""
        if not isinstance(e, dict): raise ValueError('event must be an object')
        if not re.fullmatch(r'[\w.-]{1,64}', str(e.get('name') or '')): raise ValueError('an event needs a name of letters, digits . _ -')
        m = dict(event='trigger', time=time.time(), **{k: str(e[k])[:200] for k in ('name', 'zone', 'when', 'who') if e.get(k) is not None})
        for c in [c for c, events in s.subs.items() if events]: s.send(c, m)
    def send(s, c, m):
        """One line. A reader that doesn't keep up is dropped, so it can't hold up the others"""
        try: c.sendall((json.dumps(m)+'\n').encode(), socket.MSG_DONTWAIT); return True
        except OSError:
            s.subs.pop(c, None)
            try: c.shutdown(socket.SHUT_RDWR)
            except OSError: pass
    def client(s, c):
        try:
            with c, c.makefile('rb') as f:
                while l := f.readline(1 << 20):
                    with s.lock:
                        try:
                            m = json.loads(l)
                            if not isinstance(m, dict): raise ValueError('send one object per line')
                            now = time.monotonic(); s.emit(m.get('event')) if m.get('op') == 'emit' else s.room.handle(m, now); s.publish()
                            if m.get('op') == 'subscribe': s.subs[c] = m.get('events') is True
                            r = dict(ok=True, **(dict(event='state', **s.room.state(now)) if m.get('op') in ('get', 'subscribe') else {}))
                        except (ValueError, KeyError, TypeError) as e: r = dict(ok=False, error=f'{e.args[0]} is missing' if isinstance(e, KeyError) else str(e))
                        if not s.send(c, r): break
        except OSError: pass
        finally:
            with s.lock: s.subs.pop(c, None)
    def follow_openxr(s, lib):
        """Keep the offset of the PC's STAGE space. In a process of its own: a crash in the library must not take us down"""
        while not s.end.is_set():
            p = subprocess.Popen([sys.executable, '-m', 'shared.monado', lib, 'watch'], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            try:
                for l in p.stdout:
                    with s.lock: s.room.stage = pose.check(json.loads(l)); s.publish()
            except ValueError: pass
            finally: p.kill(); p.wait()
            with s.lock: s.room.stage = None; s.publish()
            s.end.wait(5)
    def close(s):
        s.end.set()
        try: s.sock.shutdown(socket.SHUT_RDWR)
        except OSError: pass
        s.sock.close()
        try: os.unlink(s.path)
        except FileNotFoundError: pass
def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--room', default=HERE/'room'); a.add_argument('--socket', default=socket_path()); a.add_argument('--openxr', metavar='LIBMONADO', help="also give positions in the PC's OpenXR STAGE space"); a.add_argument('--height-offset', type=float, default=0., help='the height setting in the headset app, if the app does not report it')
    o = a.parse_args(); s = Server(Room(o.room, o.height_offset), o.socket); signal.signal(signal.SIGTERM, lambda *_: s.close())
    if o.openxr: threading.Thread(target=s.follow_openxr, args=(o.openxr,), daemon=True).start()
    print('ready on', o.socket, flush=True)
    try: s.run()
    except KeyboardInterrupt: pass
    finally: s.close()
if __name__ == '__main__': main()
