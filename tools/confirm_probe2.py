#!/usr/bin/env python3
"""confirm_probe2.py -- can the YES/NO box be moved at all?

Every d-pad key was tried in earlier rounds and never moved the highlight. The
left stick drives this title's menus, so try the stick here: read which button is
lit (mean luma of the YES / NO boxes), push the stick one way, read again.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


def lit(path):
    try:
        im = Image.open(path).convert('L')
    except Exception:
        return None
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return ('YES' if my > mn else 'NO'), my, mn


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
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    os.makedirs(g.OUT, exist_ok=True)
    g.start_game()
    t0 = time.time()
    tries = 0
    try:
        while time.time() - t0 < secs:
            time.sleep(1.0)
            f = grab('n')
            if not f:
                continue
            try:
                kind, nb, top = g.classify(f)
            except Exception:
                continue
            if kind == 'confirm' and tries < 6:
                tries += 1
                st = lit(f)
                print('[cp] t=%3d CONFIRM lit=%s %s' % (time.time() - t0, st[0] if st else '?',
                                                        ('%.1f/%.1f' % (st[1], st[2])) if st else ''), flush=True)
                stick = [(0, 128), (255, 128), (128, 0), (128, 255), (0, 0), (255, 255)][tries - 1]
                g.pad(0, 300, stick, settle=0.0, release=False)
                time.sleep(1.8)
                g2 = grab('c%d' % tries)
                if g2:
                    st2 = lit(g2)
                    print('[cp]   after stick %s -> lit=%s %s'
                          % (stick, st2[0] if st2 else '?',
                             ('%.1f/%.1f' % (st2[1], st2[2])) if st2 else ''), flush=True)
                    Image.open(g2).save(os.path.join(g.SHOTS, 'cp_%d.png' % tries))
                g.pad(0, 60, (128, 128), settle=0.2)
                if tries == 6:
                    g.press(g.CIRCLE)
            elif kind == 'title':
                g.press(g.START)
            elif kind in ('menu', 'nameentry', 'loadlist', 'other'):
                g.press(g.CIRCLE)
            elif kind == 'results':
                g.press(g.START)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[cp] done', flush=True)


if __name__ == '__main__':
    main()
