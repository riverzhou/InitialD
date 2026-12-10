#!/usr/bin/env python3
"""dump_probe.py -- do the in-game frame dumps keep flowing during a race?

PrintWindow returns corrupted frames for roughly half the race captures, which
has been blocking every in-race A/B. If the game's own dumper keeps writing
clean PPMs during a race, that is the capture path to use instead.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g


def idx(p):
    return int(os.path.basename(p).split('_')[1].split('.')[0])


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 300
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
            print('[dp] never reached a race', flush=True)
            return
        print('[dp] in a race; watching the dump dir for 20 s', flush=True)
        for k in range(10):
            fs = sorted(glob.glob(os.path.join(g.OUT, 'frame_*.ppm')))
            print('[dp]   t=%2d newest=%s count=%d'
                  % (k * 2, idx(fs[-1]) if fs else -1, len(fs)), flush=True)
            time.sleep(2.0)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[dp] done', flush=True)


if __name__ == '__main__':
    main()
