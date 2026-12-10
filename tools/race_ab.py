#!/usr/bin/env python3
"""race_ab.py -- in-race A/B using LD_SURF_DUMP as the capture path.

PrintWindow returns corrupted frames for most race captures and the flip dumper
stops entirely during a race, which made every in-race experiment unreliable.
LD_SURF_DUMP does fire during a race: touching its gate dumps every live surface
once, and surface 01 (0xA50000) is the clean presented 1280x720 frame.
"""
import glob
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

SURF = os.path.join(g.ROOT, 'work', 'outs', 'surf')
GATE = os.path.join(g.ROOT, 'work', 'surfgate')


def race_shot(tag):
    try:
        open(GATE, 'w').close()
    except Exception:
        return None
    time.sleep(0.6)
    try:
        os.remove(GATE)
    except OSError:
        pass
    fs = [f for f in glob.glob(os.path.join(SURF, '*surf_01_00A50000_1280x720.ppm'))]
    if not fs:
        fs = glob.glob(os.path.join(SURF, '*_1280x720.ppm'))
    if not fs:
        return None
    fs.sort(key=lambda p: int(re.search(r'f(\d+)_', p).group(1)) if re.search(r'f(\d+)_', p) else 0)
    dst = os.path.join(g.SHOTS, 'race_%s.png' % tag)
    try:
        Image.open(fs[-1]).convert('RGB').save(dst)
    except Exception:
        return None
    return dst


def speed_crop(path, tag):
    try:
        im = Image.open(path)
        im.crop((880, 500, 1210, 700)).save(os.path.join(g.SHOTS, 'spd_%s.png' % tag))
        return True
    except Exception:
        return False


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 320
    os.makedirs(SURF, exist_ok=True)
    for f in glob.glob(os.path.join(SURF, '*.ppm')):
        os.remove(f)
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
            print('[rab] never reached a race', flush=True)
            return
        print('[rab] in a race; A/B with surface captures', flush=True)
        # One phase per candidate input, 4.5 s each: with surface captures the
        # speedometer digits are finally trustworthy, so this list settles the
        # throttle question in a single race.
        phases = [('O', g.CIRCLE), ('X', g.CROSS), ('SQ', g.SQUARE), ('TRI', g.TRIANGLE),
                  ('L1', g.L1), ('R1', g.R1), ('L2', g.L2), ('R2', g.R2)]
        for cycle in range(1):
            for phase, mask in phases:
                g.pad(mask, 900, (128, 128), settle=0.0, release=False)
                time.sleep(4.5)
                p = race_shot('%s%d' % (phase, cycle))
                if p and speed_crop(p, '%s%d' % (phase, cycle)):
                    print('[rab]   %s%d captured' % (phase, cycle), flush=True)
                else:
                    print('[rab]   %s%d capture failed' % (phase, cycle), flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[rab] done', flush=True)


if __name__ == '__main__':
    main()
