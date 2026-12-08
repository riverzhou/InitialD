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

### 2. 现在基点是确定性的（FINDINGS 第五十二轮）

两条相同命令各跑一次，结果完全一致：**每次运行恰好一次 push**，`fd=150` 读数 3，
`total` 8,075,338。上一轮写的"发送侧间歇/随机"**是错的** —— 那是不同
`GCM_LFQ_MODULUS` 配置造成的，不是随机性。

那唯一一次 push 到达时：`h8=1 h1=0` → 队列判定为满 → 被拒（`blocking=3`）。
`h8=1` 不是 `_cellSpursLFQueueInitialize` 的 `+0x0C` 那一写造成的（默认已不写）。

### 3. 下一轮第一件事：确认 `h8=1` 是谁写的

在 `_cellSpursLFQueueInitialize` **写完头部之后立刻 dump 一次**，和 push 那次对比：
- init 时 `h8=0`、push 时 `h8=1` → 中间有人写，用 `GCM_LFQ_WATCH` + 时间窗去抓；
- init 时就是 1 → 是我们自己写的，逐字节核对 `+0x10 / +0x14` 的 4 字节写会不会碰到 `+0x0E`。

（上一轮尝试加这个 dump 时 `str.replace` 锚点没匹配上、静默失败 —— 下次用 `assert` 或
逐行插入，别依赖整段字符串替换。）
