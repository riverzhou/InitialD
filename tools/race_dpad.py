#!/usr/bin/env python3
"""race_dpad.py -- in a real race, does the D-PAD steer the car?

The YES/NO box already moves with the D-pad after the cellPad mirror fix, so the
remaining question is the car.  This reaches a race through the save (deterministic
timing chain measured by hand) and then holds the accelerator (○) with:

    centre  "0x2000 300"        (no stick fields -> mirror has no direction)
    left    "0x2080 300"        (CIRCLE + D-pad LEFT -> mirror sets lx=0)
    right   "0x2020 300"        (CIRCLE + D-pad RIGHT -> mirror sets lx=255)

No stick fields on purpose: an explicit lx/ly overrides the mirror.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

CIRCLE = 0x2000
LEFT = 0x0080
RIGHT = 0x0020
START = 0x0008
CROSS = 0x4000
DOWN = 0x0040


def raw(text):
    with open(g.PAD, 'w') as f:
        f.write(text + '\n')


def latest_png(tag):
    for _ in range(8):
        time.sleep(0.5)
        fs = g.glob.glob(os.path.join(g.OUT, 'frame_*.ppm'))
        if not fs:
            continue
        fs.sort(key=os.path.getmtime)
        try:
            im = Image.open(fs[-1]).convert('RGB')
        except Exception:
            continue
        im.save(os.path.join(g.SHOTS, 'rd_%s.png' % tag))
        im.crop((60, 400, 360, 700)).save(os.path.join(g.SHOTS, 'rd_nav_%s.png' % tag))
        print('[rd] %-7s %s' % (tag, os.path.basename(fs[-1])), flush=True)
        return True
    print('[rd] %-7s no frame' % tag, flush=True)
    return False


def main():
    import glob
    for p in glob.glob(os.path.join(g.OUT, '*.ppm')):
        try: os.remove(p)
        except OSError: pass
    try: os.remove(g.PAD)
    except OSError: pass
    g.start_game()
    t0 = time.time()
    # 1. title -> START
    while time.time() - t0 < 70:
        time.sleep(1.0)
        f = g.snapshot('a')
        if not f:
            continue
        try:
            kind, nb, _ = g.classify(f)
        except Exception:
            continue
        print('[rd] t=%3d %s' % (time.time() - t0, kind), flush=True)
        if kind == 'title':
            raw('0x0008 40')
            break
    time.sleep(2.0)
    # 2. menu -> ○ (default is ロード when the save is present)
    raw('0x2000 40')
    time.sleep(3.0)
    # 3. if that opened 新規作成, back out and pick the second item
    f = g.snapshot('b')
    try:
        kind, _, _ = g.classify(f)
    except Exception:
        kind = '?'
    print('[rd] after menu ○: %s' % kind, flush=True)
    if kind in ('nameentry', 'other'):
        raw('0x4000 40')            # ✕ back
        time.sleep(2.0)
        raw('0x0040 40')            # DOWN -> ロード
        time.sleep(1.0)
        raw('0x2000 40')            # ○
        time.sleep(3.0)
    # 4. load list -> ○
    raw('0x2000 40')
    time.sleep(5.0)
    # 5. game modes -> ○ (公道最速伝説 is the first entry)
    raw('0x2000 40')
    time.sleep(10.0)
    # 6. story cutscene -> START to skip
    for _ in range(4):
        raw('0x0008 40')
        time.sleep(2.0)
    time.sleep(8.0)
    latest_png('start')
    # 7. accelerator + D-pad steering
    for tag, text in (('centre', '0x2000 300'),
                      ('left', '0x2080 300'),
                      ('right', '0x2020 300')):
        raw(text)
        time.sleep(4.0)
        latest_png(tag)
    raw('0x0000 40')
    import subprocess
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
    print('[rd] done', flush=True)


if __name__ == '__main__':
    main()
