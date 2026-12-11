#!/usr/bin/env python3
"""g3_drive.py -- drive Initial D from boot into a race, headlessly.

Why this file exists: reaching a given screen by fixed timings does not work
(the title alone appears anywhere between 24 s and 195 s), so the flow has to be
driven by looking at frames. `classify()` turns a frame into a screen kind and
the loop below reacts to it.

Input model learned from measurements (docs/FINDINGS.md 140-163):

  * START             starts the title.
  * ○                 confirms menus / advances pages. NOT the throttle.
  * ✕                 back / give up. NOT the throttle.
  * LEFT STICK UP     the throttle (28 km/h measured). This title drives the car
                      from the stick, which is why every "press ✕" attempt sat
                      at 1-2 km/h.
  * LEFT STICK X      steering (assumed -- same axis pair as the throttle).

PAD_FILE ("<mask> <hold> [lx ly]") carries a button mask AND the left stick, so
throttle and steering can be commanded together.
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
LOG = os.path.join(ROOT, 'work', 'run_drive.log')
PAD = os.path.join(ROOT, 'work', 'pad.txt')
GATE = os.path.join(ROOT, 'work', 'dumpgate')
SHOTS = os.path.join(ROOT, 'work', 'shots')

# PS3 digital-button bits (DIGITAL2 << 8 | DIGITAL1).
SELECT = 0x0001
L3 = 0x0002
R3 = 0x0004
START = 0x0008
UP = 0x0010
RIGHT = 0x0020
DOWN = 0x0040
LEFT = 0x0080
L2 = 0x0100
R2 = 0x0200
L1 = 0x0400
R1 = 0x0800
TRIANGLE = 0x1000
CIRCLE = 0x2000
CROSS = 0x4000
SQUARE = 0x8000

STICK_CENTRE = (128, 128)


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------
THROTTLE = [128, 128]          # left-stick position kept by every command


def pad(mask=0, hold=40, stick=None, settle=0.35, release=None):
    """Send one PAD_FILE command: a button mask and (optionally) the left stick.

    hold is in guest reports (~30-60/s); release=0 leaves the command in place
    so the next call can change only the stick (used while driving).
    """
    if stick:
        THROTTLE[0], THROTTLE[1] = stick
    lx, ly = THROTTLE
    with open(PAD, 'w') as f:
        f.write('0x%04X %d %d %d\n' % (mask, hold, lx, ly))
    if hold > 0 and release is not False:
        time.sleep(settle)
        if release is None:
            with open(PAD, 'w') as f:
                f.write('0x0000 40 128 128\n')


def press(mask, hold=40, settle=0.35):
    pad(mask, hold, None, settle)


def drive(lx, ly, hold=200):
    """Throttle/steer: one long command that the next call replaces."""
    pad(0, hold, (lx, ly), settle=0.0, release=False)


# --------------------------------------------------------------------------
# Screen classification
# --------------------------------------------------------------------------
def newest_frame():
    fs = sorted(glob.glob(os.path.join(OUT, 'frame_*.ppm')))
    return fs[-1] if fs else None


def classify(path):
    """-> (kind, nonblack, top_rgb); kind in
    {black, disclaimer, title, menu, nameentry, confirm, loadlist, race, results, other}
    """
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

    slots = 0
    for y in range(355, 465, 3):
        for x in range(200, 1080, 6):
            r, g, b = px[x, y]
            if r > 150 and g > 150 and b > 150:
                slots += 1

    yellow = 0
    for y in range(200, 430, 6):
        for x in range(250, 950, 6):
            r, g, b = px[x, y]
            if r > 170 and g > 140 and b < 110:
                yellow += 1

    # A menu screen has a SOLID bright red title band across y=55..105; a race
    # screen's top strip is a dark orange-brown that also "looks red" by average
    # colour (that mis-classification is why the race branch never ran). Counting
    # strongly-red pixels separates them cleanly: menus ~26%, races ~9%.
    tr = tg = tb = n = redn = 0
    for y in range(55, 105, 4):
        for x in range(0, w, 8):
            r, g, b = px[x, y]
            tr += r
            tg += g
            tb += b
            n += 1
            if r > 120 and r > g + 40 and r > b + 50:
                redn += 1
    tr //= n
    tg //= n
    tb //= n
    top = (tr, tg, tb)
    redbar = nb > 200000 and (redn * 100) >= (n * 18)

    # Race HUD: a bright speedometer at the bottom right plus the wide orange
    # ADVANTAGE bar at the top right.
    spd = sum(1 for y in range(580, 690, 4) for x in range(930, 1150, 4)
              if px[x, y][0] > 150 and px[x, y][1] > 150 and px[x, y][2] > 150)
    adv = sum(1 for y in range(30, 75, 2) for x in range(950, 1270, 4)
              if px[x, y][0] > 140 and 30 < px[x, y][1] < 120 and px[x, y][2] < 80)
    # The ロード list has a vertical scrollbar at x~1126 that the menus lack.
    sb = sum(1 for y in range(200, 640, 4)
             if px[1126, y][0] > 110 and px[1126, y][1] > 110 and px[1126, y][2] > 110)

    if redbar and sb > 40:
        return 'loadlist', nb, top
    if redbar and slots > 200:
        if 870000 <= nb <= 895000:
            return 'confirm', nb, top
        return 'nameentry', nb, top
    if redbar:
        return 'menu', nb, top
    if spd > 15 and adv > 100 and yellow < 150:
        return 'race', nb, top
    if yellow > 300 and nb > 300000:
        return 'title', nb, top
    if nb < 2000:
        return 'black', nb, top
    if nb < 200000:
        return 'disclaimer', nb, top
    return 'other', nb, top


def luma_yes_no(path):
    im = Image.open(path).convert('L')
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return my, mn, ('YES' if my > mn else 'NO')


# --------------------------------------------------------------------------
# Launch
# --------------------------------------------------------------------------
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
        'set PS3_OSK_SEED=ID',
        'set OSK_AUTO_CONFIRM_MS=2500',
        'set ID_WATCHDOG=25',
        'set PS3_HLE_TOP=20',
        'set PAD_RATE=' + os.environ.get('PAD_RATE', '2'),
        'set PAD_PRESS_FILL=1',
        'set AUDIO_WAV=' + os.environ.get('AUDIO_WAV', ''),
        'set AUDIO_RAW=' + os.environ.get('AUDIO_RAW', ''),
        'set AUDIO_RATE=' + os.environ.get('AUDIO_RATE', ''),
        'set AUDIO_PEAK=' + os.environ.get('AUDIO_PEAK', ''),
        'set ID_VM_DUMP_GATE=' + os.environ.get('ID_VM_DUMP_GATE', ''),
        'set ID_VM_DUMP_DIR=' + os.environ.get('ID_VM_DUMP_DIR', ''),
        'set LD_SURF_DUMP_RACE=' + os.environ.get('LD_SURF_DUMP_RACE', ''),
        # Optional passthroughs used by the input experiments.
        'set PAD_NO_SENSOR=' + os.environ.get('PAD_NO_SENSOR', ''),
        'set ID_WATCH_EA=' + os.environ.get('ID_WATCH_EA', ''),
        'set ID_WATCHDOG=' + os.environ.get('ID_WATCHDOG', '25'),
        'set ID_WATCH_INPUT=' + os.environ.get('ID_WATCH_INPUT', ''),
        'set PAD_DPAD_TO_STICK=' + os.environ.get('PAD_DPAD_TO_STICK', ''),
        'set RESC_FLIP_PACE=' + os.environ.get('RESC_FLIP_PACE', ''),
        'set RESC_FLIP_COALESCE=' + os.environ.get('RESC_FLIP_COALESCE', ''),
        'set GCM_FLIPCOUNT=' + os.environ.get('GCM_FLIPCOUNT', ''),
        'set RESC_FLIP_WAIT=' + os.environ.get('RESC_FLIP_WAIT', ''),
        'set RESC_FLIP_PRESENT=' + os.environ.get('RESC_FLIP_PRESENT', ''),
        'set PS3_CALLTRACE=' + os.environ.get('PS3_CALLTRACE', ''),
        'set PS3_CALLTRACE_TO=' + os.environ.get('PS3_CALLTRACE_TO', ''),
        'set PS3_CALLTRACE_RANGE=' + os.environ.get('PS3_CALLTRACE_RANGE', ''),
        'set PS3_CALLTRACE_AFTER=' + os.environ.get('PS3_CALLTRACE_AFTER', ''),
        'set PS3_CALLTRACE_LR=' + os.environ.get('PS3_CALLTRACE_LR', ''),
        'set PAD_ALWAYS_CHANGE=' + os.environ.get('PAD_ALWAYS_CHANGE', ''),
        'set ID_FLASHCOUNT=1',
        'set LD_FRAME_DUMP=' + OUT,
        'set LD_FRAME_DUMP_EVERY=30',
        'set LD_FRAME_DUMP_GATE=' + GATE,
        'set LD_SURF_DUMP=' + os.path.join(ROOT, 'work', 'outs', 'surf'),
        'set LD_SURF_DUMP_GATE=' + os.path.join(ROOT, 'work', 'surfgate'),
        # G3_EXTRA_ENV='K=V;K2=V2': arbitrary diagnostics for the game process.
        # MUST land before the start line: command lines are executed in order,
        # and a 'set' after 'start' never reaches the game.
        *['set %s=%s' % (kv.split('=', 1)[0].strip(), kv.split('=', 1)[1].strip())
          for kv in os.environ.get('G3_EXTRA_ENV', '').split(';') if '=' in kv],
        'start /b "" "' + exe + '" work' + os.sep + 'eboot_jp' + os.sep + 'EBOOT.elf'
        ' > "' + LOG + '" 2>&1',
    ]
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    subprocess.run(['cmd', '/c', bat], check=False)


# --------------------------------------------------------------------------
# Flow
# --------------------------------------------------------------------------
def _corrupt(path):
    """PrintWindow on a D3D12 flip-model window returns a garish green mess for
    roughly half the frames. A corrupted frame used to be classified as "other",
    which left the flow stuck for entire runs, so every capture is now checked."""
    try:
        im = Image.open(path).convert('RGB')
        px = im.load()
        n = tot = 0
        for y in range(100, 700, 10):
            for x in range(100, 1200, 10):
                r, gg, b = px[x, y]
                tot += 1
                if gg > 110 and r < 90 and b < 90:
                    n += 1
        return n * 100 >= tot * 3
    except Exception:
        return True


SURF_DIR = os.path.join(ROOT, 'work', 'outs', 'surf')
SURF_GATE = os.path.join(ROOT, 'work', 'surfgate')


def _surface_shot(tag):
    """Capture through LD_SURF_DUMP: touch the gate, every live surface is
    written once, and surface 01 (0xA50000) is the clean presented frame.

    This works during a race, where PrintWindow returns green noise and the flip
    dumper stops writing entirely -- so it is the primary capture now.
    """
    try:
        open(SURF_GATE, 'w').close()
    except Exception:
        return None
    time.sleep(0.25)
    try:
        os.remove(SURF_GATE)
    except OSError:
        pass
    fs = glob.glob(os.path.join(SURF_DIR, '*surf_01_00A50000_1280x720.ppm'))
    if not fs:
        return None
    fs.sort(key=lambda p: os.path.getmtime(p))
    dst = os.path.join(SHOTS, 'snap_%s.png' % tag)
    try:
        im = Image.open(fs[-1]).convert('RGB')
        im.save(dst)
    except Exception:
        return None
    return dst


def snapshot(tag, tries=5):
    """Live frame for the driver's decisions: surface dump first, PrintWindow as
    a fallback (focus-free). Corrupted captures are retried."""
    p = _surface_shot(tag)
    if p and not _corrupt(p):
        return p
    dst = os.path.join(SHOTS, 'snap_%s.png' % tag)
    for k in range(tries):
        raw = os.path.join(SHOTS, 'snap_%s_%d_000s.png' % (tag, k))
        try:
            subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                            '-File', os.path.join(ROOT, 'tools', 'capture_window_silent.ps1'),
                            '-Proc', 'InitialD', '-Out', SHOTS, '-Prefix', 'snap_%s_%d' % (tag, k)],
                           capture_output=True, timeout=25, check=False)
        except Exception:
            continue
        if not os.path.exists(raw):
            continue
        try:
            im = Image.open(raw).convert('RGB')
            if im.size != (1280, 720):
                im = im.crop((8, 31, 1288, 751))
            im.save(dst)
            os.remove(raw)
        except Exception:
            continue
        if not _corrupt(dst):
            return dst
    return dst if os.path.exists(dst) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=int, default=420)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    os.makedirs(SHOTS, exist_ok=True)
    for f in glob.glob(os.path.join(OUT, '*.ppm')):
        try:
            os.remove(f)
        except OSError:
            pass
    if os.path.exists(PAD):
        os.remove(PAD)
    open(GATE, 'w').close()

    start_game()
    t0 = time.time()
    last = None
    confirm_tries = 0
    n = 0
    raced = False
    EXP = [0]
    STUCK = [0]
    CYCLE = [0]
    raced_t = None
    base_course = 0
    CALLS = {}
    LIST = [0]
    try:
        while time.time() - t0 < args.seconds:
            n += 1
            time.sleep(1.0)
            if n % 25 == 0 and not raced and kind in ('other', 'black') and not os.environ.get('NO_FALLBACK'):
                # Safety net: some runs sit on an unrecognised screen (the boot
                # sequence or the attract loop) and never move again. A START
                # every 25 frames either starts the game or does nothing.
                press(START)

            # The race load is visible in the game's own log: it opens
            # data/COURSE/COURSE_DATA.ini as the battle starts. Pixel
            # classification cannot tell a race from a manga page or the
            # results screen reliably (measured: overlapping brightness), so the
            # log is the trigger for driving.
            if not raced:
                # Two independent triggers, because either one alone has missed:
                # the log (COURSE_DATA.ini is opened when a battle loads) and the
                # HUD on screen (an orange ADVANTAGE bar plus the speedometer).
                try:
                    with open(LOG, 'r', errors='replace') as lf:
                        cnt = lf.read().count('COURSE_DATA.ini')
                    if time.time() - t0 < 20:
                        base_course = cnt
                    elif cnt > base_course:
                        raced = True
                        print('[drive] race load detected in log -> driving', flush=True)
                except Exception:
                    pass

            f = snapshot('t%03d' % n)
            kind = 'other'
            if f:
                try:
                    kind, nb, top = classify(f)
                except Exception:
                    kind = 'other'
                if kind != last:
                    print('[drive] t=%3ds %-10s nb=%-7d top=%s'
                          % (time.time() - t0, kind, nb, top), flush=True)
                    last = kind
                if kind == 'race' and not raced:
                    raced = True
                    raced_t = time.time()
                    print('[drive] race HUD on screen -> driving', flush=True)

            # Pre-race dialogue (the rival intro with the manga panels) and the
            # VS screen both advance on START, and waiting them out costs ~40 s
            # per run. Press it while a race is expected but not yet detected;
            # once racing, START would open the pause menu.
            if not raced and time.time() - t0 > 40 and int(time.time()) % 4 == 0:
                press(START, 30, settle=0.1)

            if not raced and time.time() - t0 > 55:
                # Hold the throttle (left stick up) BEFORE the race starts: a
                # race only begins after the menus, and by the time the HUD is
                # detected the 90 s clock is already ticking down, so waiting for
                # detection wasted entire races.
                THROTTLE[0], THROTTLE[1] = 128, 0

            # Leaving the race (results screen, menus, black) must hand control
            # back to the flow: the "driving" branch used to stay latched for the
            # rest of the run, so every capture after the first race was the
            # RESULTS screen with the throttle still held -- and the run never
            # advanced to the next race.
            if raced:
                # Only real screens count as 'left the race'. 'other' and
                # 'black' are common DURING a night race, so counting them reset
                # the latch every few frames and the throttle kept getting
                # interrupted by the menu pulses.
                if kind in ('results', 'menu'):
                    off_race = CALLS.get('off', 0) + 1
                    CALLS['off'] = off_race
                    if off_race >= 3:
                        raced = False
                        CALLS['off'] = 0
                        print('[drive] left the race -> back to the flow', flush=True)
                else:
                    CALLS['off'] = 0

            if raced:
                # Throttle = left stick UP, steering = left stick X. One command
                # holds both; split the road time into gentle left/right phases.
                # Steering sweep: alternate a few seconds of straight with a few
                # of left and right, so the captures show whether the view
                # rotates at all. Throttle (ly=0) is held throughout.
                # Accelerator: ○ HELD (measured 64 km/h in 3 s). Pulsing it was
                # why every earlier "○ should accelerate" test sat at 1-2 km/h.
                phase = (n // 6) % 4
                lx = 128 if phase in (0, 2) else (60 if phase == 1 else 196)
                const = os.environ.get('STEER_CONST')
                if const:
                    lx = int(const)          # hold one steering value for the whole run
                # Measured: the car does respond — a run that pressed ○ every
                # ~1.5 s went from 2 to 32 km/h (work/shots/g3_driving_32kmh.png).
                # A single very long hold did not work, so use repeated presses
                # with the steering stick attached to each one.
                # Throttle is R2 (0x0200), not ○: this title reads the analog
                # right-trigger pressure word, which PAD_PRESS_FILL fills in.
                # ○ only confirms menus, so the earlier long ○ hold left the
                # car at 1-2 km/h in the driver runs.
                # AUDIO SE TEST (SE_PROBE=1): tap START twice, 8 s apart, so the
                # pause menu's own sound effect fires at two known moments.  The
                # captured AUDIO_WAV then shows whether memory voices (ADXM) make
                # any sound at all.
                if raced_t is None:
                    raced_t = time.time()   # the log-trigger path sets raced without it
                if os.environ.get('SE_PROBE'):
                    dtp = time.time() - raced_t
                    if 12.0 <= dtp < 15.0 or 22.0 <= dtp < 25.0:
                        pad(START, 20, (128, 128), settle=0.0, release=False); time.sleep(0.5)
                        print('[drive] SE probe: START at +%.1fs' % dtp, flush=True)
                        continue
                pad(R2, 300, (lx, 128), settle=0.0, release=False)
                # Guest-memory snapshots exactly at the race (VMGATE=<file>, used
                # with ID_VM_DUMP_GATE): on at the race, off, then on again so
                # the dump thread re-arms for a second snapshot 9 s later.
                g = os.environ.get('VMGATE')
                if g and raced_t is not None:
                    dt = time.time() - raced_t
                    ddir = os.environ.get('ID_VM_DUMP_DIR', '')
                    need2 = bool(ddir) and not os.path.exists(os.path.join(ddir, 'vm_01.bin'))
                    if dt < 1.0 or (7.0 <= dt < 40.0 and need2):
                        try: os.remove(g)
                        except OSError: pass
                        try: open(g, 'w').close()
                        except OSError: pass
                if n % 3 == 0:
                    snapshot('st%d' % n)
                continue

            # STUCK BREAKER: if the screen does not change for N iterations,
            # cycle through the confirm/back/menu buttons.  The new-game flow
            # (name entry -> confirms -> car select) does not always advance on
            # CIRCLE alone, and a blind fixed schedule cannot know which screen
            # wants which button.
            if kind == last:
                STUCK[0] += 1
            else:
                STUCK[0] = 0
            if STUCK[0] >= 10:
                CYCLE[0] = (CYCLE[0] + 1) % 4
                _b = (CROSS, CIRCLE, DOWN, START)[CYCLE[0]]
                print('[drive] stuck on %s -> press 0x%04X' % (kind, _b), flush=True)
                press(_b)
                STUCK[0] = 0
                time.sleep(1.0)
                continue
            if kind == 'title':
                press(START)
            elif kind == 'confirm':
                if confirm_tries < 6:
                    confirm_tries += 1
                    try:
                        my, mn, hi = luma_yes_no(f)
                        print('[drive]   confirm lit=%s (YES=%.1f NO=%.1f)' % (hi, my, mn), flush=True)
                    except Exception:
                        pass
                    # The stick drives this title's menus, so try it here first.
                    drive(0 if confirm_tries % 2 else 255, 128, hold=100)
                    time.sleep(1.4)
                    g2 = snapshot('cf%d' % confirm_tries)
                    if g2:
                        try:
                            print('[drive]   after stick: lit=%s' % luma_yes_no(g2)[2], flush=True)
                        except Exception:
                            pass
                else:
                    press(CIRCLE)
            elif kind == 'nameentry':
                # The name-entry OSK confirms with CROSS on this title; CIRCLE only
                # moves the caret, which is why the new-game flow used to stall here.
                press(CROSS)
                time.sleep(0.6)
                press(START)
                time.sleep(5.0)
            elif kind == 'results':
                press(START)        # "▶ START : 次へ"
            elif kind == 'loadlist':
                # The ロード list is EMPTY with this save, so ○ does nothing and
                # the flow sits there for ever. Try twice, then go back (✕) and
                # let the menu pick 新規作成 instead.
                LIST[0] += 1
                if LIST[0] <= 2:
                    press(CIRCLE)
                else:
                    print('[drive]   load list is empty -> back out', flush=True)
                    press(CROSS)
                    LIST[0] = 0
            elif kind in ('menu', 'other'):
                # MENU_EXPLORE=1: walk the menu items instead of always taking the first
                # one, so screens the fixed flow never visits (my-car/garage, settings)
                # get a chance to run -- the per-car sound load may live in one of them.
                if os.environ.get('MENU_EXPLORE'):
                    EXP[0] += 1
                    for _k in range(EXP[0] % 6):
                        press(DOWN, settle=0.25)
                    time.sleep(1.5)
                # MENU_DWELL=<s>: sit on menus before confirming (lets the
                # car-select preview load its per-car sound bank).
                dw = float(os.environ.get('MENU_DWELL', '0') or 0)
                if dw > 0:
                    time.sleep(dw)
                press(CIRCLE)
            elif kind in ('disclaimer', 'black'):
                pass    # boot sequence: let it play, pressing keys can restart it
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
        print('[drive] done', flush=True)


if __name__ == '__main__':
    main()
