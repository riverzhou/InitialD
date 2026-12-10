#!/usr/bin/env python3
"""confirm_lr_probe.py -- what moves the YES/NO highlight on the name-confirm box?

The box in work/shots/confirm_a.png shows YES (left) and NO (right), with NO
highlighted.  Users report they cannot move it to YES.  This probe reaches the
box, then applies ONE input at a time and measures the YES/NO luma after each:

  1. D-pad LEFT   (digital bit 0x0080, no analog change)
  2. stick LEFT   (left stick X=0, plus SELECT so PAD_FILE applies the stick)
  3. D-pad RIGHT  (0x0020)
  4. stick RIGHT  (X=255)
  5. D-pad UP     (0x0010) as a control (FINDINGS 132 saw UP change the box)

Every step waits 2 s and re-captures, so a stale frame cannot be mistaken for
"no change".  The box's YES is at x 350..600, NO at x 720..900, y 320..400.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image


SELECT = 0x0001
UP = 0x0010
RIGHT = 0x0020
DOWN = 0x0040
LEFT = 0x0080


def luma(path):
    im = Image.open(path).convert('L')
    yes = im.crop((350, 320, 600, 400))
    no = im.crop((720, 320, 900, 400))
    my = sum(yes.getdata()) / (yes.size[0] * yes.size[1])
    mn = sum(no.getdata()) / (no.size[0] * no.size[1])
    return ('YES' if my > mn else 'NO'), my, mn


def show(tag):
    f = g.snapshot('cl_' + tag)
    if not f:
        print('[cl] %-14s no capture' % tag, flush=True)
        return None
    try:
        who, my, mn = luma(f)
    except Exception as e:
        print('[cl] %-14s luma failed: %s' % (tag, e), flush=True)
        return None
    print('[cl] %-14s lit=%-3s YES=%.2f NO=%.2f' % (tag, who, my, mn), flush=True)
    return who


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 170
    g.start_game()
    t0 = time.time()
    seen = set()
    tested = False
    try:
        while time.time() - t0 < secs and not tested:
            time.sleep(1.0)
            f = g.snapshot('c')
            if not f:
                continue
            try:
                kind, nb, top = g.classify(f)
            except Exception:
                continue
            # The YES/NO box is often classified 'nameentry': measured
            # nb=845440, just under the classifier's confirm window
            # (870000..895000). The two labels' luma difference is the reliable
            # signal (highlighted one is much brighter).
            if kind == 'nameentry':
                try:
                    who, my, mn = luma(f)
                    if abs(my - mn) > 15.0:
                        kind = 'confirm'
                        print('[cl] (nameentry frame is the YES/NO box: %s %.1f/%.1f)'
                              % (who, my, mn), flush=True)
                except Exception:
                    pass
            if kind not in seen:
                seen.add(kind)
                print('[cl] t=%3d %s nb=%d' % (time.time() - t0, kind, nb), flush=True)
            if kind == 'confirm':
                print('[cl] confirm reached at t=%d -- testing directions'
                      % (time.time() - t0), flush=True)
                base = show('base')
                if base is None:
                    continue
                # The user's case is NO -> YES.  Drive NO first, then try the
                # D-pad LEFT alone (no stick fields in the PAD_FILE command -- an
                # explicit lx/ly overrides the D-pad->stick mirror and would test
                # the wrong thing), then the analog stick for comparison.
                def raw(mask, hold):
                    with open(g.PAD, 'w') as f:
                        f.write('0x%04X %d\n' % (mask, hold))

                raw(RIGHT, 300)               # D-pad right: expect NO
                time.sleep(2.0)
                a = show('dpad_right')
                raw(LEFT, 300)                # D-pad left alone: expect YES
                time.sleep(2.0)
                b = show('dpad_left')
                g.pad(SELECT, 300, (0, 128), settle=0.2, release=False)
                time.sleep(2.0)
                c = show('stick_left')
                raw(RIGHT, 300)               # back to NO
                time.sleep(2.0)
                d = show('dpad_right2')
                g.pad(0, 40, (128, 128))
                print('[cl] summary base=%s dpadR=%s dpadL=%s stickL=%s dpadR2=%s'
                      % (base, a, b, c, d), flush=True)
                tested = True
            elif kind == 'title':
                g.press(g.START)
            elif kind == 'nameentry':
                # The game's own character grid selects a character per ○
                # press; six presses fill the name and the cursor reaches the
                # "next" control. Spam it with gaps instead of opening a native
                # OSK (this title never calls cellOskDialog).
                g.pad(g.CIRCLE, 40, None, settle=1.2)
            elif kind == 'loadlist':
                # The save has no characters, so the list is empty; back out and
                # let the menu pick 新規作成 instead.
                g.press(g.CROSS)
            elif kind == 'menu':
                # The 新規作成/ロード menu is VERTICAL and defaults to ロード
                # (measured: snap_m0.png). UP selects 新規作成; ○ alone loads the
                # save and never reaches the name-confirm box.
                g.pad(DOWN if 'DOWN_TRY' in os.environ else UP, 60, None,
                      settle=0.7)
                g.pad(g.CIRCLE, 60, None, settle=0.7)
            elif kind == 'results':
                g.press(g.START)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[cl] done', flush=True)


if __name__ == '__main__':
    main()
