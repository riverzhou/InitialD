# ADX2 / SE 无声 —— 最终交接（2026-12-13，200+ 轮调查后）

> **目标未达成**：用户实机听不到菜单音效与引擎声，BGM 正常。
> 但链路已被切成**可数的几段**，每段都有独立实测证据，且**只剩最后一段没确认**。
>
> - 完整过程（含 10 次自我否证）：`docs/ENGINE_SOUND.md` 第 44–62 节
> - 本文只留"能直接开始工作"的内容

---

## 1. 已确定的链路（每步都有实测）

```
游戏按键/进比赛
  → CRI 处理 SE 请求                                    ✅ 实测：cellSpursEventFlagSet 114 次 / 25 s
    → spu_taskset_signal_task                           ✅ 同样 114 次
      → SPU 解码任务被唤醒、运行 16 ms/块                ✅ 实测：WAIT_SIGNAL 217 次 / 30 s，ran=16ms
        → LS 里算出非零数据                              ✅ 实测：LS 0x2D181/0x30000/0x30983 有内容
          → **把 PCM DMA 出去**                          ❌ **断在这里**
```

**断点的证据**：

- 任务的 DMA 输出只有 8/16/64 字节的状态字
  （`0xF60F00` 64B、`0x1380E180` 16B、`0x138F4180` 8B）；
- **没有任何一次 PUT 指向 `0x114xxxxx`**（上下文区）；
- 而硬件 dump 里同一块（`+堆 delta` 后）**有真实 PCM**（浮点样本，菜单/比赛都有）；
- 硬件那份 SE 任务的 LS 数据区非零字节约 **14400**，我们约 **8294**（代码区完全一致：1803 vs 1819）。

## 2. 已修的 10 处运行时 bug（均有依据、全部无回归）

| # | 位置 | 问题 | 可观测变化 |
|---|---|---|---|
| 1 | `spu_channels.c` | `stop 0x102` 被当暂停续跑 | 僵尸循环 200 次/50s → **0** |
| 2 | `spu_channels.c` | `stop 0x110` 服务被"永不 halt"挡住 | 开始收到真事件 |
| 3 | `sys_timer.c` | 时间返回开机秒数而非 Unix 纪元 | voice 槽 0 → **14**，与 RPCS3 逐字节一致 |
| 4 | `spurs_taskset.c` | `TaskInfo.context` 缺 `alloc_ls_blocks` | — |
| 5 | `cellSpurs.c` | `sizeContext` 取错寄存器 | — |
| 6 | `cellSpurs.c` | `eaContext` 取描述符地址而非 `*(r7)` | — |
| 7 | `spu_workload.c` | 任务 `r3` 从全零上下文区读 | — |
| 8 | `cellSpurs.c` | taskset `wid` 硬编码 0、`wkl_flag_wait_task` 从不写 | WAIT_SIGNAL 5 → 73 |
| 9 | `spu_workload.c` | taskset 位状态机缺失（ready 永不晴、waiting 永不置）| 同上；taskset 头与硬件 **0 差异** |
| 10 | `spu_workload.c` | `WAIT_SIGNAL` 的 CV 超时 1000 ms → **1 ms** | 语义更正确，实测无行为变化 |

## 3. 已否证的方向（**不要重复**）

| 假设 | 否证方式 |
|---|---|
| `wobj=0` 是判据 | 只对 image 3 成立 |
| "任务 0 ms 工作" | `ran=0ms` 只是毫秒取整 |
| "SPU 写回没落地" | PUT 监听实测有 GET→处理→PUT 往返 |
| `outer+0x60` 的值流到描述符 `+0x34` | 10 ms 高频覆盖测试：描述符不变 |
| 端口配置是 `0x2000` 的来源 | 两边 `portSize=0x10000` 完全一致 |
| 堆复用陈旧数据 | 描述符构造前那块内存**全零** |
| 内联 store 绕过监听 | `vm_inline_st_ok=0`（arm 诊断时确实被关掉）|
| 运行时裸写路径 | 穷举全仓，没有写 CRI 堆的 |
| **"E08080900 = SE 静音的根因"** | 两边输入/邮箱状态相同；抑制该消息反而更糟 |
| **"SE 从未被请求"**（我当时用的指标是 q=5 轮询次数）| `cellSpursEventFlagSet` 实测 114 次/25 s，请求**确实在发生** |
| "按键不触发 SE"（用跨运行差分）| 跨运行差分无效；同运行 + 对照组的正确实验显示按键对 CRI 堆零影响，但**请求走的是 HLE 路径**，堆差分看不到 |

## 4. 关键地址与结构

