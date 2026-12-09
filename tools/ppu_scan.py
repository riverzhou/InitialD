#!/usr/bin/env python3
"""ppu_scan.py -- cheap static queries on a PPU EBOOT without a disassembler.

Used to answer "who calls this function / who points at this string" before
spending minutes in IDA.  Everything here is a byte-level pattern match on the
big-endian PowerPC encoding, so it is fast and dependency-free.

Queries:
    bl    TARGET            every `bl TARGET` (LK=1, AA=0) in code
    b     TARGET            every `b TARGET` and `bl TARGET`
    ptr   TARGET            every 4-byte big-endian word equal to TARGET
    toc   TARGET            D-form loads/stores off r2/r13 hitting TARGET
    str   TEXT              every occurrence of TEXT in the image
"""
import struct
import sys


class Elf:
    def __init__(self, path):
        self.d = open(path, "rb").read()
        d = self.d
        phoff, = struct.unpack(">Q", d[32:40])
        phnum, = struct.unpack(">H", d[56:58])
        self.segs = []
        self.entry, = struct.unpack(">Q", d[24:32])
        for i in range(phnum):
            o = phoff + i * 56
            t, = struct.unpack(">I", d[o:o + 4])
            off, va, _pa, fsz, _ms, _al = struct.unpack(">QQQQQQ", d[o + 8:o + 56])
            if t == 1 and fsz:
                self.segs.append((off, va, fsz))
        # TOC from the runtime stub area is 0x86a070 for this title; allow override
        self.toc = 0x86a070

    def va_of(self, off):
        for o, va, fsz in self.segs:
            if o <= off < o + fsz:
                return va + (off - o)
        return None

    def off_of(self, va):
        for o, va2, fsz in self.segs:
            if va2 <= va < va2 + fsz:
                return o + (va - va2)
        return None


def code_words(e):
    o0 = e.off_of(0x10200)
    o1 = e.off_of(0x7c0000)
    n = (o1 - o0) // 4
    return 0x10200, struct.unpack(">%dI" % n, e.d[o0:o0 + n * 4])


def q_bl(e, target, want_lk=None):
    base, words = code_words(e)
    out = []
    for i, w in enumerate(words):
        if (w >> 26) != 18:
            continue
        if want_lk is not None and (w & 1) != want_lk:   # LK is bit 0
            continue
        li = w & 0x03FFFFFC
        if li & 0x02000000:
            li -= 0x04000000
        addr = base + i * 4
        if addr + li == target:
            out.append(addr)
    return out


def q_ptr(e, target):
    pat = struct.pack(">I", target)
    out = []
    i = 0
    while True:
        i = e.d.find(pat, i)
        if i < 0:
            return out
        out.append(e.va_of(i))
        i += 1


def q_toc(e, target):
    disp = (target - e.toc) & 0xFFFF
    base, words = code_words(e)
    dform = {14: "addi", 15: "addis", 32: "lwz", 33: "lwzu", 34: "lbz", 35: "lbzu",
             36: "stw", 37: "stwu", 38: "stb", 39: "stbu", 40: "lhz", 41: "lhzu",
             42: "lha", 43: "lhau", 44: "sth", 45: "sthu", 48: "lfs", 50: "lfd",
             52: "stfs", 54: "stfd"}
    out = []
    for i, w in enumerate(words):
        op = w >> 26
        if op in dform and (w & 0xFFFF) == disp:
            ra = (w >> 16) & 0x1F
            if ra in (2, 13):
                out.append((base + i * 4, dform[op], (w >> 21) & 0x1F))
    return out


def q_str(e, text):
    pat = text.encode("latin1", "replace")
    out = []
    i = 0
    while True:
        i = e.d.find(pat, i)
        if i < 0:
            return out
        out.append(e.va_of(i))
        i += 1


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    e = Elf(sys.argv[1])
    op = sys.argv[2]
    arg = sys.argv[3]
    if op == "str":
        for va in q_str(e, arg):
            print(f"{va:#010x}")
    else:
        target = int(arg, 0)
        if op == "bl":
            hits = [(a, "bl") for a in q_bl(e, target)]
        elif op == "b":
            hits = [(a, "b") for a in q_bl(e, target, want_lk=False)]
        elif op == "ptr":
            hits = [(a, "ptr") for a in q_ptr(e, target)]
        elif op == "toc":
            hits = q_toc(e, target)
        else:
            print("unknown query")
            return 2
        for h in hits:
            print(" ".join(str(x) if not isinstance(x, int) else f"{x:#010x}" for x in h))
        print(f"-- {len(hits)} hit(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
