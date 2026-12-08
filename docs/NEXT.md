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

## 当前优先级

### 0. 快照版已做好，等一次肉眼确认（FINDINGS 第六十七轮）

`LD_PRESENT_SNAP=1`（`patches/0015`）：一块常驻 1280×720 快照纹理，
每次 present 先 `backbuffer ← 快照`（上一帧）再 `快照 ← 当前面`。默认关闭。

实测 60 秒：flip 706 次（=60 fps，与基线一致）、间隔主峰 15/16 ms、
frame 3456、0 次 d3d-fail —— **不掉帧、不报错**。

**唯一没被数据回答的问题：菜单白闪消不消失。**
- 消失 → 印证"present 落在清白与画 UI 之间"，设为默认；
- 仍闪 → 白帧来自别处，回去查 FIFO 里 clear/UI 命令与 flip 标记的先后。

测试：`set LD_PRESENT_SNAP=1` 然后 `play.bat`。

### 1. G3：判据好了，但**反应太慢**（FINDINGS 第七十轮）

`tools/g3_drive.py` 已按局部颜色分类（红顶栏=菜单 / 夜景=标题 / 黑底白字=免责声明 /
全黑=片头），并修掉了 .bat 里 `` 被当退格符导致游戏没启动的 bug。

但实测 460 秒没走到菜单，原因是**反应延迟被落帧节奏卡住**：
`LD_FRAME_DUMP_EVERY=250` + 15 fps ⇒ 约 **17 秒才有一张新帧**，
驱动器看到的是 17 秒前的画面，按下去时游戏早已换屏。

**下一轮先修这个**（二选一）：
1. `LD_FRAME_DUMP_EVERY` 降到 **1~5**（只看最近几帧、覆盖写，别攒几百张）；
2. 或者**不用 GPU 回读**，改用日志状态行当判据。

修好延迟再谈推进流程，否则按键永远对不上时机。

### 2. 更正：0013 的"冻结"是误判（FINDINGS 第七十二轮）

`nonblack` 148 秒不变**不等于画面停了** —— 同一份日志里 `[live-draw] frame 30112`，
present 一直在跑；标题本来就是静态图。所以 0013 是否真的有害，**目前没有证据**，
它保持 opt-in，但理由要重写，下次重测。

**新判据修正**：`nonblack` 不变 **且** `[live-draw] frame` 不涨，才算画面停了。

### 3. `[pad]` 仪表已修好（FINDINGS 第七十四轮）

打印已从 PAD_FILE **之前**挪到**之后**：标题时写 `pad.txt="0x0008 400"`，
日志里立刻出现 `[pad] buttons=0x0008 D1=0x08 D2=0x00`（7 条）。
这才是 guest 实际收到的值。

### 4. 0013 里还有一处没关掉的语义改动，已修（FINDINGS 第七十五轮）

`SetConvertAndFlip` 里的 `s_flip_status = 1` 原来是无条件的，而 0013 之前是 0。
差别是 handler 触发时机：0013 之后即使 pace=0，下一次 `GetFlipStatus` 就会触发
flip/vblank handler，顺序变了，可能影响菜单状态机。已改成 `pace ? 1 : 0`。

### 5. 下一步：给 pad HLE 补「按键历史位」（FINDINGS 第七十七轮）

查过 `libs/input/cellPad.{c,h}`：`CellPadData` 只有**电平**
（`DIGITAL1/2`、四轴、八压感），**没有按键历史字段**（真机 SDK 在末尾有
pressed / released / turned-on 位）。grep `history|PRESSED|TURNED` 全无命中。

这与第七十六轮的观测吻合：按住 START 能**暂停 attract**（电平被看到），
但**进不了菜单**（如果进菜单用的是"刚按下"的历史位，我们从来没提供过）。

**下一步**：
1. 按真机布局在 `cellPadGetInfo`/`cellPadGetInfo2` 里补历史位，
   由 HLE 维护"上一帧掩码"来算 pressed/released；
2. 判据：短按 START 能否从标题进 New Game/Load；
3. 仍不行 → 上 IDA 看标题的输入检查读了 `button[]` 的哪些下标（唯一能终结猜测的证据）。

**本轮没改代码**：补历史位必须先确认真机布局，盲写会引入新的错误语义。

### 6. 菜单闪白 —— 历史分析改用「短按 + 高频重试」（FINDINGS 第七十六轮）

