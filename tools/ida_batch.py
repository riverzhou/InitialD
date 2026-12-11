"""Headless IDA batch decompiler (idat.exe -A -S).

Usage (from the repo root):
  "C:\Program Files\IDA Professional 9.4\idat.exe" -A -S"tools\ida_batch.py <outdir> 0x10CBB4,0x4B19EC" work\eboot_jp\EBOOT.elf

Arguments after the script path are passed to IDA and appear in idc.ARGV.
Each address is decompiled and written to <outdir>/fn_<ADDR>.c.  Runs after
auto-analysis (auto_wait), then exits -- no server, no GUI.
"""
import os
import sys
import time

import idaapi
import idc
import ida_hexrays
import ida_funcs

def log(msg):
    print("[ida-batch] " + msg)
    sys.stdout.flush()

def main():
    argv = list(idc.ARGV)
    log("argv=" + repr(argv))
    if len(argv) < 3:
        log("usage: ida_batch.py <outdir> <addr1,addr2,...>")
        idc.qexit(2)
        return
    outdir = argv[1]
    addrs = [a.strip() for a in argv[2].split(",") if a.strip()]
    if not os.path.isdir(outdir):
        os.makedirs(outdir, exist_ok=True)

    log("waiting for auto-analysis")
    idaapi.auto_wait()
    log("analysis done, decompiling %d functions" % len(addrs))
    if not ida_hexrays.init_hexrays_plugin():
        log("hexrays init failed")
        idc.qexit(3)
        return
    ok = 0
    for a in addrs:
        ea = int(a, 0)
        fn = ida_funcs.get_func(ea)
        if fn is None:
            log("no function at %s" % a)
            continue
        fname = "fn_%08X" % fn.start_ea
        try:
            cf = ida_hexrays.decompile(fn.start_ea)
            if cf is None:
                log("decompile NULL at %s" % a)
                continue
            text = str(cf)
            with open(os.path.join(outdir, fname + ".c"), "w", encoding="utf-8") as f:
                f.write(text)
            ok += 1
            log("wrote %s.c (%d lines)" % (fname, len(text.splitlines())))
        except Exception as e:
            log("decompile failed at %s: %r" % (a, e))
    log("done: %d/%d" % (ok, len(addrs)))
    idc.qexit(0)

main()
