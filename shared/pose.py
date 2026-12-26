"""Poses the way OpenXR defines them: metres, y up, right handed, orientation x y z w. A pose P of a space B in a
space A turns coordinates in B into coordinates in A: a = P(b). Standard library only."""
import math
IDENTITY = dict(position=[0., 0., 0.], orientation=[0., 0., 0., 1.])
def cross(a, b): return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
def dot(a, b): return sum(x*y for x, y in zip(a, b))
def unit(v):
    l = math.sqrt(dot(v, v))
    if l < 1e-9: raise ValueError('a direction has no length')
    return [x/l for x in v]
def qmul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return [aw*bx+ax*bw+ay*bz-az*by, aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw, aw*bw-ax*bx-ay*by-az*bz]
def rotate(q, v): c = [2*x for x in cross(q[:3], v)]; d = cross(q[:3], c); return [v[i]+q[3]*c[i]+d[i] for i in range(3)]
def apply(p, v): r = rotate(p['orientation'], v); return [r[i]+p['position'][i] for i in range(3)]
def mul(a, b): return dict(position=apply(a, b['position']), orientation=unit(qmul(a['orientation'], b['orientation'])))
def inverse(p): q = [-x for x in p['orientation'][:3]]+[p['orientation'][3]]; return dict(position=[-x for x in rotate(q, p['position'])], orientation=q)
def turned(yaw, position=(0, 0, 0)): return dict(position=list(map(float, position)), orientation=[0., math.sin(yaw/2), 0., math.cos(yaw/2)])
def axes(q): return [rotate(q, v) for v in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
def from_axes(x, y, z):
    """Orientation from three right-angled unit axes"""
    m = [[x[i], y[i], z[i]] for i in range(3)]; t = m[0][0]+m[1][1]+m[2][2]
    if t > 0: s = 2*math.sqrt(t+1); return unit([(m[2][1]-m[1][2])/s, (m[0][2]-m[2][0])/s, (m[1][0]-m[0][1])/s, s/4])
    i = max(range(3), key=lambda k: m[k][k]); j, k = (i+1) % 3, (i+2) % 3; s = 2*math.sqrt(1+m[i][i]-m[j][j]-m[k][k]); q = [0.]*4
    q[i], q[j], q[k], q[3] = s/4, (m[j][i]+m[i][j])/s, (m[k][i]+m[i][k])/s, (m[k][j]-m[j][k])/s; return unit(q)
def check(p):
    """A clean copy of a pose, or ValueError"""
    if not isinstance(p, dict): raise ValueError('a pose needs position and orientation')
    a, q = ([float(x) for x in p.get(k, d)] for k, d in (('position', []), ('orientation', IDENTITY['orientation'])))
    if len(a) != 3 or len(q) != 4 or not all(map(math.isfinite, a+q)): raise ValueError('a pose needs 3 position and 4 orientation numbers')
    return dict(position=a, orientation=unit(q))
def differs(a, b, mm=.5, deg=.05):
    if (a is None) != (b is None): return True
    return a is not None and (math.dist(a['position'], b['position'])*1000 > mm or 2*math.degrees(math.acos(min(1, abs(dot(a['orientation'], b['orientation']))))) > deg)
