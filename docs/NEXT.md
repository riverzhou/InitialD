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

## G2：菜单可交互

已知的现象与要查的点：

1. **翻页速度偏慢**：100 秒只到 900 帧（≈9 帧/秒），而窗口标题报 60 FPS。
   大概率是过场动画/加载在等某个 fence，或 `cellPamf`（影片解码）还没通 ——
   `movie.sfd` 会 `open` 但不读。先用 `PS3_HLE_TOP=10` 看主线程在等哪个导入。
2. **输入**：`cellPadGetInfo` 每 10 秒约 1.3 万次（一直在轮询），说明输入路径在跑。
   要确认的是菜单的按键响应：开 `PS3_HLE_TRACE` 或直接在 `port/stubs.cpp` 里
   给 `cellPadGetInfo` 加"注入按键"的调试开关，先验证**按下 X 会不会推进画面**。
3. **影片**：`cellPamf` 若是空实现，序章动画会卡住。`work/game/PS3_GAME/USRDIR/media/`
   下的 `.sfd` 是 MPEG-2 PS；先看 `libs/` 里 `cellPamf` 的实现程度再决定是补解析
   还是先跳过（参考 Tourline 的 `GT5P_NATIVE_OPENING`：把片头用宿主播放器放掉）。

## 别再做这些（已证否，别再花时间）

`LD_FORCE_GREEN` / `LD_FORCE_VA` / `LD_FORCE_COL0` / `LD_FORCE_A1_OPAQUE` /
`LD_NO_DEPTH` / `CLEAR_RGB` / `RENDER_OFFSCREEN_FLIPS` / `ID_DISPLAY` /
`ID_PRESENT_RT` / `GCM_DEFAULT_CTX_REPOINT` / `YDKJ_SPURS_READY` /
`GCM_GET_EQ_PUT` / `GCM_FIFO_SEGMENT` —— 全部无效。
G1 的真正三个盖子是 `patches/0007`（cellResc ABI + src 布局）、`0008`（顶点下标）、
以及 `0006`（put/get，正确但不是瓶颈）。

## 测量纪律（血的教训）

**任何来自日志的计数，先确认没有 `PS3_LOG_FIRST` 上限。**
`semaphore_post=40` / `timer_usleep=60` / `[fs] read=53` / `SetConvertAndFlip=4` 全是上限值，
用它们推出来的「0.5 Hz」结论错了六轮。可信的只有：
`PS3_HLE_TOP=<秒>`、`GCM_RATE=1`、`LD_SURF_DUMP`、`LD_FRAME_DUMP`、`ID_DUMP_VRAM`、
`RSX_DRAW_CSV`、`LD_VTX_TRACE`。

## 三个取证器的用法（都是这轮加/找到的）

| 开关 | 回答什么问题 |
|---|---|
| `LD_FRAME_DUMP=<dir>` + `_EVERY=n` | 真正上屏的那一面长什么样（PPM + `nonblack`） |
| `LD_SURF_DUMP=<dir>` + `_FRAME=n` | 引擎里**每一面**的 `nonblack` / draw 代际 / clear 代际 |
| `RSX_DRAW_CSV=<file>` | 逐 draw 的 CSV：目标面、prim、顶点数、视口、剔除/深度/混合、属性 mask |
| `LD_VTX_TRACE=<面 offset>` | 逐顶点打印**取到的坐标** + fetch plan + 源字节 hexdump |
