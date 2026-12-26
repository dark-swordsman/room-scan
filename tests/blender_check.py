"""Run by tests/test_mocap.py inside Blender: imports a recording and compares it with what went in"""
import json, math, pathlib, sys
import bpy
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent/'blender')); import import_mocap
f, want, raw = sys.argv[sys.argv.index('--')+1:]; o = import_mocap.load(f, raw == 'raw'); worst = 0
for t, dev, place, props in json.load(open(want)):
    x = 1+t*bpy.context.scene.render.fps; bpy.context.scene.frame_set(math.floor(x), subframe=x % 1); m = o[dev].matrix_world
    worst = max(worst, math.dist(m.translation, place['at']), math.dist(m.col[0][:3], place['x']), math.dist(m.col[1][:3], place['y']))
    for k, v in props.items():
        g = o[dev][k]; g = list(g) if hasattr(g, '__len__') else [g]; v = v if isinstance(v, list) else [v]; worst = max(worst, max(abs(a-b) for a, b in zip(g, v)))
print(f'RESULT {worst:.6f} {sorted(o)}')
