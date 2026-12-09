#!/usr/bin/env python3
"""confirm_probe.py -- does the YES/NO box move now?

Starts the title with the new-game path (name entry auto-confirms its OSK), then
once the confirm box is up: read the YES/NO brightness, press LEFT once, wait for
the frame to refresh, read again. Prints both. Used to A/B HLE changes such as
the cellPadGetRawData handler.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


def luma(path):
    im = Image.open(path).convert('L')
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return my, mn, ('YES' if my > mn else 'NO')


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    os.makedirs(g.OUT, exist_ok=True)
    g.start_game()
    t0 = time.time()
    seen_confirm = 0
    try:
        while time.time() - t0 < secs:
            time.sleep(2)
            f = g.newest_frame()
            if not f:
                continue
            try:
                kind, nb, top = g.classify(f)
            except Exception:
                continue
            if kind == 'title':
                g.press(g.START)
                continue
            if kind in ('menu', 'nameentry'):
                g.press(g.CIRCLE)
                continue
            if kind == 'confirm' and seen_confirm < 4:
                seen_confirm += 1
                my, mn, hi = luma(f)
                print('[probe] t=%3ds confirm YES=%.1f NO=%.1f -> %s'
                      % (time.time() - t0, my, mn, hi), flush=True)
                g.press(g.LEFT, hold_reports=400)
                time.sleep(2.0)
                g2 = g.newest_frame()
                if g2:
                    try:
                        m2y, m2n, h2 = luma(g2)
                        print('[probe]    after LEFT YES=%.1f NO=%.1f -> %s'
                              % (m2y, m2n, h2), flush=True)
                    except Exception as e:
                        print('[probe]    luma2 failed:', e, flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[probe] done')


if __name__ == '__main__':
    main()
