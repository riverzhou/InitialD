#!/usr/bin/env python3
"""flicker_probe.py -- is the UI text flickering frame to frame?

Takes a dense burst of presented frames on a menu screen and compares
consecutive pairs. A UI window that is drawn on even frames and missing on odd
ones shows up as a large alternating diff; a genuinely animated screen shows a
small, smooth difference.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image, ImageChops

BURST = os.path.join(g.ROOT, 'work', 'outs', 'burst')


def diffcount(a, b, step=4):
    d = ImageChops.difference(Image.open(a).convert('RGB'), Image.open(b).convert('RGB'))
    px = d.load()
    n = 0
    for y in range(0, 720, step):
        for x in range(0, 1280, step):
            if sum(px[x, y]) > 30:
                n += 1
    return n


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    os.makedirs(BURST, exist_ok=True)
    for f in glob.glob(os.path.join(g.OUT, 'frame_*.ppm')):
        try:
            os.remove(f)
        except OSError:
            pass
    for f in glob.glob(os.path.join(BURST, '*.ppm')):
        os.remove(f)
    # Point the flip dumper at our burst dir; the gate makes it dump every frame.
    os.environ['DENSE'] = '1'
    g.start_game()
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(1.0)
            f = g.snapshot('n')
            if not f:
                continue
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                continue
            if kind in ('menu', 'nameentry', 'loadlist'):
                print('[fl] reached %s at t=%ds; idle 3 s, then dense burst' % (kind, time.time() - t0), flush=True)
                # Send NOTHING for a few seconds first: pressing ○ re-triggers the
                # selection fade-in, which looks exactly like a flicker and would
                # be measured as one.
                time.sleep(3.0)
                open(g.GATE, 'w').close()
                time.sleep(3.0)
                os.remove(g.GATE)
                time.sleep(0.4)
                fs = sorted(glob.glob(os.path.join(g.OUT, 'frame_*.ppm')))
                fs = fs[-40:]
                print('[fl] %d burst frames' % len(fs), flush=True)
                for i in range(1, len(fs)):
                    print('[fl]   %s -> %s  changed=%d'
                          % (os.path.basename(fs[i-1]), os.path.basename(fs[i]),
                             diffcount(fs[i-1], fs[i])), flush=True)
                for i, p in enumerate(fs[-4:]):
                    try:
                        Image.open(p).save(os.path.join(g.SHOTS, 'burst_%d.png' % i))
                    except Exception:
                        pass
                return
            if kind == 'title':
                g.press(g.START)
            elif kind in ('menu', 'loadlist', 'other', 'disclaimer', 'results'):
                g.press(g.CIRCLE)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[fl] done', flush=True)


if __name__ == '__main__':
    main()
