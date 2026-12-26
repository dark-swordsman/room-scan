"""What a trigger zone does: reads the config file and carries out actions. Only this file decides what may run; nothing
comes in over the room service's socket. Guide: docs/TRIGGERS.md"""
import json, os, pathlib, re, shutil, stat, subprocess as sp, sys, time, tomllib
from .client import ask
from .wayvr_pin import send
WHO, WHEN, DO = ('head', 'left', 'right', 'hand'), ('enter', 'leave', 'stay'), ('switch_set', 'start', 'stop', 'script', 'event')
UNIT = 'room-trigger-'                              # programs run as user services with this name, so only those can be stopped
def default(): return pathlib.Path(os.environ.get('XDG_CONFIG_HOME') or pathlib.Path.home()/'.config')/'room-scan/triggers.toml'
class Bad(ValueError): pass
def load(path):
    """dict(enabled, tracking, triggers), or Bad with a message a person can use"""
    path = pathlib.Path(path)
    try:
        with open(path, 'rb') as f: st = os.fstat(f.fileno()); text = f.read()
    except OSError as e: raise Bad(f'{path}: {e.strerror}')
    if st.st_uid != os.getuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH): raise Bad(f'{path}: other users may change this file. Fix: chmod 600 {path}')
    try: d = tomllib.loads(text.decode())
    except (ValueError, UnicodeError) as e: raise Bad(f'{path}: {e}')
    unknown = set(d)-{'enabled', 'tracking', 'trigger'}
    if unknown: raise Bad(f'unknown setting: {", ".join(sorted(unknown))}')
    if not isinstance(d.get('enabled', False), bool): raise Bad('enabled must be true or false')
    if d.get('tracking', 'auto') not in ('auto', 'wayvr', 'openxr'): raise Bad('tracking must be auto, wayvr or openxr')
    if not isinstance(d.get('trigger', []), list): raise Bad('write triggers as [[trigger]], with two brackets')
    out = [check(t, f'trigger {n}') for n, t in enumerate(d.get('trigger', []), 1)]; names = {t['name'] for t in out if 'start' in t}
    for n, t in enumerate(out, 1):
        t['n'] = n
        if 'stop' in t and t['stop'] not in names: raise Bad(f"trigger {n}: nothing here starts a program called \"{t['stop']}\"")
    return dict(enabled=d.get('enabled', False), tracking=d.get('tracking', 'auto'), triggers=out)
def check(t, w):
    if not isinstance(t, dict): raise Bad(f'{w}: write it as [[trigger]]')
    t = dict(t); unknown = set(t)-{'zone', 'when', 'who', 'after', 'cooldown', 'name', *DO}; does = [k for k in DO if k in t]
    if unknown: raise Bad(f'{w}: unknown setting {", ".join(sorted(unknown))}')
    if not isinstance(t.get('zone'), str): raise Bad(f'{w}: zone is missing')
    if t.get('when') not in WHEN: raise Bad(f'{w}: when must be {", ".join(WHEN)}')
    if t.setdefault('who', 'head') not in WHO: raise Bad(f'{w}: who must be {", ".join(WHO)}')
    if len(does) != 1: raise Bad(f'{w}: needs exactly one of {", ".join(DO)}. Write a second [[trigger]] for a second action')
    for k, d in (('cooldown', 5.), ('after', 0.)):
        v = t.setdefault(k, d)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 86400: raise Bad(f'{w}: {k} is a number of seconds')
    if (t['when'] == 'stay') != (t['after'] > 0): raise Bad(f'{w}: "after" belongs to when = "stay", and that needs it')
    k = does[0]; v = t[k]
    if k == 'switch_set' and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 20): raise Bad(f'{w}: switch_set is the number of a WayVR set, 0 hides all')
    if k in ('start', 'script'):
        if not isinstance(v, list) or not v or not all(isinstance(x, str) and '\0' not in x for x in v) or not v[0]: raise Bad(f'{w}: {k} is a list: ["program", "first argument", ...]')
        p = os.path.expanduser(v[0]); full = shutil.which(p) if '/' not in p or os.path.isabs(p) else None
        if not full: raise Bad(f'{w}: cannot run {v[0]}: not found, not executable, or not a full path')
        t[k] = [full, *v[1:]]
    if k == 'start' or 'name' in t:
        if k != 'start': raise Bad(f'{w}: name belongs to start')
        if not isinstance(t.get('name'), str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,30}', t['name']): raise Bad(f'{w}: start needs a name of a-z 0-9 -, to stop it by')
    if k == 'stop' and not isinstance(v, str): raise Bad(f'{w}: stop is the name of a program started here')
    if k == 'event' and (not isinstance(v, str) or not re.fullmatch(r'[\w.-]{1,64}', v)): raise Bad(f'{w}: event is a word of letters, digits . _ -')
    return t
def describe(t):
    k = next(k for k in DO if k in t); v = t[k]
    return dict(switch_set='hide all WayVR sets' if v == 0 else f'switch WayVR to set {v}', start=f"start \"{t.get('name')}\": {json.dumps(v)}", stop=f'stop "{v}" if it was started here', script=f'run {json.dumps(v)}', event=f'send the event "{v}" to subscribed programs')[k]
def details(t, zone, event):
    clean = lambda x: ''.join(c for c in str(x) if c.isprintable())
    return dict(ROOM_ZONE=zone['id'], ROOM_ZONE_NAME=clean(zone.get('name', zone['id'])), ROOM_EVENT=event, ROOM_WHO=t['who'], ROOM_TRIGGER=str(t['n']))
def unit(command, env, name=None):
    """A user service of its own: goes on when this program restarts, and can be stopped with everything it started"""
    r = sp.run(['systemd-run', '--user', '--quiet', '--collect', '--expand-environment=no', *([f'--unit={UNIT}{name}'] if name else []), *(f'--setenv={k}={v}' for k, v in env.items()), '--', *command], capture_output=True, text=True, timeout=15)
    if r.returncode: raise OSError(r.stderr.strip()[:200] or 'systemd-run failed')
def running(name): return sp.run(['systemctl', '--user', 'is-active', '--quiet', f'{UNIT}{name}.service']).returncode == 0
def perform(t, zone, event, wayvrctl='wayvrctl'):
    """Do it. Returns what happened, raises OSError or ValueError if it failed"""
    if 'switch_set' in t:
        if not send(wayvrctl, f"switch-set {t['switch_set']}"): raise OSError('WayVR did not answer')
        return 'switched'
    if 'start' in t:
        if running(t['name']): return 'already running'
        unit(t['start'], details(t, zone, event), t['name']); return 'started'
    if 'stop' in t:
        if not running(t['stop']): return 'was not running'
        r = sp.run(['systemctl', '--user', 'stop', f"{UNIT}{t['stop']}.service"], capture_output=True, text=True, timeout=100)
        if r.returncode: raise OSError(r.stderr.strip()[:200])
        return 'stopped'
    if 'script' in t: unit(t['script'], details(t, zone, event)); return 'started'
    ask(op='emit', event=dict(name=t['event'], zone=zone['id'], when=event, who=t['who'])); return 'sent'
