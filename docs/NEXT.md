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

### 4. 队列握手能完成（FINDINGS 第五十六轮），但还没和"影片前进"对上

新增 `ID_WATCHDOG_TS=<taskset EA>`：每 tick dump 该 taskset 前 128 字节 + 队列
`h1/h4/h5/h8/w0C/w30`，两个视角同时刻对齐。

观测到（110 秒 / 64 tick，尾部稳定）：
```
[wd-q] h1=0001 h4=0001 h5=0001 h8=0001 w0C=00000001 w30=00220000
```
**`h1=1`** —— push(h5/h8 0→1) 之后**消费者真的 POP 了**(h1/h4 0→1)。
即 push → signal → POP 这条链**可以完整跑通一次**；之前"h1 恒 0"说明存在竞争。

但这次运行 `fd=150`=0（movie.sfd 根本没打开），因为叠加了每 tick 的 128 字节 dump，
时序变了。**所以还不能说"握手完成 = 影片前进"。**

### 5. 下一轮第一件事

**关掉 taskset dump、只留队列 tick**（`ID_WATCHDOG=15` + `GCM_LFQ_WATCH=100D4D00`，
不要 `ID_WATCHDOG_TS`），跑一次确认在**能跑到影片的配置下** `h1` 是否也前进：
- 若 `h1` 前进而影片仍停在 3~4 MB → 队列不是瓶颈，去查 job 系统的完成标志；
- 若 `h1` 不前进 → 竞争就在"signal 到 pop 之间"，去查 `spu_signalled_update` 的落点。

### 6. 别再用读数做判据（跨配置）

同一份代码、不同 env，`fd=150` 在 0 / 3 / 4 之间变化。**结论只用结构性证据**
（`WAIT_SIGNAL ran=`、`h1`、槽位状态），不要用 `fd=150`/`total` 跨配置比较。
