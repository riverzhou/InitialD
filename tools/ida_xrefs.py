#!/usr/bin/env python3
"""ida_xrefs.py -- 列出引用某个 guest 地址的所有位置（数据/代码都行）。

用法：.venv\Scripts\python.exe tools\ida_xrefs.py 0x00F61000
输出：每个 xref 的地址、类型、所在函数起始地址与名字，便于接着反编译那个函数。
"""
import sys

import idapro
import ida_funcs
import idautils
import ida_auto
import ida_bytes
import idc


def main():
    if len(sys.argv) < 2:
        print("usage: ida_xrefs.py <guest addr> [elf]")
        return 2
    target = int(sys.argv[1], 0)
    elf = sys.argv[2] if len(sys.argv) > 2 else r"work\eboot\EBOOT.elf"

    idapro.open_database(elf, True)
    ida_auto.auto_wait()

    n = 0
    for xr in idautils.XrefsTo(target, 0):
        fn = ida_funcs.get_func(xr.frm)
        fstart = fn.start_ea if fn else 0
        name = idc.get_func_name(fstart) if fstart else "?"
        print("from 0x%08X type=%d func=0x%08X %s" % (xr.frm, xr.type, fstart, name))
        n += 1
    print("total xrefs: %d" % n)
    idapro.close_database(False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
