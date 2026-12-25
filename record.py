#!/usr/bin/env python3
"""Record a passthrough video and the head tracking that goes with it.
On the headset: WiVRn Piano > Piano box > Mark the piano (full passthrough), then run this.
Usage: record.py [seconds]   Output: scans/<time>/video.mp4 and poses.txt"""
import subprocess as sp, sys, time, pathlib
secs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
wait = int(sys.argv[2]) if len(sys.argv) > 2 else 5
serial = next((l.split()[0] for l in sp.run(['adb', 'devices'], capture_output=True, text=True).stdout.splitlines()
               if l.startswith('192.0.2.10:') and l.endswith('device')), None)
if not serial: sys.exit('Headset not reachable over adb')
adb = ['adb', '-s', serial]
say = lambda t: sp.run(['timeout', '6', 'spd-say', '-w', t])
out = pathlib.Path(__file__).parent / 'scans' / time.strftime('%Y%m%d-%H%M%S'); out.mkdir(parents=True)
if wait > 5: time.sleep(wait - 5)
say('Recording in five seconds'); time.sleep(3)
with open(out / 'poses.txt', 'w') as f:
    log = sp.Popen(adb + ['logcat', '-T', '1', '-s', 'WiVRn:I'], stdout=f)
    time.sleep(.7); say('Recording')
    tmp = '/data/local/tmp/room-scan.mp4'
    rc = sp.run(adb + ['shell', f'screenrecord --size 3664x1920 --bit-rate 120000000 --time-limit {secs} {tmp}']).returncode
    say('Done'); time.sleep(.5); log.terminate()
sp.run(adb + ['pull', tmp, str(out / 'video.mp4')], check=True, stdout=sp.DEVNULL); sp.run(adb + ['shell', 'rm', '-f', tmp])
box = [l for l in sp.run(adb + ['logcat', '-d', '-s', 'WiVRn:I'], capture_output=True, text=True).stdout.splitlines() if 'Passthrough box saved' in l]
if box: (out / 'box.txt').write_text(box[-1] + '\n')
n = sum('scanpose' in l for l in open(out / 'poses.txt'))
print(out, 'rc', rc, 'poses', n)
if n < secs * 20: sys.exit('Too few head positions: was the app in "Mark the piano" (version piano3 or later)?')
