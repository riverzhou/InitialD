#!/usr/bin/env python3
"""afs_extract.py -- CRI AFS container lister/extractor (Genki PS3 titles).

Layout (little endian):
    0x00  "AFS\0"
    0x04  u32 file count
    0x08  count * { u32 offset, u32 size }      (offsets are from file start)
    ...   file payloads, table is padded up to the first offset
    end   optional { u32 name_table_offset, u32 name_table_size } trailer;
          all-zero when the container carries no names (the case here --
          Initial D's MEDIA/*.AFS have no name table, so entries are numbered).

Usage:
    python tools/afs_extract.py FILE.AFS --list
    python tools/afs_extract.py FILE.AFS OUTDIR [--limit N] [--ext .bin]
"""
import argparse
import os
import struct
import sys


def read_table(path):
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) < 8 or head[:4] != b"AFS\x00":
            raise SystemExit(f"{path}: not a CRI AFS container (magic {head[:4]!r})")
        count = struct.unpack("<I", head[4:8])[0]
        raw = f.read(count * 8)
        if len(raw) != count * 8:
            raise SystemExit(f"{path}: truncated entry table")
        entries = [struct.unpack("<II", raw[i * 8:i * 8 + 8]) for i in range(count)]
        size = os.path.getsize(path)
        names = {}
        if size >= 8:
            f.seek(size - 8)
            t_off, t_len = struct.unpack("<II", f.read(8))
            if 0 < t_off < size and 0 < t_len <= size - t_off:
                f.seek(t_off)
                table = f.read(t_len)
                # name table: u16 offset-into-table per file, then NUL strings
                if t_len >= 2 * count:
                    offs = struct.unpack(f"<{count}H", table[:2 * count])
                    for i, o in enumerate(offs):
                        if o < len(table):
                            end = table.find(b"\x00", o)
                            if end < 0:
                                end = len(table)
                            nm = table[o:end].decode("ascii", "replace")
                            if nm:
                                names[i] = nm
    return entries, names


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024


def main():
    ap = argparse.ArgumentParser(description="CRI AFS lister/extractor")
    ap.add_argument("afs")
    ap.add_argument("outdir", nargs="?")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="only the first N entries")
    ap.add_argument("--ext", default=None, help="force output extension")
    ap.add_argument("--start", type=int, default=0)
    args = ap.parse_args()

    entries, names = read_table(args.afs)
    sel = entries[args.start:(args.start + args.limit) if args.limit else None]
    total = sum(size for _, size in entries)
    if args.list:
        for i, (off, size) in enumerate(sel, start=args.start):
            print(f"[{i:5d}] off=0x{off:08x} {human(size):>9}  {names.get(i, '')}")
        print(f"\n{len(entries)} entries, {human(total)} payload -> {os.path.basename(args.afs)}"
              f"{' (named)' if names else ' (unnamed)'}")
        return

    if not args.outdir:
        raise SystemExit("need OUTDIR unless --list")
    os.makedirs(args.outdir, exist_ok=True)
    with open(args.afs, "rb") as f:
        for i, (off, size) in enumerate(sel, start=args.start):
            base = names.get(i, f"{i:05d}")
            if args.ext:
                base = os.path.splitext(base)[0] + args.ext
            dest = os.path.join(args.outdir, base)
            f.seek(off)
            left = size
            with open(dest, "wb") as out:
                while left > 0:
                    chunk = f.read(min(left, 4 << 20))
                    if not chunk:
                        raise SystemExit(f"short read on entry {i}")
                    out.write(chunk)
                    left -= len(chunk)
            print(f"[{i:5d}] {base} ({human(size)})", flush=True)
    print(f"\nextracted {len(sel)} of {len(entries)} entries -> {args.outdir}")


if __name__ == "__main__":
    main()
