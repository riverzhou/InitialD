"""Headless IDA immediate scanner (idat.exe -A -S).

Usage:
  idat.exe -A -S"tools\ida_scan_imm.py <out.txt> 0x4002C0,0x2002C0" work\eboot_jp\EBOOT.elf

Scans every instruction of every function for operand values equal to one of
the given 32-bit constants and writes "<value> <func_ea> <insn_ea>" lines.
"""
import sys
import idaapi
import idc
import idautils
import ida_funcs
import ida_segment

def log(m):
    print("[ida-scan] " + m)
    sys.stdout.flush()

def main():
    argv = list(idc.ARGV)
    log("argv=" + repr(argv))
    if len(argv) < 3:
        log("usage: ida_scan_imm.py <out.txt> <v1,v2,...>")
        idc.qexit(2)
        return
    out = argv[1]
    vals = [int(v.strip(), 0) for v in argv[2].split(",") if v.strip()]
    vset = set(vals)
    log("waiting for auto-analysis")
    idaapi.auto_wait()
    log("scanning for " + ", ".join(hex(v) for v in vals))
    hits = []
    for ea in idautils.Heads():
        for i in range(3):
            try:
                v = idc.get_operand_value(ea, i)
            except Exception:
                continue
            if v in vset:
                fn = ida_funcs.get_func(ea)
                if fn is not None:
                    hits.append((v, fn.start_ea, ea))
    with open(out, "w", encoding="utf-8") as f:
        for v, fn, ea in hits:
            f.write("0x%08X 0x%08X 0x%08X\n" % (v, fn, ea))
    log("hits=%d -> %s" % (len(hits), out))
    idc.qexit(0)

main()
