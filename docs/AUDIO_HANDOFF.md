# ADX2/SE 无声 —— 最终交接（2026-12-12）

> **结论：目标未达成**（用户仍听不到 SE）。
> 但失败点已从"整个音频系统黑箱"缩到**两条具体指令的选择上**，并沿途修掉 **9 处确定的运行时错误**。
> 完整过程（含 6 次自我否证）见 `docs/ENGINE_SOUND.md` 第 44–57 节。

---

## 1. 已经确定的事实（别重复排查）

| # | 事实 | 证据 |
|---|---|---|
| 1 | CriSr（SPU 渲染器）的 LS 代码段与 RPCS3 **逐字节相同** | `work/lstime` vs RPCS3 dump |
| 2 | CRI 300 项对象表是**刚性镜像**（delta `0x1FC1B180`）| 整片堆对比 81% 一致 |
| 3 | 音频端口参数两边**完全相同**：`nChannel=8 / nBlock=8 / portSize=0x10000` | 两边 dump 直接读 `0xF65C08` |
| 4 | 端口下混**包含中置/环绕**；`ch2` 恒 0 是 **guest 没写** | `AUDIO_CHSTAT` 逐声道能量 |
| 5 | 菜单态 CriSr 停在 `pc=0x21494`（`stop 0x110`），**RPCS3 也一样** | manifest 的 per-SPU pc |
| 6 | SE 解码是 **SPURS 任务**：镜像 `spu_0003_at_00798100.elf`，入口 `0x3078` | `[cellSpurs] CreateTask(id=1,…)` |
| 7 | 任务**确实在执行**（两次停下之间 LS 变化 9201 字节）| `SPU_TASK_LS_DUMP` |
| 8 | 任务的上下文区 / 参数 / r3 / 等待槽 / SPU↔guest 读写**全部实测正常** | 见 §3 |
| 9 | CRI 报 **`E08080900: Address of sound data from SPU is 0`**，每会话 3–4 次 | 所有日志 |

## 2. 已修的 9 处运行时 bug（全部有依据、全部无回归）

| # | 文件 | 问题 | 依据 | 行为 |
|---|---|---|---|---|
| 1 | `runtime/spu/spu_channels.c` | `stop 0x102`（线程退出）被当成暂停续跑 | 实测 200 次/50 s 僵尸循环 | 200 → **0** |
| 2 | `runtime/spu/spu_channels.c` | `stop 0x110`（收事件）服务被"永不 halt"规则挡住 | 事件从未送达 | 开始收到真事件 |
| 3 | `runtime/syscalls/sys_timer.c` | `sys_time_get_current_time` 返回开机秒数而非 Unix 纪元 | 差 56 年 | voice 槽 0 → **14**，与 RPCS3 逐字节一致 |
| 4 | `libs/spurs/spurs_taskset.c` | `TaskInfo.context` 缺 `alloc_ls_blocks` 低位 | RPCS3 `cellSpurs.cpp:4123` | 无 |
| 5 | `libs/spurs/cellSpurs.c` | `sizeContext` 取 r8（实为 r9 = `0x3D400`）| 调用点 `0x43D50C` 反汇编 | 无 |
| 6 | `libs/spurs/cellSpurs.c` | `eaContext` 取描述符地址而非 `*(r7)` | 同上 | 无 |
| 7 | `runtime/spu/spu_workload.c` | 任务 `r3` 从 `eaContext+0x10` 读（读到全 0 的上下文区）| SPURS 任务 ABI | 无 |
| 8 | `libs/spurs/cellSpurs.c` | taskset `wid` 硬编码 0；`wkl_flag_wait_task` 从不写 | RPCS3 `cellSpurs.cpp:3976-3981` | WAIT_SIGNAL 5 → 73 |
| 9 | `runtime/spu/spu_workload.c` | taskset 位状态机缺失（ready 永不清、waiting 永不置、`last_scheduled_task` 不打点）| RPCS3 `spuSpu.cpp:1476` | 同上 |

