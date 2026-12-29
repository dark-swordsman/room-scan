"""Tells the shared room service (python3 -m shared.server) what the recorder knows. If that isn't running, nothing happens."""
import math, queue, threading
from shared.client import ask
from shared.pose import inverse, turned
from boxes import SOURCE, ZONES
Q = queue.Queue(maxsize=50); warned = False
def pose_of(tr):
    """The recorder keeps headset -> room (turn, then shift). The format wants the pose of the room in the headset's space"""
    return inverse(turned(tr['turn'], tr['shift']))
def work():
    global warned
    while True:
        m = Q.get()
        try: m() if callable(m) else ask(timeout=2, **m)
        except OSError: continue
        except ValueError as e:
            if not warned: print('room service:', e, flush=True); warned = True
def tell(**m):
    """Never waits and never fails: the scanner must not depend on this"""
    try: Q.put_nowait(m)
    except queue.Full: pass
def found(tr, session, room): tell(op='found', pose=pose_of(tr), session=session, room=room)
def headset(session, height_offset=None): tell(op='headset', session=session, height_offset=height_offset)
def zones(room, new): boxes(room, new, ZONES)
def screens(what, zone): tell(op='emit', event=dict(name='screens', when=what, zone=zone))
def boxes(room, new, source=SOURCE):
    """Replace the boxes of the headset app in the service: only what changed, and never a thing of another program"""
    def sync():
        st = ask(op='get', timeout=2)
        if (st['room'] or {}).get('id') != room: raise ValueError('the boxes belong to another room')
        old = {t['id']: t for t in st['things']}; mine = {i for i, t in old.items() if t.get('source') == source}
        for i in mine-set(new): ask(op='remove', id=i, timeout=2)
        for i, t in new.items():
            if i in mine or i not in old:
                if any(old.get(i, {}).get(k) != v for k, v in t.items()): ask(op='put', room=room, thing=t, timeout=2)
    try: Q.put_nowait(sync)
    except queue.Full: pass
def moved(reason): tell(op='moved', reason=reason)
threading.Thread(target=work, daemon=True).start()
