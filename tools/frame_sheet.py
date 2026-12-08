#!/usr/bin/env python3
"""frame_sheet.py -- 把 LD_FRAME_DUMP 落下的一串 PPM 拼成一张联系表。

用法：
    python tools/frame_sheet.py work/outs/frames_z work/shots/sheet.png [--cols 4]

为什么需要它：D3D12 窗口用 PrintWindow 抓会死锁，用 CopyFromScreen 抓又会被前台窗口
挡住，所以"画面到底长什么样"只能靠运行时自己回读上屏面（LD_FRAME_DUMP）。
回读出来是一堆单帧 PPM，拼成一张才能一眼看出**序列**（fade in/out、换页顺序）。
"""
import argparse
import glob
import os

from PIL import Image, ImageDraw

TILE = (426, 240)
LABEL_BG = (20, 20, 20)
LABEL_FG = (0, 255, 120)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="LD_FRAME_DUMP 目录")
    ap.add_argument("out", help="输出 PNG")
    ap.add_argument("--cols", type=int, default=4)
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.src, "frame_*.ppm")))
    if not files:
        raise SystemExit(f"no frame_*.ppm under {args.src}")

    tiles = []
    for f in files:
        im = Image.open(f).convert("RGB").resize(TILE, Image.LANCZOS)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 96, 18], fill=LABEL_BG)
        d.text((4, 3), "f" + os.path.basename(f)[6:-4].lstrip("0"), fill=LABEL_FG)
        tiles.append(im)

    cols = max(1, args.cols)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * TILE[0], rows * TILE[1]), (12, 12, 12))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * TILE[0], (i // cols) * TILE[1]))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    sheet.save(args.out)
    print(f"{len(tiles)} frames -> {args.out} {sheet.size}")


if __name__ == "__main__":
    main()
