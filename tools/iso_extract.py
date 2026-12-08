#!/usr/bin/env python3
"""iso_extract.py -- plain ISO9660 (.iso) lister/extractor for PS3 disc images.

Why not 7-Zip: this Initial D image has a self-linked root directory that 7-Zip
refuses (ERROR = Self-linked directory).  Why not RPCS3: RPCS3 only *mounts*
disc images inside the emulated machine; it has no dump/extract path.  So we
parse ISO9660 directly -- 2048-byte logical sectors, one primary volume
descriptor at LBA 16, names in the primary tree with a ";1" version suffix.

Usage:
    python tools/iso_extract.py IMAGE.iso --list
    python tools/iso_extract.py IMAGE.iso OUTDIR [--only PREFIX] [--skip PREFIX]
    python tools/iso_extract.py IMAGE.iso OUTDIR --only PS3_GAME/USRDIR/MEDIA
"""
import argparse
import os
import struct
import sys

SECTOR = 2048


class Iso:
    def __init__(self, path):
        self.f = open(path, "rb")
        self.f.seek(16 * SECTOR)
        vd = self.f.read(SECTOR)
        if vd[1:6] != b"CD001":
            raise SystemExit(f"not an ISO9660 image (VD magic {vd[1:6]!r} at LBA 16)")
        self.root = self._root_record(vd)
        self.volume_blocks = struct.unpack("<I", vd[80:84])[0]

    @staticmethod
    def _root_record(vd):
        rec = vd[156:156 + 34]
        return struct.unpack("<I", rec[2:6])[0], struct.unpack("<I", rec[10:14])[0]

    def read(self, lba, size):
        self.f.seek(lba * SECTOR)
        left = size
        chunks = []
        while left > 0:
            chunk = self.f.read(min(left, 1 << 20))
            if not chunk:
                raise SystemExit(f"short read at LBA {lba}")
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks)

    def write(self, lba, size, out_path):
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        tmp = out_path + ".part"
        with open(tmp, "wb") as out, open(self.f.name, "rb") as src:
            src.seek(lba * SECTOR)
            left = size
            while left > 0:
                chunk = src.read(min(left, 4 << 20))
                if not chunk:
                    raise SystemExit(f"short read while writing {out_path}")
                out.write(chunk)
                left -= len(chunk)
        os.replace(tmp, out_path)

    def entries(self, lba, size):
        """Yield (name, is_dir, lba, size) for one directory extent."""
        data = self.read(lba, size)
        off = 0
        while off < len(data):
            length = data[off]
            if length == 0:                      # padding to next sector
                off = (off // SECTOR + 1) * SECTOR
                continue
            rec = data[off:off + length]
            off += length
            ext = struct.unpack("<I", rec[2:6])[0]
            fsize = struct.unpack("<I", rec[10:14])[0]
            flags = rec[25]
            name_len = rec[32]
            raw = rec[33:33 + name_len]
            if name_len in (1,) and raw in (b"\x00", b"\x01"):
                continue
            name = raw.decode("ascii", "replace")
            if ";" in name:
                name = name.split(";", 1)[0]
            if name.endswith("."):               # trailing dot from empty ext
                name = name[:-1]
            yield name, bool(flags & 0x02), ext, fsize

    def walk(self, lba=None, size=None, prefix=""):
        if lba is None:
            lba, size = self.root
        for name, is_dir, ext, fsize in self.entries(lba, size):
            path = f"{prefix}/{name}" if prefix else name
            if is_dir:
                yield path, True, ext, fsize
                yield from self.walk(ext, fsize, path)
            else:
                yield path, False, ext, fsize


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024


def main():
    ap = argparse.ArgumentParser(description="ISO9660 lister/extractor")
    ap.add_argument("image")
    ap.add_argument("outdir", nargs="?")
    ap.add_argument("--list", action="store_true", help="list contents only")
    ap.add_argument("--only", action="append", default=[], help="extract only paths with this prefix (repeatable)")
    ap.add_argument("--skip", action="append", default=[], help="skip paths with this prefix (repeatable)")
    args = ap.parse_args()

    iso = Iso(args.image)
    count = 0
    total = 0
    for path, is_dir, lba, size in iso.walk():
        if is_dir:
            if args.list:
                print(f"[D] {path}")
            continue
        if args.only and not any(path.startswith(p) for p in args.only):
            continue
        if args.skip and any(path.startswith(p) for p in args.skip):
            continue
        count += 1
        total += size
        if args.list:
            print(f"    {path}  lba={lba} {human(size)}")
            continue
        if not args.outdir:
            raise SystemExit("need OUTDIR unless --list")
        dest = os.path.join(args.outdir, *path.split("/"))
        iso.write(lba, size, dest)
        print(f"[{count}] {path} ({human(size)})", flush=True)

    if args.list:
        print(f"\n{count} file(s), {human(total)}")
    else:
        print(f"\nextracted {count} file(s), {human(total)} -> {args.outdir}")


if __name__ == "__main__":
    main()
