#!/usr/bin/env python3
"""Reads what a running VR server (WiVRn, Monado) tracks, next to the game: head, controllers, body trackers, buttons.
  python3 -m shared.xr list                       devices and inputs that can be read right now
  python3 -m shared.xr stream [options]           one JSON object per line, until stopped. Format: see "Tracking source" in docs/MOCAP.md
Uses a session without a picture (XR_MND_headless), so nothing is drawn and the game keeps the focus. Standard library and the OpenXR loader only."""
import argparse, ctypes as C, json, math, os, sys, time
U32, U64, I64, F, P, S = C.c_uint32, C.c_uint64, C.c_int64, C.c_float, C.c_void_p, C.c_char_p
def struct(number, *fields):
    """OpenXR structures start with a type number and a pointer"""
    class Struct(C.Structure):
        _fields_ = [('type', U32), ('next', P), *fields]
        def __init__(s, **k): super().__init__(type=number, **k)
    return Struct
class Pose(C.Structure): _fields_ = [(k, F) for k in ('qx', 'qy', 'qz', 'qw', 'x', 'y', 'z')]
class AppInfo(C.Structure): _fields_ = [('app', C.c_char*128), ('app_version', U32), ('engine', C.c_char*128), ('engine_version', U32), ('api', U64)]
Instance = struct(3, ('flags', U64), ('app', AppInfo), ('layers', U32), ('layer_names', P), ('count', U32), ('names', C.POINTER(S)))
Extension = struct(2, ('name', C.c_char*128), ('version', U32))
SystemGet = struct(4, ('form', U32))
SessionNew = struct(8, ('flags', U64), ('system', U64))
SessionBegin = struct(10, ('view', U32))
Event = struct(16, ('data', C.c_uint8*4000))
StateChanged = struct(18, ('session', U64), ('state', U32), ('time', I64))
SpaceNew = struct(37, ('kind', U32), ('pose', Pose))
Location = struct(42, ('flags', U64), ('pose', Pose))
SetNew = struct(28, ('name', C.c_char*64), ('local', C.c_char*128), ('priority', U32))
ActionNew = struct(29, ('name', C.c_char*64), ('kind', U32), ('count', U32), ('paths', C.POINTER(U64)), ('local', C.c_char*128))
class Binding(C.Structure): _fields_ = [('action', U64), ('path', U64)]
Suggest = struct(51, ('profile', U64), ('count', U32), ('bindings', C.POINTER(Binding)))
Attach = struct(60, ('count', U32), ('sets', C.POINTER(U64)))
class ActiveSet(C.Structure): _fields_ = [('set', U64), ('path', U64)]
Sync = struct(61, ('count', U32), ('sets', C.POINTER(ActiveSet)))
StateGet = struct(58, ('action', U64), ('path', U64))
Bool = struct(23, ('v', U32), ('changed', U32), ('time', I64), ('active', U32))
Float = struct(24, ('v', F), ('changed', U32), ('time', I64), ('active', U32))
Vec = struct(25, ('x', F), ('y', F), ('changed', U32), ('time', I64), ('active', U32))
XListNew = struct(1000444002)
XGet = struct(1000444003, ('id', U64))
XProps = struct(1000444004, ('name', C.c_char*256), ('serial', C.c_char*256), ('space', U32))
XSpace = struct(1000444005, ('list', U64), ('id', U64), ('offset', Pose))
HandNew = struct(1000051001, ('hand', U32), ('set', U32))
HandAt = struct(1000051002, ('base', U64), ('time', I64))
class Joint(C.Structure): _fields_ = [('flags', U64), ('pose', Pose), ('radius', F)]
Joints = struct(1000051003, ('active', U32), ('count', U32), ('at', C.POINTER(Joint)))
class Timespec(C.Structure): _fields_ = [('s', C.c_long), ('ns', C.c_long)]
HEADLESS, XDEV, HANDS, CLOCK = b'XR_MND_headless', b'XR_MNDX_xdev_space', b'XR_EXT_hand_tracking', b'XR_KHR_convert_timespec_time'
BOOL, FLOAT, VEC = 1, 2, 3; STAGE = 3; VALID, TRACKED = 3, 12
# name: (kind, path on a Touch controller, path on an Index controller). {l} and {u} are the lower and upper button of the hand
INPUTS = dict(trigger=(FLOAT, 'trigger/value', 'trigger/value'), grip=(FLOAT, 'squeeze/value', 'squeeze/value'), stick=(VEC, 'thumbstick', 'thumbstick'), trigger_touch=(BOOL, 'trigger/touch', 'trigger/touch'),
    stick_touch=(BOOL, 'thumbstick/touch', 'thumbstick/touch'), stick_click=(BOOL, 'thumbstick/click', 'thumbstick/click'), thumbrest_touch=(BOOL, 'thumbrest/touch', None),
    lower=(BOOL, '{l}/click', 'a/click'), lower_touch=(BOOL, '{l}/touch', 'a/touch'), upper=(BOOL, '{u}/click', 'b/click'), upper_touch=(BOOL, '{u}/touch', 'b/touch'), menu=(BOOL, 'menu/click', None))
