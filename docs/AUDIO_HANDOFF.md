# ADX2/SE 无声 —— 交接摘要（2026-12-12）

> 一句话：**目标未达成**（用户仍听不到 SE），但问题已从"整个音频系统"缩到
> **CRI（PPU）与 SPU 解码任务之间的一个字段交接**，并沿途修掉 7 个确定的运行时错误。
> 详情见 `docs/ENGINE_SOUND.md` 第 44–56 节（每轮实测与自我否证都在里面）。

---

## 1. 已经确定的事实（别重复排查）

| # | 事实 | 证据 |
|---|---|---|
| 1 | CriSr（image 1）的 LS 代码段与 RPCS3 **逐字节相同** | `work/lstime` vs RPCS3 dump 的 `ls_diff` |
| 2 | CRI 的 300 项对象表是**刚性镜像**（delta `0x1FC1B180`）| 整片堆对比 81% 字节一致 |
| 3 | 音频端口参数两边完全相同：`nChannel=8 / nBlock=8 / portSize=65536` | 两边 dump 直接读 `0xF65BE8` 与 `GetPortConfig` |
| 4 | 端口下混**包含中置/环绕**；`ch2` 恒 0 是 **guest 没写**，不是我们丢的 | `AUDIO_CHSTAT` 逐声道能量 |
| 5 | 菜单态 CriSr 停在 `pc=0x21494`（`stop 0x110`），**RPCS3 也一样**，属正常待命 | RPCS3 manifest 的 per-SPU pc |
| 6 | SE 解码走 **SPURS 任务**：镜像 `spu_0003_at_00798100.elf`，入口 `0x3078` | `[cellSpurs] CreateTask(id=1, entry=0x7A8100 …)` |
| 7 | 任务**确实在执行**（两次停下之间 LS 变化 9201 字节，任务库在算 lsPattern）| `SPU_TASK_LS_DUMP` 存前三次停下 |
| 8 | 任务参数/上下文/等待槽**全部正确** | 见第 3 节 |
| 9 | CRI 自己报 **`E08080900: Address of sound data from SPU is 0`**，累计 425 次 | 所有日志 |
| 10 | 游戏**确实在反复尝试播放 SE**（不是没请求） | 同上，425 次 |

## 2. 已修的 7 处运行时 bug

| # | 文件 | 问题 | 依据 | 行为 |
|---|---|---|---|---|
| 1 | `runtime/spu/spu_channels.c` | `stop 0x102`（线程退出）被当成暂停续跑 | 实测 200 次/50 s 僵尸循环 | 200 → **0** |
| 2 | `runtime/spu/spu_channels.c` | `stop 0x110`（收事件）服务被"永不 halt"规则挡住 | 事件从未送达 | 开始收到真事件 |
| 3 | `runtime/syscalls/sys_timer.c` | `sys_time_get_current_time` 返回开机秒数而非 Unix 纪元 | 差 56 年 | voice 槽 0 → **14**，与 RPCS3 逐字节一致 |
| 4 | `libs/spurs/spurs_taskset.c` | `TaskInfo.context` 缺 `alloc_ls_blocks` 低位 | RPCS3 `cellSpurs.cpp:4123` | 无 |
| 5 | `libs/spurs/cellSpurs.c` | `sizeContext` 取 r8（实为 r9 = `0x3D400`）| 调用点 `0x43D50C` 反汇编 | 无 |
| 6 | `libs/spurs/cellSpurs.c` | `eaContext` 取描述符地址而非 `*(r7)` | 同上 | 无 |
| 7 | `runtime/spu/spu_workload.c` | 任务 `r3` 从 `eaContext+0x10` 读（读到全 0 的上下文区）| SPURS 任务 ABI | 无 |

第 4–7 项都是**与实机调用点或 RPCS3 逐字对照**确认的错误，虽然没带来可听变化，但都属"本来就错"。

## 3. SE 任务侧的现状（全部已核对正确）

```
任务镜像    spu_0003_at_00798100.elf（代码 0x3000 起，入口 0x3078）
上下文区    0x11401980 / 0x1143ED80（各 250 KB，正好相邻 0x3D400）
sizeContext 0x3D400
任务 r3     00400000 00F60F00 00F60F7C 00F69080
等待槽      used=0x8000, task id 0/1, dir=2, taskset=0x11400080
事件标志    0xF60F80 / 0xF61200，与任务等待对象完全匹配
```

CRI 参数块（作为 `arg[1]` 交给任务）：

```
0x00F60F00: {1(状态), 0, 0, ctx=0x11401980, size=0x3D400, flagA=0xF60F80, flagB=0xF61000, obj=0xF60F7C}
             +0x04 / +0x08 全程为 0（两个时刻的 dump 都是）
```

## 3.1 后来又否证掉的三个假设（别重复）

| 假设 | 为什么被否掉 |
|---|---|
| 「等待对象 wobj=0，所以叫不醒」 | wobj=0 的是 **image 3**（SPURS 内核空闲循环，正常）；image 4 是 `0xF60F83`/`0xF61203`，合法 |
| 「任务 0 ms 工作，从未执行」 | 任务 LS 在两次停下之间变化 **9201 字节**，`ran=0ms` 只是毫秒取整 |
| 「SPU 写回没落到 guest 内存」 | PUT 监听实测：任务对 `0xF60F00` 做了完整 **GET→处理→PUT** |

