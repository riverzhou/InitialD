#!/usr/bin/env python3
"""iso_extract.py -- plain ISO9660 (.iso) lister/extractor for PS3 disc images.

Why not 7-Zip: this Initial D image has a self-linked root directory that 7-Zip
refuses (ERROR = Self-linked directory).  Why not RPCS3: RPCS3 only *mounts*
disc images inside the emulated machine; it has no dump/extract path.  So we
parse ISO9660 directly -- 2048-byte logical sectors, one primary volume
descriptor at LBA 16, names in the primary tree with a ";1" version suffix.

Multi-extent files
------------------
PS3 discs hold files larger than one directory record can address as several
consecutive records with the same name: every record except the last has bit 7
(0x80) of the file-flags byte set, and the data is the concatenation of the
records' extents in order.  COURSE.AFS and INID4.AFS on this disc are like that.
Ignoring the flag silently truncates them to the *last* extent (a 1.2 GB file
becomes 205 MB), which then looks like a game bug.  `walk()` coalesces them and
`write()` writes every extent back to back.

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
FLAG_DIR = 0x02
FLAG_MULTI_EXTENT = 0x80


class Iso:
    """ISO9660 reader that prefers the Joliet (UCS-2) directory tree.

    The primary tree obeys ISO9660 level 1 name rules, so this disc's real names
    are mangled there: `FIT1KMATISSEV-B-U.FIT` becomes `FIT1KMATISSEV_B_U.FIT`
    and `SXE10_InteriorFix_genuine_00.ini` becomes `SXE10_INTERIORFIX_GENUINE_00.IN`.
    The title asks for the real names, so an extract from the primary tree yields
    whole directories the game cannot open (measured: the entire
    `data/FONT/FiT_FONT` set, every `-` turned into `_`), which the game answers
    with its "file read error" dialog.  The supplementary volume descriptor
    (escape %/@) carries the full names in UCS-2, and that is what we use.
    """

    def __init__(self, path, joliet=True):
        self.f = open(path, "rb")
        self.name = path
        self.f.seek(16 * SECTOR)
        vd = self.f.read(SECTOR)
        if vd[1:6] != b"CD001":
            raise SystemExit(f"not an ISO9660 image (VD magic {vd[1:6]!r} at LBA 16)")
        self.volume_blocks = struct.unpack("<I", vd[80:84])[0]
        self.ucs2 = False
        self.primary_root = self._root_record(vd)
        self.root = self.primary_root
        if joliet:
            svd = self._find_joliet()
            if svd is not None:
                self.root = self._root_record(svd)
                self.ucs2 = True

    def _find_joliet(self):
        for lba in range(17, 17 + 16):
            self.f.seek(lba * SECTOR)
            vd = self.f.read(SECTOR)
            if vd[1:6] != b"CD001" or vd[0] == 255:
                break
            if vd[0] == 2 and vd[88:91] in (b"%/@", b"%/C", b"%/E"):
                return vd
        return None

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

    def write(self, extents, out_path):
        """Write one file made of one or more (lba, size) extents."""
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        tmp = out_path + ".part"
        with open(tmp, "wb") as out, open(self.name, "rb") as src:
            for lba, size in extents:
                src.seek(lba * SECTOR)
                left = size
                while left > 0:
                    chunk = src.read(min(left, 4 << 20))
                    if not chunk:
                        raise SystemExit(f"short read while writing {out_path}")
                    out.write(chunk)
                    left -= len(chunk)
        os.replace(tmp, out_path)

    def raw_entries(self, lba, size):
        """Yield (name, is_dir, flags, lba, size) for one directory extent."""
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
            if name_len == 1 and raw in (b"\x00", b"\x01"):   # "." / ".."
                continue
            if self.ucs2:
                # Joliet: UCS-2 big-endian, no version suffix, may keep case
                name = raw.decode("utf-16-be", "replace").rstrip("\x00")
            else:
                name = raw.decode("ascii", "replace")
            if ";" in name:
                name = name.split(";", 1)[0]
            if name.endswith("."):               # trailing dot from empty ext
                name = name[:-1]
            yield name, bool(flags & FLAG_DIR), flags, ext, fsize

    def entries(self, lba, size):
        """Yield (name, is_dir, [(lba,size), ...]) with multi-extent coalesced."""
        pending_name = None
        pending_dir = False
        pending = []
        for name, is_dir, flags, ext, fsize in self.raw_entries(lba, size):
            if pending and (name != pending_name or is_dir):
                # previous group ended without clearing its flag; emit anyway
                yield pending_name, pending_dir, pending
                pending, pending_name = [], None
            if is_dir:
                yield name, True, [(ext, fsize)]
                continue
            if not pending:
                pending_name, pending_dir = name, False
            pending.append((ext, fsize))
            if not (flags & FLAG_MULTI_EXTENT):
                yield pending_name, False, pending
                pending, pending_name = [], None
        if pending:
            yield pending_name, pending_dir, pending

    def walk(self, lba=None, size=None, prefix=""):
        if lba is None:
            lba, size = self.root
        for name, is_dir, extents in self.entries(lba, size):
            path = f"{prefix}/{name}" if prefix else name
            total = sum(s for _l, s in extents)
            if is_dir:
                yield path, True, extents
                yield from self.walk(extents[0][0], extents[0][1], path)
            else:
                yield path, False, extents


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
    multi = 0
    for path, is_dir, extents in iso.walk():
        if is_dir:
            if args.list:
                print(f"[D] {path}")
            continue
        if args.only and not any(path.startswith(p) for p in args.only):
            continue
        if args.skip and any(path.startswith(p) for p in args.skip):
            continue
        count += 1
        size = sum(s for _l, s in extents)
        total += size
        if len(extents) > 1:
            multi += 1
        if args.list:
            note = f"  [{len(extents)} extents]" if len(extents) > 1 else ""
            print(f"    {path}  lba={extents[0][0]} {human(size)}{note}")
            continue
        if not args.outdir:
            raise SystemExit("need OUTDIR unless --list")
        dest = os.path.join(args.outdir, *path.split("/"))
        iso.write(extents, dest)
        print(f"[{count}] {path} ({human(size)}){' multi' if len(extents) > 1 else ''}", flush=True)

    if args.list:
        print(f"\n{count} file(s), {human(total)}, {multi} multi-extent")
    else:
        print(f"\nextracted {count} file(s), {human(total)} -> {args.outdir}")


if __name__ == "__main__":
    main()
