#!/usr/bin/env python3
"""ab_probe.py -- inside one race, alternate "hold ○" and "hold nothing".

Prints the speedometer crop for each phase so the accelerator question is
answered by one run: if ○ is the throttle the speed rises while it is held and
falls when it is released.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


def good(path):
    try:
        im = Image.open(path).convert('RGB')
        px = im.load()
        n = tot = 0
        for y in range(100, 700, 10):
            for x in range(100, 1200, 10):
                r, gg, b = px[x, y]
                tot += 1
                if gg > 110 and r < 90 and b < 90:
                    n += 1
        return n * 100 < tot * 3
    except Exception:
        return False


def grab(tag, tries=5):
    for k in range(tries):
        f = g.snapshot('%s_%d' % (tag, k))
        if f and good(f):
            return f
        time.sleep(0.3)
    return None


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 330
    os.makedirs(g.OUT, exist_ok=True)
    g.start_game()
    t0 = time.time()
    in_race = False
    nav_counter = [0]
    try:
        while time.time() - t0 < secs and not in_race:
            time.sleep(1.0)
            f = grab('nav')
            if not f:
                continue
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                continue
            print('[ab] t=%3d %s' % (time.time() - t0, kind), flush=True)
            if kind == 'race':
                in_race = True
            elif kind == 'title':
                g.press(g.START)
            elif kind == 'loadlist':
                g.press(g.CIRCLE if nav_counter[0] < 2 else g.CROSS)
                nav_counter[0] += 1
            elif kind in ('menu', 'nameentry', 'other', 'results'):
                g.press(g.CIRCLE)
        if not in_race:
            print('[ab] never reached a race', flush=True)
            return
        print('[ab] in a race', flush=True)
        # Right stick: never tested cleanly. "mask hold lx ly rx ry" makes the
        # right stick reachable while menus are still driven by the left one.
        phases = (('RSup', (128, 128, 128, 0)), ('RSdown', (128, 128, 128, 255)),
                  ('RSleft', (128, 128, 0, 128)), ('RSright', (128, 128, 255, 128)),
                  ('idle', (128, 128, 128, 128)))
        for cycle in range(2):
            for phase, (lx, ly, rx, ry) in phases:
                with open(g.PAD, 'w') as fh:
                    fh.write('0x0000 900 %d %d %d %d' % (lx, ly, rx, ry) + chr(10))
                time.sleep(5.0)
                f = grab('%s%02d' % (phase, cycle))
                if f:
                    Image.open(f).crop((880, 500, 1210, 700)).save(
                        os.path.join(g.SHOTS, 'st_%s%02d.png' % (phase, cycle)))
                print('[ab]   cycle %d %-5s sampled' % (cycle, phase), flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[ab] done', flush=True)


if __name__ == '__main__':
    main()
