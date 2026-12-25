"""Writes a finished scan: room.ply and the 3D page."""
import base64, json, pathlib, re, numpy as np
def write(out, m, col, cams, box, title):
    """m: points, col: brightness 0-255, cams: head positions, box: box.txt of the recording"""
    if len(m) > 900000: z = np.random.default_rng(0).choice(len(m), 900000, replace=False); m, col = m[z], col[z]
    col = np.clip(255*(col/255)**.55, 0, 255).astype('u1'); out.mkdir(exist_ok=True, parents=True)
    with open(out/'room.ply', 'wb') as f:
        f.write(f'ply\nformat binary_little_endian 1.0\nelement vertex {len(m)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n'.encode())
        z = np.empty(len(m), dtype=[('p', '<f4', 3), ('c', 'u1', 3)]); z['p'] = m; z['c'] = col[:, None]; f.write(z.tobytes())
    mid = np.median(m, 0); keys = []
    if box.exists():
        v = [float(x) for x in re.findall(r'-?\d+\.\d+(?:e-?\d+)?', box.read_text().split('saved:')[1])]; c_, y_, w_, d_ = np.array(v[:3]), v[3], v[4], v[5]; X_, Z_ = np.array([np.cos(y_), 0, -np.sin(y_)]), np.array([np.sin(y_), 0, np.cos(y_)])
        keys = [(c_+X_*w_/2*i-Z_*d_*j-mid).round(4).tolist() for i, j in ((-1, 0), (1, 0), (1, 1), (-1, 1), (-1, 0))]
    b = lambda x: base64.b64encode(x.tobytes()).decode(); sc = min(8000, 32000/np.abs(m-mid).max()); html = (pathlib.Path(__file__).parent/'viewer.html').read_text().replace('8000', f'{sc:.3f}')
    for k, v in {'@TITLE@': f'Room scan: {title}, {len(m):,} points', '@POS@': b(((m-mid)*sc).astype('<i2')), '@COL@': b(col), '@KEYS@': json.dumps(keys), '@CAMS@': json.dumps((cams-mid).round(4).tolist())}.items(): html = html.replace(k, v)
    (out/'room-3d.html').write_text(html); return m
