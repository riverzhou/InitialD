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

### 1. ~~落地 `_cellSpursLFQueuePushBody`~~ 已完成（`patches/0011`），但消费者不取

已实现并注册（未实现导入 6 → 5），第一次推送确实让影片多读了一个 1 MB 块
（`total` 8,075,338 → 8,679,498）。但之后永远 "no room"：`h8=1 h1=0` 不动，
**SPU 消费者一次都没 pop**（FINDINGS 第四十九轮）。

接下来按优先级：

1. **查 `h8` 为什么是 1**：`GCM_LFQDBG=1` 的每秒 dump 里看 `h8` 从哪一刻变 1。
   `_cellSpursLFQueueInitialize()` 的 `vm_write32(q+0x0C, depth)` 会把它写成 `depth`，
   但 `GCM_LFQ_MODULUS=0` 关掉之后 `w0C` 仍是 1 —— 所以还有第二个写入点。
2. ~~补 `push2` 占用位图~~ **先别做**：墙钟采样显示整个队列头两次采样逐字节相同、
   `h1` 全程 0 —— 消费者连"看一眼再拒绝"都没有，补位图字段很可能白费。
   先回答"消费这条队列的 SPU 任务有没有被调度"（FINDINGS 第四十九轮补）。
3. **`cellSpursLFQueueAttachLv2EventQueue` 现在是空壳**：它该把 `m_eq_id`（+0x7C）
   记下来，出队时唤醒对应的事件队列。如果 SPU 侧靠事件而不是轮询，这里必须补。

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
