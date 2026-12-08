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

### 1. 修闪烁：先量，再改（FINDINGS 第六十轮）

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
