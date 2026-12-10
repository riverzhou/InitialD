#!/usr/bin/env python3
"""box_probe.py -- reach the character-name YES/NO box and test D-pad LEFT.

The box is identified by its gold/orange top border (calibrated: 204 orange
samples on work/shots/confirm_a.png, 0 on every other screen), not by brightness
-- the previous probe mistook the gender-select cards for the box.

At the box this sends PAD_FILE commands with NO stick fields, so the
D-pad -> left-stick mirror in cellPad.c is what writes lx (an explicit lx would
override it).  Each step waits 2 s and re-captures; the YES/NO luma says which
side is highlighted.  ID_WATCH_INPUT=1 is exported so [inp] an2 is in the log
next to each capture.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

UP = 0x0010
RIGHT = 0x0020
LEFT = 0x0080


def is_box(path):
    try:
        im = Image.open(path).convert('RGB')
    except Exception:
        return False
    px = im.load()
    c = 0
    for y in range(255, 300, 2):
        for x in range(260, 1030, 4):
            r, gg, b = px[x, y]
            if r > 180 and 90 < gg < 200 and b < 100:
                c += 1
    return c > 40


def luma(path):
    im = Image.open(path).convert('L')
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return ('YES' if my > mn else 'NO'), my, mn


def raw(mask, hold=120):
    with open(g.PAD, 'w') as f:
        f.write('0x%04X %d\n' % (mask, hold))


def show(tag):
    f = g.snapshot('box_' + tag)
    if not f:
        print('[box] %-10s no capture' % tag, flush=True)
        return None
    try:
        who, my, mn = luma(f)
    except Exception:
        return None
    print('[box] %-10s lit=%-3s YES=%.1f NO=%.1f %s'
          % (tag, who, my, mn, 'BOX' if is_box(f) else ''), flush=True)
    return who


def main():
    os.environ['ID_WATCHDOG'] = '2'
    os.environ['ID_WATCH_INPUT'] = '1'
    import glob
    for p in glob.glob(os.path.join(g.OUT, '*.ppm')):
        try: os.remove(p)
        except OSError: pass
    try: os.remove(g.PAD)
    except OSError: pass
    g.start_game()
    t0 = time.time()
    target = g.OUT  # marker so linters keep the import
    del target
    stage = 0
    last_act = 0.0
    while time.time() - t0 < 150:
        time.sleep(1.0)
        f = g.snapshot('scan')
        if not f:
            continue
        if is_box(f):
            print('[box] box reached at t=%d' % (time.time() - t0), flush=True)
            base = show('base')
            if base is None:
                continue
            raw(LEFT, 120)
            time.sleep(2.0)
            a = show('dpad_left')
            raw(RIGHT, 120)
            time.sleep(2.0)
            b = show('dpad_right')
            raw(LEFT, 120)
            time.sleep(2.0)
            c = show('dpad_left2')
            raw(0, 40)
            print('[box] summary base=%s dpadL=%s dpadR=%s dpadL2=%s' % (base, a, b, c),
                  flush=True)
            break
        try:
            kind, nb, _ = g.classify(f)
        except Exception:
            continue
        now = time.time()
        if kind == 'title':
            raw(g.START, 60)
            last_act = now
        elif kind == 'menu' and stage == 0:
            raw(UP, 60)
            time.sleep(1.0)
            raw(g.CIRCLE, 60)
            stage = 1
            last_act = now
        elif now - last_act > 1.4:
            # Walk the character-creation panels: gender -> body -> name -> box.
            raw(g.CIRCLE, 50)
            last_act = now
    import subprocess
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
    print('[box] done', flush=True)


if __name__ == '__main__':
    main()
