#!/usr/bin/env python3
"""throttle_probe2.py -- find the accelerator empirically, inside one race.

Navigates until the race HUD is on screen, then holds each candidate input for
three seconds and saves a crop of the speedometer for every attempt. The speed
digits in the resulting strip say which input is the throttle.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

CANDS = [
    ('X',      g.CROSS, None),
    ('O',      g.CIRCLE, None),
    ('SQ',     g.SQUARE, None),
    ('TRI',    g.TRIANGLE, None),
    ('L1',     g.L1, None),
    ('R1',     g.R1, None),
    ('L2',     g.L2, None),
    ('R2',     g.R2, None),
    ('LSup',   0, (128, 0)),
    ('LSdn',   0, (128, 255)),
    ('LSleft', 0, (0, 128)),
    ('LSrt',   0, (255, 128)),
    ('RSup',   0, (128, 128, 128, 0)),
    ('RSdn',   0, (128, 128, 128, 255)),
]


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    os.makedirs(g.OUT, exist_ok=True)
    os.makedirs(g.SHOTS, exist_ok=True)
    for f in os.listdir(g.OUT):
        if f.endswith('.ppm'):
            try:
                os.remove(os.path.join(g.OUT, f))
            except OSError:
                pass
    g.start_game()
    t0 = time.time()
    in_race = False
    try:
        while time.time() - t0 < secs and not in_race:
            time.sleep(1.0)
            f = g.snapshot('nav')
            if not f:
                continue
            try:
                kind, nb, top = g.classify(f)
            except Exception:
                continue
            print('[p2] t=%3d %s' % (time.time() - t0, kind), flush=True)
            if kind == 'race':
                in_race = True
            elif kind == 'title':
                g.press(g.START)
            elif kind in ('menu', 'loadlist', 'nameentry', 'other'):
                g.press(g.CIRCLE)
            elif kind == 'results':
                g.press(g.START)
        if not in_race:
            print('[p2] never reached a race', flush=True)
            return
        print('[p2] in a race -- cycling candidates', flush=True)
        for name, mask, stick in CANDS:
            if mask:
                g.pad(mask, 400, None, settle=0.0, release=False)
            else:
                lx, ly = stick[0], stick[1]
                g.THROTTLE[0], g.THROTTLE[1] = lx, ly
                g.pad(0, 400, (lx, ly), settle=0.0, release=False)
            time.sleep(3.0)
            f = g.snapshot('c_%s' % name)
            if f:
                try:
                    Image.open(f).crop((880, 520, 1210, 700)).save(
                        os.path.join(g.SHOTS, 'p2_%s.png' % name))
                except Exception:
                    pass
            print('[p2]   %-6s done' % name, flush=True)
            g.pad(0, 60, (128, 128), settle=0.3)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[p2] done', flush=True)


if __name__ == '__main__':
    main()
