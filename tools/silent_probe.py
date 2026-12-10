#!/usr/bin/env python3
"""silent_probe.py -- enter a race, then send NO input at all for 30 s.

If the car does not move and the battle still ends in RETIRE, the battle we reach
is scripted (story mode), not player-controlled -- which would explain why no
button, D-pad direction or stick deflection has ever moved the car.

Frames come from the in-game dumper (clean 1280x720 PPMs); the window capture is
only used for the navigation decisions, where its occasional corruption does not
matter because a bad frame is simply retried.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


def idx(path):
    return int(os.path.basename(path).split('_')[1].split('.')[0])


def speed_crop(path):
    im = Image.open(path).convert('RGB')
    px = im.load()
    adv = sum(1 for y in range(30, 75, 2) for x in range(950, 1270, 4)
              if px[x, y][0] > 140 and 30 < px[x, y][1] < 120 and px[x, y][2] < 80)
    return adv, im


def grab(tag, tries=5):
    for k in range(tries):
        f = g.snapshot('%s_%d' % (tag, k))
        if f:
            try:
                Image.open(f).convert('RGB').load()
                return f
            except Exception:
                pass
        time.sleep(0.3)
    return None


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    os.makedirs(g.OUT, exist_ok=True)
    g.start_game()
    t0 = time.time()
    in_race = False
    nav = [0]
    try:
        while time.time() - t0 < secs and not in_race:
            time.sleep(1.0)
            f = grab('n')
            if not f:
                continue
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                continue
            if kind != 'race':
                print('[sil] t=%3d %s' % (time.time() - t0, kind), flush=True)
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
            print('[sil] never reached a race', flush=True)
            return
        print('[sil] in a race; sending NOTHING for 30 s', flush=True)
        g.pad(0, 1, (128, 128), settle=0.0)     # neutral, then silence
        # The in-game dumper produces nothing during a race (it stops when the
        # race display path takes over), so sample the window instead.
        for k in range(6):
            time.sleep(5.0)
            f = g.snapshot('sil%d' % k)
            if not f:
                print('[sil]   sample %d: no clean capture' % k, flush=True)
                continue
            im = Image.open(f)
            im.crop((880, 500, 1210, 700)).save(os.path.join(g.SHOTS, 'sil_%d.png' % k))
            px = im.load()
            adv = sum(1 for y in range(30, 75, 2) for x in range(950, 1270, 4)
                      if px[x, y][0] > 140 and 30 < px[x, y][1] < 120 and px[x, y][2] < 80)
            print('[sil]   sample %d adv=%d' % (k, adv), flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[sil] done', flush=True)


if __name__ == '__main__':
    main()
