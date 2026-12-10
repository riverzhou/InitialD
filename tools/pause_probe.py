#!/usr/bin/env python3
"""pause_probe.py -- in a race, press START once and see what happens.

If the game is a real interactive battle, START opens a pause/retire menu. If the
screen does not change at all, the "battle" we reach is a non-interactive demo.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image, ImageChops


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
            print('[pz] never reached a race', flush=True)
            return
        a = g.snapshot('before')
        print('[pz] in a race, pressing START', flush=True)
        g.press(g.START, hold=60)
        time.sleep(2.0)
        b = g.snapshot('after')
        if a and b:
            d = ImageChops.difference(Image.open(a).convert('RGB'), Image.open(b).convert('RGB'))
            n = sum(1 for y in range(0, 720, 4) for x in range(0, 1280, 4)
                    if sum(d.getpixel((x, y))) > 20)
            print('[pz] changed samples after START: %d' % n, flush=True)
            Image.open(b).save(os.path.join(g.SHOTS, 'pause_after.png'))
        # also try ○ and a direction, to see whether ANY key reacts here
        for name, key in (('O', g.CIRCLE), ('X', g.CROSS), ('L', g.LEFT), ('R', g.RIGHT)):
            g.press(key, hold=60)
            time.sleep(1.5)
            c = g.snapshot('k' + name)
            if c and b:
                d = ImageChops.difference(Image.open(b).convert('RGB'), Image.open(c).convert('RGB'))
                n = sum(1 for y in range(0, 720, 4) for x in range(0, 1280, 4)
                        if sum(d.getpixel((x, y))) > 20)
                print('[pz] %-2s changed=%d' % (name, n), flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[pz] done', flush=True)


if __name__ == '__main__':
    main()
