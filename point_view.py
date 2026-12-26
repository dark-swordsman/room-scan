#!/usr/bin/env python3
"""Shows the saved check points in the headset, in today's coordinates. Started by recorder.py until the app closes the tool.
Usage: point_view.py <adb serial> <turn> <shift x> <y> <z>   (turn and shift: headset -> saved room, from Find my room)"""
import json, os, socket, subprocess as sp, sys, threading, time
import numpy as np
from find import ROOM, yawm
from points import FILE, rows
PORT = 47600; FIRST = 16                            # same as in scan_paint.h: kind 16 + 4 * number, position in mm
def cells(turn, shift, room, touches):
    """The first touch of every point: later ones are compared with it"""
    first = {}
    for r in touches:
        if r.get('room') == room and isinstance(r.get('point'), int) and 0 < r['point'] <= 1000: first.setdefault(r['point'], r['at'])
    if not first: return np.zeros((0, 4), '<i2')
    p = np.rint((np.array(list(first.values()), float)-shift)@yawm(turn)*1000); n = np.array(list(first)); ok = np.abs(p).max(1) < 32000
    return np.c_[p, FIRST+4*n][ok].astype('<i2')
def serve(c, now):
    sent = b''; c.settimeout(.3)
    while True:
        try: b = now()
        except (OSError, ValueError, KeyError): b = sent              # the file is being written
        try:
            if b != sent: c.sendall(b); sent = b
            if not c.recv(1): break                 # closed by the app
        except TimeoutError: pass
        except OSError: break
    c.close()
if __name__ == '__main__':
    serial, turn, *shift = sys.argv[1:]; server = socket.create_server(('127.0.0.1', PORT)); sp.run(['adb', '-s', serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}'], stdout=sp.DEVNULL)
    def now(): return cells(float(turn), np.array(shift, float), json.loads((ROOM/'things.json').read_text())['scan'], rows()).tobytes()
    print(f'{len(now())//8} points', flush=True)
    while True: c, _ = server.accept(); threading.Thread(target=serve, args=(c, now), daemon=True).start()
