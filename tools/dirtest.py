#!/usr/bin/env python3
"""4-minute direction test: reach the menu, press DOWN once, save before/after.

Frame dumping is the slow part of every other harness here: LD_FRAME_DUMP_EVERY=120
drops the title to ~15 fps, so reaching the menu costs 8-10 minutes. At 600 the
game runs near full speed and the menu arrives in ~3, which is what makes this
test cheap enough to run per hypothesis.
"""
import glob
import os
import subprocess
import sys
import time

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'outs', 'frames_dir')
PAD = os.path.join(ROOT, 'work', 'pad.txt')
DOWN, CIRCLE, START = 0x0040, 0x2000, 0x0008


def newest():
    fs = sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))
    return fs[-1] if fs else None


def metrics(path):
    for _ in range(2):
        try:
            im = Image.open(path); im.load(); im = im.convert('RGB')
            px = im.load(); w, h = im.size
            nb = sum(1 for y in range(0, h, 8) for x in range(0, w, 8)
                     if sum(px[x, y]) > 36) * 64
            # Red menu bar: a white frame also scores ~921600, so brightness
            # alone is not enough to recognise a menu.
            tr = tg = tb = n = 0
            for y in range(55, 105, 4):
                for x in range(0, w, 8):
                    r, g, b = px[x, y]
                    tr += r; tg += g; tb += b; n += 1
            tr //= n; tg //= n; tb //= n
            red = tr >= 50 and tr * 3 >= tg * 4 and tr * 3 >= tb * 4
            return nb if red else -2
        except Exception:
            time.sleep(0.3)
    return -1


def snap(name):
    p = newest()
    if not p:
        return
    for _ in range(2):
        try:
            im = Image.open(p); im.load()
            im.convert('RGB').save(os.path.join(ROOT, 'work', 'shots', name + '.png'))
            print('[dir] saved %s' % name, flush=True)
            return
        except Exception:
            time.sleep(0.3)
            p = newest()


def press(mask, hold=60):
    with open(PAD, 'w') as f:
        f.write('0x%04X %d\n' % (mask, hold))
    time.sleep(0.3)
    with open(PAD, 'w') as f:
        f.write('0x0000\n')


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, '*.ppm')):
        os.remove(f)
    with open(PAD, 'w') as f:
        f.write('0x0000\n')
    bat = os.path.join(os.environ.get('TEMP', '.'), 'dirtest.bat')
    with open(bat, 'w') as f:
        f.write('@echo off\ncd /d ' + ROOT + '\n')
        f.write('set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game') + '\n')
        f.write('set GCM_CTX_PUTGET=1\nset ID_LIVE_DRAW=1\n')
        f.write('set PAD_FILE=' + PAD + '\n')
        f.write('set LD_FRAME_DUMP=' + OUT + '\nset LD_FRAME_DUMP_EVERY=600\n')
        f.write('start /b "" "' + os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
                + '" work' + os.sep + 'eboot' + os.sep + 'EBOOT.elf > "'
                + os.path.join(ROOT, 'work', 'run_dir.log') + '" 2>&1\n')
    subprocess.run(['cmd', '/c', bat], check=False)

    t0 = time.time()
    shot = 0
    last_nb = None
    menu_seen = 0
    try:
        while time.time() - t0 < 420:
            time.sleep(4)
            p = newest()
            if not p:
                continue
            nb = metrics(p)
            if nb == -2:
                continue          # not a red-bar screen
            if nb < 0:
                continue
            if nb != last_nb:
                print('[dir] t=%ds nb=%d' % (time.time() - t0, nb), flush=True)
                last_nb = nb
            if 850000 < nb < 930000:
                print('[dir] menu up at t=%ds, probing' % (time.time() - t0), flush=True)
                snap('dir_before')
                press(DOWN); time.sleep(2.5); snap('dir_after_down')
                press(CIRCLE); time.sleep(2.5); snap('dir_after_circle')
                press(DOWN); time.sleep(0.3); press(CIRCLE); time.sleep(2.5); snap('dir_after_down_circle')
                break
            # Advance the intro/title: START at the title, then CIRCLE for menus.
            if 200000 < nb < 400000 or nb > 930000:
                press(CIRCLE)
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[dir] done')


if __name__ == '__main__':
    main()
