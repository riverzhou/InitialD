#!/usr/bin/env python3
"""ida_decompile.py -- 反编译 EBOOT.elf 里某个 guest 地址所在的函数。

用法（必须用装了 idapro 的那个解释器）：

    .venv\Scripts\python.exe tools\ida_decompile.py 0x429B14 [-n 60]

输出：函数范围、伪代码（默认前 60 行）、所有调用者（xref），以及反编译失败的原因。
相对于 IDA GUI 的价值：可脚本化、可 diff、可批量；分析结果会缓存成 .i64 下次秒开。

注意：首次运行要对 9 MB 的 EBOOT 做自动分析（约 2-3 分钟，34,513 个函数）。
      分析结果写回同目录的 .i64，第二次起很快。不要在 GUI 里同时打开同一个文件
      （idalib 会锁库）。
"""
import argparse
import os
import sys

import idapro  # 必须先于任何 ida_* 模块导入

import ida_funcs
import ida_hexrays
import idautils
import ida_auto


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("addr", help="guest 地址，例如 0x429B14")
    ap.add_argument("elf", nargs="?", default=r"work\eboot\EBOOT.elf")
    ap.add_argument("-n", "--lines", type=int, default=60, help="伪代码打印行数")
    ap.add_argument("--xrefs", type=int, default=12, help="打印多少个调用者")
    args = ap.parse_args()

    ea = int(args.addr, 0)
    path = os.path.abspath(args.elf)
    if not os.path.isfile(path):
        sys.exit(f"ELF not found: {path}")

    if idapro.open_database(path, run_auto_analysis=True) != 0:
        sys.exit("idapro.open_database failed")
    try:
        ida_auto.auto_wait()
        f = ida_funcs.get_func(ea)
        if not f:
            sys.exit(f"no function at {hex(ea)} -- 地址可能落在数据/未识别区域内")
        print(f"func {hex(f.start_ea)}..{hex(f.end_ea)}  size={f.end_ea - f.start_ea}")
        cf = ida_hexrays.decompile(f.start_ea)
        if cf is None:
            print("decompile failed (hexrays 拿不到伪代码，可能需要按 F5 或用反汇编)")
        else:
            for line in str(cf).splitlines()[: args.lines]:
                print(line)
        xr = list(idautils.XrefsTo(f.start_ea, 0))
        print(f"-- {len(xr)} xref(s) --")
        for x in xr[: args.xrefs]:
            print(f"   from {hex(x.frm)}")
    finally:
        idapro.close_database(False)


if __name__ == "__main__":
    main()
