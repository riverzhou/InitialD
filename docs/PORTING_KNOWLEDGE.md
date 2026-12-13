# PS3 游戏静态重编译移植：知识手册

> 来源：**INITIAL D EXTREME STAGE (BLJM60055)** 从"全白画面"到"画面 + 音效 + 引擎声全部正常"的完整开发过程。
> 目标读者：准备用 **ps3recomp** 移植下一款 PS3 游戏的人。
> 本文只写**被验证过**的东西；不确定的地方会明确标注。
> 配套：`PITFALLS.md`（踩坑日记）、`ENGINE_SOUND.md`（本作音效的完整排查记录）。

---

## 目录

1. [心智模型：静态重编译到底在做什么](#1-心智模型静态重编译到底在做什么)
2. [工具链与环境](#2-工具链与环境)
3. [移植的六个阶段](#3-移植的六个阶段)
4. [观察手段：这是最重要的一章](#4-观察手段这是最重要的一章)
5. [图形：RSX + cellResc](#5-图形rsx--cellresc)
6. [音频：CRI ADX2 / SPURS](#6-音频cri-adx2--spurs)
7. [存档、输入、系统层](#7-存档输入系统层)
8. [工作方法：如何不浪费 400 轮](#8-工作方法如何不浪费-400-轮)

---

## 1. 心智模型：静态重编译到底在做什么

### 1.1 三件事，不要混

| 层 | 它做什么 | 出问题时你怎么看 |
|---|---|---|
| **Lift（重编译）** | 把 PPU/SPU 机器码翻成 C/C++，**语义必须逐位等价** | 几乎不会错；错了会立刻崩，不会"静默算错" |
| **HLE（高层仿真）** | 用宿主代码实现 PS3 固件 API（`cellFs`/`cellSpurs`/`cellGcmSys`…） | **绝大多数移植问题在这里** |
| **Port（游戏层）** | 加载 ELF、注册函数、帧循环、以及**本作特有的 workaround** | 你写的那部分 |

**这一条能省你几百小时：**

> **画面/声音"不对"几乎永远不是 lift 错了，而是某个 HLE 函数的语义与真机不一致。**

**证据**：本作最终确认，SPU 浮点运算 1.9 亿个 lane **零不符**；PPU 侧内存检查点逐字节与硬件一致；
而 bug 出在运行时把两种事件**投进了同一个队列**（见 §6.5）。

### 1.2 什么能改，什么不能改

```
port/            ← 你的。随便改
ps3recomp/       ← 上游。改要记录原因，并尽量做成通用修复
work/recompiled/ ← 生成物。改了会被覆盖，永远不要手改
work/spu/        ← 生成物。同上
```

**铁律：game-specific 逻辑只写在 `port/`。**
想改框架行为，优先做成**通用修复 + 环境变量开关**，这样能回报上游，也方便二分排查。

---

## 2. 工具链与环境

### 2.1 基线

| 项 | 值 |
|---|---|
| 上游 | `sp00nznet/ps3recomp` |
| 编译器 | **clang-cl**（MSVC 的 `cl.exe` 在 40 万行生成代码上慢很多） |
| 构建 | CMake + Ninja；**日常用 Release**（本作 45 秒到影片，Debug 180 秒） |
| 逆向 | **IDA Pro 9.4**（ELF 基址 `0x10000`，IDA 里看到的地址就是 guest 地址） |

### 2.2 一次完整流程的耗时基线（本作实测）

```
loader        ~10 s
lift          ~2 min   （25 个 chunk，1.3 GB）
全量编译      ~3 min
日常增量编译  ~15 s
```

**⇒ 所以：改 `port/` 是秒级的；改 lift 参数才是分钟的。**

**推论：优先在 `port/` 或运行时里解决问题，不要动不动重新 lift。**

### 2.3 VFS 根目录 —— 第一个必踩的坑

```
PS3_VFS_ROOT 必须指向 ISO 解包的根（含 PS3_GAME/ 的那一层）
不是 USRDIR
```

**踩错的症状**：`open FAILED ...\USRDIR\USRDIR\data\...`（路径重复了两遍）。

---

## 3. 移植的六个阶段

### 阶段 1：让它启动（能看到任何输出）

**验收**：日志里有 guest 的 `printf`/`sys_tty_write` 输出。

**典型障碍**：
- ELF 段加载错误 → 立刻 `illegal instruction`
- HLE 函数缺失 → `[HLE] UNIMPLEMENTED` 日志（**这个计数应该是 0**）

**做法**：把 `[HLE] UNIMPLEMENTED` 逐个实现，直到归零。

### 阶段 2：让它有画面（哪怕全白）

**验收**：窗口不是黑屏，或者 `LD_FRAME_DUMP` 出来的帧不是全黑。

**本作的关键**：这个游戏**不用** `cellGcmSetDisplayBuffer`/`cellGcmSetFlip`，
而是走 `cellGcmSetTile` + `cellResc` + **raw FIFO**。**不要假设游戏用的是标准路径。**

### 阶段 3：让画面正确（不是花屏）

**验收**：截图能认出游戏内容（logo / 标题 / 菜单）。

**本作的两个真 bug**：
- `patches/0007`：`cellResc` 的上下文优先 ABI + 按实测布局填 `CellRescSrc`
- `patches/0008`：**`frequency <= 1` 被当成 MODULO**（`vertex_id % 1` 恒 0）→ 四个顶点全塌成第 0 个 → 退化三角形

### 阶段 4：让它可交互（输入）

**验收**：按键有反应。

**本作**：`cellPad` 是**键盘后端**（见 §7.2）。

### 阶段 5：让它能进游戏内容（过场 → 菜单 → 实际游戏）

**这是最容易卡住的一步**，因为要穿过**多层状态机**。

**本作的做法**：写脚本化输入，一屏一屏推进（见 §4.4）。

**踩过的坑**：把**片头动画**当成"已经进游戏"。见 `PITFALLS.md` 第 3 节。

### 阶段 6：让音频正确

**验收**：BGM + 音效 + 引擎声都有。

**本作**：BGM 一直正常，**SE 完全无声**，最终定位到运行时的**事件队列污染**（见 §6.5）。

---

## 4. 观察手段：这是最重要的一章

> **所有重大突破都来自"把某个东西打出来看"，而不是来自更复杂的推理。**

### 4.1 三个层次的观察

| 层次 | 手段 | 能看到什么 |
|---|---|---|
| **画面** | `LD_FRAME_DUMP` + 看图 | 游戏在哪一屏（**最直接**） |
| **日志** | 运行时打的各种 `[xxx]` | HLE 调用、状态、命中 |
| **内存** | `ID_VM_DUMP_*` / `SPU_LS_DUMP` | guest 内存与 SPU 局部存储的真实内容 |

**新手最容易忽略的是第一层。** 花 3 秒截一帧能省 30 轮推理。

### 4.2 本作验证过好用的开关

| 开关 | 作用 |
|---|---|
| **`LD_FRAME_DUMP=<dir>` + `LD_FRAME_DUMP_EVERY=<n>`** | 每 n 帧导出 `.ppm`；**这是唯一可靠的画面通道**（`PrintWindow` 在 D3D12 上无效） |
| **`TTY_BT=<子串>`** | 游戏打印含该子串的行时，同时输出寄存器 + 栈链。**非侵入、不受代码布局影响** |
| `AUDIO_WAV=<file>` | 录制最终混音（f32le 立体声 48 kHz，**无 WAV 头，是裸数据**） |
| `AUDIO_CHSTAT=1` | 每声道能量（**判断 SE 有没有出声的硬指标**） |
| `SPU_PCSAMPLE=<ms>` | 采样每个 SPU 的 PC（看它停在哪个循环） |
| `SPU_PUTLOG=<n>` | 记录前 n 次 SPU 写 guest 内存（不过滤地址） |
| `SPU_GETWATCH=<ea>` | 记录某地址范围的 SPU 读取（回答"它到底读没读这块"） |
| `EVT_PUSH_WATCH=<qid>` | 记录某事件队列的**所有推送者**（**本作破案的关键**） |
| `FS_READ_ALL=1` + `FS_READ_PATH=1` | 全部文件读取 + 来源路径 |

### 4.3 内存 dump 的两个致命陷阱

**这两个坑我都踩过，而且每次都会得出"内存是零"的错误结论。**

**陷阱 1：dump 的范围常常不覆盖你想看的地址。**

**⇒ 读之前必须检查 `LO <= addr < HI`。不满足就重抓，绝不能相信读出来的零。**

**陷阱 2：`ID_VM_DUMP_LO/HI` 在不同实现里的语义不同。**
本会话遇到的情况是：**配置了 LO/HI，但导出的是整个 256MB VM（从 EA 0 开始）**。

**⇒ 所以索引方式可能是"绝对 EA"而不是"相对 LO"。读文件前先验证：
用一个**已知写过的字段**去校准偏移**，不要假设。

### 4.4 脚本化输入：怎么让游戏自己走到你想看的那一屏

**本作最终用的方案（`PAD_SCRIPT` / `PAD_CMD_FILE`）：**

| 工具 | 用法 |
|---|---|
| **`PAD_SCRIPT="秒:掩码,秒:掩码,…"`** | 时间驱动的按键序列，每个按住 ~250 ms |
| **`PAD_CMD_FILE=<路径>`** | **实时**：文件里写 `0x2000` 就按住 ○，改成别的就换键。**"看一帧 → 写按键 → 再看"** |

**掩码（`CELL_PAD_CTRL_*`）：**

```
START 0x0008   ↑ 0x0010   → 0x0020   ↓ 0x0040   ← 0x0080
L1 0x0400      R1 0x0800  L2 0x0100  R2 0x0200
△ 0x1000       ○ 0x2000   × 0x4000   □ 0x8000
```

**关键教训（本作花了 30 轮）：**

> **按键注入必须直接改 `data->button[CELL_PAD_BTN_OFFSET_DIGITAL1/2]`。
> 改 `s_host_state.buttons` 这种"上层状态"到不了游戏。**

**而且：先截帧看清那一屏要什么键，再按。
盲按同一个键会在菜单里来回打转（本作卡在「新規作成／ロード」很久，因为光标停在"ロード"而盲按确认）。**

### 4.5 音频验证：怎么客观判断"有没有播"

**不要靠"听起来像不像"，用这两个：**

1. **`AUDIO_CHSTAT=1` 的每声道能量** —— 如果一个声道之前一直是 0，现在有值，那就是有新声音；
2. **频谱** —— 对引擎声这类**周期性**声源，看 50–300 Hz 的最强峰**是否随转速平滑移动**。

**本作实测**：修复前只有 ch0/ch1（BGM）有能量，ch3/ch4/ch5 全是 0；
修复后 ch3=0.077 / ch4=0.140 / ch5=0.103。

---

## 5. 图形：RSX + cellResc

### 5.1 不要假设游戏走标准路径

**本作**：`cellGcmSetDisplayBuffer` / `cellGcmSetFlip` 都没用，走
`cellGcmSetTile` + `cellResc` + raw FIFO。

**⇒ 先确认"它到底怎么上屏"，再动手。**

### 5.2 surface 与离屏 RT

**本作**：主 surface `0xA50000`（1280×720, pitch 5120）；
UI 先画进 512×256 离屏 RT，再由 RSX **2D 引擎 blit** 合进主面。

**⇒ 这个 2D blit 是 CPU 拷 guest 内存，而源 RT 在 GPU 上——这是个经典的"有绘制、零像素"陷阱。**

### 5.3 顶点频率除数：一个真实的坑

**症状**：几何、视口、draw call 全对，就是不出像素。

**根因**：`frequency <= 1` 被当成 MODULO，`vertex_id % 1` 恒 0
⇒ **所有顶点塌成第 0 个** ⇒ 退化三角形。

**⇒ 看到"什么都对但不出像素"时，优先查顶点取数。**

### 5.4 常用排查开关

| 开关 | 用途 |
|---|---|
| `RSX_DRAW_CSV` | 逐 draw 记录（几何/视口/纹理） |
| `LD_VTX_TRACE` | 顶点取数取证 |
| `GCM_RATE=1` / `PS3_HLE_TOP=<秒>` | 速率统计（**注意下面 §8.2 的日志上限陷阱**） |

---

## 6. 音频：CRI ADX2 / SPURS

### 6.1 CRI 的结构（本作实测）

```
游戏 (PPU)
  → CRI 的 SE 驱动 sub_374140 ── 在事件队列 5 上等"音效数据地址"
  → CriSr (SPU image 1) ── 收到命令、算地址、通过 SPURS 端口消息回传
```

**BGM 和 SE 走的是**两条不同路径**：**
- **BGM**：流式播放（一直正常）
- **SE/引擎声**：需要 CriSr 先初始化成功

**⇒ "BGM 有声、SE 无声" 是非常有诊断价值的信号：它说明 CRI 起来了，
但 SE 子系统的初始化失败了。**

### 6.2 SPURS 的两套调度路径（本作踩了很久）

运行时里有两套东西：

| 路径 | 用于 | 特点 |
|---|---|---|
| **协调器 `spurs_kernel_thread`** | `cellSpursAddWorkload` 式的 workload | 有四道门（enabled/state、`s_workloads[wid].in_use`、priority、maxContention、policy module） |
| **直接派发 `spu_workload_dispatch_async`** | **taskset**（`cellSpursCreateTask`） | 由 `CreateTask` 直接派到宿主线程 |

**⇒ 一个游戏用哪种，决定了你要看哪套代码。**

**本作**：CRI 用 taskset ⇒ 走直接派发那条。

### 6.3 `cellSpursCreateTask` 必须做的三件事

**对照 RPCS3 的 `_spurs::task_start`：**

1. 设置 `pending_ready` 位（**不只是 `ready`**）
2. `cellSpursSendWorkloadSignal`（`wklSignal1/2` 的位）
3. `cellSpursWakeUp`（含 `handlerDirty`）

**本作原本只做了 `enabled`+`ready`，缺了上面三步。**

### 6.4 结构体布局必须与 guest 一致

**这是本作一个真实的坑：**

```c
/* 错：tasksetSize 放在 0x18，覆盖了 guest 的 max_contention */
u32 revision; u32 flags; u64 args; u8 priority[8]; u32 tasksetSize;  /* 0x18 ✗ */

/* 对（对照 RPCS3 cellSpurs.h）*/
/* 0x00 revision  0x04 sdk_version  0x08 args  0x10 priority[8]
   0x18 max_contention  0x1C name  0x20 taskset_size    */
```

**⇒ 后果：`max_contention` 被写成 `tasksetSize`，`(u8)` 截断成 0，
调度条件 `maxContention > contention` 永远假。**

**教训**：**凡是"宿主结构体 + guest 内存"共存的地方，布局必须逐字段核对上游。**

### 6.5 ★ 本作的真正根因：事件队列被两种事件污染

**症状**：`Error(criAudio) = E08080900:Address of sound data from SPU is 0.`
**BGM 正常，SE 全无。**

**根因**：运行时有**两条**通路往**同一个事件队列**投事件：

| 通路 | 事件内容 |
|---|---|
| **SPURS 端口消息**（`lv2_register.c`） | `{source=0xFFFFFFFF53505501, data1=spu_id, data2=port\|value, **data3=真实数据**} ` |
| **邮箱通知**（`spu_channels.c`） | `{source=spu<<32\|1, **data1=邮箱值**} ` |
| **stop 码通知**（`spu_channels.c`） | `{source=spu<<32\|1, **data1=stop_code**} ` |

**而 CRI 的 SE 驱动读的是 `data1`，且不按 `source` 过滤。**

**⇒ 它读到的是后两条通路里的 `0` / `0x110`，而不是 `data3` 里的真实地址。**

**修复**：在 `port/main.cpp` 里为本作默认关闭后两条注入
（`SPU_MBOX_EVENT=0`、`SPU_STOP_EVENT=0`），**不改上游**。

**⇒ 那两条注入对别的游戏是必要的（注释里有说明），所以要按游戏区分。**

### 6.6 通用教训：确认数据通路的"端点身份"

**本作在这一点上浪费了 400 轮。**

**我一直假设"SE 驱动收到的就是 SPU 发出来的值"。这个假设从未被验证过。**

**破案的那一步是**一行日志**：在 `sys_event_queue_push_by_id` 里打印
"谁、往哪个队列、推了什么"**——问题立刻显形。

> **不要假设数据通路的端点身份。先把它打出来。**

### 6.7 SPU 侧的观察要点

| 现象 | 含义 |
|---|---|
| PC 长期停在同一个地址 | 那个地址是它的**停车点**（`stop`/等事件），不是 bug |
| `stop 0x110/0x111` | 等事件；**不是停机**，运行时必须投递 `{CELL_OK,d1,d2,d3}` 到入站邮箱再恢复 |
| `stop 0x100` | yield |
| `stop 0x101/0x102` | **线程终止**，不要把"永不 halt"策略套上去 |
| SPU 写邮箱 | 注意 **1 深**，写满会阻塞 |

---

## 7. 存档、输入、系统层

### 7.1 存档（`cellSaveData`）

**本作实测流程**：`AutoLoad2` → `LOAD` → `funcStat` 回调 → `SYS-DATA` 读写 → `LOAD complete`。

**注意**：**存档读取成功 ≠ 游戏会据此进入下一步。**
本作曾观察到 `LOAD complete` 之后游戏又回到「新規作成／ロード」，那是**菜单流程**，不是 bug。

**⇒ 判断"存档有没有问题"，看 `funcStat` 返回的 `cbResult.result` 是否 0，而不是看菜单有没有走。**

### 7.2 输入（`cellPad`）

**本作的 `cellPad` 是键盘后端**，映射：

```
方向键       → ↑↓←→
X / Z / A / S → ○ / × / □ / △
Q / W         → L1 / R1
1 / 2         → L2 / R2
Enter / Tab   → START / SELECT
```

**⇒ 自动化测试时不要模拟键盘（会抢窗口焦点），用 `PAD_SCRIPT` / `PAD_CMD_FILE`。**

### 7.3 系统层

- `cellSysutil` 的错误对话框会**阻塞游戏**；移植时应让它返回"用户已确认"
- `cellNetCtl` / `sceNp` 直接返回"无网络"通常是对的
- `cellUsbd` 返回"无设备"

---

## 8. 工作方法：如何不浪费 400 轮

### 8.1 一次只改一个假设

**本作后半段的模式是：观察 → 认为是根因 → 因果实验 → 无效 → 推翻。
21 次里有 6 次是同一类错误。**

**⇒ 记录每一次"我认为 X"，然后写下"用什么实验可以否证 X"。**
**如果一个假设无法被否证，它就不该进入你的排查清单。**

### 8.2 日志上限陷阱（本作错了六轮）

**很多计数被 `PS3_LOG_FIRST` 截断到固定条数。**

**⇒ 看到 `semaphore_post=40` / `timer_usleep=60` / `[fs] read=53` 这种"正好是整数"的数字，
先怀疑它是**上限值**，不是真实值。**

**可信的只有：`PS3_HLE_TOP=<秒>`、`GCM_RATE=1`、`LD_FRAME_DUMP`、`ID_DUMP_VRAM`。**

### 8.3 时间戳：没有它就永远不知道"谁先谁后"

**本作有一次直接栽在这上面：把两个线程交错输出的日志行顺序当成了执行顺序。**

**⇒ 给所有诊断输出加**统一的时间戳**，是性价比最高的一步。**

### 8.4 不要跨运行时做内存差分

**本作报告的每一个"内存差异"，最终都证明是**读取了 dump 覆盖范围之外的地址**。**

**⇒ 如果要做差分，必须：**
1. 按**内容特征**（不是按偏移）定位对象；
2. 用**正确的 dump 范围**复核；
3. 同一时刻抓取。

**否则 90% 的"差异"是假的。**

### 8.5 什么时候应该停止

**判据：如果你已经排除了所有**可观测**的层面，而每个新实验都需要新工具，
那就该停下来建工具，而不是继续试。**

**本作的转折点是：放弃了 400 轮的"找字段"，转而加了一个"看谁在发事件"的日志。**

### 8.6 记录什么

**每轮至少记三条：**
1. **观察**（带数据和日志行号）
2. **假设**（可否证）
3. **结果**（成立 / 否证 / 无结论）

**本作的 `ENGINE_SOUND.md` 有 13000 行，其中 33 条是"我上次说错了"。
这些"说错了"的记录，比"说对了"的更有价值——它们防止下一个人重走。**

---

## 9. 附录：本项目的发布配置（可复用）

### 9.1 仓库结构（发布态）

```
docs/            文档（含本手册、PITFALLS、ENGINE_SOUND）
port/            移植工程主体（main/stubs/port_extension）
tools/           解包、IDA 辅助、上游 PR 补丁
patches/         本项目对上游的历史补丁（编号）
launcher/        recomplauncher 集成配置
setup.bat        recomplauncher 的 prepare 入口
play.bat         启动脚本
LICENSE          GPLv3
.gitignore       排除 work/、port/build*/、ps3recomp/、gamedata/、dist/
```

**`ps3recomp/` 是独立 git 仓库，主仓库忽略它** —— 用 `tools/upstream_prs/` 里的补丁应用。

### 9.2 发布物（二进制）

**`port/build_rel/InitialD.exe` 是**自包含**的：lift 产物已经编译进去（约 250 MB）。**

**⇒ 发布包 = exe + `play.bat` + `README.txt` + `LICENSE`，压缩后约 100 MB。**

**⇒ 用户不需要工具链，只需要自己的游戏数据。**

### 9.3 分发时的法律边界

- **仓库里不含任何游戏数据**（ISO/EBOOT/存档/模型/音频）
- **用户必须自备光盘镜像**，自行解包 + 解密 EBOOT
- **代码 GPLv3；游戏著作权归 SEGA / 講談社 / しげの秀一**

**⇒ `.gitignore` 里要显式排除 `gamedata/`（存档属于用户数据 + 游戏内容）。**

### 9.4 让项目被发现的几个动作

| 动作 | 作用 |
|---|---|
| 仓库设 **topics**（`ps3`、`static-recompilation`、`ps3recomp`…）| GitHub 搜索 |
| **`launcher/recomplauncher.json`** | recomplauncher 平台一键安装 |
| **`setup.bat`** 遵循 recomplauncher 的 `progress <0-1> <text>` 协议 | 同上 |
| 向上游提交 PR | 上游 README 的"游戏列表"里可能会收录 |
| Release 附带**预编译二进制** | 大幅降低试用门槛 |
