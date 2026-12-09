#!/usr/bin/env python3
"""throttle_probe.py -- which input actually accelerates the car?

Navigates into a race (blind: START, then ○ with direction nudges), then tries
each candidate throttle for a few seconds and saves a frame for every attempt.
The speedometer digit tells which one works.
"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
import glob


def snap(tag):
    """Fresh capture through the dump gate. newest_frame() alone returns a STALE
    file when the gate is closed, which silently invalidated a whole probe run."""
    try:
        open(g.GATE, 'w').close()
    except Exception:
        pass
    for f in glob.glob(os.path.join(g.OUT, 'frame_*.ppm')):
        try:
            os.remove(f)
        except Exception:
            pass
    deadline = time.time() + 8
    while time.time() < deadline:
        time.sleep(0.3)
        fs = sorted(glob.glob(os.path.join(g.OUT, 'frame_*.ppm')))
        if fs:
            time.sleep(0.5)                      # let the writer finish
            dst = os.path.join(g.ROOT, 'work', 'shots', 'thr_%s.ppm' % tag)
            try:
                shutil.copyfile(fs[-1], dst)
                return dst
            except Exception:
                pass
    return None

CANDS = [('L2', g.L2), ('R2', g.R2), ('CROSS', g.CROSS), ('CIRCLE', g.CIRCLE)]


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 260
    start_drive = int(sys.argv[2]) if len(sys.argv) > 2 else 150
    g.start_game()
    t0 = time.time()
    try:
        while time.time() - t0 < 40:
            g.press(g.START)
            time.sleep(3.0)
        n = 0
        while time.time() - t0 < start_drive:
            n += 1
            g.press(g.CIRCLE, hold_reports=25)
            time.sleep(0.5)
            if n % 4 == 0:
                g.press(g.LEFT if (n // 4) % 2 == 0 else g.RIGHT, hold_reports=120)
                time.sleep(0.6)
        print('[probe] trying throttle candidates', flush=True)
        for name, key in CANDS:
            g.press_hold(key, 600)
            time.sleep(4.0)
            snap(name)
            print('[probe]   tried %s' % name, flush=True)
            g.press(0, hold_reports=30)
            time.sleep(1.0)
        # let it run a bit with the last candidate to see the effect
        g.press_hold(g.CROSS, 6000)
        time.sleep(8.0)
        snap('after')
        print('[probe] done', flush=True)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)


if __name__ == '__main__':
    main()
