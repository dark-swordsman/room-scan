#!/usr/bin/env python3
"""Shows the saved room in the headset, as dots in today's coordinates. Started by recorder.py until the app closes the view.
Usage: view.py <adb serial> <turn> <shift x> <y> <z>   (turn and shift: headset -> saved room, from Find my room)"""
import socket, subprocess as sp, sys, threading, time
import numpy as np
from find import ROOM
from match import load, thin, yawm
from live import PORT
MAX = 180_000                                       # the app holds 200,000
def dots(turn, shift):
    """details (4) and surfaces (5) in cm, nearest first to the middle of the room so the first picture is useful"""
    z = np.load(ROOM/'spots.npz'); X = z['X'][z['seen'] >= 4]; P, n = thin(load(ROOM/'room.ply'), .08); P = P[n >= 3]; keep = MAX-min(len(X), 80_000); rng = np.random.default_rng(0)
    X = X[rng.permutation(len(X))[:80_000]]; P = P[rng.permutation(len(P))[:keep]]; a = np.r_[np.c_[X, np.full(len(X), 4)], np.c_[P, np.full(len(P), 5)]]; a[:, :3] = (a[:, :3]-shift)@yawm(turn)*100
    a = a[rng.permutation(len(a))]; return np.rint(a[np.abs(a[:, :3]).max(1) < 32000]).astype('<i2')
if __name__ == '__main__':
    serial, turn, *shift = sys.argv[1:]; server = socket.create_server(('127.0.0.1', PORT)); sp.run(['adb', '-s', serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}'], stdout=sp.DEVNULL); a = dots(float(turn), np.array(shift, float)); print(f'{(a[:, 3] == 4).sum()} details, {(a[:, 3] == 5).sum()} surface dots', flush=True)
    while True:
        c, _ = server.accept()
        try: c.sendall(a.tobytes())
        except OSError: c.close(); continue
        threading.Thread(target=lambda c=c: c.recv(1), daemon=True).start()   # stays open until the app closes it
