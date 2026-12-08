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

### 1. 已定位到**主线程卡在哪**（FINDINGS 第五十轮）

```
guest-tid 1  lr=0x00239E28  r31=0x100D4C80（正是 LF 队列 0x100D4D00 的宿主结构）
chain: func_00239D7C <- func_003CB320 <- func_0003FF1C <- func_002CFC74
主线程在 sub_239D7C 里：push 一个 job -> while(!done) sys_timer_usleep(1000)
```

`h1` 恒 0 = **SPU 侧消费者从不 pop**。所以下一步不是改队列协议字段，而是回答
**"消费这条队列的 SPU 任务为什么没被调度"**。

三条可直接上手的具体线索：

1. `sub_470830` 是"提交"、`sub_47084C`(=`JUMPOUT(0x3C0CE8)`) 是"完成检查"，
   都在 `0x470xxx / 0x3C0xxx`。反编译 `0x3C0CE8` 那段（IDA 没识别成函数，
   从 `sub_3C0D20` 往前找边界）看它读的是哪个字段判"完成"。
2. `_cellSpursLFQueueInitialize` 的 `owner_ea = 0x1147C380`（taskset），
   `+0x70 eaSignal` 也写的它。查这个 taskset 里到底有几个 task、它们等的是
   SPURS 事件标志还是 lv2 事件队列。`cellSpursLFQueueAttachLv2EventQueue` 现在是空壳
   （只打印），如果消费者靠事件唤醒，这里必须补。
3. 两个 worker（tid 3/4）停在同一个 guest PC `0x85F420`、`r28=0xBEEDCAFE` 哨兵：
   反查 `0x85F420` 是什么等待原语、由谁唤醒。

