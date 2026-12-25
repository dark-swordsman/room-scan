"""Stand-in for the app's paint connection. Usage: app.py <seconds>"""
import socket, sys, time, numpy as np
end = time.time()+float(sys.argv[1]); b = b''; first = None
while time.time() < end:
    try:
        c = socket.create_connection(('127.0.0.1', 47600), 1); c.settimeout(1); T = time.time()
        while time.time() < end:
            try: x = c.recv(65536)
            except TimeoutError: continue
            if not x: break
            first = first or time.time()-T; b += x
        break
    except OSError: time.sleep(.2)
a = np.frombuffer(b[:len(b)//8*8], '<i2').reshape(-1, 4); q = {tuple(x[:3]): x[3] for x in a.tolist()}; a = a[:, :3]; print('quality of the squares, faint to bright:', np.bincount(list(q.values()), minlength=4).tolist()); print(f'app received {len(a)} squares, first after {first or 0:.1f} s, {len(np.unique(a, axis=0))} different, room size {np.round(np.ptp(np.percentile(a, [2, 98], axis=0), axis=0)*.06, 1).tolist() if len(a) else None} m')