```
CRI 根配置对象      obj = 0x11000048        (硬件 0x30C1B228，delta 0x1FC1B1E0)
描述符             p   = *(obj+0x40) = 0x1111B960
SE 工作描述符      0xF60F00: {1, 0, 0, ctx=0x11401980, size=0x3D400,
                      flagA=0xF60F80, flagB=0xF61000, obj=0xF60F7C, +0x24=0xF37D00, +0x28=0x5C}
SE 任务            镜像 work/spu/images/spu_0003_at_00798100.elf，入口 0x3078，taskset 0x11400080
上下文/输出区      0x11401980（硬件此处有 PCM，我们全零）
CRI 每块驱动       sub_374140（q=5 轮询，实际只跑了 1 次）
SE 驱动入口链       0x41E860 → 0x23D46C → 0x5C0CC8 → 0x238AA0 → 0x3727C8
                    → 0x370670 → 0x3768D8 → 0x378978 → 0x378390 → 0x374140
CE 表             0x110DB400（0x204 步长的对象表，初始化后不再变）
```

## 5. 工具（默认全关）

| 探针 | 用途 |
|---|---|
| `PS3_SAMPLE=<ms>` / `GCM_RATE=1` | 采样剖析 / 帧率（实测 **59.8 fps**，正常）|
| `SPU_PUTHIST` / `SPU_GETHIST` | DMA 目标/来源直方图（含 `srcNonZero`）|
| `SPU_TASK_LS_DUMP=<dir>` | SPURS 任务停下时的完整 256 KB LS |
| `SPU_SIG_STATS=1` | 每秒信号数 + 调用者（实测 29/s，来自我们自己的运行时）|
| `SPU_MBOX_EVENT` / `SPU_MBOX_SKIP_ZERO` | SPU→PPU 邮箱事件的投递开关（**别关**，关了音乐就没了）|
| `PS3_EVT_RECV_TRACE` / `PS3_EVT_SEND_STACK` | 队列收发内容 + 生产者栈 |
| `TTY_BT=<子串>` | **游戏自己打印某行时的精确 guest 栈（最有用）** |
| `ID_GUARD_EA` + `ID_GUARD_GATE` | 页级写保护（**已修好**，见 §6）|
| `ID_TASK_REARM=<n>` | 任务返回后的重挂预算（默认 4，0 = 关）|
| `ID_VM_DUMP_LO/HI/DIR/GATE` | 小范围高频 dump（文件偏移 = 客户机地址）|
| `PPU_WWATCH` / `PS3_WRAP_RET` / `PS3_WRAP_RET_LR` | 写监听 / 间接调用参数与返回值 / 按调用者过滤 |

## 6. 会误导结论的坑（全部踩过）

1. **`ppu_guard_page` 曾经只能 arm 一次**（`if (s_guard_page) return;`）。
   第一次 arm 发生在 `sys_memory_allocate` 之前，之后那次 `MEM_COMMIT` 把保护改回可写，
   **页保护从头到尾是死的**，却一直报"没有写者"。**已修**（允许重 arm），修完立刻抓到写者。
2. 页保护的 VEH 记录一次后会把页恢复可写，下次重 arm 在 ~50 ms 后 ⇒ **每周期只抓第一笔写**。
3. **HLE 用 `vm_to_host` 裸写**（`write_be32` 等），**`PPU_WWATCH` 看不见这些写**。
   监听 guest 内存必须同时覆盖 `vm_write*` 和 HLE 裸写。
4. `PS3_WRAP_RET` 只拦间接调用；`bctrl` 的 LR 是**返回地址**（差 4 字节就查不到）。
5. **日志上限会被热点吃满**（`PS3_WRAP_RET` 前 200 条可能是混音线程的），
   必须用 `PS3_WRAP_RET_LR` 之类按调用者过滤。
6. **动态结构不能跨阶段/跨运行比较**（菜单 vs 比赛、两次独立运行）。
   我在这上面栽了三次：两次按键差分、一次 vtable 推断。
   **差分实验必须在同一次运行内 + 有对照组**。
7. **错误指标会否证正确的事实**：我用"q=5 轮询次数"推断"SE 从未被请求"，
   而真正的请求走 `cellSpursEventFlagSet`（HLE 路径），堆差分和 q=5 都看不到。
8. SPU ELF 是 **ELF32**；`image=N` 与 `spu_000N_*.elf` **差一位**；
   `SPU_LS_DUMP_GATE` 必须与 `SPU_LS_DUMP` 同时设置。
9. 观察者效应：arm 任何 store 监听都会把 `vm_inline_st_ok` 置 0，
   187 Hz 混音线程被拖垮 ⇒ **音频消失**。任何"没看到"的结论都要先做活性对照。

## 6.5 最后一个未解差异（第 205 轮，最干净的一次对比）

同一阶段（菜单）、同一份工作描述符（`0xF60F00` 两边逐字节相同，含 `size=0x3D400`），
按各自描述符里记录的 context EA 比内容：