PROFILES = ('/interaction_profiles/oculus/touch_controller', '/interaction_profiles/valve/index_controller')
class Error(OSError): pass
class Reader:
    def __init__(s, hands=False, loader=None):
        s.lib = C.CDLL(loader or 'libopenxr_loader.so.1'); s.instance = U64(0); s.found = s.offered(); need = [x for x in (HEADLESS, CLOCK) if x not in s.found]
        if need: raise Error(f"this VR server has no {', '.join(x.decode() for x in need)}")
        s.use = [HEADLESS, CLOCK]+[x for x, want in ((XDEV, True), (HANDS, hands)) if want and x in s.found]; names = (S*len(s.use))(*s.use)
        s.call('xrCreateInstance', C.byref(Instance(app=AppInfo(b'room-scan tracking reader', 1, b'', 0, 1 << 48), count=len(s.use), names=names)), C.byref(s.instance), direct=True)
        system, s.session = U64(), U64(); s.call('xrGetSystem', s.instance, C.byref(SystemGet(form=1)), C.byref(system)); s.call('xrCreateSession', s.instance, C.byref(SessionNew(system=system)), C.byref(s.session))
        s.actions(); s.base = s.reference(STAGE); s.running = False; s.end = None; s.devices = {}; s.places = {}; s.spaces = {}; s.xlist = U64(0); s.generation = None; s.hands = {}
        if HANDS in s.use:
            for n, k in (('left', 1), ('right', 2)):
                h = U64()
                try: s.call('xrCreateHandTrackerEXT', s.session, C.byref(HandNew(hand=k, set=0)), C.byref(h)); s.hands[n] = h
                except Error: pass
    def offered(s):
        n = U32()
        if r := s.lib.xrEnumerateInstanceExtensionProperties(None, U32(0), C.byref(n), None): raise Error(f'no VR server found (error {r})')
        a = (Extension*n.value)(*(Extension() for _ in range(n.value))); s.lib.xrEnumerateInstanceExtensionProperties(None, n, C.byref(n), a); return {e.name for e in a}
    def call(s, name, *a, direct=False, ok=(0,)):
        """Calls an OpenXR function. Handles are 64 bit numbers, passed as c_uint64"""
        f = getattr(s, '_'+name, None)
        if not f:
            if direct: f = getattr(s.lib, name)
            else:
                p = P(); r = s.lib.xrGetInstanceProcAddr(s.instance, name.encode(), C.byref(p))
                if r: raise Error(f'{name} is missing')
                f = C.CFUNCTYPE(C.c_int, *(type(x) if isinstance(x, C._SimpleCData) else P for x in a))(p.value)
            setattr(s, '_'+name, f)
        r = f(*a)
        if r not in ok: raise Error(f'{name}: error {r}')
        return r
    def path(s, t): v = U64(); s.call('xrStringToPath', s.instance, S(t.encode()), C.byref(v)); return v.value
    def reference(s, kind): v = U64(); s.call('xrCreateReferenceSpace', s.session, C.byref(SpaceNew(kind=kind, pose=Pose(qw=1))), C.byref(v)); return v
    def actions(s):
        s.top = {h: s.path(f'/user/hand/{h}') for h in ('left', 'right')}; both = (U64*2)(*s.top.values()); s.set = U64(); s.act = {}
        s.call('xrCreateActionSet', s.instance, C.byref(SetNew(name=b'read', local=b'Tracking reader')), C.byref(s.set))
        for n, (kind, *_) in INPUTS.items(): a = U64(); s.call('xrCreateAction', s.set, C.byref(ActionNew(name=n.encode(), kind=kind, count=2, paths=both, local=n.encode())), C.byref(a)); s.act[n] = a
        for which, profile in enumerate(PROFILES):
            b = []
            for n, (_, *paths) in INPUTS.items():
                for h in s.top:
                    p = paths[which]
                    if p and not (n == 'menu' and h == 'right'): b.append(Binding(s.act[n].value, s.path(f'/user/hand/{h}/input/'+p.format(l='x' if h == 'left' else 'a', u='y' if h == 'left' else 'b'))))
            s.call('xrSuggestInteractionProfileBindings', s.instance, C.byref(Suggest(profile=s.path(profile), count=len(b), bindings=(Binding*len(b))(*b))))
        s.call('xrAttachSessionActionSets', s.session, C.byref(Attach(count=1, sets=(U64*1)(s.set))))
    def poll(s):
        """Handles what the server says; False once it is over"""
        while True:
            e = Event()
            if s.call('xrPollEvent', s.instance, C.byref(e), ok=(0, 4)) == 4: return s.end is None
            if e.type == 17: s.end = 'the VR server is closing'
            if e.type == 18:
                st = C.cast(C.byref(e), C.POINTER(StateChanged))[0].state
                if st == 2 and not s.running: s.call('xrBeginSession', s.session, C.byref(SessionBegin(view=2))); s.running = True
                if st in (6, 7, 8): s.end = 'the VR session ended'
    def now(s):
        t = time.clock_gettime_ns(time.CLOCK_MONOTONIC); v = I64(); s.call('xrConvertTimespecTimeToTimeKHR', s.instance, C.byref(Timespec(*divmod(t, 10**9))), C.byref(v)); return v.value, t
    def refresh(s):
        """The devices of the server. True if they changed"""
        if XDEV not in s.use:
            if s.spaces: return False
            s.devices = {'head': dict(name='Headset', serial='', kind='head')}; s.spaces = {'head': s.reference(1)}; return True
        if s.xlist.value:
            g = U64(); s.call('xrGetXDevListGenerationNumberMNDX', s.xlist, C.byref(g))
            if g.value == s.generation: return False
            for v in s.spaces.values(): s.call('xrDestroySpace', v)
            s.call('xrDestroyXDevListMNDX', s.xlist); s.spaces = {}
        s.xlist = U64(); s.call('xrCreateXDevListMNDX', s.session, C.byref(XListNew()), C.byref(s.xlist)); g = U64(); s.call('xrGetXDevListGenerationNumberMNDX', s.xlist, C.byref(g)); s.generation = g.value
        n = U32(); s.call('xrEnumerateXDevsMNDX', s.xlist, U32(0), C.byref(n), None); ids = (U64*n.value)(); s.call('xrEnumerateXDevsMNDX', s.xlist, n, C.byref(n), ids); s.devices = {}
        for i in ids:
            p = XProps(); s.call('xrGetXDevPropertiesMNDX', s.xlist, C.byref(XGet(id=i)), C.byref(p))
            if not p.space: continue
            v = U64()
            try: s.call('xrCreateXDevSpaceMNDX', s.session, C.byref(XSpace(list=s.xlist, id=i, offset=Pose(qw=1))), C.byref(v))
            except Error: continue
            k = d = name(p.name.decode(errors='replace'), p.serial.decode(errors='replace')); m = 2
            while k in s.devices: k = f'{d}-{m}'; m += 1
            s.devices[k] = dict(name=p.name.decode(errors='replace'), serial=p.serial.decode(errors='replace'), kind='head' if d == 'head' else 'controller' if d in ('left', 'right') else 'tracker'); s.spaces[k] = v
        return True
    def sample(s, back_ns=0):
        """One moment: poses in the server's STAGE space, and the inputs"""
        xr, mono = s.now(); at = I64(xr-back_ns); r = dict(t=mono-back_ns, p={}); guess = []
        for k, v in s.spaces.items():
            l = Location()
            if s.call('xrLocateSpace', v, s.base, at, C.byref(l), ok=(0, -51)) or l.flags & VALID != VALID: continue
            q = l.pose; a = [q.x, q.y, q.z, q.qx, q.qy, q.qz, q.qw]
            if not all(map(math.isfinite, a)): continue
            r['p'][k] = [round(x, 4) for x in a[:3]]+[round(x, 5) for x in a[3:]]
            if l.flags & TRACKED != TRACKED: guess.append(k)
        if guess: r['guess'] = guess
        i = s.inputs()
        if i: r['i'] = i
        h = {n: j for n, t in s.hands.items() if (j := s.joints(t, at))}
        if h: r['h'] = h
        return r
    def inputs(s):
        s.call('xrSyncActions', s.session, C.byref(Sync(count=1, sets=(ActiveSet*1)(ActiveSet(s.set.value, 0)))), ok=(0, 8)); out = {}
        for n, (kind, *_) in INPUTS.items():
            for h, top in s.top.items():
                v = (None, Bool, Float, Vec)[kind](); s.call(('', 'xrGetActionStateBoolean', 'xrGetActionStateFloat', 'xrGetActionStateVector2f')[kind], s.session, C.byref(StateGet(action=s.act[n], path=top)), C.byref(v))
                if v.active: out.setdefault(h, {})[n] = int(v.v) if kind == BOOL else round(v.v, 3) if kind == FLOAT else [round(v.x, 3), round(v.y, 3)]
        return out
    def joints(s, t, at):
        a = (Joint*26)(); r = Joints(count=26, at=a)
        if s.call('xrLocateHandJointsEXT', t, C.byref(HandAt(base=s.base, time=at)), C.byref(r), ok=(0, -51)) or not r.active: return None
        return [[round(x, 4) for x in (j.pose.x, j.pose.y, j.pose.z)]+[round(x, 5) for x in (j.pose.qx, j.pose.qy, j.pose.qz, j.pose.qw)] if j.flags & VALID == VALID else None for j in a]
    def close(s):
        if s.instance.value: s.call('xrDestroyInstance', s.instance); s.instance = U64(0)
