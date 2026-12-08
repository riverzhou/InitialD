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

## G2 已达成（FINDINGS 第五十八轮）

标题画面（`頭文字D EXTREME STAGE` / `PRESS START BUTTON`）→ New Game/Load →
YES/NO 确认 → 角色名输入，`PAD_FILE` 注入 START/CROSS/DOWN 能推进流程。

## 下一步优先级

### 1. 修闪烁：RESC 的 convert + 双 display buffer（用户已提出）

成因已定：只有一个 display buffer，游戏 `SetSrc(0)` 恒指 `0xA50000` 那一块面（24,822 次），
我们把**渲染面直接当扫描面**上屏。hardware 上 RESC 是
**src（渲染）→ convert → display buffer（扫描，双/三缓冲）**。vsync 默认就是开的，
不是刷新率设置问题。

做法：
1. `cellRescSetConvertAndFlip` 里维护 2 个 display buffer（`s_flip_target % 2`）；
2. flip 之前把 src 那一面用 GPU 侧 blit 拷进当前 display buffer
   （上游已有 `rsx_live_draw_blit` / `rsx_live_draw_resolve_blit` 可复用）；
3. `cellRescGcmSurface2RescSrc` 已经能拿到 src 的 offset/pitch/格式。

判据：`LD_FRAME_DUMP` 连续两帧内容一致、肉眼看不出闪。

### 2. G3：进一场比赛

菜单可操作之后，用 `PAD_FILE` 依次走：新規作成 → 角色名 → 选车 → 选赛道。
每一步先落一帧确认画面，再按下一个键。

## 测量纪律（血泪）

1. **`fd=150` 计数不能当进度指标**（`FS_READ_ALL` 日志上限，恒为 4）—— 看 `total=`。
2. **跨配置不比读数**：换 env 就是另一条时间线。
3. **结构性证据 > 读数**：`WAIT_SIGNAL ran=`、`h1`、**帧内容**最可靠。
4. `LD_FRAME_DUMP` 的 GPU 回读很贵，把 `_EVERY` 放大或用 `LD_FRAME_DUMP_FROM`。
