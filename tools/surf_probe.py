#!/usr/bin/env python3
"""surf_probe.py -- capture the race through LD_SURF_DUMP instead of PrintWindow.

The in-game flip dumper stops during a race and PrintWindow returns garbage, but
LD_SURF_DUMP dumps every live surface when a gate file appears. If that path
runs during a race, it becomes the in-race capture we need.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    d = os.path.join(g.ROOT, 'work', 'outs', 'surf')
    os.makedirs(d, exist_ok=True)
    for f in glob.glob(os.path.join(d, '*.ppm')):
        os.remove(f)
    gate = os.path.join(g.ROOT, 'work', 'surfgate')
    g.start_game()
    t0 = time.time()
    nav = [0]
    in_race = False
    try:
        while time.time() - t0 < secs and not in_race:
            time.sleep(1.0)
            f = g.snapshot('n')
            if not f:
                continue
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                continue
            if kind == 'race':
                in_race = True
            elif kind == 'title':
                g.press(g.START)
            elif kind == 'loadlist':
                g.press(g.CIRCLE if nav[0] < 2 else g.CROSS)
                nav[0] += 1
            elif kind in ('menu', 'nameentry', 'other', 'results'):
                g.press(g.CIRCLE)
        if not in_race:
            print('[sf] never reached a race', flush=True)
            return
        print('[sf] in a race; opening the surface-dump gate', flush=True)
        open(gate, 'w').close()
        time.sleep(3.0)
        os.remove(gate)
        fs = sorted(glob.glob(os.path.join(d, '*.ppm')))
        print('[sf] %d surfaces dumped' % len(fs), flush=True)
        for f in fs[:12]:
            print('[sf]   %s' % os.path.basename(f), flush=True)
        g.press(g.START)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[sf] done', flush=True)


if __name__ == '__main__':
    main()
