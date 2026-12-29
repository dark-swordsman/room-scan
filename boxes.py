"""The passthrough boxes of the headset app as things for the shared room service, and rectangles of the service as boxes for the app.
Everything is in coordinates of the saved room. A box of the app: middle of its front edge, turned by yaw, with extra space around it."""
import math, re, unicodedata
from shared.pose import apply, axes, rotate, turned
SOURCE, ZONES = 'wivrn-piano', 'wivrn-piano-zones'
def slug(name, taken):
    s = re.sub(r'[^a-z0-9]+', '-', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()).strip('-')[:40] or 'box'; n = 1
    while (i := f'box-{s}' + (f'-{n}' if n > 1 else '')) in taken: n += 1
    return i
def to_things(boxes):
    out = {}
    for b in boxes:
        x, y, z, yaw, w, d, above, below, front, sides = (float(b[k]) for k in ('x', 'y', 'z', 'yaw', 'width', 'depth', 'above', 'below', 'front', 'sides')); i = slug(str(b['name']), out)
        out[i] = dict(id=i, name=str(b['name']), type='box', pose=turned(yaw, apply(turned(yaw, (x, y, z)), [0, (above-below)/2, (front-d)/2])), size=[max(w+2*sides, .01), max(above+below, .01), max(d+front, .01)],
            source=SOURCE, shown=bool(b['enabled']), one_sided=bool(b['one_sided']), surface=dict(front=[x, y, z], yaw=yaw, width=w, depth=d))
    return out
def to_zones(zones):
    """The screen zones of the app, for the trigger zones and shared.screens. Their number stays when the user renames them"""
    out = {}
    for b in zones:
        x, y, z, yaw, w, d, above, below = (float(b[k]) for k in ('x', 'y', 'z', 'yaw', 'width', 'depth', 'above', 'below')); i = f"screens-{int(b['id'])}"
        out[i] = dict(id=i, name=str(b['name']), type='zone', pose=turned(yaw, apply(turned(yaw, (x, y, z)), [0, (above-below)/2, -d/2])), size=[max(w, .01), max(above+below, .01), max(d, .01)],
            source=ZONES, screens=True, shown=bool(b['enabled']), ignore_height=False, enter_after=.4, leave_after=.8, margin=.2)
    return out
def from_rects(things):
    """(name, numbers for the app) for each rectangle. Tilted ones become the level box around them, flat ones get space above for hands"""
    out = []
    for t in things:
        if t['type'] != 'rect' or t['id'] == 'piano-keys': continue      # the app has the piano already
        q = t['pose']['orientation']; w, h = t['size']; x, _, n = axes(q); flat = math.hypot(x[0], x[2])
        yaw = math.atan2(-x[2], x[0]) if flat > .5 else math.atan2(n[0], n[2])       # on its side: use where it faces
        c = [rotate(turned(-yaw)['orientation'], rotate(q, [sx*w/2, sy*h/2, 0])) for sx in (-1, 1) for sy in (-1, 1)]; lo, hi = ([f(p[k] for p in c) for k in range(3)] for f in (min, max)); thick = max(hi[2]-lo[2], .04)
        at = apply(turned(yaw, t['pose']['position']), [(lo[0]+hi[0])/2, lo[1], (hi[2]+lo[2]+thick)/2]); tall = hi[1]-lo[1]
        out.append((re.sub(r'[^\w .-]', '', t['name']).strip().encode()[:22].decode(errors='ignore').strip() or 'Box', (*at, yaw, max(hi[0]-lo[0], .05), thick, tall if tall > .1 else .25)))
    return out
