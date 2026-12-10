#!/usr/bin/env python3
"""plate_probe.py -- reproduce the stuck Number Plate screen and test which key advances.

The user reports: on the plate screen the D-pad moves the region highlight and
BACK (✕) works, but CONFIRM (○) never leaves the screen.  So input reaches the
UI; the question is whether ○ arrives (input layer) or is rejected by a
condition (screen logic).

Flow driven from the name-confirm box (which the port now handles): the box is
found by its gold border, LEFT selects YES, ○ confirms, then the character
creation panels follow until the plate screen (a large white plate in the lower
middle) is detected.

At the plate, one input at a time, with a frame capture after each:
  ○ 80 reports, ○ 200, START, TRIANGLE, CROSS
For each, the mean pixel difference from the previous capture says whether the
screen changed at all.  PAD_RATE=2 also logs the mask the guest actually got.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

CIRCLE = 0x2000
CROSS = 0x4000
TRIANGLE = 0x1000
START = 0x0008
UP = 0x0010
DOWN = 0x0040
LEFT = 0x0080


def raw(mask, hold=80):
    with open(g.PAD, 'w') as f:
        f.write('0x%04X %d\n' % (mask, hold))


def px(path):
    im = Image.open(path).convert('L')
    return im


def plate_score(path):
    """Large bright rectangle in the plate area (the plate is white)."""
    im = Image.open(path).convert('L')
    p = im.load()
    n = 0
    for y in range(430, 540, 6):
        for x in range(470, 830, 8):
            if p[x, y] > 170:
                n += 1
    return n


def finish_button(path):
    """Green 終了 button at the bottom right of the My Character Parts screen."""
    im = Image.open(path).convert('RGB')
    p = im.load()
    n = 0
    for y in range(650, 700, 3):
        for x in range(1040, 1175, 4):
            r, gg, b = p[x, y]
            if gg > 110 and r < 110 and b < 110:
                n += 1
    return n


def diff(a, b):
    ia, ib = Image.open(a).convert('L'), Image.open(b).convert('L')
    pa, pb = ia.load(), ib.load()
    s = 0
    for y in range(0, 720, 12):
        for x in range(0, 1280, 12):
            s += abs(pa[x, y] - pb[x, y])
    return s / (60 * 107)


def redbar(path):
    im = Image.open(path).convert('RGB')
    p = im.load()
    n = red = 0
    for y in range(55, 105, 4):
        for x in range(0, 1280, 8):
            r, gg, b = p[x, y]
            n += 1
            if r > 120 and r > gg + 40 and r > b + 50:
                red += 1
    return red * 100 >= n * 18


def box_score(path):
    im = Image.open(path).convert('RGB')
    p = im.load()
    c = 0
    for y in range(255, 300, 2):
        for x in range(260, 1030, 4):
            r, gg, b = p[x, y]
            if r > 180 and 90 < gg < 200 and b < 100:
                c += 1
    return c


def shot(tag):
    return g.snapshot('pl_' + tag)


def main():
    os.environ['PAD_RATE'] = '2'
    os.environ['ID_WATCHDOG'] = '30'
    import glob
    for p in glob.glob(os.path.join(g.OUT, '*.ppm')):
        try: os.remove(p)
        except OSError: pass
    try: os.remove(g.PAD)
    except OSError: pass
    g.start_game()
    t0 = time.time()
    stage = 0
    last = 0.0
    tested = False
    prev = None
    while time.time() - t0 < 170 and not tested:
        time.sleep(1.0)
        f = g.snapshot('scan')
        if not f:
            continue
        try:
            kind, nb, _ = g.classify(f)
        except Exception:
            kind, nb = '?', 0
        bs = plate_score(f)
        box = box_score(f)
        print('[pl] t=%3d %-9s nb=%-7d plate=%-6d box=%d' %
              (time.time() - t0, kind, nb, bs, box), flush=True)
        if box > 40:
            # name-confirm box: LEFT selects YES, then CIRCLE confirms
            print('[pl] name confirm: LEFT + CIRCLE', flush=True)
            raw(LEFT, 120)
            time.sleep(1.5)
            raw(CIRCLE, 60)
            time.sleep(3.0)
            continue
        fin = finish_button(f)
        if fin > 80:
            # My Character Parts: the bottom bar is 髪型..装飾 then the green
            # 終了 button.  Walk RIGHT until the orange highlight reaches the
            # 終了 slot, then confirm.  (Pressing a fixed number of RIGHTs is
            # unreliable: the bar clamps, so extra presses change nothing.)
            im = Image.open(f).convert('RGB')
            pp = im.load()
            xs = [x for y in range(655, 700, 4) for x in range(60, 1200, 4)
                  if (lambda c: c[0] > 170 and 80 < c[1] < 180 and c[2] < 90)(pp[x, y])]
            xmax = max(xs) if xs else 0
            print('[pl] parts screen fin=%d highlight_x=%d' % (fin, xmax), flush=True)
            if xmax > 1020:
                raw(CIRCLE, 60)
                time.sleep(3.0)
            else:
                raw(0x0020, 30)
                time.sleep(0.5)
            continue
        if bs > 300 and nb < 900000 and redbar(f) and fin < 100:
            print('[pl] plate screen reached at t=%d' % (time.time() - t0), flush=True)
            base = shot('base')
            results = []
            for tag, mask, hold in (('circle80', CIRCLE, 80),
                                    ('circle200', CIRCLE, 200),
                                    ('start', START, 80),
                                    ('triangle', TRIANGLE, 80),
                                    ('cross', CROSS, 80)):
                raw(mask, hold)
                time.sleep(2.2)
                cur = shot(tag)
                d = diff(base, cur) if (base and cur) else -1
                results.append((tag, round(d, 2)))
                print('[pl]   %-9s diff=%.2f' % (tag, d), flush=True)
                if cur:
                    base = cur
            print('[pl] results: %s' % results, flush=True)
            tested = True
            break
        now = time.time()
        if kind == 'title':
            raw(START, 60)
            last = now
        elif kind == 'menu' and stage == 0:
            raw(UP, 60)
            time.sleep(1.0)
            raw(CIRCLE, 60)
            stage = 1
            last = now
        elif now - last > 1.6:
            raw(CIRCLE, 50)
            last = now
    import subprocess
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
    print('[pl] done', flush=True)


if __name__ == '__main__':
    main()
