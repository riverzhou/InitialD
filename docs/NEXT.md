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

### 1. 落地 `_cellSpursLFQueuePushBody`（最高优先）

被 `faking CELL_OK` 的 6 个导入里，只有这一个会**卡住整条 PPU→SPU 工作队列**：

```
0x8A85674D  r3=pQueue  r4=pData  r5=isBlocking=3   r7=1280  r8=720   <- 一帧视频的描述符
```

现在它只回 `CELL_OK`、什么都不写：生产者以为推成功，SPU 消费者永远饿死。
`libs/spurs/cellSpurs.c` 的 `_cellSpursLFQueueInitialize()` 已经把 guest 侧队列头
反出来了（`+0x00 pop1 / +0x08 push1 / +0x0C ring 模数 / +0x10 size / +0x14 depth / +0x18 buffer / +0x70 eaSignal`），
缺的就是 push 本体。完整的 `CellSyncLFQueue` 布局与 push/pop 语义在 RPCS3 的
`rpscs3/Emu/Cell/Modules/cellSync.cpp`（`_cellSyncLFQueuePushBody` / `GetPushPointer` /
`CompletePushPointer`）与 `cellSync.h`（`struct CellSyncLFQueue`）。要点已抄进 FINDINGS 第四十八轮。

先只实现 **PPU2SPU（direction=2）** 一条路：容量判定 → 写环形缓冲 → 推进 `h5`。
`h5` 一旦推进，SPU 侧的 `(W1-W0) mod 2*W3` 就能看到新元素。
验证判据：`grep -c "fd=150"` 应明显超过 3，`total=` 继续增长，画面从黑变出影片。

### 2. 顺手补 `cellRescVideoOutResolutionId2RescBufferMode`（`0xD1CA0503`）

它必须**写出**一个 buffer mode；现在 faked OK 留了个未初始化的输出。参考 RPCS3
`cellResc.cpp:72`（`cellRescVideoOutResolutionId2RescBufferMode`）。

### 3. 之后才是菜单

影片过了才会出现标题画面。那时用 `PAD_FILE` 做闭环导航（写入掩码即可按键，
菜单会自动重复长按，`echo 0x0040 4 > pad.txt` 表示 DOWN 按 4 次报告）。

## 别再做的事

- 不要再用 `LD_FRAME_DUMP` 观测进度（GPU 回读会把整局拖到 ~4 fps），
  要观测后期请用 `LD_FRAME_DUMP_FROM=<帧号>`。
- 不要相信 `printf` 写的日志行（taskkill 时 stdout 缓冲会丢）；
  只信 `fprintf(stderr, ...)`。
- `LD_FORCE_GREEN` / `LD_NO_DEPTH` / `PAD_AUTOPRESS` 之类的开关在 G1 阶段已排查干净。
