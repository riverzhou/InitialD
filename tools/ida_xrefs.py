"""Headless IDA xref dump (idat.exe -A -S).

Usage: idat.exe -A -S"tools\ida_xrefs.py <out.txt> 0x4AF7C0,0x1CA280" EBOOT.elf
For each address, writes lines: "<ea> <from_ea> <type> <from_func>"
"""
import sys
import idaapi
import idc
import idautils
import ida_funcs
import ida_xref

def log(m):
    print("[ida-xrefs] " + m)
    sys.stdout.flush()

def main():
    argv = list(idc.ARGV)
    log("argv=" + repr(argv))
    if len(argv) < 3:
        log("usage: ida_xrefs.py <out.txt> <addr1,addr2,...>")
        idc.qexit(2)
        return
    out = argv[1]
    addrs = [int(a.strip(), 0) for a in argv[2].split(",") if a.strip()]
    idaapi.auto_wait()
    with open(out, "w", encoding="utf-8") as f:
        for ea in addrs:
            n = 0
            for x in idautils.XrefsTo(ea):
                fn = ida_funcs.get_func(x.frm)
                f.write("0x%08X 0x%08X %d 0x%08X\n" % (ea, x.frm, x.type,
                        fn.start_ea if fn else 0))
                n += 1
            log("0x%08X xrefs=%d" % (ea, n))
    idc.qexit(0)

main()
