#!/usr/bin/env python3
"""lifted_calls.py -- call graph of a guest function, read straight from the
lifted C++ instead of a decompiler.

The lifter emits one `void func_<ADDRESS>(ppu_context* ctx)` per guest
function, and every call site is a literal `func_<ADDRESS>(ctx)`.  That makes
the lifted tree a complete, byte-faithful call graph: no analysis pass, no
decompiler warm-up, and the HLE stubs (addresses from EBOOT.imports.json) can
be resolved to `library.NID -> name` so a listing reads like real code.

Usage:
    python tools/lifted_calls.py 0x132e38              # direct callees
    python tools/lifted_calls.py 0x132e38 --depth 3    # expand recursively
    python tools/lifted_calls.py 0x132e38 --all        # include libc helpers
"""
import argparse
import glob
import json
import os
import re
import sys

RECOMP = "work/recompiled"
OUT = "work/out_jp"


def load_imports():
    path = os.path.join(OUT, "EBOOT.imports.json")
    if not os.path.isfile(path):
        return {}
    sys.path.insert(0, os.path.join("ps3recomp", "tools"))
    try:
        import nid_database as nd

        db = {nid: (mod, name) for nid, mod, name in nd.get_default_db().all_entries()}
    except Exception:
        db = {}
    out = {}
    for e in json.load(open(path)):
        nid = int(e["nid"], 16)
        mod, name = db.get(nid, ("?", "?"))
        out[int(e["stub"], 16)] = f"{e['library']}.0x{nid:08X} -> {name}"
    return out


FUNC_RE = re.compile(r"^void func_([0-9A-Fa-f]{8})\(ppu_context\* ctx\) \{$", re.M)
CALL_RE = re.compile(r"func_([0-9A-Fa-f]{8})\(ctx\)")


class Lifted:
    def __init__(self, root):
        self.body = {}
        for path in glob.glob(os.path.join(root, "*.cpp")):
            text = open(path, encoding="utf-8", errors="replace").read()
            marks = list(FUNC_RE.finditer(text))
            for i, m in enumerate(marks):
                start = m.start()
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                self.body[int(m.group(1), 16)] = text[start:end]

    def calls(self, addr):
        """Callees in call order, de-duplicated but counting repeats."""
        b = self.body.get(addr)
        if b is None:
            return None
        seen = []
        counts = {}
        for m in CALL_RE.finditer(b):
            t = int(m.group(1), 16)
            counts[t] = counts.get(t, 0) + 1
            if t not in seen:
                seen.append(t)
        return [(t, counts[t]) for t in seen]

    def indirect(self, addr):
        b = self.body.get(addr) or ""
        return b.count("ps3_indirect_call") + b.count("g_trampoline_fn =")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("addr")
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--recomp", default=RECOMP)
    ap.add_argument("--all", action="store_true", help="also show libc-style helpers below 0x80000")
    ap.add_argument("--indirect", action="store_true", help="mark functions that call through pointers")
    args = ap.parse_args()

    imports = load_imports()
    lf = Lifted(args.recomp)
    root = int(args.addr, 0)

    if root not in lf.body:
        sys.exit(f"no lifted body for {root:#x} (not a lifted function start?)")

    def label(a):
        if a in imports:
            return f"HLE {imports[a]}"
        return ""

    def walk(addr, depth, prefix=""):
        calls = lf.calls(addr)
        if calls is None:
            print(f"{prefix}{addr:#010x}  (no body)")
            return
        ind = lf.indirect(addr)
        note = f"  [{ind} indirect]" if ind and args.indirect else ""
        print(f"{prefix}{addr:#010x}{note}")
        for t, n in calls:
            if not args.all and t < 0x80000 and t not in imports:
                continue
            tag = label(t)
            x = f" x{n}" if n > 1 else ""
            print(f"{prefix}  -> {t:#010x}{x}  {tag}")
            if depth > 1 and t not in imports:
                walk(t, depth - 1, prefix + "     ")

    walk(root, args.depth)


if __name__ == "__main__":
    main()
