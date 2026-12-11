#!/usr/bin/env python3
"""snd_drive.py -- get from boot into a RACE with minimum wall-clock time.

Why this exists: the opening movie and the pre-race dialogue both advance on
START, and waiting them out costs minutes per run.  This driver presses START
every few seconds *until the race is loaded* (the game opens
data/COURSE/COURSE_DATA.ini at that moment, which is a far better trigger than
a pixel classifier), then stops pressing START -- during a race START opens the
pause menu, so pressing it would stop the thing we want to record.

After the race loads it holds the throttle (circle) and a steer sweep, which is
all the engine-sound work needs: the car moving.

Usage:
  python tools/snd_drive.py --seconds 150 [--start-every 2.5]
"""
import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAD = os.path.join(ROOT, 'work', 'pad.txt')
LOG = os.path.join(ROOT, 'work', 'run_snd_%d.log' % os.getpid())
EXE = os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
ELF = os.path.join(ROOT, 'work', 'eboot_jp', 'EBOOT.elf')
GAME = os.path.join(ROOT, 'work', 'game_jp')

START = 0x0008
CIRCLE = 0x2000


def pad(mask=0, hold=40, lx=128, ly=128):
    with open(PAD, 'w') as f:
        f.write('0x%04X %d %d %d\n' % (mask, hold, lx, ly))


def launch(extra_env):
    bat = os.path.join(os.environ.get('TEMP', '.'), 'snddrive.bat')
    lines = [
        '@echo off',
        'cd /d ' + ROOT,
        'set PS3_VFS_ROOT=' + GAME,
        'set GCM_CTX_PUTGET=1',
        'set ID_LIVE_DRAW=1',
        'set PAD_PRESS_FILL=1',
        'set PAD_FILE=' + PAD,
        # The opening movie and the pre-race dialogue are skipped with START,
        # so let the game's own skip do the movie and keep the pad script for
        # everything the game will not skip on its own.
        'set ID_SKIP_OPENING=1',
        'set ID_KB_TYPE=ID',
        'set PS3_OSK_SEED=ID',
        'set OSK_AUTO_CONFIRM_MS=2500',
        'set ID_WATCHDOG=40',
        'set PS3_HLE_TOP=20',
    ]
    for k, v in extra_env.items():
        lines.append('set %s=%s' % (k, v))
    lines.append('start /b "" "%s" "%s" > "%s" 2>&1' % (EXE, ELF, LOG))
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    subprocess.run(['cmd', '/c', bat], check=False)


def race_loaded():
    try:
        with open(LOG, 'r', errors='replace') as f:
            return 'surf-race' in f.read()   # the game's own race pass (LD_SURF_DUMP_RACE)
    except Exception:
        return False


def kill():
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                   capture_output=True, check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=int, default=150)
    ap.add_argument('--start-every', type=float, default=2.5)
    ap.add_argument('--env', action='append', default=[],
                    help='extra ENV=VALUE for the game process')
    args = ap.parse_args()

    extra = {}
    for e in args.env:
        if '=' in e:
            k, v = e.split('=', 1)
            extra[k] = v

    kill()
    if os.path.exists(PAD):
        os.remove(PAD)
    open(LOG, 'w').close()   # never let a previous run's log satisfy the race trigger
    open(PAD, 'w').close()

    launch(extra)
    t0 = time.time()
    raced_at = None
    last_start = 0.0
    try:
        while time.time() - t0 < args.seconds:
            time.sleep(0.5)
            if raced_at is None and race_loaded():
                raced_at = time.time() - t0
                print('[snd] race loaded at %.1fs -> driving' % raced_at, flush=True)
                # Guest-memory snapshots exactly at the race: the dump thread
                # needs the gate present, then absent to re-arm.
                g = os.environ.get('VMGATE')
                if g:
                    open(g, 'w').close()
            if raced_at is None:
                if time.time() - t0 - last_start >= args.start_every:
                    last_start = time.time() - t0
                    # The title takes START and every menu after it confirms
                    # with CIRCLE, but the first START lands during boot and is
                    # lost, so alternate instead of switching once: a START in a
                    # menu does nothing and a CIRCLE on the title does nothing,
                    # so alternating always makes progress.
                    n_press = int(round(last_start / args.start_every))
                    use_start = (n_press % 3 == 0)
                    pad(START if use_start else CIRCLE, 30)
                    print('[snd] t=%.1fs %s' % (last_start, 'START' if use_start else 'CIRCLE'), flush=True)
            else:
                # Throttle + a slow steering sweep so the car actually moves.
                g = os.environ.get('VMGATE')
                if g and raced_at is not None:
                    dt = time.time() - t0 - raced_at
                    if 8 <= dt < 8.6 or 16 <= dt < 16.6:
                        try: os.remove(g)
                        except OSError: pass
                        open(g, 'w').close()
                phase = int((time.time() - t0) // 6) % 3
                lx = 128 if phase == 0 else (70 if phase == 1 else 190)
                pad(CIRCLE, 200, lx, 128)
    finally:
        kill()
        try:
            os.remove(PAD)
        except OSError:
            pass
        print('[snd] done, log: %s' % LOG, flush=True)


main()
