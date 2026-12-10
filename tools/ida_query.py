#!/usr/bin/env python3
"""ida_query.py -- batch reverse-engineering queries against one EBOOT.

Why batch: idalib re-runs auto analysis on every process start unless the
database is saved.  A 9 MB PPU EBOOT takes 2-3 minutes to analyse, so a
one-query-per-process workflow wastes almost all of its time.  This tool takes
many queries in one invocation and (with --save) persists the .i64 next to the
ELF, so later runs open in seconds.

Usage:
    .venv\\Scripts\\python.exe tools/ida_query.py work/eboot_jp/EBOOT.elf --save ^
        "str MOVIE.SFD" "xref 0x71db00" "dec 0x429b14 120" "dis 0x10230 20"

Query forms:
    str  TEXT            find string (ASCII, case-sensitive substring) -> ea
    xref EA [MAX]        code/data xrefs to EA, with enclosing function
    dec  EA [LINES]      decompile the function containing EA
    dis  EA [COUNT]      disassemble COUNT instructions at EA
    func EA              function bounds / flags / name
    callers EA [MAX]     direct callers of the function containing EA
    name EA              resolve a name at EA
"""
import argparse
import os
import sys

import idapro  # must be imported before any ida_* module

import ida_auto
import ida_bytes
import ida_funcs
import ida_hexrays
import ida_name
import ida_search
import idautils
import idc
import ida_xref


def fn_of(ea):
    f = ida_funcs.get_func(ea)
    if not f:
        return "?"
    return f"{f.start_ea:#x}..{f.end_ea:#x}"


def cmd_str(text, _args):
    """Locate every occurrence of TEXT by scanning the loaded image bytes."""
    import ida_ida

    out = []
    pat = text.encode("latin1", "replace")
    lo, hi = ida_ida.inf_get_min_ea(), ida_ida.inf_get_max_ea()
    cur = lo
    while True:
        cur = ida_search.find_binary(cur, hi, " ".join(f"{b:02X}" for b in pat), 16,
                                     ida_search.SEARCH_DOWN)
        if cur == idc.BADADDR:
            break
        out.append(f"{cur:#010x}  {fn_of(cur)}")
        cur += 1
        if len(out) >= 40:
            out.append("...")
            break
    return out


def cmd_xref(ea, args):
    n = int(args[0]) if args else 12
    out = []
    for x in idautils.XrefsTo(ea, 0):
        t = "code" if x.iscode else "data"
        out.append(f"from {x.frm:#010x} ({t}) in {fn_of(x.frm)}")
        if len(out) >= n:
            break
    return out or ["(no xrefs)"]


def cmd_dec(ea, args):
    n = int(args[0]) if args else 80
    f = ida_funcs.get_func(ea)
    if not f:
        return [f"no function at {ea:#x}"]
    text = ida_hexrays.decompile(f.start_ea)
    if text is None:
        return [f"decompile failed at {f.start_ea:#x}"]
    lines = str(text).splitlines()
    return [f"== {f.start_ea:#x}..{f.end_ea:#x} ({len(lines)} lines)"] + lines[:n]


def cmd_dis(ea, args):
    n = int(args[0]) if args else 20
    out = []
    cur = ea
    for _ in range(n):
        out.append(f"{cur:#010x}  {idc.GetDisasm(cur)}")
        nxt = idc.next_head(cur)
        if nxt <= cur:
            break
        cur = nxt
    return out


def cmd_func(ea, args):
    f = ida_funcs.get_func(ea)
    if not f:
        return [f"no function at {ea:#x}"]
    return [f"func {f.start_ea:#010x}..{f.end_ea:#010x} size={f.end_ea - f.start_ea} "
            f"name={idc.get_func_name(f.start_ea)} flags={f.flags:#x}"]


def cmd_callers(ea, args):
    n = int(args[0]) if args else 20
    f = ida_funcs.get_func(ea)
    if not f:
        return [f"no function at {ea:#x}"]
    out = []
    for x in idautils.XrefsTo(f.start_ea, ida_xref.XREF_ALL):
        out.append(f"from {x.frm:#010x} in {fn_of(x.frm)}")
        if len(out) >= n:
            break
    return out or ["(no callers)"]


def cmd_name(ea, args):
    return [f"{ea:#010x} {idc.get_name(ea) or '?'} / {ida_name.get_ea_name(ea)}"]


def cmd_mem(ea, args):
    """Dump raw words: `mem EA COUNT` -- guest .data, vtables, tables."""
    n = int(args[0]) if args else 16
    out = []
    for i in range(n):
        cur = ea + i * 4
        val = ida_bytes.get_dword(cur)
        extra = ""
        if val and 0x10000 <= val < 0x900000:
            nm = idc.get_func_name(val) or idc.get_name(val)
            if nm:
                extra = f"  -> {nm}"
        out.append(f"{cur:#010x}  {val:#010x}{extra}")
    return out


def cmd_vt(ea, args):
    """Follow one level of indirection, then dump the vtable words."""
    n = int(args[0]) if args else 16
    if args and len(args) > 1 and args[1] == "ptr":
        ea = ida_bytes.get_dword(ea)
        print(f"  [vt] pointer -> {ea:#010x}")
    return cmd_mem(ea, [str(n)])



def cmd_vtbl(ea, args):
    """Walk a PPC vtable: entries are pointers to {code,toc} descriptors.

    `vtbl EA COUNT` -> slot index, byte offset, code address, function name.
    """
    n = int(args[0]) if args else 16
    out = []
    for i in range(n):
        slot = ea + i * 4
        desc = ida_bytes.get_dword(slot)
        if not desc:
            out.append(f"slot {i:2d} @+{i*4:#04x}  (null)")
            continue
        code = ida_bytes.get_dword(desc)
        toc = ida_bytes.get_dword(desc + 4)
        nm = idc.get_func_name(code) or idc.get_name(code) or "?"
        out.append(f"slot {i:2d} @+{i*4:#04x}  desc {desc:#010x}  code {code:#010x} "
                   f"toc {toc:#010x}  {nm}")
    return out

COMMANDS = {
    "str": cmd_str,
    "xref": cmd_xref,
    "dec": cmd_dec,
    "dis": cmd_dis,
    "func": cmd_func,
    "callers": cmd_callers,
    "name": cmd_name,
    "mem": cmd_mem,
    "vt": cmd_vt,
    "vtbl": cmd_vtbl,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("elf", nargs="?", default=r"work\eboot\EBOOT.elf")
    ap.add_argument("queries", nargs="+")
    ap.add_argument("--save", action="store_true", help="save the .i64 after analysis")
    ap.add_argument("--no-analyze", action="store_true", help="skip auto analysis (fast, for saved dbs)")
    args = ap.parse_args()

    path = os.path.abspath(args.elf)
    if not os.path.isfile(path):
        sys.exit(f"ELF not found: {path}")

    if idapro.open_database(path, run_auto_analysis=not args.no_analyze) != 0:
        sys.exit("idapro.open_database failed")
    try:
        ida_auto.auto_wait()
        for q in args.queries:
            parts = q.split()
            op = parts[0]
            rest = parts[1:]
            fn = COMMANDS.get(op)
            if fn is None:
                print(f"?? unknown query: {q}")
                continue
            if op == "str":
                target = " ".join(rest)
                res = fn(target, [])
            else:
                ea = int(rest[0], 0)
                res = fn(ea, rest[1:])
            print(f"\n### {q}")
            for line in res:
                print(f"  {line}")
    finally:
        idapro.close_database(args.save)


if __name__ == "__main__":
    main()
