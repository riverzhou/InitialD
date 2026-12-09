#!/usr/bin/env python3
"""G3 反应式驱动器：看画面 -> 判断在哪一屏 -> 写按键 -> 再看。

已经确立的事实（见 docs/FINDINGS.md 第 78/80 轮，不要再推翻）：

* **○ 決定 / ✕ 戻る** —— 本作是日式键位。CIRCLE(0x2000) 确认，CROSS(0x4000) 返回。
  第 68~80 轮一直按 CROSS，等于一直在按「返回」。
* 标题 -> 菜单要**短按 START**；按住 START 只会暂停 attract。
* 按键要生效，`CellPadData.len` 必须非零（第 78 轮修的就是这个）。
* 判据：红条在 y≈60..100；标题是黄色 logo；免责声明 nonblack 很小。

用法：
    python tools/g3_drive.py [--seconds 520]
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
GATE = os.path.join(ROOT, 'work', 'dumpgate')

START = 0x0008
CIRCLE = 0x2000
CROSS = 0x4000
DOWN = 0x0040
UP = 0x0010
LEFT = 0x0080
RIGHT = 0x0020
SELECT = 0x0001
L3 = 0x0002
R3 = 0x0004
SQUARE = 0x8000
TRIANGLE = 0x1000
L1 = 0x0400
R1 = 0x0800
L2 = 0x0100
R2 = 0x0200


def newest_frame():
    fs = sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))
    return fs[-1] if fs else None


def classify(path):
    """-> (kind, nonblack, top_rgb). kind in {black, disclaimer, title, menu, nameentry}."""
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

    # 名字输入界面的六个字符格：y≈355..465 有一圈亮边框，而菜单同一区域是纯深蓝。
    slots = 0
    for y in range(355, 465, 3):
        for x in range(200, 1080, 6):
            r, g, b = px[x, y]
            if r > 150 and g > 150 and b > 150:
                slots += 1

    # 标题的黄色 logo
    yellow = 0
    for y in range(200, 430, 6):
        for x in range(250, 950, 6):
            r, g, b = px[x, y]
            if r > 170 and g > 140 and b < 110:
                yellow += 1

    # 红顶栏（y≈60..100）
    tr = tg = tb = n = 0
    for y in range(55, 105, 4):
        for x in range(0, w, 8):
            r, g, b = px[x, y]
            tr += r
            tg += g
            tb += b
            n += 1
    tr //= n
    tg //= n
    tb //= n
    top = (tr, tg, tb)

    redbar = nb > 200000 and tr >= 50 and tr * 3 >= tg * 4 and tr * 3 >= tb * 4
    # 名字输入必须比 menu 先判：它也有红顶栏。
    if redbar and slots > 200:
        # The YES/NO confirmation sits on the same screen but darkens everything
        # behind it: its nonblack count is ~886k against the plain entry's ~915k.
        if 870000 <= nb <= 895000:
            return 'confirm', nb, top
        return 'nameentry', nb, top
    if redbar:
        return 'menu', nb, top
    if yellow > 300 and nb > 300000:
        return 'title', nb, top
    if nb < 2000:
        return 'black', nb, top
    if nb < 200000:
        return 'disclaimer', nb, top
    return 'other', nb, top


def press_hold(mask, hold_reports=2000):
    """Hold a mask for a long, explicit number of guest reports (no release)."""
    with open(PAD, 'w') as f:
        f.write('0x%04X %d\n' % (mask, hold_reports))


def press(mask, hold_reports=40, release=True):
    """一次干净的短按：写掩码 -> 让游戏采到 -> 写 0 制造抬起边沿。

    `len` 的坑（第 78 轮）已经修好，短按现在真的能生效；按住会让菜单一直
    处于「按下」状态，反而没有第二次边沿。
    """
    with open(PAD, 'w') as f:
        f.write('0x%04X %d\n' % (mask, hold_reports))
        time.sleep(0.35)
        with open(PAD, 'w') as f:
            f.write('0x0000\n')


def start_game():
    bat = os.path.join(os.environ.get('TEMP', '.'), 'g3drive.bat')
    exe = os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
    lines = [
        '@echo off',
        'cd /d ' + ROOT,
        'set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game_jp'),
        'set GCM_CTX_PUTGET=1',
        'set ID_LIVE_DRAW=1',
        'set PAD_FILE=' + PAD,
        'set "ID_KB_TYPE=ID"',
        # The OSK is our native Win32 window: a PAD_FILE press cannot confirm it,
        # so ask it to confirm itself after the name is seeded. Without this the
        # dialog reports LOADED (0x502) and never FINISHED (0x503), and the game
        # sits on the name-entry screen for ever (measured, round 128).
        'set PS3_OSK_SEED=ID',
        'set OSK_AUTO_CONFIRM_MS=2500',
        'set ID_WATCHDOG=25',
        'set PS3_HLE_TOP=20',
        'set ID_WATCHDOG=15',
        'set PAD_DBG=1',
        'set PAD_RATE=2',
        
        # Left stick hard LEFT. The character grid may be driven by the stick
        # rather than the D-pad: on the name screen the D-pad and CIRCLE do
        # nothing while CROSS works, and with no host pad the sticks sit at
        # centre (docs/FINDINGS.md round 89).
        'set PAD_STICK=0,128,128,128',
        'set ID_FLASHCOUNT=1',          # 名字输入走 USB 键盘（见 FINDINGS 82）
        'set LD_FRAME_DUMP=' + OUT,
        # 120: every dump allocates a fresh readback resource and waits on a
        # fence, so 8 put the game at 2.6 fps (round 79). 120 keeps ~58 fps.
        'set LD_FRAME_DUMP_EVERY=120',
        'set LD_FRAME_DUMP_GATE=' + GATE,
        'start /b "" "' + exe + '" work' + os.sep + 'eboot_jp' + os.sep + 'EBOOT.elf'
        ' > "' + LOG + '" 2>&1',
    ]
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    subprocess.run(['cmd', '/c', bat], check=False)


CONFIRM_UP_DONE = [0]
CONFIRM_TRY = [0]
MENU_TEST = [0]
CTRL_CIRCLE = [0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=int, default=520)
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
    name_step = 0
    gate_open_at = 0.0
    n_menu_press = 0
    try:
        while time.time() - t0 < args.seconds:
            time.sleep(3)
            f = newest_frame()
            if not f:
                continue
            for old in sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))[:-3]:
                try:
                    os.remove(old)
                except OSError:
                    pass
            try:
                kind, nb, top = classify(f)
            except Exception:
                continue
            if kind != last_kind or (time.time() - t_print) >= 15:
                print('[drive] t=%3ds %-10s nonblack=%-7d top=%s'
                      % (time.time() - t0, kind, nb, top), flush=True)
                last_kind = kind
                t_print = time.time()

            if kind == 'title':
                press(START)
            elif kind == 'menu':
                # Does LEFT/RIGHT move the 新規作成／ロード highlight? (It is a
                # horizontal menu.) UP/DOWN already measured as working there;
                # if LEFT/RIGHT do nothing while DOWN does, the direction bits
                # are being packed wrong -- and that alone explains why the
                # YES/NO box never leaves NO.
                from PIL import Image, ImageChops
                import shutil
                stage = MENU_TEST[0]
                keys = [LEFT, RIGHT]
                if stage < len(keys):
                    MENU_TEST[0] = stage + 1
                    shutil.copyfile(f, os.path.join(ROOT, 'work', 'shots', 'mv_a.ppm'))
                    press(keys[stage], hold_reports=300)
                    time.sleep(2.0)
                    g2 = newest_frame()
                    if g2:
                        shutil.copyfile(g2, os.path.join(ROOT, 'work', 'shots', 'mv_b.ppm'))
                        try:
                            a = Image.open(os.path.join(ROOT, 'work', 'shots', 'mv_a.ppm')).convert('RGB')
                            b = Image.open(os.path.join(ROOT, 'work', 'shots', 'mv_b.ppm')).convert('RGB')
                            d = ImageChops.difference(a, b)
                            n = sum(1 for y in range(0, 720, 2) for x in range(0, 1280, 2)
                                    if sum(d.getpixel((x, y))) > 12)
                            print('[drive]   menu %s changed=%d'
                                  % ('LEFT' if stage == 0 else 'RIGHT', n), flush=True)
                        except Exception as e:
                            print('[drive]   menu diff failed:', e, flush=True)
                else:
                    print('[drive]   menu: pressing CIRCLE', flush=True)
                    press(CIRCLE)
                time.sleep(1.0)
            elif kind == 'confirm':
                # MEASURED: this box moves on the ANALOG STICK, not the d-pad.
                # A stick sweep flipped the highlight to YES (luma YES 107.7 vs
                # NO 58.1). PAD_STICK holds LS hard left; if that is the YES
                # side, one CIRCLE should confirm.
                try:
                    im = Image.open(f).convert('L')
                    yes = im.crop((350, 320, 600, 400))
                    no = im.crop((720, 320, 900, 400))
                    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
                    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
                    hi = 'YES' if my > mn else 'NO'
                    step = '?'
                    try:
                        with open(LOG, 'rb') as lf:
                            lf.seek(0, 2)
                            lf.seek(max(0, lf.tell() - 4000))
                            tail = lf.read().decode('utf-8', 'replace')
                        for ln in tail.splitlines():
                            if '[PADSWEEP] step' in ln:
                                step = ln.split('step', 1)[1].strip()[:34]
                    except Exception:
                        pass
                    print('[drive]   t=%3ds confirm luma YES=%.1f NO=%.1f -> %s sweep=%s'
                          % (time.time()-t0, my, mn, hi, step), flush=True)
                    if hi == 'YES' and CTRL_CIRCLE[0] == 0:
                        CTRL_CIRCLE[0] = 1
                        print('[drive]   confirm: highlight on YES, pressing CIRCLE', flush=True)
                        press(CIRCLE, hold_reports=120)
                        time.sleep(2.0)
                        continue
                except Exception as e:
                    print('[drive]   confirm luma failed:', e, flush=True)
                time.sleep(1.0)
            elif kind == 'nameentry':
                # 名字由 ID_KB_TYPE 打进 USB 键盘缓冲；这里只要按 ○（次へ）。
                name_step += 1
                # LONG hold this time: 2000 guest reports is ~3.7 s at the pad's
                # ~540 polls/s, so a widget layer polling at 60 Hz cannot miss
                # the edge the way it can with a 40-report tap.
                # ✕ 退回菜单已经证明这一屏**会响应输入**（实测 t=448s menu），
                # 所以 ○ 的「次へ」是被"名字为空"拒绝的。剩下的问题是把焦点
                # 移到字符格上再按 ○（默认焦点可能在"次へ"按钮上）。
                # 序列：↑ 把焦点移到字符行 -> ○ 打开输入 -> 再 ○ 确认。
                press(CIRCLE)
                name_step += 1
                if name_step % 7 == 1:
                    print('[drive]   name entry: cycle %d' % name_step, flush=True)
                continue
                if name_step % 5 == 1:
                    print('[drive]   name entry: pressed CIRCLE x%d' % name_step,
                          flush=True)
            elif kind == 'other':
                # 未知画面（可能是选车/赛道）：○ 是通用的「決定」。
                press(CIRCLE)
            # black / disclaimer: 什么都不按（按了会把它们重新计时）
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[drive] done')


if __name__ == '__main__':
    main()
