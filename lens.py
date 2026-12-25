#!/usr/bin/env python3
"""Measure the headset's lens from one or more scanned recordings together, and save it to lens.json.
Usage: lens.py scans/<time>...   Also prints how well each recording fits with a lens measured without it."""
import json, pathlib, sys, time
import numpy as np
from concurrent.futures import ProcessPoolExecutor
from core import Tracks, summary
def run(job):
    train, test = job; th, l = Tracks.load(train).solve(); return (train, th, l, [Tracks.load([x]).solve(th[:5]) for x in test])
if __name__ == '__main__':
    f = [str(pathlib.Path(d)/'tracks.npz') for d in sys.argv[1:]]; jobs = [(f, f)]+([([y for y in f if y != x], [x]) for x in f] if len(f) > 1 else [])
    with ProcessPoolExecutor(3) as ex: res = list(ex.map(run, jobs))
    for i, (train, th, l, tests) in enumerate(res):
        print('ALL TOGETHER' if i == 0 else f'without {jobs[i][1][0].split("/")[-2]}', summary(th, l))
        for x, (t2, l2) in zip(jobs[i][1], tests): print('   used on', x.split('/')[-2], f'error median {np.median(l2):.2f}px, {(l2<6).mean():.0%} within 6px, clock {t2[5]*1000:.1f} ms')
    json.dump({'clock_ms': round(res[0][1][5]*1000, 1), 'lens': res[0][1][:5].tolist(), 'from': [x.split('/')[-2] for x in f]}, open(pathlib.Path(__file__).parent/'lens.json', 'w'))
