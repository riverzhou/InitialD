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

    # 比赛 HUD：右下转速表/速度数字是亮白，左上 TIME LEFT 是橙红条。
    spd = 0
    for y in range(580, 690, 4):
        for x in range(930, 1150, 4):
            r, g, b = px[x, y]
            if r > 150 and g > 150 and b > 150:
                spd += 1
    # ロード列表：右侧有一条竖直滚动条（x≈1124..1132），菜单没有。
    sb = 0
    for y in range(200, 640, 4):
        r, g, b = px[1126, y]
        if r > 110 and g > 110 and b > 110:
            sb += 1
    redbar = nb > 200000 and tr >= 50 and tr * 3 >= tg * 4 and tr * 3 >= tb * 4
    # 具体界面判定（都要求先满足各自的结构特征，避免开机白屏/标题误判）：
    #   ロード列表 = 红顶栏 + 右侧竖直滚动条
    #   比赛       = 无红顶栏 + 右下转速表亮 + 非黑像素量落在 HUD 区间 + 无黄色 logo
    if redbar and sb > 40:
        return 'loadlist', nb, top
    # 比赛 HUD 的右上角有一条橙色 ADVANTAGE 条（纯色、高饱和）。灰色剧情讲解页
    # 也会让"转速表白像素"命中，所以必须再要这一条，否则会误判（用户已指出一次）。
    adv = 0
    for y in range(30, 75, 2):
        for x in range(950, 1270, 4):
            r, g, b = px[x, y]
            if r > 140 and 30 < g < 110 and b < 70:
                adv += 1
    # Time Attack has no orange ADVANTAGE bar; it has green RECORDS/DIFFERENTIAL
    # bars on the right. Either HUD counts as a race.
    grn = 0
    for y in range(40, 120, 3):
        for x in range(950, 1270, 4):
            r, g, b = px[x, y]
            if r < 110 and g > 130 and b < 110:
                grn += 1
    # 比赛画面左下角有导航图（白色路线）；结算页(RESULTS)没有。
    nav = 0
    for y in range(480, 660, 4):
        for x in range(60, 340, 4):
            r, g, b = px[x, y]
            if r > 150 and g > 150 and b > 150:
                nav += 1
    if (not redbar) and spd > 80 and (adv > 60 or grn > 40) and yellow < 150:
        return ('race' if nav > 40 else 'results'), nb, top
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
LONGHOLD = [0]
RACE = [0]
ACCEL = [0]
RACE_N = [0]
SURVEY = [0]
LOADTEST = [0]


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
    blind = os.environ.get('DRIVE_BLIND')
    try:
        if blind:
            # No screen classification at all: hold ○ (confirm/accelerate --
            # safe on every screen this title shows) and pulse LEFT/RIGHT so the
            # car steers whenever a race is up. Classification proved too brittle
            # (it failed on every known race frame), so remove it from the loop.
            print('[drive] blind mode: START early, then drive when the race loads', flush=True)
            # Two facts from the frames: ○ does NOT accelerate (a whole race
            # went by at 1 km/h with ○ held), and the race is only entered after
            # the 新規作成/ロード flow. The game's own log tells us the moment the
            # race loads -- it opens COURSE_DATA.ini -- so the throttle can start
            # exactly then instead of being guessed from screenshots.
            while time.time() - t0 < 40:
                press(START)
                time.sleep(3.0)
            raced = False
            n = 0
            while time.time() - t0 < args.seconds:
                n += 1
                if not raced:
                    press(CIRCLE, hold_reports=25)
                    time.sleep(0.5)
                    try:
                        with open(LOG, 'r', errors='replace') as lf:
                            tail = lf.read()[-20000:]
                        if 'COURSE_DATA.ini' in tail:
                            raced = True
                            print('[drive]   race loading detected -> throttle', flush=True)
                    except Exception:
                        pass
                    if n % 4 == 0:
                        press(LEFT if (n // 4) % 2 == 0 else RIGHT, hold_reports=120)
                        time.sleep(0.6)
                else:
                    # Throttle candidates that need ANALOG pressure: L2/R2 are
                    # the pedals in this series. PAD_PRESS_FILL=1 makes the
                    # pressure words non-zero (an A/B earlier proved the game
                    # reads them), so hold one pedal for 3 s, then the other.
                    key = L2 if (n // 6) % 2 == 0 else R2
                    press_hold(key, 300)
                    time.sleep(0.4)
                    if n % 2 == 0:
                        press(LEFT, hold_reports=100)
                        time.sleep(0.3)
                        press(key, hold_reports=300)
                        time.sleep(0.3)
                if n % 3 == 0:
                    import shutil
                    g7 = newest_frame()
                    if g7:
                        try:
                            shutil.copyfile(g7, os.path.join(ROOT, 'work', 'shots', 'bl_%02d.ppm' % (n // 3)))
                        except Exception:
                            pass
            return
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

            # SURVEY MODE: press ○ slowly, save one frame every ~6 s, and take
            # NO other action. The point is to see the actual screen sequence
            # after loading the save (story narration vs menus) instead of
            # guessing and pressing the accelerator on a text page.
            if kind == 'nameentry':
                # Open the OSK once, then LEAVE IT ALONE: OSK_AUTO_CONFIRM_MS
                # presses OK after 2.5 s, and pressing ○ again during that window
                # cancels the dialog -- which is why the flow kept bouncing
                # between the entry screen and the menu instead of reaching the
                # confirm box.
                print('[drive]   nameentry: CIRCLE then wait for the OSK', flush=True)
                press(CIRCLE)
                time.sleep(7.0)
                continue
            if kind == 'confirm':
                # Does the YES/NO box move now? Read the button luma, press LEFT
                # once, wait, read again. This is the single question the
                # PAD_NO_SENSOR experiment is meant to answer.
                try:
                    im = Image.open(f).convert('L')
                    yes = im.crop((350, 320, 600, 400))
                    no = im.crop((720, 320, 900, 400))
                    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
                    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
                    hi = 'YES' if my > mn else 'NO'
                    print('[drive]   confirm luma YES=%.1f NO=%.1f -> %s' % (my, mn, hi), flush=True)
                    if CONFIRM_TRY[0] < 6:
                        CONFIRM_TRY[0] += 1
                        press(LEFT, hold_reports=300)
                        time.sleep(2.0)
                        g4 = newest_frame()
                        if g4:
                            im2 = Image.open(g4).convert('L')
                            y2 = im2.crop((350, 320, 600, 400))
                            n2 = im2.crop((720, 320, 900, 400))
                            m2y = sum(y2.getdata()) / (y2.size[0] * y2.size[1])
                            m2n = sum(n2.getdata()) / (n2.size[0] * n2.size[1])
                            print('[drive]   after LEFT: YES=%.1f NO=%.1f -> %s'
                                  % (m2y, m2n, 'YES' if m2y > m2n else 'NO'), flush=True)
                except Exception as e:
                    print('[drive]   confirm probe failed:', e, flush=True)
                time.sleep(1.0)
                continue
            if kind == 'loadlist':
                # Does ANY post-load UI move on a direction key? The load list
                # has two slots, so DOWN must move the highlight if directions
                # reach the game at all.
                from PIL import Image, ImageChops
                import shutil
                if LOADTEST[0] < 2:
                    LOADTEST[0] += 1
                    shutil.copyfile(f, os.path.join(ROOT, 'work', 'shots', 'ld_a.ppm'))
                    press(DOWN, hold_reports=400)
                    time.sleep(2.0)
                    g5 = newest_frame()
                    if g5:
                        shutil.copyfile(g5, os.path.join(ROOT, 'work', 'shots', 'ld_b.ppm'))
                        try:
                            a = Image.open(os.path.join(ROOT, 'work', 'shots', 'ld_a.ppm')).convert('RGB')
                            b = Image.open(os.path.join(ROOT, 'work', 'shots', 'ld_b.ppm')).convert('RGB')
                            d = ImageChops.difference(a, b)
                            n = sum(1 for y in range(0, 720, 2) for x in range(0, 1280, 2)
                                    if sum(d.getpixel((x, y))) > 12)
                            print('[drive]   loadlist DOWN changed=%d' % n, flush=True)
                        except Exception as e:
                            print('[drive]   loadlist diff failed:', e, flush=True)
                    continue
            if kind == 'confirm':
                # The confirm box is the other context that ignores directions,
                # and it is reachable in ~50 s (unlike the race). Hold LEFT and
                # watch the game's own input state with ID_WATCH_EA=0x100CD8C0:
                # if the mask gains 0x80 the input arrived and the box dropped
                # it; if it never does, the box polls something else.
                if CONFIRM_TRY[0] == 0:
                    CONFIRM_TRY[0] = 1
                    print('[drive]   CONFIRM: hold LEFT', flush=True)
                    press_hold(LEFT, 900000)
                time.sleep(2.0)
                continue
            if kind == 'results':
                print('[drive]   RESULTS: press START (next)', flush=True)
                press(START)
                time.sleep(2.0)
                continue
            if kind == 'race':
                # ○ is the accelerator in this title (✕ is 戻る/brake): the run
                # that reached 38 km/h was pressing ○, the one that stayed at
                # 19 km/h was holding ✕. Hold ○ and alternate steering so the
                # car has a chance of following the road.
                if RACE[0] == 0:
                    RACE[0] = 1
                    print('[drive]   RACE: hold CIRCLE (accelerate only)', flush=True)
                    # One mask holds both: PAD_FILE carries a single mask, so
                    # accelerating and steering at once needs the bits ORed.
                    press_hold(CIRCLE, 900000)
                RACE_N[0] += 1

                if RACE_N[0] % 4 == 0:
                    import shutil
                    g6 = newest_frame()
                    if g6:
                        try:
                            shutil.copyfile(g6, os.path.join(ROOT, 'work', 'shots', 'run_%02d.ppm' % (RACE_N[0] // 4)))
                        except Exception:
                            pass
                time.sleep(2.0)
                continue
            if kind == 'title':
                press(START)
                time.sleep(1.5)
                continue
            if kind == 'menu':
                # Straight ○ on the default item (新規作成): that is the flow
                # that reaches the name-entry -> OSK -> confirm box, and the
                # confirm box is the shortest path to the input question.
                print('[drive]   menu: CIRCLE', flush=True)
                press(CIRCLE)
                time.sleep(1.8)
                continue
            if kind == 'loadlist':
                from PIL import Image, ImageChops
                import shutil
                if LOADTEST[0] < 2:
                    LOADTEST[0] += 1
                    shutil.copyfile(f, os.path.join(ROOT, 'work', 'shots', 'ld_a.ppm'))
                    press(DOWN, hold_reports=400)
                    time.sleep(2.0)
                    g5 = newest_frame()
                    if g5:
                        shutil.copyfile(g5, os.path.join(ROOT, 'work', 'shots', 'ld_b.ppm'))
                        try:
                            a = Image.open(os.path.join(ROOT, 'work', 'shots', 'ld_a.ppm')).convert('RGB')
                            b = Image.open(os.path.join(ROOT, 'work', 'shots', 'ld_b.ppm')).convert('RGB')
                            d = ImageChops.difference(a, b)
                            n = sum(1 for y in range(0, 720, 2) for x in range(0, 1280, 2)
                                    if sum(d.getpixel((x, y))) > 12)
                            print('[drive]   loadlist DOWN changed=%d' % n, flush=True)
                        except Exception as e:
                            print('[drive]   loadlist diff failed:', e, flush=True)
                else:
                    press(CIRCLE)
                    time.sleep(1.5)
                continue
            SURVEY[0] += 1
            if SURVEY[0] % 3 == 0 and kind != 'black':
                import shutil
                g3 = newest_frame()
                if g3:
                    dst = os.path.join(ROOT, 'work', 'shots', 'sv_%02d.ppm' % (SURVEY[0] // 3))
                    try:
                        shutil.copyfile(g3, dst)
                        print('[drive]   survey -> %s (%s)' % (os.path.basename(dst), kind), flush=True)
                    except Exception:
                        pass
            if kind != 'black':
                press(CIRCLE)
            time.sleep(2.0)
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[drive] done')


if __name__ == '__main__':
    main()
