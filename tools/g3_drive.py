#!/usr/bin/env python3
"""G3 反应式驱动器：看画面 -> 判断在哪一屏 -> 写按键 -> 再看。

为什么不能用墙钟排按键：片头黑段长度随机器负载浮动（实测 891 帧 / 5000+ 帧），
固定时间表会整段落空（第六十八轮：8 连按全落在黑里）。

为什么不能用整屏 nonblack 当判据：标题和菜单都约 72 万像素，
第六十九轮实测驱动器在两种状态下都只会按 CROSS，结果回到 attract 循环。
所以这里用**局部颜色**：菜单顶栏是红色横条，标题顶部是夜景（暗），
免责声明是黑底白字（nonblack 很小）。

用法：
    python tools/g3_drive.py [--seconds 480]
"""
import argparse
import glob
import os
import subprocess
import sys
import time

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'outs', 'frames_drive')
PAD = os.path.join(ROOT, 'work', 'pad.txt')
LOG = os.path.join(ROOT, 'work', 'run_drive.log')

START, CROSS, CIRCLE, DOWN = 0x0008, 0x4000, 0x2000, 0x0040


def newest_frame():
    fs = sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))
    return fs[-1] if fs else None


def classify(path):
    """-> (kind, nonblack, top_rgb). kind in {black, disclaimer, menu, title}."""
    im = Image.open(path).convert('RGB')
    px = im.load()
    w, h = im.size
    nb = 0
    for y in range(0, h, 8):
        for x in range(0, w, 8):
            r, g, b = px[x, y]
            if r > 12 or g > 12 or b > 12:
                nb += 1
    nb *= 64
    # Title-screen test: the logo is a large saturated YELLOW mass around
    # (250..950, 200..430). Mid-movie frames are dark or white and never have
    # thousands of saturated-yellow pixels, which is what made the earlier
    # classifier spam START during the movie.
    yellow = 0
    for y in range(200, 430, 6):
        for x in range(250, 950, 6):
            r, g, b = px[x, y]
            if r > 170 and g > 140 and b < 110:
                yellow += 1
    tr = tg = tb = n = 0
    for y in range(55, 105, 4):   # the red title bar sits at y~60..100, not at the very top
        for x in range(0, w, 8):
            r, g, b = px[x, y]
            tr += r
            tg += g
            tb += b
            n += 1
    tr //= n
    tg //= n
    tb //= n
    # The RED TOP BAR must be tested BEFORE the yellow logo: the menu's gold
    # "新規作成" box and white text also pass the yellow test, so testing yellow
    # first labelled the menu as the title and the driver pressed START there
    # forever (measured: 30960 frames, nonblack=921600, still "title").
    if nb > 200000 and tr >= 50 and tr * 3 >= tg * 4 and tr * 3 >= tb * 4:
        kind = 'menu'
        return kind, nb, (tr // max(n, 1), tg // max(n, 1), tb // max(n, 1))
    if yellow > 300 and nb > 300000:
        kind = 'title'
        return kind, nb, (tr // max(n, 1), tg // max(n, 1), tb // max(n, 1))
    if nb < 2000:
        kind = 'black'
    elif nb < 200000:
        kind = 'disclaimer'
    else:
        kind = 'title'
    return kind, nb, (tr, tg, tb)


def press_hold(mask):
    """Hold the mask for a long, explicit number of guest reports."""
    with open(PAD, 'w') as f:
        f.write('0x%04X 4000\n' % mask)


def press(mask):
    with open(PAD, 'w') as f:
        f.write('0x%04X\n' % mask)


def start_game():
    bat = os.path.join(os.environ.get('TEMP', '.'), 'g3drive.bat')
    exe = os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
    lines = [
        '@echo off',
        'cd /d ' + ROOT,
        'set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game'),
        'set GCM_CTX_PUTGET=1',
        'set ID_LIVE_DRAW=1',
        'set PAD_FILE=' + PAD,
        'set LD_FRAME_DUMP=' + OUT,
        'set LD_FRAME_DUMP_EVERY=120',
        'start /b "" "' + exe + '" work' + os.sep + 'eboot' + os.sep + 'EBOOT.elf'
        ' > "' + LOG + '" 2>&1',
    ]
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    subprocess.run(['cmd', '/c', bat], check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=int, default=480)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, '*.ppm')):
        os.remove(f)
    if os.path.exists(PAD):
        os.remove(PAD)

    start_game()
    t0 = time.time()
    last_kind = None
    t_print = time.time()
    cross_n = 0
    try:
        while time.time() - t0 < args.seconds:
            time.sleep(4)
            f = newest_frame()
            if not f:
                continue
            # Keep only the newest few: at EVERY=8 a long run would otherwise
            # leave tens of thousands of 2.7 MB PPMs behind.
            for old in sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))[:-3]:
                try:
                    os.remove(old)
                except OSError:
                    pass
            try:
                kind, nb, top = classify(f)
            except Exception:
                continue
            # Print on change AND every 15 s: a title that never changes kind
            # looks identical to a hang when only changes are printed, which cost
            # one round of not knowing whether the screen was frozen.
            if kind != last_kind or (time.time() - t_print) >= 15:
                print('[drive] t=%3ds %-10s nonblack=%-7d top=%s'
                      % (time.time() - t0, kind, nb, top), flush=True)
                last_kind = kind
                t_print = time.time()
            if kind == 'title':
                # HOLD rather than tap: run speed varies so much between runs
                # (frame 16200 vs 30112 at the same wall clock) that a timed tap
                # lands before the title as often as after it. "4000" guest
                # reports is roughly 9 s of continuous hold, and PAD_FILE re-reads
                # the file every poll, so rewriting it keeps the button down.
                press_hold(START)
            elif kind == 'menu':
                # CROSS only: "新規作成" is already highlighted, and a DOWN here
                # would move the cursor onto "ロード" and load a non-existent slot.
                # CIRCLE, not CROSS: the on-screen hint reads "○ 決定 / ✕ 戻る",
                # i.e. the Japanese convention where CIRCLE confirms and CROSS
                # backs out. Pressing CROSS on this menu opened "return to the
                # title screen?" and cancelled every choice -- which is exactly
                # what the recorder saw for the last thirty rounds.
                cross_n += 1
                press(CIRCLE)
            # disclaimer: press NOTHING. Round 79 sat on it for 400+ s while the
            # driver pressed CROSS every 4 s -- it looks like "press any key
            # restarts the timer", so waiting it out is the only safe action.
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[drive] done')


if __name__ == '__main__':
    main()
