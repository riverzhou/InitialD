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

### 0. 启动黑屏：已遮（FINDINGS 第六十一轮）

`ID_BOOTTIME=1` 量出移植层启动 9.6 ms，所以那 3–5 秒是 guest 自己的初始化。
`patches/0012-boot-mask.patch` 在这段时间把窗口清成炭灰 + 标题写 `loading`。
**加速没有空间**：那几秒是游戏逻辑，除非把 `work/game` 放到更快的盘上（值得一试）。

### 1. 闪烁已修（FINDINGS 第六十二轮）

根因是**双 flip**：`SetConvertAndFlip` 把状态直接置"完成"，游戏能在同一帧里再 flip 一次，
第二次上屏的是半更新帧。改成按 vblank（≥16 ms）retire 后，`GCM_FLIPCOUNT` 的间隔分布里
`0 ms` 从 8 次降到 0 次，flip 总量不变（4060/70s = 58 fps）。

### 1b. 下一步：G3（进一场比赛）

菜单已可交互、画面已配平。接下来用 `PAD_FILE` 走：新規作成 → 角色名 → 选车 → 选赛道，
每一步先落一帧确认画面再按下一个键。

：候选一已排除（FINDINGS 第六十一轮补）

数日志（不用回读）：100 秒里 `no registered/rendered scanout` 只出现 **2 次**（都在启动早期），
`frame present skipped` **0 次** —— present 没有周期性取错面，候选一排除。

剩下两个候选，按可证伪排序：

1. **渲染面 == 扫描面**（单缓冲）：`SetSrc(0)` 全指 `0xA50000`，display buffer 0 也是它。
   验证：让 present 的那次 GPU 拷贝在 flip 点**同步完成**（加 fence 等待），
   闪烁减弱即为它 → 修法就是"拷贝后等完成"或"双缓冲"。
2. **没有帧率配平**：`GCM_FLIPCOUNT=1` 看 flip 节奏是否真在 60 Hz、有没有被丢弃。

**别再用 `LD_FRAME_DUMP_EVERY=1` 抓闪烁** —— 回读把帧率压到 12 fps，测量本身破坏了被测对象。

：先量，再改（FINDINGS 第六十轮）

连续帧回读已验证可行（一次 891 帧）。上一轮窗口选错（`frame_%06u` 是 **dump 序号**，
不是 `g_ld_frames`；`LD_FRAME_DUMP_FROM` 比的是后者）。

下一轮第一件事：在**静止菜单**（角色名输入，约 `g_ld_frames` 12400）上抓 40 帧连续回读，
看帧间是否出现"偶发几帧大幅不同"：

```bat
set LD_FRAME_DUMP=...rames_flk
set LD_FRAME_DUMP_EVERY=1
set LD_FRAME_DUMP_FROM=12300
```

判据：静止画面下连续帧的 `nonblack` 应几乎一致、帧间像素差≈0。
出现跳变 → 去数 `[live-draw] flip ... falling back to current surface` 的次数，
并对得上就是"present 取错了面"。

候选修法（按风险从低到高）：
1. present 的 GPU 拷贝后立刻 `ld_flush(LD_FLUSH_READBACK)` 等它完成，
   保证每一帧上屏的是**一致的快照**而不是画到一半的面；
2. 按 RESC 真实模型做 src → convert → 双 display buffer（要新的显存区，风险高）。

### 1b. 已知：序章有一段 ~890 帧（约 74 秒）的纯黑期

`g_ld_frames` 2600..3488 全部 `nonblack=0`。**这不是渲染坏了**，是加载/黑屏期。
别把它当 bug 排查。
