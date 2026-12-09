#!/usr/bin/env python3
"""func_diff.py -- compare two lifted PPU function tables by function body hash.

Establishing "are these two builds the same code, only shifted?" matters before
switching a port to a different disc revision: it tells us whether the previous
guest-address knowledge transfers and how many functions genuinely changed.

Usage: python tools/func_diff.py OLD.elf OLD.functions.json NEW.elf NEW.functions.json
"""
import hashlib
import json
import struct
import sys


class Elf:
    def __init__(self, path):
        self.data = open(path, "rb").read()
        d = self.data
        phoff, = struct.unpack(">Q", d[32:40])
        phnum, = struct.unpack(">H", d[56:58])
        self.segs = []
        for i in range(phnum):
            o = phoff + i * 56
            p_type, = struct.unpack(">I", d[o:o + 4])
            p_off, p_va, _pa, p_fsz, _msz, _al = struct.unpack(">QQQQQQ", d[o + 8:o + 56])
            if p_type == 1 and p_fsz:                       # PT_LOAD with file content
                self.segs.append((p_va, p_va + p_fsz, p_off))

    def read(self, va, n):
        for lo, hi, off in self.segs:
            if lo <= va and va + n <= hi:
                o = off + (va - lo)
                return self.data[o:o + n]
        return b""


def load(path):
    fns = json.load(open(path))
    out = []
    for f in fns:
        s = int(f["start"], 16)
        e = int(f["end"], 16)
        out.append((s, e, f.get("opd")))
    return out


def digest(elf, s, e):
    if e <= s or e - s > 0x40000:
        return None
    b = elf.read(s, e - s)
    if len(b) != e - s:
        return None
    return hashlib.sha1(b).hexdigest()


def main():
    a_elf, a_fns, b_elf, b_fns = sys.argv[1:5]
    ea, eb = Elf(a_elf), Elf(b_elf)
    fa, fb = load(a_fns), load(b_fns)
    print(f"functions: A={len(fa)}  B={len(fb)}")

    da = {}
    for s, e, opd in fa:
        h = digest(ea, s, e)
        if h:
            da.setdefault(h, []).append((s, e))
    db = {}
    for s, e, opd in fb:
        h = digest(eb, s, e)
        if h:
            db.setdefault(h, []).append((s, e))

    ha, hb = set(da), set(db)
    common = ha & hb
    print(f"unique bodies: A={len(ha)}  B={len(hb)}  identical={len(common)}")
    print(f"only in A={len(ha - hb)}  only in B={len(hb - ha)}")

    n_a = sum(len(da[h]) for h in ha)
    n_common_a = sum(len(da[h]) for h in common)
    print(f"A functions with byte-identical counterpart: {n_common_a}/{n_a}")

    # address delta for identical bodies
    deltas = {}
    for h in common:
        sa = da[h][0][0]
        sb = db[h][0][0]
        deltas.setdefault(sb - sa, 0)
        deltas[sb - sa] += 1
    top = sorted(deltas.items(), key=lambda kv: -kv[1])[:10]
    print("top address deltas (JP - ASIA):", [(f"{d:+#x}", c) for d, c in top])

    onlya = sorted(sa for h in (ha - hb) for sa, _ in da[h])
    onlyb = sorted(sb for h in (hb - ha) for sb, _ in db[h])
    print(f"\nfirst 15 only-in-A addresses: {[hex(x) for x in onlya[:15]]}")
    print(f"first 15 only-in-B addresses: {[hex(x) for x in onlyb[:15]]}")

    # write the mapping for later use
    mp = {}
    for h in common:
        sa = da[h][0][0]
        sb = db[h][0][0]
        mp[f"{sa:#x}"] = f"{sb:#x}"
    json.dump(mp, open("work/func_map_asia_to_jp.json", "w"), indent=0)
    print(f"\nwrote work/func_map_asia_to_jp.json ({len(mp)} entries)")


if __name__ == "__main__":
    main()
