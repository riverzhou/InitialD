#!/usr/bin/env python3
"""steer_probe.py -- does the car steer?

Holds the accelerator (○, measured at 64 km/h) and then applies each steering
candidate for a few seconds, capturing the speedometer AND the navigation map so
the heading change is visible. Corrupted captures (a known PrintWindow artifact
on D3D12 flip windows) are retried and rejected.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

CANDS = [
    ('straight', (128, 128), 0),
    ('LSleft',   (0, 128), 0),
    ('LSright',  (255, 128), 0),
    ('dpadL',    (128, 128), g.LEFT),
    ('dpadR',    (128, 128), g.RIGHT),
]


def good(path):
    """A corrupted capture is mostly garish green; reject those."""
    try:
        im = Image.open(path).convert('RGB')
        px = im.load()
        n = 0
        tot = 0
        for y in range(100, 700, 10):
            for x in range(100, 1200, 10):
                r, gg, b = px[x, y]
                tot += 1
                if gg > 110 and r < 90 and b < 90:
                    n += 1
        return n * 100 < tot * 3
    except Exception:
        return False


def grab(tag, tries=4):
    for k in range(tries):
        f = g.snapshot('%s_%d' % (tag, k))
        if f and good(f):
            return f
        time.sleep(0.4)
    return None


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 320
    os.makedirs(g.OUT, exist_ok=True)
    g.start_game()
    t0 = time.time()
    in_race = False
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
            print('[sp] t=%3d %s' % (time.time() - t0, kind), flush=True)
            if kind == 'race':
                in_race = True
            elif kind == 'title':
                g.press(g.START)
            elif kind in ('menu', 'loadlist', 'nameentry', 'other', 'results'):
                g.press(g.CIRCLE)
        if not in_race:
            print('[sp] never reached a race', flush=True)
            return
        print('[sp] in a race: holding O and applying steering candidates', flush=True)
        for name, stick, mask in CANDS:
            # Accelerator stays held; steering varies.
            g.pad(g.CIRCLE | mask, 500, stick, settle=0.0, release=False)
            time.sleep(3.5)
            f = grab('s_' + name)
            if f:
                im = Image.open(f)
                im.crop((880, 520, 1210, 700)).save(os.path.join(g.SHOTS, 'spd_%s.png' % name))
                im.crop((80, 440, 330, 700)).save(os.path.join(g.SHOTS, 'navm_%s.png' % name))
                print('[sp]   %-9s captured' % name, flush=True)
            else:
                print('[sp]   %-9s no clean capture' % name, flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[sp] done', flush=True)


if __name__ == '__main__':
    main()
