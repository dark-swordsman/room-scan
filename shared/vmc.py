"""Sends tracking as VMC messages (OSC over UDP), the way VSeeFace, VMagicMirror, Warudo and Blender add-ons read it.
Only to this PC. https://protocol.vmc.info/english  Standard library only."""
import ipaddress, math, socket, struct, time
from . import pose
def text(t): b = t.encode()+b'\0'; return b+b'\0'*(-len(b) % 4)
def message(address, *args):
    tags, data = ',', b''
    for a in args:
        if isinstance(a, str): tags += 's'; data += text(a)
        elif isinstance(a, int): tags += 'i'; data += struct.pack('>i', a)
        else: tags += 'f'; data += struct.pack('>f', a)
    return text(address)+text(tags)+data
def bundle(messages): return b'#bundle\0'+struct.pack('>Q', 1)+b''.join(struct.pack('>i', len(m))+m for m in messages)
def unity(p): x, y, z = p['position']; a, b, c, w = p['orientation']; return x, y, -z, -a, -b, c, w      # left handed, z forward
class Vmc:
    def __init__(s, to):
        host, _, port = to.rpartition(':'); host = {'localhost': '127.0.0.1', '': '127.0.0.1'}.get(host, host)
        if not ipaddress.ip_address(host).is_loopback: raise ValueError('VMC goes to this PC only (127.0.0.1:port)')
        s.to = host, int(port); s.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.t0 = time.monotonic(); s.kinds, s.was = {}, {}
    def add(s, m, space):
        """space: the pose of the wanted coordinates in the source's space, None if not known: then nobody should move"""
        if 'devices' in m: s.kinds = {k: v['kind'] for k, v in m['devices'].items()}; return
        if 'p' not in m: return s.send([message('/VMC/Ext/OK', 0)])
        out = [message('/VMC/Ext/OK', int(space is not None)), message('/VMC/Ext/T', time.monotonic()-s.t0)]
        for k, v in m['p'].items() if space else ():
            p = pose.mul(pose.inverse(space), dict(position=v[:3], orientation=v[3:])); out.append(message(dict(head='/VMC/Ext/Hmd/Pos', controller='/VMC/Ext/Con/Pos').get(s.kinds.get(k), '/VMC/Ext/Tra/Pos'), k, *map(float, unity(p))))
        for h, i in m.get('i', {}).items():
            for n, v in i.items():
                if s.was.get((h, n)) == v: continue
                s.was[h, n] = v; x, y = v if isinstance(v, list) else (v, 0.); axis = not isinstance(v, int)
                out.append(message('/VMC/Ext/Con', 2 if axis else int(v), n, int(h == 'left'), int(n.endswith('_touch')), int(axis), float(x), float(y), 0.))
        s.send(out)
    def send(s, messages):
        part, size = [], 16
        for m in messages+[None]:                          # packets that fit without being split
            if m is None or size+4+len(m) > 1400:
                try: s.sock.sendto(bundle(part), s.to)
                except OSError: pass                       # nobody is listening
                part, size = [], 16
            if m is not None: part.append(m); size += 4+len(m)
    def close(s): s.send([message('/VMC/Ext/OK', 0)]); s.sock.close()