对照组实测定案：**完全不输入时，游戏自己把 attract 循环跑下去**
（内容 → 免责声明 → 黑 → 再一轮）；而**按住 START 时画面钉在标题**，
循环不再推进。所以 START 确实被游戏看见了，缺的是"进入菜单"那一步。

最可能：标题要的是**按下那一刻的边沿**，而我一直在给**电平（按住）**。
第 13/20 轮成功的那两次是"写一次 `0x0008` 让它自然过期"= 一个干净的短按。

下一轮改法：
- 一次按 **40 个报告**（默认，约 0.1 秒），空 2 秒，再按一次；
- 每 2 秒采样画面（`EVERY=8` 延迟约 0.14 秒，之前算的 17 秒是错的分母）；
- 连续重试 20 次，一旦分类变成 `menu` 就停。

### 6. 菜单闪白 —— 历史分析速度波动 2 倍

| 墙上时间 | 到达帧 |
|---|---|
| 275 s | 16200 |
| 300 s | 17440 |
| 520 s | 30112 |

任何"第 N 秒按键"都不可靠；画面驱动又受 GPU 回读成本限制。
**这是测试装置的问题，不是游戏的问题。** 下一步要么把回读换成更便宜的判据
（例如从 `[live-draw]`/`[cellResc]` 日志推断状态），要么接受多次尝试、
每次都靠驱动器按画面决定。

### 6. 菜单闪白 —— 历史分析速度波动

同一份代码三次运行：300 秒到 frame 17440 / 520 秒到 30112 / 275 秒只有 16200。
**"按在第几秒"不稳定**，固定时刻按键必然有时按早有时按晚。

下一轮的改法：**按住而不是点按** —— 进入标题后每 2 秒重写 `0x0008 400`（持续按住），
一旦出现菜单特征（红顶栏）就切 CROSS。按住能跨过"按早/按晚"的不确定性。

### 5. 菜单闪白 —— 历史分析我的 `[pad]` 打印位置错了（FINDINGS 第七十三轮）

标题出现时写 `pad.txt=0x0008`，日志里有 **`[cellPad] PAD_FILE press 0x0008`** ——
注入成功。但我的 `[pad]` 打印显示全是 0，因为**它被插在 PAD_FILE 块之前**，
打印时按键还没 OR 进 `data->button[]`。第七十二轮"注入没生效"的结论因此也是错的。

**以后取证以 `[cellPad] PAD_FILE press 0xNNNN` 为准，或先把 `[pad]` 挪到 PAD_FILE 之后。**

### 4. 所以现在要查的是游戏侧

START 确实注入了，但标题画面不推进。下一轮三步：
1. 把 `[pad]` 打印挪到 PAD_FILE 之后（否则继续被误导）；
2. `echo 0x0008 400 > pad.txt` 按住更久（默认 40 个 guest 报告可能太短）；
3. 若仍不动，用 IDA 看标题的输入检查是否读**边沿/历史**而不是电平。

### 5. 菜单闪白 —— 历史分析T 在标题上无效（FINDINGS 第七十二轮）

常按和"按下-抬起边沿"两种都试过，都不动；而第 13/20 轮同样的 PAD_FILE 用法是成功的。
所以是**回归或输入路径不稳定**。

下一步先取证（别猜）：标题画面同时开 `PAD_DBG=1` + 驱动器按键，确认
1) guest 收到的掩码里有没有 `0x0008`；
2) 有没有两次以上的边沿。
有而不动 → 查游戏的状态机；没有 → 查注入。

### 4. 菜单闪白 —— 历史分析NDINGS 第七十一轮）

`patches/0013` 的 vblank 配平确实消掉了双 flip，但**让游戏在标题画面彻底冻结**
（148 秒画面逐字节不变、START 无效）；关掉它同一份代码 300 秒跑到 frame 17440（58 fps）。
已改成 opt-in：`RESC_FLIP_PACE=1` 才开。

**新增的判据（以后每次改渲染都要看）**：`LD_FRAME_DUMP_EVERY=8` +
周期性打印 `nonblack`，**只要这个数连续两次不变，就说明画面停了** ——
之前几轮的验证只看帧率/flip 间隔，全都漏掉了"游戏停了"。

要查 0013 为什么卡：冻结时打 `[resc] status/stamp`，
看 `s_flip_status` 是不是永远是 1、`s_flip_stamp_us` 是不是从不更新。

### 3. 菜单闪白 —— 历史分析，但判据要换成局部特征（FINDINGS 第六十九轮）

