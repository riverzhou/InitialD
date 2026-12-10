#!/usr/bin/env python3
"""ida_decomp.py -- headless Hex-Rays decompilation of specific PS3 PPU functions.

Uses IDA's idalib (no GUI) so an agent can ask "what does 0x0C0A44 actually do?"
and get real C instead of reading 400k lines of lifted pseudo-assembly.

Run it with the venv python and PYTHONPATH pointing at IDA's idalib:

    PYTHONPATH="C:\\Program Files\\IDA Professional 9.4\\idalib\\python" \
        .venv/Scripts/python.exe tools/ida_decomp.py \
            work/eboot/EBOOT.elf -o work/ida/decomp 0xC0A44 0xC100C 0xC1314

First run analyzes the ELF (minutes) and leaves a database in `work/ida/db`;
later runs reopen it (seconds).

Options:
  --callers N     also decompile up to N direct callers of each address
  --follow 0xADDR also decompile the function at ADDR (a vtable target, say)
  --pseudo        skip Hex-Rays, dump the disassembly listing instead
"""

import argparse
import os
import sys

import idapro  # MUST be imported before any ida_* module

import ida_auto
import ida_bytes
import ida_funcs
import ida_hexrays
import ida_name
import ida_nalt
import idautils
import idc


def open_db(elf: str, db_dir: str) -> int:
    os.makedirs(db_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(elf))[0]
    idb = os.path.join(db_dir, base + ".i64")
    if os.path.exists(idb):
        print(f"[ida] reopening {idb}", flush=True)
        return idapro.open_database(idb, True)
    print(f"[ida] analyzing {elf} -> {idb} (this takes minutes)", flush=True)
    return idapro.open_database(elf, True)


def func_name(ea: int) -> str:
    n = ida_funcs.get_func_name(ea)
    if n:
        return n
    n = ida_name.get_name(ea)
    return n or f"sub_{ea:X}"


def decompile(ea: int, out_dir: str, pseudo: bool) -> str:
    f = ida_funcs.get_func(ea)
    if f is None:
        ida_funcs.add_func(ea)
        f = ida_funcs.get_func(ea)
    if f is None:
        print(f"[ida] no function at 0x{ea:X}", flush=True)
        return ""
    start = f.start_ea
    name = func_name(start)
    path = os.path.join(out_dir, f"{start:08X}_{name}.c")
    if pseudo:
        body = []
        cur = start
        while cur < f.end_ea:
            body.append(f"{cur:08X}  {idc.generate_disasm_line(cur, 0)}")
            cur = idc.next_head(cur, f.end_ea)
            if cur == idc.BADADDR:
                break
        text = "\n".join(body)
    else:
        try:
            cf = ida_hexrays.decompile(start)
        except Exception as exc:  # noqa: BLE001
            print(f"[ida] decompile 0x{start:X} failed: {exc}", flush=True)
            cf = None
        if cf is None:
            print(f"[ida] hexrays unavailable for 0x{start:X}", flush=True)
            return ""
        text = str(cf)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(f"// {name} @ 0x{start:08X}-0x{f.end_ea:08X}\n")
        fp.write(text)
        fp.write("\n")
    print(f"[ida] wrote {path} ({len(text)} bytes)", flush=True)
    return path


def callers(ea: int, limit: int) -> list[int]:
    out = []
    f = ida_funcs.get_func(ea)
    target = f.start_ea if f else ea
    for xref in idautils.CodeRefsTo(target, 0):
        if xref == target:
            continue
        cf = ida_funcs.get_func(xref)
        if cf and cf.start_ea not in out:
            out.append(cf.start_ea)
        if limit and len(out) >= limit:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("elf")
    ap.add_argument("-o", "--output", default="work/ida/decomp")
    ap.add_argument("--db", default="work/ida/db")
    ap.add_argument("--callers", type=int, default=0)
    ap.add_argument("--follow", action="append", default=[])
    ap.add_argument("--pseudo", action="store_true")
    ap.add_argument("addrs", nargs="*")
    args = ap.parse_args()

    elf = os.path.abspath(args.elf)
    if open_db(elf, os.path.abspath(args.db)) != 0:
        print("[ida] open failed", flush=True)
        return 1
    ida_auto.auto_wait()
    print("[ida] auto-analysis done", flush=True)
    if not args.pseudo and not ida_hexrays.init_hexrays_plugin():
        print("[ida] hexrays plugin not available, falling back to pseudo", flush=True)
        args.pseudo = True

    out_dir = os.path.abspath(args.output)
    os.makedirs(out_dir, exist_ok=True)

    todo = []
    for a in args.addrs:
        todo.append(int(a, 0))
    for a in args.follow:
        todo.append(int(a, 0))
    seen = set()
    queue = list(todo)
    while queue:
        ea = queue.pop(0)
        if ea in seen:
            continue
        seen.add(ea)
        if decompile(ea, out_dir, args.pseudo) and args.callers:
            for c in callers(ea, args.callers):
                if c not in seen:
                    queue.append(c)

    idapro.close_database()
    return 0


if __name__ == "__main__":
    sys.exit(main())
