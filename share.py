"""Tells the shared room service (python3 -m shared.server) what the recorder knows. If that isn't running, nothing happens."""
import math, queue, threading
from shared.client import ask
from shared.pose import inverse, turned
Q = queue.Queue(maxsize=50); warned = False
def pose_of(tr):
    """The recorder keeps headset -> room (turn, then shift). The format wants the pose of the room in the headset's space"""
    return inverse(turned(tr['turn'], tr['shift']))
def work():
    global warned
    while True:
        m = Q.get()
        try: ask(timeout=2, **m)
        except OSError: continue
        except ValueError as e:
            if not warned: print('room service:', e, flush=True); warned = True
def tell(**m):
    """Never waits and never fails: the scanner must not depend on this"""
    try: Q.put_nowait(m)
    except queue.Full: pass
def found(tr, session, room): tell(op='found', pose=pose_of(tr), session=session, room=room)
def headset(session, height_offset=None): tell(op='headset', session=session, height_offset=height_offset)
def moved(reason): tell(op='moved', reason=reason)
threading.Thread(target=work, daemon=True).start()