def name(device, serial):
    """A short, steady name for a device: head, left, right, or its own name in small letters"""
    import re
    l = f'{device} {serial}'.lower()
    if 'tracker' not in l:
        if re.search(r'hmd|headset|head\b', l): return 'head'
        if re.search(r'hand interaction', l): return 'hand-'+('left' if 'left' in l else 'right')
        for h in ('left', 'right'):
            if re.search(rf'\b{h}\b', l): return h
    t = re.search(r'"(.+)"|\((.+)\)', device); return re.sub(r'[^a-z0-9]+', '-', ((t and (t[1] or t[2])) or serial or device).lower()).strip('-')[:40] or 'device'
def socket_there():
    """Whether a VR server is running with a headset: its socket. Without it we don't knock"""
    d = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'; return any(os.path.exists(os.path.join(d, f)) for f in ('wivrn/comp_ipc', 'monado_comp_ipc'))
def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('what', choices=('list', 'stream')); a.add_argument('--rate', type=float, default=60, help='times per second'); a.add_argument('--hands', action='store_true', help='also ask for finger joints')
    a.add_argument('--back-ms', type=float, default=50, help='read this far in the past, where positions are measured and not predicted'); a.add_argument('--loader'); o = a.parse_args(); say = lambda m: print(json.dumps(m, separators=(',', ':')), flush=True)
    if not socket_there(): sys.exit('no VR session is running')
    r = Reader(o.hands, o.loader); back = int(o.back_ms*1e6); next_, looked = time.monotonic(), 0.
    if o.what == 'list':
        for _ in range(20): r.poll(); time.sleep(.02)
        r.refresh(); m = r.sample(back); print(json.dumps(dict(devices=r.devices, positions=m['p'], estimated=m.get('guess', []), inputs=m.get('i', {}), hands=sorted(m.get('h', {}))), indent=1)); return r.close()
    while r.poll():
        if time.monotonic()-looked > 1:
            looked = time.monotonic()
            if r.refresh(): say(dict(devices=r.devices))
        if r.running: say(r.sample(back))
        next_ += 1/o.rate; w = next_-time.monotonic()
        if w > 0: time.sleep(w)
        else: next_ = time.monotonic()
    say(dict(end=r.end))
if __name__ == '__main__':
    try: main()
    except (OSError, AttributeError) as e: sys.exit(f'failed: {e}')
    except KeyboardInterrupt: pass