| | 非零字 |
|---|---|
| 我们 `context = 0x11401980` | **0 / 1024** |
| 硬件 `context = 0x310D3700` | **828 / 1024** |

页保护显示：context **之前**的 0x960 字节被写了 591 次，**context 本身从未被任何代码写过**。

运行时的注释也印证了这个方向（`spu_workload.c:1874`）：

> "The policy module restores the task context from a save buffer into LS 0xB200;
> LS[0xBEC0] = ctxbuf + 0xCC0."

⇒ **硬件上，SPURS 的策略模块会把任务状态存进/取出 context 缓冲区；我们的运行时直接派发任务、
从不做这套 save/restore，所以 context 一直是空的。**

这是目前**最具体、最可验证**的差异：同阶段、同结构、按逻辑 EA 对齐，不依赖任何跨运行假设。

## 6.6 最终因果链（第 216–217 轮，pc 采样 + 收包日志）

```
游戏按键 / 引擎运转
  → CRI 处理 → cellSpursEventFlagSet 通知 image 4       ✅ 698 次 / 80 s（比赛）
    → image 4 被唤醒、运行 16 ms/块                        ✅
      → 它算出数据，但只写 8/16 字节状态字                  ❌ 无 PCM
  → CRI 的 SE 驱动 sub_374140 只在"有 voice"时才跑
    → 20 秒里只跑了 1 次（0x378390 在空表上直接跳过）
      → 只发出 2 个 port_send 工作项
        → 渲染器 image 1 收 2 个就再没工作 → halt 在 LS 0x21490
```

**关键实测（可复现）**：

| 命令 | 结果 |
|---|---|
| `SPU_PCSAMPLE=4` 跑 90 s（含比赛）| image 1 **17676 个样本全在 pc=0x21490** |
| `SPU_STOP_DUMP=1` | 全运行只有 **3** 次 stop，全是 `img=1 pc=0x21490 code=0x110` |
| `SPU_RECV_LOG=1` | image 1 只收到 **2** 个工作项（`q=3 got=1`，EA 与 port_send 一致）|
| `SPU_SIG_STATS=1` | 信号 29/s，但**来自我们自己的运行时**，不是 CRI |

**所以：绑定、唤醒、`stop 0x110` 处理都是对的；渲染器只是没有工作可做。**
上游 CRI 的 SE 驱动因为它那张 `0x204` 步长的 voice 表是空的而跳过——
**"voice 为什么没被创建"是唯一没有答案的问题**，而它不在这几层里。

## 7. 下一步（按价值排序）

1. **跟踪任务构造的 DMA 命令**（LS 里的 `mfc_put` 描述符 / `wrch MFC_CMD` 的 LSU 数据），
   看它到底想往哪写、写多少。这能一次性区分：
   - 它**不想发**（判定无输出）→ 查它的输出条件（voice 数/音量）；
   - 它**想发但被我们丢掉** → 查 `mfc_do_transfer` 的丢弃路径。
2. 若确认"不想发"，回到 CRI 的 voice 参数：SE 请求虽然到了，
   但 voice 的**音量/采样率/输出总线**可能被设成 0（这能解释"算出数据但不输出"）。
3. 对照硬件那份 SE 任务的 **LS 数据区**（18403 vs 8294 非零字节）逐段比对，
   找出我们少算的那部分是什么。

## 8. 本次会话（第 180–223 轮）对运行时改动的清单

`ps3recomp/` 下 6 个文件、+257/−13 行，**只有一处是行为改动，其余全是默认关闭的探针**：

| 文件 | 改动 | 性质 |
|---|---|---|
| `runtime/spu/spu_workload.c` | `WAIT_SIGNAL` 的条件变量超时 1000 ms → **1 ms** | **行为**（更符合"PPU 直接 store 唤醒"的语义；实测无行为变化）|
| `runtime/ppu/ppu_loader.cpp` | 页保护**允许重 arm**（原来只能 arm 一次，导致整场调查页保护是死的）| **修复** |
| `runtime/ppu/ppu_loader.cpp` | `PS3_WRAP_RET_LR`（按调用者过滤）| 探针 |
| `runtime/ppu/ppu_loader.cpp` | `ID_TTY_DUMP` / `ID_STACKSCAN` / `ID_FRAME` | 探针 |
| `runtime/spu/spu_dma.h` | `ID_PUTSRC` / `ID_PUTVERIFY` | 探针 |
| `runtime/syscalls/sys_event.c` | `ID_SENDDUMP`、`PS3_EVT_RECV_TRACE` 加 lr/跳过 | 探针 |
| `libs/spurs/cellSpurs.c` | QueuePop 载荷打印 | 探针 |
| `runtime/spu/spu_channels.c` | `SPU_PCSAMPLE` 改为毫秒 | 探针 |

**除页保护重 arm 那一处修复外，其余都不改变正常运行行为**（全部由环境变量开启，默认关闭）。