`tools/g3_drive.sh` 已实现"看最新帧的 nonblack → 决定按键"，实测：
**等到了标题、也按了 START**（比上轮"8 连按全落黑"是实质进步），
但画面回到 attract 循环的 `Presented by SEGA`，没进 New Game/Load。

原因：`nonblack` 只能区分"有没有画面"，**区分不了标题和菜单**（两者都 ~72 万）。

**下一轮改判据**：取固定小区域算平均颜色 ——
- 菜单顶栏是**红色横条**（例如 (0,20)-(400,60)）；
- 标题是**黄色 logo + 夜景**；
- 免责声明是黑底白字（`nonblack≈62299`）。
三种状态颜色差异明显，足够驱动。

有了判据就能"看到标题才按 START、确认进菜单才按 CROSS"。

### 2. 菜单闪白 —— 历史分析动，不能按墙钟排按键（FINDINGS 第六十八轮）

实测：片头那段黑的长度**随机器负载浮动**（第六十三轮量到 891/989 帧，
第六十八轮量到 **5000+ 帧 ≈ 80 秒**）。我按"200 秒后 START、然后每 18 秒一个键"
排了 8 连按，**8 次全落在黑里** —— 按键发出去了，但那时游戏还在片头。

**正确做法**：写一个外部驱动脚本，循环做三件事
1. 看 `work/run_*.log` 最新一行 / 最新的 `LD_FRAME_DUMP` 的 `nonblack`；
2. 判断当前在哪个画面（黑 → 等；标题 → START；New Game/Load → CROSS；角色名 → CROSS…）；
3. 往 `work/pad.txt` 写一个掩码，等 3~5 秒再看。

判据用 `nonblack` 的**变化**（黑→亮、亮→另一个亮），不需要每帧回读。

### 2. 菜单闪白 —— 历史分析帧」需要一块 present 快照纹理（FINDINGS 第六十六轮）

试过 `RESC_FLIP_DELAY=1`（记住一次待 flip、下一次调用才提交）——**错的，帧率减半**：
它的实际效果是"隔帧丢一次上屏"（31/32 ms 间隔），不是延迟。**已回退**。

正确做法：把 `presented_surface->tex` 先拷进一块**独立的 present 纹理**，
下一次 present 时拷贝那块 —— 这样上屏的永远是"上一帧的完整快照"，
代价是多一次全屏 GPU 拷贝 + 一块 1280×720 纹理。

前提仍待确认（第六十五轮）：白帧是 present 落在「清白→画 UI」之间。
若做完快照版仍然闪，说明白帧来自别的路径，再回到 FIFO 顺序去查。

### 1. 菜单闪白 —— 历史分析设已排除，指向「present 落在清白与画 UI 之间」（FINDINGS 第六十五轮）

读完 present 的真实代码：`CopyResource(bb, presented_surface->tex)` 之后调
`ld_flush(LD_FLUSH_PRESENT)`，而 `ld_flush` 里是 `ExecuteCommandLists` + `Signal` +
**等 fence 完成**。所以**拷贝在 Present 前已经同步完成**，
"backbuffer 没写完"不成立。

白是 `presented_surface->tex` **本来就有**的内容：present 落在游戏的
"清成白 → 再画 UI" 两步之间。与用户"静止时也闪"一致 —— 每帧都有那个中间态。

**下一步两条：**
1. 找菜单帧里「清白」与「画 UI」在 FIFO 中的命令，以及 flip 标记的相对位置。
   flip 标记若在「画 UI」之前 → **present 太早**，就是 ours。
2. 修法候选：cellResc 的 flip 不再用 FIFO 标记触发，改成**挂到 vblank tick**
   （`patches/0013` 已经让 status 按 vblank 退，但 present 仍由标记触发）。
   挂 tick = "本帧命令全部执行完、下一个 vblank 才上屏"，与 hardware 一致。

### 0b. 单缓冲 A/B 仍待确认（第六十四轮）

`ID_SWAP_BUFFERS=1` 编译一版就能测；但既然 fence 已排除，"退化成单缓冲"多半不是正确修法，
优先级降到这条之后。

### 1. 菜单闪白 —— 历史分析：一次编译期 A/B 就能定案（FINDINGS 第六十四轮）

`patches/0014` 把 swap-chain 缓冲数做成编译期开关 `ID_SWAP_BUFFERS`（默认 2）。
临时用 1 缓冲编译跑过：**渲染正常、无设备错误、frame 7000+**，所以单缓冲可用。

