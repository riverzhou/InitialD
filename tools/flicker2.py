#!/usr/bin/env python3
"""flicker2.py -- 定量分析"文字窗口闪烁"：到底哪一块变了、变成什么。

上一轮（FINDINGS 177）只量了顶部消息窗的平均亮度，看到偶发单帧 50.6 -> 35.3。
平均亮度下降既可能是"字没了"，也可能是"底板变暗"，两者的修法完全不同。
这个探针在同一个界面上密集抓帧，对每个候选 UI 区域同时记：

  mean   平均亮度        —— 底板 alpha 变了会整体平移
  text   亮像素数(>150)  —— 文字消失会暴跌，底板变暗不会
  dark   暗像素数(<30)   —— 底板变不透明会涨

然后按 text 的最小值挑出"掉字帧"，连同前后邻居存成 PNG，肉眼可判。

用法：
    python tools/flicker2.py [秒数]          默认 120 秒，走到菜单就抓
    REGION=y0,y1,x0,x1 python tools/flicker2.py   自定义区域
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g
from PIL import Image

BURST = os.path.join(g.ROOT, 'work', 'outs', 'burst2')

# 顶部消息窗（菜单/对话时的说明文字框）
DEFAULT_REGION = (108, 168, 270, 1150)


def region_from_env():
    r = os.environ.get('REGION')
    if not r:
        return DEFAULT_REGION
    y0, y1, x0, x1 = [int(v) for v in r.split(',')]
    return (y0, y1, x0, x1)


def stats(path, box):
    y0, y1, x0, x1 = box
    im = Image.open(path).convert('L')
    crop = im.crop((x0, y0, x1, y1))
    data = list(crop.getdata())
    n = len(data)
    mean = sum(data) / float(n)
    text = sum(1 for v in data if v > 150)
    dark = sum(1 for v in data if v < 30)
    return mean, text, dark


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    box = region_from_env()
    os.makedirs(BURST, exist_ok=True)
    for f in glob.glob(os.path.join(g.OUT, 'frame_*.ppm')):
        try:
            os.remove(f)
        except OSError:
            pass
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
                print('[f2] reached %s at t=%ds; idle 3 s then burst'
                      % (kind, time.time() - t0), flush=True)
                time.sleep(3.0)
                open(g.GATE, 'w').close()
                time.sleep(2.5)
                try:
                    os.remove(g.GATE)
                except OSError:
                    pass
                time.sleep(0.5)
                analyze(box)
                return
            if kind == 'title':
                g.press(g.START)
            elif kind in ('disclaimer', 'other', 'results'):
                g.press(g.CIRCLE)
            elif kind in ('menu', 'loadlist', 'nameentry', 'confirm'):
                g.press(g.CIRCLE)
    finally:
        import subprocess
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        print('[f2] done', flush=True)


def analyze(box):
    fs = sorted(glob.glob(os.path.join(g.OUT, 'frame_*.ppm')))[-60:]
    print('[f2] %d burst frames, region %s' % (len(fs), box), flush=True)
    rows = []
    for p in fs:
        try:
            mean, text, dark = stats(p, box)
        except Exception as exc:
            print('[f2] %s unreadable: %s' % (os.path.basename(p), exc), flush=True)
            continue
        rows.append((p, mean, text, dark))
    if not rows:
        return
    # 逐帧打印：一屏够看，异常帧最容易在大列表里被眼睛抓住
    for p, mean, text, dark in rows:
        print('[f2]   %-22s mean=%6.2f text=%6d dark=%6d'
              % (os.path.basename(p), mean, text, dark), flush=True)
    texts = [r[2] for r in rows]
    means = [r[1] for r in rows]
    med_t = sorted(texts)[len(texts) // 2]
    med_m = sorted(means)[len(means) // 2]
    worst = sorted(rows, key=lambda r: r[2])[:3]
    print('[f2] median text=%d mean=%.2f' % (med_t, med_m), flush=True)
    for i, (p, mean, text, dark) in enumerate(worst):
        print('[f2] DIP %d: %s mean=%.2f text=%d (median %d, %.0f%%)'
              % (i, os.path.basename(p), mean, text, med_t,
                 100.0 * text / med_t if med_t else 0), flush=True)
    # 保存最差帧和它的前后邻居
    for i, (p, *_rest) in enumerate(worst):
        idx = rows.index((p,) + tuple(_rest))
        for off, tag in ((-1, 'prev'), (0, 'dip'), (1, 'next')):
            j = idx + off
            if 0 <= j < len(rows):
                try:
                    Image.open(rows[j][0]).save(
                        os.path.join(g.SHOTS, 'f2_%d_%s.png' % (i, tag)))
                except Exception:
                    pass
    # 直方图式结论：text 掉但 mean 稳 = 字丢了；mean 掉 text 稳 = 底板变暗
    print('[f2] verdict: text spread=%d..%d (median %d), mean spread=%.2f..%.2f (median %.2f)'
          % (min(texts), max(texts), med_t, min(means), max(means), med_m), flush=True)


if __name__ == '__main__':
    main()
