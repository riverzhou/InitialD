"""Headless IDA: xrefs to given data addresses -> decompile the owning functions.

Usage (from the repo root):
  idat.exe -A -S"tools/ida_str_xref.py <outdir> 0x706B60,0x707740" work/eboot_jp/EBOOT.elf

For every address, prints each reference (code/data, from-EA, containing
function) and writes the decompilation of every distinct containing function to
<outdir>/fn_<ADDR>.c.  Written for the engine-sound hunt: the game has
EngineSound::start / EngineLevel / ExhaustLevel strings, and the question is
which code touches them and under what condition.
"""
import os
import sys

import idaapi
import idc
import idautils
import ida_funcs
import ida_hexrays


def log(m):
    print("[ida-str] " + m)
    sys.stdout.flush()


def main():
    argv = list(idc.ARGV)
    if len(argv) < 3:
        log("usage: ida_str_xref.py <outdir> <v1,v2,...>")
        idc.qexit(2)
        return
    outdir = argv[1]
    vals = [int(v.strip(), 0) for v in argv[2].split(",") if v.strip()]
    os.makedirs(outdir, exist_ok=True)

    log("waiting for auto-analysis")
    idaapi.auto_wait()
    try:
        ida_hexrays.init_hexrays_plugin()
    except Exception as e:
        log("hexrays init failed: %r" % (e,))

    lines = []
    funcs = set()
    for a in vals:
        got = 0
        for x in idautils.XrefsTo(a, 0):
            fn = ida_funcs.get_func(x.frm)
            fstart = fn.start_ea if fn else 0
            # the containing function may be reached through an OPD indirection
            lines.append("0x%08X <- 0x%08X %-4s fn=0x%08X %s"
                         % (a, x.frm, "CODE" if x.iscode else "DATA",
                            fstart, idc.get_func_name(fstart) if fstart else "?"))
            if fstart:
                funcs.add(fstart)
            got += 1
        lines.append("0x%08X refs=%d" % (a, got))

    with open(os.path.join(outdir, "xrefs.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    log("refs: " + "; ".join(lines))

    for fa in sorted(funcs):
        path = os.path.join(outdir, "fn_%08X.c" % fa)
        try:
            txt = ida_hexrays.decompile(fa)
        except Exception as e:
            txt = "/* decompile failed: %r */\n" % (e,)
        with open(path, "w", encoding="utf-8") as f:
            f.write("/* %s */\n" % idc.get_func_name(fa))
            f.write(str(txt) if txt else "/* empty */\n")
    log("decompiled %d function(s) into %s" % (len(funcs), outdir))
    idc.qexit(0)


main()
