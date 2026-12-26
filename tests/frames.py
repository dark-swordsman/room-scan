"""Stored recordings for the accuracy tests. Reads scans (never writes there) and keeps a copy in work/frames/ (about 0.4 MB a picture)."""
import os, pathlib, sys
HERE = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(HERE))
import numpy as np
from recording import LENS, h, read, w
SCANS = pathlib.Path(os.environ.get('SCANS', HERE/'scans')); WORK = HERE/'work'
def load(name, fps=10):
    f = WORK/'frames'/f'{name}.npz'
    if not f.exists(): z = read(SCANS/name, fps); f.parent.mkdir(parents=True, exist_ok=True); np.savez(f, **z); print(name, z['im'].shape, 'unreadable', int(z['unread']), flush=True)
    z = np.load(f); return {k: z[k] for k in z.files}
if __name__ == '__main__':
    for x in sys.argv[1:]: load(x)
