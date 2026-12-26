"""Named things in the room, in room coordinates: checking, and making them from touched points"""
import math, re
from . import pose
SIZES = dict(point=0, rect=2, box=3, zone=3)
def check(t):
    """A clean copy of a thing, or ValueError. Unknown extra fields are kept, so newer programs can add some"""
    if not isinstance(t, dict): raise ValueError('a thing must be an object')
    t = dict(t); kind = t.get('type')
    if not isinstance(t.get('id'), str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', t['id']): raise ValueError('id: 1 to 64 of a-z 0-9 . _ -')
    if kind not in SIZES: raise ValueError(f'type must be one of {", ".join(SIZES)}')
    t['name'] = str(t.get('name') or t['id'])[:200]; t['pose'] = pose.check(t.get('pose')); n = SIZES[kind]
    if n:
        s = [float(x) for x in t.get('size') or []]
        if len(s) != n or not all(math.isfinite(x) and 0 < x < 1000 for x in s): raise ValueError(f'size: {n} lengths in metres')
        t['size'] = s
    else: t.pop('size', None)
    if kind == 'zone':
        for k, d in (('margin', .15), ('enter_after', 1.), ('leave_after', .5)):
            t[k] = float(t.get(k, d))
            if not 0 <= t[k] < 3600: raise ValueError(f'{k} must be 0 or more')
        t['ignore_height'] = bool(t.get('ignore_height', True))
    return t
def rect_from_corners(a, b, c):
    """Rectangle from three touched corners: top left, top right, bottom left, as seen from its front. The corners are
    never exactly square, so the top edge sets the direction and the size is what fits"""
    x = pose.unit([b[i]-a[i] for i in range(3)]); d = [a[i]-c[i] for i in range(3)]; k = pose.dot(d, x); up = [d[i]-k*x[i] for i in range(3)]; h = math.sqrt(pose.dot(up, up))
    if h < .01 or math.dist(a, b) < .01 or abs(k) > .35*h: raise ValueError('those corners do not make a rectangle: top left, top right, bottom left')
    y = pose.unit(up); w = math.dist(a, b); mid = [a[i]+x[i]*w/2-y[i]*h/2 for i in range(3)]
    return dict(pose=dict(position=mid, orientation=pose.from_axes(x, y, pose.cross(x, y))), size=[w, h])
def piano(b):
    """The passthrough box of room-scan as a lying rectangle: front facing up, its top edge at the back"""
    q = pose.qmul(pose.turned(b['yaw'])['orientation'], [-math.sqrt(.5), 0, 0, math.sqrt(.5)]); back = pose.rotate(pose.turned(b['yaw'])['orientation'], [0, 0, -b['depth']/2])
    return check(dict(id='piano-keys', name='Piano keys', type='rect', pose=dict(position=[b['origin'][i]+back[i] for i in range(3)], orientation=q), size=[b['width'], b['depth']], source='room-scan'))
def zone_around(points, extra=.2, height=2.5):
    """A level zone around touched points, seen from above. The first two set its direction"""
    if len(points) < 2: raise ValueError('at least two points')
    a, b = points[:2]
    if math.hypot(b[0]-a[0], b[2]-a[2]) < .05: raise ValueError('the first two points are too close together')
    f = pose.turned(math.atan2(-(b[2]-a[2]), b[0]-a[0])); i = pose.inverse(f); q = [pose.apply(i, p) for p in points]; lo, hi = ([g(p[k] for p in q) for k in (0, 2)] for g in (min, max))
    return dict(pose=dict(position=pose.apply(f, [(lo[0]+hi[0])/2, min(p[1] for p in points), (lo[1]+hi[1])/2]), orientation=f['orientation']), size=[hi[0]-lo[0]+2*extra, height, hi[1]-lo[1]+2*extra])