## 3.2 因果链已经收敛成一条（第 158–159 轮）

```
outer+0x60       我们 0x2000 / 硬件 0x100        ← 谁写的仍未观测到
  → 描述符 +0x34（0x1111B960，硬件 0x30D36AE0）
    → attach(sub_37D328 @0x373DF4) 把尺寸抄进 +0x48
      → 每块判据 sub_373AA8(p) 读 p+0x38
         我们被 attach 置成 1，硬件是 0
        → sub_37D2B8: *(p+56)=1 当作系统调用号，硬件是 0
          → 判失败 → 打印 "Address of sound data from SPU is 0"
```

关键地址：`obj = 0x11000048`（CRI 根配置对象，用 `PS3_WRAP_RET=0x3727C8` 抓到的 r3），
`p = *(obj+0x40) = 0x1111B960`（硬件 `0x30D36AE0`）。

**已排除**：端口配置（两边 `portSize=0x10000`、`nch=8`、`nblk=8` 完全一致）、
SPU DMA 写回（PUT 监听 0 命中）、队列分支（`cellSpursQueuePushBody` 全程 0 次调用）。

## 4. 卡在哪（最后一个未解问题）

任务在跑、参数全对、事件也送达，但 **CRI 从 SPU 侧拿到的"声音数据地址"始终是 0**。

**报错是同步的**：`CreateTask(id=2)` 之后**没有任何 syscall** 就打印了 `E08080900` —— 
CRI 建完两个解码任务立刻检查某个值。

**未确定**：它读的是哪个字段。三个候选地址（上下文区 `0x11401980`、任务对象 `0xF60F7C`、
参数块 `0xF60F00`）的**读监听全部 0 命中**；`0xF60F00` 的 `+0x04`/`+0x08` 全程为 0 且无人写过。

## 5. 建议的下一步（按成本）

1. **对 `0xF60F08` 做写监听 + 在任务里断点**，确认它是否参与"有没有活"的判定（最便宜）；
2. 用 `PS3_SCTRACE` 抓 `E08080900` 出现**前一瞬**的 syscall 序列，看 CRI 在等什么；
3. 若都不是，才动大改：
   - 把 SPURS 内核当真正的 SPU 代码常驻运行（RPCS3 的做法），或
   - 在 HLE 里补齐内核入口的**上下文 save/restore + 状态机迁移**（`spurs_pm.c` 已有框架）。

## 6. 工具（都可用环境变量开关，默认为空）

| 探针 | 用途 |
|---|---|
| `SPU_TASK_LS_DUMP=<dir>` | 抓 SPURS 任务的前 3 次停下时的完整 256 KB LS |
| `SPURS_ATTR_REGS=1` | 打印 `_cellSpursTaskAttributeInitialize` 的全部参数寄存器 |
| `SPURS_TASKSET_TRACE=1` | 打印任务参数指向的内存与堆对象 |
| `AUDIO_CHSTAT=1` | 逐声道能量（判断"端口里有没有 SE"与"探针有没有把音频打死"）|
| `ID_VM_DUMP_LO/HI=<hex>` | 小范围高频 dump（抓 1 秒级音效必须）|
| `PS3_WWATCH=<ea>[,len]` / `PPU_RWATCH` / `PPU_WVAL` | 写/读/按值监听 |
| `PS3_COH_TRACE=<ea>` | 最底层 guest 写入监听 |
| `PS3_WRAP_RET/RANGE` | 间接调用参数与返回值（**直接 bl 调用拦不到**）|
| `SPU_PCHIT/PCPATH` | SPU 解释执行时的 PC 命中/路径 |
| `SPU_LS_DUMP=1` + `SPU_LS_DUMP_GATE=<file>` | 真实 SPU 线程的 LS 快照（**必须两个都设**）|
| `work/gdblive.py` | RPCS3 在线 GDB 控制台（断点/内存/寄存器）|
| `work/spu_xref.py` | SPU LS 反汇编/交叉引用（ELF 是 **ELF32**）|
| `work/ls_diff.py` | 两份 SPU LS 的差异 |

## 7. 踩过并记录的坑（会误导结论的那种）

1. **观察者效应**：arm 任何 store 监听都会把 `vm_inline_st_ok` 置 0，让每条 guest store 走 out-of-line，
   187 Hz 的混音线程被拖垮 ⇒ **音频直接消失**。任何"没看到"的结论都必须先做活性对照（`AUDIO_CHSTAT`）。
2. `PS3RECOMP_SPU_PUT_WATCH` 原来静默跳过 PUTL/原子行（已修）。
3. 页保护（`ppu_guard_page`）对**新提交的页**不生效，同页对照可证。
4. SPU 的 ELF 是 **ELF32**；按 ELF64 解析会一个段都读不出来。
5. 日志里 `image=N` 与 `spu_000N_*.elf` **差一位**（`image=4` 对应 `spu_0003`）。
6. `PS3_WRAP_RET` 只拦**间接调用**，直接 `bl` 调用拦不到。
7. `SPU_LS_DUMP_GATE` 必须与 `SPU_LS_DUMP` 同时设置才生效。
