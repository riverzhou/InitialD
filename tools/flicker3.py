#!/usr/bin/env python3
"""flicker3.py -- 用"窗口快照"（PrintWindow 连拍）判断闪烁是否真实存在。

flicker2.py 走的是 LD_FRAME_DUMP：它在我们自己的呈现路径里做整帧回读，
回读期间 guest 侧画下一帧的线程还在跑，所以抓到的可能是"画到一半"的 surface
——这本身就会制造出假的丢字帧。要判断**用户实际看到的**画面，必须抓窗口。

这个探针：
  1. 用 g3_drive 走到菜单/确认框；
  2. 静置 3 秒（避免 ○ 触发的选中动画被当成闪烁）；
  3. 用 tools/capture_burst.ps1 连拍 N 张（进程内循环，不抢焦点）；
  4. 丢掉绿色噪点帧，对消息窗区域逐帧记 mean/text/dark；
  5. 打印序列 + 最差 3 帧，并把它们和邻居存成 PNG。

用法：
    python tools/flicker3.py [秒数] [连拍张数]
"""
import glob
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

BURST = os.path.join(g.ROOT, 'work', 'outs', 'burst3')
REGION = (108, 168, 270, 1150)


def corrupt(im):
    """PrintWindow 在 D3D12 flip-model 窗口上约一半帧是绿色噪点。"""
    px = im.convert('RGB').load()
    n = tot = 0
    for y in range(100, 700, 10):
        for x in range(100, 1200, 10):
            r, gg, b = px[x, y]
            tot += 1
            if gg > 110 and r < 90 and b < 90:
                n += 1
    return n * 100 >= tot * 5


def stats(im, box):
    y0, y1, x0, x1 = box
    crop = im.convert('L').crop((x0, y0, x1, y1))
    data = list(crop.getdata())
    n = len(data)
    return (sum(data) / float(n),
            sum(1 for v in data if v > 150),
            sum(1 for v in data if v < 30))


def burst(count):
    for f in glob.glob(os.path.join(BURST, '*.png')):
        os.remove(f)
    subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                    '-File', os.path.join(g.ROOT, 'tools', 'capture_burst.ps1'),
                    '-Proc', 'InitialD', '-Count', str(count), '-IntervalMs', '15',
                    '-Out', os.path.join('work', 'outs', 'burst3'), '-Prefix', 'w'],
                   capture_output=True, timeout=180, check=False)
    return sorted(glob.glob(os.path.join(BURST, '*.png')))


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 90
    g.start_game()
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(1.0)
            f = g.snapshot('n')
            if not f:
                continue
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                continue
            if kind in ('menu', 'nameentry', 'loadlist', 'confirm'):
                print('[f3] reached %s at t=%ds; idle 3 s then burst of %d'
                      % (kind, time.time() - t0, count), flush=True)
                time.sleep(3.0)
                fs = burst(count)
                analyze(fs)
                return
            if kind == 'title':
                g.press(g.START)
            elif kind in ('disclaimer', 'other', 'results'):
                g.press(g.CIRCLE)
            elif kind in ('menu', 'loadlist', 'nameentry', 'confirm'):
                g.press(g.CIRCLE)
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[f3] done', flush=True)


def analyze(fs):
    rows = []
    bad = 0
    for p in fs:
        try:
            im = Image.open(p)
            if corrupt(im):
                bad += 1
                continue
            mean, text, dark = stats(im, REGION)
        except Exception:
            continue
        rows.append((p, mean, text, dark))
    print('[f3] %d captures, %d usable, %d green-noise' % (len(fs), len(rows), bad),
          flush=True)
    for p, mean, text, dark in rows:
        print('[f3]   %-14s mean=%6.2f text=%6d dark=%6d'
              % (os.path.basename(p), mean, text, dark), flush=True)
    if not rows:
        return
    texts = sorted(r[2] for r in rows)
    med = texts[len(texts) // 2]
    worst = sorted(rows, key=lambda r: r[2])[:3]
    print('[f3] median text=%d, spread %d..%d' % (med, min(texts), max(texts)),
          flush=True)
    for i, (p, mean, text, dark) in enumerate(worst):
        print('[f3] WORST %d %s mean=%.2f text=%d (%.0f%% of median)'
              % (i, os.path.basename(p), mean, text, 100.0 * text / med if med else 0),
              flush=True)
        idx = [r[0] for r in rows].index(p)
        for off, tag in ((-1, 'prev'), (0, 'worst'), (1, 'next')):
            j = idx + off
            if 0 <= j < len(rows):
                try:
                    Image.open(rows[j][0]).save(
                        os.path.join(g.SHOTS, 'f3_%d_%s.png' % (i, tag)))
                except Exception:
                    pass


if __name__ == '__main__':
    main()
