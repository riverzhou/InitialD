# NEXT：G1 已完成，下一步是 G2（菜单可交互）

> 2026-12-08：**画面出来了。** cavia 厂标 → 日文字体授权声明 → 「このゲームはフィクションです」
> 依次真实上屏，主面 `0xA50000` `nonblack=920930/921600`。
> 根因是三个叠在一起的 bug，见 `docs/FINDINGS.md` 第四十三 / 四十七轮。

## 现在跑一次就能看到画面

```bat
call env.cmd
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
set ID_LIVE_DRAW=1
set GCM_CTX_PUTGET=1
port\build_rel\InitialD.exe work\eboot\EBOOT.elf
```

取证（不依赖截屏，D3D12 窗口用 PrintWindow 会死锁）：

```bat
set LD_FRAME_DUMP=D:\GitHub\InitialD\work\outs\frames
set LD_FRAME_DUMP_EVERY=300        :: 把"真正上屏"的那一面读回成 PPM
set LD_SURF_DUMP=D:\GitHub\InitialD\work\outs\surf
set LD_SURF_DUMP_FRAME=400         :: 把引擎里每一面的 nonblack 打出来
```

## G2 现状：卡在序章影片（Sofdec）解码，不在输入

已验证（FINDINGS 第四十八轮）：

- **输入链路是通的**：`PAD_DBG=1` 能看到 guest 收到的掩码
  （`buttons=0x4000`=CROSS，`0x0008`=START），键盘 → `PAD_AUTOPRESS`/`PAD_SCRIPT`/`PAD_FILE`
  → `cellPadGetInfo` 全通。所以「菜单不动」不是因为我们没按键。
- **卡点是 `movie.sfd` 只读 3 MB 就不读了**，三次运行读数逐字节相同（`total=8075338`）。
  420 MB 的 CRI Sofdec 流，`magic=000001BA`（MPEG-PS pack header）。
  本作没有导入 `cellPamf/cellVdec/cellDmux`，所以解码器是游戏自带的（PPU+SPU）。

## 下一步（按顺序）

### 1. 根因已定位：影片解码的 SPU 任务 `ran=0ms`，从没跑过（FINDINGS 第五十一轮）

```
[cellSpurs] _LFQueueInitialize(owner=0x1147C380 q=0x100D4D00 size=16 depth=1 dir=2)
[spu_workload] WAIT_SIGNAL#1 enter task=0 taskset=0x1147C380 ran=0ms
[spu_workload] task 0 (taskset 0x1147C380) sleeping Ns in WAIT_SIGNAL   （10 分钟一直如此）
主线程 sub_239D7C：push job -> while(!done) sys_timer_usleep(1000)
```

**queue 的主人 taskset 是 0x1147C380，它的 task 0 一次都没被唤醒。**

已补：推送成功后按硬件语义 `spu_taskset_signal_task(eaSignal, 0)`（`GCM_LFQ_NOSIG=1` 可关）。
信号确实发了（`[lfq] signalled taskset 0x1147C380 task 0 after push (h5=1)`），
但那个 task 仍在`WAIT_SIGNAL`。

**复现这一状态必须设 `GCM_LFQ_MODULUS=0`** —— 默认设置下 `+0x0C` 那一写让 `h8=depth`，
队列一开始就"满"，推送直接被拒，连信号都到不了。

### 2. 已解决：`h8=1` 是我自己的门控写错了函数（FINDINGS 第五十三轮）

`GCM_LFQ_MODULUS` 默认值有两处（3568 与 **4200**），上一轮的替换只命中 3568，
真正生效的 4200 一直是"写"，于是 `vm_write32(q+0x0C, depth)` 把 `h8` 写成 `depth=1`，
队列一出生就是满的，影片那唯一一次 push 永远被拒。两处都翻成默认"不写"之后：

```
[lfq] init  ... h8=0 w0C=00000000          <- 头部确实空的
[lfq] push#1 ... h5=0 h8=0 h1=0 blocking=3 <- 有位置
no room after : 0                          <- 落进去了
[lfq] signalled taskset 0x1147C380 task 0 after push (h5=1)
fd=150 读数 4，total 8,679,498（原始基线 3 / 8,075,338）
```

### 3. 「假装完成」这条路已封（FINDINGS 第五十四轮）

上一轮想的"找到完成字段、主动写它"**不成立**：`sub_47084C` 的 `JUMPOUT(0x3C0CE8)`
且 IDA 不认为 `0x3C0CE8` 是函数（它正好是 `sub_3C0A18` 的结束地址）——
这是**间接跳转/C++ 虚调用**，不是读标志位。所以没有字段可写。

这套 job 系统是 guest 自己的 C++ 线程池（槽位状态机用 `lwarx/stwcx.`，
状态 0/1/4），没有 HLE 接口可插手。只能让 SPU 侧真的把 job 处理完。

### 4. 方向又修正一次：consumer **会跑**，只是不读那条队列（FINDINGS 第五十五轮）

```
WAIT_SIGNAL#1  enter task=0 taskset=0x1147C380 ran=0ms
[lfq] push#1 ... h8=0        +  signalled taskset 0x1147C380 task 0 (h5=1)
WAIT_SIGNAL#14 enter task=0 taskset=0x1147C380 ran=32ms     <- 醒了、跑了 32 ms、又回去等
h1 全程 0
```

即：**唤醒链路通、任务能干活**，只是它这 32 ms 里没有从 `0x100D4D00` 这条 depth=1 的
LF 队列 `POP`。所以**这条队列很可能不是 job 的主要投递通道** —— guest 自己的提交路径
（`sub_470830 -> sub_3C0A08 -> sub_3C0558`）才是，真正让任务干活的是**任务槽 + taskset 信号**。

下一步（不再盯队列）：
1. signal 之后 dump **taskset 0x1147C380 的 SpursTasksetContext**：task 表、
   pending/enabled 位、每个 task 的 entry/arg；
2. dump **job 槽区域 `0x100D4C80`**（`0x100D4D00 - 0x80`，128 字节步长、状态 0/1/4），
   看任务把完成标志写到哪；
3. 用 `ID_WATCHDOG=10` 在 stall 之后连续采样这两块，看哪几个字在动。

### 5. 别再用读数做判据（跨配置）

本轮 `fd=150`=0（影片文件根本没打开）而上一轮是 4 —— 同一份代码、不同 env。
**结论只用结构性证据**（`WAIT_SIGNAL ran=`、`h1`、槽位状态），不要用 `fd=150`/`total`。