第 8/9 项修完后，**taskset 头 0x80 字节与硬件 dump 除实例指针外 0 差异**。

## 3. SE 任务侧现状（全部已核对正确）

```
镜像        spu_0003_at_00798100.elf（代码 0x3000 起，入口 0x3078）
上下文区    0x11401980 / 0x1143ED80（各 250 KB，正好相邻 0x3D400）
sizeContext 0x3D400       任务 r3  00400000 00F60F00 00F60F7C 00F69080
等待槽      used=0x8000, task id 0/1, dir=2, taskset=0x11400080
事件标志    0xF60F80 / 0xF61200，与任务等待对象完全匹配
CellSpurs 实例  wklState1/wklEvent1 = 0x02020000（与硬件相同）
```

## 4. 卡在哪（唯一未解问题）

报错判据已经追到指令级：

```c
/* sub_3727F8（每块混音回调） */
if (*(u32*)(obj + 0x40) != 0)  sub_371C20(obj);

/* sub_371C20 */
if (*(u32*)(obj + 72) == 1)                       // +0x48
    if (sub_373AA8(*(u32*)(obj + 64)) == 0)       // +0x40
        printf("Error(criAudio) = E08080900:Address of sound data from SPU is 0.");

/* sub_373AA8(p) */
if (*(u32*)(p + 0x90) == 1) return sub_37D0D8(p + 148, …);  // SPURS LF 队列推送
else                        return sub_37D2B8(p + 56, …);   // guest 系统调用
```

实测：`obj = 0x11000048`（用 `PS3_WRAP_RET=0x3727C8` 抓到），`p = 0x1111B960`（硬件 `0x30D36AE0`）。

| 字段 | 我们 | 硬件 |
|---|---|---|
| `p+0x38` | **1** | **0** |
| `p+0x40` | **2** | **0** |
| `p+0x94` | **0x11000010** | **0** |

`p+0x38` 的写者是 **`sub_37D328`（attach）**，调用点 `0x373DF4`，入参含 `p+0x34`。
**硬件那边 attach 没有发生**（三个字段都是 0）。

## 4.1 最后一个已证实的环节（第 167 轮）

attach 之前的那个虚调用已经抓到（新探针 `PS3_WRAP_RET_LR`，注意 `bctrl` 的 LR 是返回地址 `0x373DC8`）：

```
PS3_WRAP_RET=0x386448 PS3_WRAP_RET_LR=0x373DC8
[wrap-ret] fn=00386448 arg=1111B960/00000080/007448D0 ret=00000001 tid=1
```

`0x386448` = 描述符对象自己的 `vtable[0x10]`（`*(0x1111B960)=0x7D3810` → `+0x10` → OPD `0x858240`），
实现只是"能不能申请到 `4*p[9]` 字节"：成功返回 1 → 走 attach。

⇒ **这个检查两边都应当成功，所以硬件也执行了 attach**，但硬件终态 `p+0x38 = 0`。

**新假设（尚未验证）**：硬件在 attach 之后**解挂了（detach / 消费完成）**，我们的状态机停在"挂接态"
（`p+0x94` 我们留着 `0x11000010`、硬件是 0，也是旁证）。

## 5. 为什么停在这里（能力边界，不是没找）

剩下两个问题都卡在**工具看不到**：

1. **`0x373DCC` 那个虚调用的返回值**（决定要不要 attach）：
   目标已解出（`vtable 0x7D36B0 +0x10 → 0x3727C8`），但 `PS3_WRAP_RET`
   只记录到混音线程的调用，**`ps3_indirect_call` 的初始化期调用拿不到**。
2. **`outer+0x60 = 0x2000` 是谁写的**：PPU 写监听（18 次命中全是写 0）、
   SPU PUT 监听（0 命中）、HLE 端口配置（两边一致）**三条路径全部排除**，
   但同一次运行里"监听开着、dump 里值却在" ⇒ 写入绕过了 `vm_write*`。

## 6. 已否证的方向（别重复）

