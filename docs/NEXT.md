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

## G2 现状：**菜单画面已经出现**，下一步是"可交互"

序章影片已经能播完，游戏进入「キャラクター名 Name Entry」角色名输入界面
（FINDINGS 第五十七轮，联系表 `work/shots/g2_late_frames.png`）。
默认配置即可（`ID_LIVE_DRAW=1 GCM_CTX_PUTGET=1`），不叠加任何实验开关。

## 下一步：验证按键能操作菜单

已知：`PAD_DBG=1` 证明 CROSS(`0x4000`) / START(`0x0008`) 能到达 guest 结构体。
未验证：这个界面是否响应、需要哪些键。

用 `PAD_FILE` 闭环（写入掩码即按键，掩码编码 `(D2<<8)|D1`）：

```bat
set PAD_FILE=D:\GitHub\InitialD\work\pad.txt
:: 然后外部按需写文件：
::   echo 0x0008 > pad.txt      START
::   echo 0x4000 > pad.txt      CROSS
::   echo 0x0040 > pad.txt      DOWN
::   echo 0x0010 > pad.txt      UP
::   echo 0x0040 4 > pad.txt    DOWN 按住 4 次报告
```

判据：每次写之前落一帧（`LD_FRAME_DUMP`），用帧内容变化判断有没有推进。
名字输入界面通常要：方向键选字 → CROSS 决定 → START 确认。

## 测量纪律（血泪）

1. **别用 `fd=150` 计数当进度指标** —— 它有 `FS_READ_ALL` 日志上限，恒为 4。
   真实进度看 `total=`（修复前十分钟恒定 8,075,338，修复后 210 秒 16.8 MB）。
2. **跨配置不比读数**：同一份代码换个 env 就是另一条时间线。
3. **结构性证据 > 读数**：`WAIT_SIGNAL ran=`、`h1`、帧内容比 `fd=150` 可靠。
4. `LD_FRAME_DUMP` 的 GPU 回读很贵，用它时把 `_EVERY` 放大，或配 `LD_FRAME_DUMP_FROM`。
