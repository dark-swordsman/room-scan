"""Brings a recording of room-scan's motion recorder (docs/MOCAP.md) into Blender, 5.0 or later: one animated empty per device,
buttons as animated custom properties on the empties of the hands.
In Blender: Scripting > Open > this file, change FILE below, Run. Or from a terminal:
  blender --background --python import_mocap.py -- RECORDING.jsonl OUT.blend [--raw]
Coordinates are those of the room where it is known, --raw: those of the VR space. Meant as a start for your own tools."""
import json, math, sys
import bpy
FILE = ''; RAW = False
def conj(q): return [-q[0], -q[1], -q[2], q[3]]
def qmul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return [aw*bx+ax*bw+ay*bz-az*by, aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw, aw*bw-ax*bx-ay*by-az*bz]
def turn(q, v): return qmul(qmul(q, [*v, 0]), conj(q))[:3]
def moments(path, raw):
    """(seconds, {device: 7 numbers}, inputs, finger joints), and None for each gap"""
    room = None
    with open(path) as f:
        h = json.loads(f.readline())
        if h.get('format') != 'room-mocap' or h.get('version') != 1: raise ValueError('not a room-mocap recording, version 1')
        for l in f:
            if not l.endswith('\n'): return
            m = json.loads(l)
            if 'room' in m:
                room = m['room']
                if not raw: yield None                     # the coordinates change: don't draw a line across
            if 'lost' in m: yield None
            if 'p' not in m or not (raw or room): continue
            def place(a):
                if raw: return a
                i = conj(room['orientation']); return turn(i, [a[k]-room['position'][k] for k in range(3)])+qmul(i, a[3:])
            yield m['t'], {k: place(v) for k, v in m['p'].items()}, m.get('i', {}), {k: [j and place(j) for j in v] for k, v in m.get('h', {}).items()}
def curves(o):
    """The place for the animation curves of an object"""
    a = bpy.data.actions.new(o.name); d = o.animation_data_create(); d.action = a; slot = a.slots.new('OBJECT', o.name); d.action_slot = slot
    return a.layers.new('Layer').strips.new(type='KEYFRAME').channelbag(slot, ensure=True).fcurves
def curve(c, path, index, frames, values, step=False):
    f = c.new(path, index=index); f.keyframe_points.add(len(frames)); f.keyframe_points.foreach_set('co', [x for p in zip(frames, values) for x in p])
    kind = bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['CONSTANT' if step else 'LINEAR'].value; f.keyframe_points.foreach_set('interpolation', [kind]*len(frames)); f.update()
def load(path, raw=False):
    fps = bpy.context.scene.render.fps/bpy.context.scene.render.fps_base; tracks, inputs, start, gap = {}, {}, None, True
    for m in moments(path, raw):
        if m is None: gap = True; continue
        t, places, ins, joints = m; start = t if start is None else start; fr = 1+(t-start)*fps
        for h, js in joints.items(): places |= {f'{h}-joint-{n:02}': j for n, j in enumerate(js) if j}
        for k, v in places.items():
            r = tracks.setdefault(k, []); x, y, z, a, b, c, w = v; q = [w, a, -c, b]                # y up -> Blender's z up
            if r and sum(i*j for i, j in zip(q, r[-1][2])) < 0: q = [-i for i in q]               # the short way round
            r.append((fr, (x, -z, y), q, gap or len(r) and fr-r[-1][0] > max(2, fps/4)))
        for h, i in ins.items():
            for n, v in i.items(): inputs.setdefault((h, n), []).append((fr, v))
        gap = False
    if not tracks: raise ValueError('nothing tracked in this recording'+('' if raw else ', or the room was never known: try raw'))
    group = bpy.data.collections.new('Mocap'); bpy.context.scene.collection.children.link(group); out = {}
    for k, r in tracks.items():
        o = out[k] = bpy.data.objects.new(k, None); o.empty_display_type = 'ARROWS'; o.empty_display_size = .02 if '-joint-' in k else .1; o.rotation_mode = 'QUATERNION'; group.objects.link(o); c = curves(o); fr = [x[0] for x in r]
        for n in range(3): curve(c, 'location', n, fr, [x[1][n] for x in r])
        for n in range(4): curve(c, 'rotation_quaternion', n, fr, [x[2][n] for x in r])
        breaks = [i for i, x in enumerate(r) if i and x[3]]                                     # hold still across a gap
        for f in c:
            for i in breaks: f.keyframe_points[i-1].interpolation = 'CONSTANT'
        for (h, n), v in inputs.items():
            if h != k: continue
            many = isinstance(v[0][1], list); o[n] = [0., 0.] if many else 0. if isinstance(v[0][1], float) else 0
            for i in range(2 if many else 1): curve(c, f'["{n}"]', i, [x[0] for x in v], [x[1][i] if many else x[1] for x in v], step=isinstance(v[0][1], int))
    s = bpy.context.scene; s.frame_start = 1; s.frame_end = max(1, math.ceil(max(r[-1][0] for r in tracks.values()))); return out
if __name__ == '__main__':
    a = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []; raw = RAW or '--raw' in a; a = [x for x in a if x != '--raw']; o = load(a[0] if a else FILE, raw); print('imported:', ', '.join(o))
    if len(a) > 1: bpy.ops.wm.save_as_mainfile(filepath=a[1])