`wobj=0`（那只对 image 3 成立）、"任务 0 ms 工作"（`ran=0ms` 只是毫秒取整）、
"SPU 写回没落地"（PUT 监听实测有 GET→处理→PUT）、
"`outer+0x60` 流到描述符 `+0x34`"（10 ms 高频覆盖测试：描述符不变）、
"端口配置是 0x2000 的来源"（两边 `portSize` 完全一致）、
"r31+偏移是判据"（`r31` 是静态字符串表）。

## 7. 工具（环境变量开关，默认全关）

| 探针 | 用途 |
|---|---|
| `SPU_TASK_LS_DUMP=<dir>` | 抓 SPURS 任务前 3 次停下时的完整 256 KB LS |
| `SPURS_ATTR_REGS=1` | 打印 `_cellSpursTaskAttributeInitialize` 的全部参数寄存器 |
| `SPURS_TASKSET_TRACE=1` | 打印任务参数指向的内存 |
| `AUDIO_CHSTAT=1` | 逐声道能量（也用于判断"探针有没有把音频打死"）|
| `ID_VM_DUMP_LO/HI=<hex>` | 小范围高频 dump（文件偏移 = 客户机地址）|
| `PS3_WWATCH` / `PPU_RWATCH` / `PPU_WVAL` | 写 / 读 / 按值监听 |
| `PS3_WRAP_RET` / `PS3_WRAP_RANGE` | 间接调用的参数与返回值（**直接 bl 调用拦不到**）|
| `PS3RECOMP_SPU_PUT_WATCH` | SPU DMA PUT 监听（已修：不再漏掉 PUTL/原子行）|
| `SPU_LS_DUMP=1` + `SPU_LS_DUMP_GATE=<file>` | 真实 SPU 线程的 LS（**必须两个都设**）|
| `work/gdblive.py` | RPCS3 在线 GDB 控制台（断点/内存/寄存器）|
| `work/diff_race.py` | RPCS3 / 我方 dump 自动对齐 + 差异段列表 |
| `work/spu_xref.py` | SPU LS 反汇编（ELF 是 **ELF32**）|

## 8. 会误导结论的坑（都踩过）

1. **观察者效应**：arm 任何 store 监听都会把 `vm_inline_st_ok` 置 0，187 Hz 的混音线程被拖垮
   ⇒ **音频直接消失**。任何"没看到"的结论都要先做活性对照。
2. `PS3_WRAP_RET` 只拦**间接调用**，直接 `bl` 拦不到；而且 `ps3_indirect_call` 的初始化期调用也可能漏。
3. 页保护对**新提交的页**不生效。
4. SPU ELF 是 **ELF32**；按 64 位解析读不出段。
5. 日志 `image=N` 与 `spu_000N_*.elf` **差一位**。
6. `SPU_LS_DUMP_GATE` 必须与 `SPU_LS_DUMP` 同时设置。
7. **不要用终态 dump 推断初始化时刻的行为**（vtable 就是被这条骗过一次）。
8. `PPU_POKE` 是**周期性**写入（不是单次），但描述符在初始化时一次性抄走值——poke 时机窗口极窄。

## 9. 下一步建议（按成本排序）

0. **（最新）** 查"attach 之后谁来解挂"：`sub_373D78` 里 `0x373E18` 还有第二个 `sub_37D328` 调用
   （dst = `p+0x4C`），那很可能就是配对的 detach；确认它在我们的端口里是否执行、返回什么。

1. 给 `ps3_indirect_call` 加一层**可观测的返回值日志**（几行改动），拿到 `0x373DCC` 那次虚调用的返回；
   若返回非 0 ⇒ attach 应该执行，问题在更下游；若返回 0 ⇒ 我们的 `0x3727C8` 返回值与硬件不同，回到它的实现。
2. 用**硬件写保护 + VEH**（不是现有 PPU 探针）抓 `outer+0x60` 的写入者。
3. 若两条都通不了，再考虑 55.7 的大改（跑真 SPURS 内核 / 补齐 HLE 的上下文 save-restore）。
