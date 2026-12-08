#!/usr/bin/env python3
"""在「角色名输入」界面上逐个试按键，看哪个能让画面变化。

为什么需要它：驱动器能稳定走到名字界面（两轮都到过），但从那里往后不知道该按什么
—— 试过 CIRCLE/RIGHT/DOWN 都不动。与其继续猜，不如把候选按键一个个按一遍，
每次重读一帧比较。

稳健性：PPM 可能在写入中途被读到（之前的临时脚本就因此崩过一次），
所以所有图像读取都包在 try/except 里并重试。
"""
import glob
import os
import subprocess
import sys
import time

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive          # 分类器只保留一份：g3_drive.classify()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'outs', 'frames_probe')
PAD = os.path.join(ROOT, 'work', 'pad.txt')
LOG = os.path.join(ROOT, 'work', 'run_probe.log')

START, SELECT = 0x0008, 0x0001
UP, RIGHT, DOWN, LEFT = 0x0010, 0x0020, 0x0040, 0x0080
L1, L2, R1, R2 = 0x0400, 0x0100, 0x0800, 0x0200
TRIANGLE, CIRCLE, CROSS, SQUARE = 0x1000, 0x2000, 0x4000, 0x8000


RUN_START = time.time()


def newest():
    fs = sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))
    # Only frames written by THIS run: a leftover PPM from a previous run made
    # the first probe announce "name entry at t=8s" and press keys into the boot.
    fs = [f for f in fs if os.path.getmtime(f) >= RUN_START]
    return fs[-1] if fs else None


def summary(path):
    for _ in range(2):
        try:
            im = Image.open(path)
            im.load()
            im = im.convert('RGB')
            px = im.load()
            w, h = im.size
            nb = 0
            for y in range(0, h, 8):
                for x in range(0, w, 8):
                    r, g, b = px[x, y]
                    if r > 12 or g > 12 or b > 12:
                        nb += 1
            nb *= 64
            slots = 0
            for y in range(355, 465, 3):
                for x in range(200, 1080, 6):
                    r, g, b = px[x, y]
                    if r > 150 and g > 150 and b > 150:
                        slots += 1
            tr = tg = tb = n = 0
            for y in range(55, 105, 4):
                for x in range(0, w, 8):
                    r, g, b = px[x, y]
                    tr += r
                    tg += g
                    tb += b
                    n += 1
            return nb, slots, (tr // n, tg // n, tb // n)
        except Exception:
            time.sleep(0.5)
    return -1, -1, (0, 0, 0)


def classify(nb, slots, top=(0, 0, 0)):
    red = top[0] >= 50 and top[0] * 3 >= top[1] * 4 and top[0] * 3 >= top[2] * 4
    # 名字输入界面有红顶栏 + 六个字符格；白色 logo 屏也有大片亮像素但没有红顶栏，
    # 之前没有这一条，probe 在 t=12s 把 SEGA logo 误判成了名字界面。
    if red and slots > 200 and nb > 500000:
        return 'nameentry'
    if nb < 2000:
        return 'black'
    if nb < 200000:
        return 'disclaimer'
    return 'other'


def press(mask):
    with open(PAD, 'w') as f:
        f.write('0x%04X\n' % mask)
    time.sleep(0.35)
    with open(PAD, 'w') as f:
        f.write('0x0000\n')


def start_game():
    os.makedirs(OUT, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, '*.ppm')):
        os.remove(f)
    with open(PAD, 'w') as f:
        f.write('0x0000\n')
    bat = os.path.join(os.environ.get('TEMP', '.'), 'probe.bat')
    with open(bat, 'w') as f:
        f.write('@echo off\n')
        f.write('cd /d ' + ROOT + '\n')
        f.write('set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game') + '\n')
        f.write('set GCM_CTX_PUTGET=1\nset ID_LIVE_DRAW=1\n')
        f.write('set PAD_FILE=' + PAD + '\n')
        f.write('set LD_FRAME_DUMP=' + OUT + '\n')
        f.write('set LD_FRAME_DUMP_EVERY=120\n')
        f.write('start /b "" "' + os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
                + '" work' + os.sep + 'eboot' + os.sep + 'EBOOT.elf > "' + LOG + '" 2>&1\n')
    subprocess.run(['cmd', '/c', bat], check=False)


def main():
    secs = 420
    if '--seconds' in sys.argv:
        secs = int(sys.argv[sys.argv.index('--seconds') + 1])
    start_game()
    t0 = time.time()
    reached = False
    confirm = 0
    while time.time() - t0 < secs:
        time.sleep(4)
        p = newest()
        if not p:
            continue
        nb, slots, top = summary(p)
        if nb < 0:
            continue
        # 用驱动器那份已经调好的判据（红顶栏 / 黄 logo / 六格）
        try:
            kind, nb2, top2 = g3_drive.classify(p)
        except Exception:
            continue
        nb, top = nb2, top2
        if kind != 'nameentry':
            confirm = 0
        if kind == 'nameentry':
            confirm += 1
        if kind == 'nameentry' and confirm < 2:
            continue
        if kind == 'nameentry':
            print('[probe] name entry at t=%ds nb=%d slots=%d'
                  % (time.time() - t0, nb, slots), flush=True)
            reached = True
            break
        if kind == 'title':
            press(START)          # 标题要 START（驱动器也是这样过了这一关）
        elif kind == 'menu':
            press(CIRCLE)         # 菜单 ○ = 決定
    if not reached:
        print('[probe] never reached name entry in %ds' % secs, flush=True)
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        return

    for name, mask in [('CIRCLE', CIRCLE), ('START', START), ('SQUARE', SQUARE),
                       ('TRIANGLE', TRIANGLE), ('SELECT', SELECT), ('L1', L1),
                       ('RIGHT', RIGHT), ('DOWN', DOWN)]:
        press(mask)
        time.sleep(3)
        p = newest()
        nb, slots, top = summary(p) if p else (-1, -1, (0,0,0))
        print('[probe] after %-9s nb=%-7d slots=%-5d kind=%s'
              % (name, nb, slots, classify(nb, slots, top)), flush=True)
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                   capture_output=True, check=False)


if __name__ == '__main__':
    main()
