#!/usr/bin/env python3
"""confirm_stick.py -- does the YES/NO box move when the LEFT STICK is pushed?

Hypothesis: menus read the D-pad bits (which work), while the name-confirm box
and the car read the ANALOG STICK. Injected D-pad presses only set the digital
bits, and an Xbox D-pad press maps to buttons only -- so those two consumers see
"centred stick = no input". If pushing the stick moves the highlight, that single
cause explains both the un-selectable YES and the car that will not steer.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


def lit(path):
    im = Image.open(path).convert('L')
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return ('YES' if my > mn else 'NO'), my, mn


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    g.start_game()
    t0 = time.time()
    tries = 0
    try:
        while time.time() - t0 < secs:
            time.sleep(1.0)
            f = g.snapshot('cs')
            if not f:
                continue
            try:
                kind, nb, _ = g.classify(f)
            except Exception:
                continue
            if kind == 'confirm' and tries < 4:
                tries += 1
                try:
                    a = lit(f)
                    print('[cs] confirm lit=%s (%.1f/%.1f)' % (a[0], a[1], a[2]), flush=True)
                except Exception:
                    continue
                stick = (0, 128) if tries % 2 else (255, 128)
                g.pad(0, 240, stick, settle=0.0, release=False)
                time.sleep(2.0)
                f2 = g.snapshot('cs%d' % tries)
                if f2:
                    try:
                        b = lit(f2)
                        print('[cs]   after stick %s -> lit=%s (%.1f/%.1f)'
                              % (stick, b[0], b[1], b[2]), flush=True)
                        Image.open(f2).save(os.path.join(g.SHOTS, 'cs_%d.png' % tries))
                    except Exception:
                        pass
                g.pad(0, 60, (128, 128), settle=0.2)
            elif kind == 'title':
                g.press(g.START)
            elif kind == 'nameentry':
                g.press(g.CIRCLE)
                time.sleep(5.0)      # let the OSK auto-confirm
            elif kind in ('menu', 'loadlist', 'other', 'results'):
                g.press(g.CIRCLE)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[cs] done', flush=True)


if __name__ == '__main__':
    main()