但**单缓冲下菜单还闪不闪，需要一双眼睛** —— 我这轮抓到的帧回读全落在黑色段，
没法用数据回答。所以没把 1 缓冲设为默认（单缓冲更容易撕裂，没确认前不拿它换）。

**下一轮**：用 `-DID_SWAP_BUFFERS=1` 编一版给人看一眼：
- 仍闪 → 双缓冲不是原因，回去查 present 拷贝时机（fence 同步）；
- 不闪 → 双缓冲是原因，正式修法是把内容**同时写进两个 backbuffer**。

### 1. 菜单静止时闪白 —— 历史分析 —— 改法已定，下一轮执行

勘察结果（FINDINGS 第六十三轮补 2）：
- 我们的 present **不走** `id_present_rt_copy`（那只在 `ID_PRESENT_RT` 下跑）；
- 真正上屏在 `rsx_d3d12_backend.c` 末尾的 `Present(swap_chain, 1, 0)`，vsync 默认开，
  `move_to_next_frame()` 在 Present 之后；
- live-draw 的内容由 `rsx_live_draw_present(buffer_id)` 拷进当前 backbuffer。

**要加的一刀**：Present 之前记一个「本帧有没有真的往这块 backbuffer 拷过东西」的标记，
**没拷过就跳过这一帧的 Present**（保持上一帧），而不是把没写过的 backbuffer 推上去。
白闪 = 推了一块没写过的 backbuffer。猜错也无害（跳过一帧只是保持上一帧）。

验证：改完看菜单是否还闪白；同时 `GCM_FLIPCOUNT=1` 确认 flip 间隔仍在 15/16 ms。

### 1. 菜单静止时闪白 —— 历史分析 —— 优先修这个（用户反馈三条）

用户实测：片头不闪、**进菜单之后闪**、**插进来的是白帧**、**静止时也闪**。

三条合起来排除"过渡态被 present"，指向**每帧都在两个状态之间来回**：
白色 = 被 present 的那一帧是**没画过的表面**（菜单清除色是白的）；
片头不闪 = 片头只有一块面在连续更新。

**候选 1（最可能）**：present 把渲染面拷进 backbuffer 时**没等拷贝完成**，
而 swapchain 是双缓冲（FRAME_COUNT=2），隔帧上屏的就是另一块没写过的 backbuffer。
→ 修法：present 前让这次拷贝**同步完成**（fence 等待或 `ld_flush`）。

验证：改完跑 `GCM_FLIPCOUNT=1` 看 flip 间隔仍是 15/16 ms（不牺牲吞吐），
并肉眼看菜单是否还闪白。

### 1. 片头动画全黑（FINDINGS 第六十三轮）六十三轮）

黑屏段就是片头：连续 891 / 989 帧全黑，`movie.sfd` 读取量 8MB → 59MB，之后能进标题。
**解码在跑，画面没出来。**

先区分两种情况（一次 `LD_SURF_DUMP` 就能分）：
- 在**黑屏那段**开 `LD_SURF_DUMP=<dir> LD_SURF_DUMP_FRAME=<帧号>`，
  看引擎里每一面的 `nonblack`；
- 某个 720p/480p 面有像素而扫描面没有 → 是**没合成**（2D blit / CPU 拷贝没发生）；
- 所有面都黑 → 是**上传了但采样黑**（格式/pitch/UV 问题）。
- 另外 `NV3089_GATE` / `LD_BLIT_DUMP` 可看黑屏期间有没有 blit 在发生；
  `[live-draw] ... movie=0` 说明这批帧没走引擎的影片路径。

### 2. G3：必须用 `PAD_FILE` 一步一步走

`PAD_AUTOPRESS=1` 跑 430 秒的结果是在「新規作成/ロード」与
「タイトル画面に戻りますか？ YES/NO」之间**来回弹**（`work/shots/g3_progress.png`）——
自动连打会不断开关对话框。要进比赛必须闭环：按一个键 → 落一帧确认 → 再按下一个。

### 3. 闪烁已修

`patches/0013`：RESC flip 按 vblank（≥16ms）retire，`GCM_FLIPCOUNT` 间隔里的 0ms 双 flip 从 8 次降到 0。
用户反馈"片头不闪、菜单闪"，若菜单仍闪，下一个查的是 present 的拷贝要不要 fence 同步。

