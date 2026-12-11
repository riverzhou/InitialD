# NEXT — 接手先读这里

## 待办 A（框架级，建议优先）：live-draw 的 viewport 通用化

**现状（本作已修，但是白名单，不是通解）**

`ps3recomp/libs/video/rsx_live_draw.c` 原实现对每个 draw 一律：

```c
D3D12_VIEWPORT dvp = {0, 0, W, H, 0, 1};      /* 整屏 */
xf = guestViewportTransform(...)               /* viewport 搬到 NDC 里施加 */
```

对整屏 pass 等价，对**子视口 pass** 不等价（D3D12 视口覆盖整屏 + shader 再变换一次）。
本作的后视镜（同一 RT 上的 `425,562,431x91`）和导航小地图（`102,471,189x189`）就靠这个洞
同时中招：后视镜几何铺满全屏盖住第一人称，小地图偏左下且没有局部放大。

`patches/0049` 的修法是**通用方向的**：D3D12 viewport/scissor 取 guest RSX viewport，
同时把 `xf` 中性化（同一变换不能施加两次）。但落地时用了白名单兜底：

```c
const int is_mirror0 = gvp0.w 420..440 && gvp0.h 85..100;   /* 431x91  */
const int is_nav0    = gvp0.w 170..210 && gvp0.h 170..210;  /* 189x189 */
const int small_vp0  = (is_mirror0 || is_nav0) && surfaces[target].w >= 1024;
```

**为什么不敢直接全局生效**：本作在结算画面等地方还有别的缩小视口 pass，
以及 512x256 的 2D UI 目标（它的 quad 用 guest 顶点坐标定位，重设视口会把 HUD 挪走）。
一次全局打开会把那些画面弄坏。

**通解应该怎么做**

1. 把「D3D12 视口 = guest RSX viewport」+「`xf` 只保留深度车道」变成**所有 3D pass 的默认行为**；
2. 对**2D/UI 目标**（顶点直接是像素坐标）单独排除：判据用“顶点是否已是像素空间”
   或“目标尺寸 == 显示目标 / 是否走 2D 引擎 blit”，而不是像现在这样按视口尺寸猜；
3. 逐标题回归：缩小视口 pass 的常见形态是 分屏、后视镜、小地图、HUD 面板、结算面板、
   画中画/监视器；每个都要看一眼；
4. 回归工具：`LD_SURF_DUMP` 逐面 dump + 与 RPCS3 同帧对照。

**判据陷阱（已经踩过，写死在这里）**：识别 pass 时不要用“某一帧测到的矩阵分量”。
小地图随车头旋转，`c256.z` 只对直道成立，转过 8 度就失配，失效后正好退化成**双重变换**
（这正是本作导航过弯“变小/偏移”的根因，见 FINDINGS 第 330 轮）。
要用**旋转不变**的量：矩阵行模长 + 行列正交。

## 待办 B（研究，已取证到“缺哪一路”）：引擎声缺失

用户对照 RPCS3 录屏确认：我们的移植版**没有引擎声**，其他声音正常。

### 已有的硬证据（2026-12-11）

一手素材：`work/port_ref.mp4`（**我们移植版的比赛录像**，42 km/h 2 档，自带音频）与
`work/ref_rpcs3.mp4`（RPCS3 参考，带 AAC 48k 立体声）。

频谱对比（0–2 kHz 线性轴，图在 `work/audio_ref/lo_port.png` / `lo_rpcs3.png`）：

| | 140–360 Hz（引擎基频带）|
|---|---|
| RPCS3 | **全程连续亮带** + 480–1300 Hz 谐波；中位能量 1.35e5，135/149 个 0.25 s 窗口 > 1e4 |
| 我们 | 只在赛前 VS 画面的音乐鼓点里出现，开跑后消失；中位 6.8e3（**低约 13 dB**），仅 57/131 窗口超标 |

⇒ 结论：**混音链路是通的**（音乐、音效、语音都在），**唯独引擎这一路声部没有**。
`cellAudio` 的 ring buffer（0x58000000）是 guest 自己填的，所以问题在 guest 侧
（游戏自己的 `EngineSound` 逻辑，或 SPU 渲染器），**不在我们的输出层**。

### 关键事实：这是 CRI ADX + 自研 cue 层

- ELF 里有 `ADXT/ADXF/ADXM Ver…7.69`（CRI ADX，2008 年版）+ `CriAcDecoderAdx`；
- 声音定义在 `media/inid4.ybo`（魔数 `YABX`），是 `yabukita::CAudio::CACueSheet`，
  cue 名单已 dump 出来：
  - **引擎（按车型）**：`CUE:AE86`、`CUE:AE86_MUF`、`CUE:FD`、`CUE:RIVCAR_AE86_MUF` ……（27 组，MUF=排气改装版）
  - 轮胎：`CUE:SQUEAL_DRY` / `CUE:SQUEAL_WET`
  - 其他：`CUE:TURBO`、`CUE:SUPERCHARGER`、`CUE:SE`
  - BGM：`SONG:…`，语音：`VC:RACE:ML:…`（6546 条）
- SPU 侧只有一个线程组：`group_create name=CriSr`（CRI sound renderer），
  所以“音乐有声、引擎无声”不是渲染器整体挂掉，而是**引擎那条 voice 没被启动，或启动时音量/音高为 0**。

### 下一步（具体到地址，2026-12-11 收尾时更新）

**已定位的代码**（详见 FINDINGS 第 333 轮）：

| 地址 | 作用 |
|---|---|
| `sub_47B08` | EngineSound::start：从 cue 表对象取 4 个 cue id → `sub_239FDC` 启动；`*(a1+104)!=0` 时反而清空 handle（停止） |
| `sub_5994C` / `sub_5CF94` / `sub_65350` | 事件处理器，`a2==3` 时调 `sub_47B08(*(obj+40))` |
| `sub_239FDC` | 播放助手（`vtbl[5]` 设参 → `vtbl[10]` 播放） |
| cue 表对象 | `*(u32*)0x8634C0` → `obj`（实测 `0x100D34E0`）；**4 个 cue id 在 `obj+0x40/+0x48/+0x54/+0x58`** |

**第一刀**：比赛中抓一份 guest 快照（`ID_VM_DUMP_GATE`/`ID_VM_DUMP_DIR`），读上面 4 个 id：

- 全 0 ⇒ 引擎 cue 组从未指派 → 查选车/音源加载那一侧；
- 非 0 ⇒ cue id 没问题 → 查 `sub_47B08` 的 `a1+104` 门控与 ADXM 播放侧。

**第二刀**（若 id 非 0）：`*(u32*)(*(u32*)(obj+40))` 是 EngineSound 对象，`+16/+20/+24/+28`
是 4 个已启动的 handle 指针；比赛里若为 0 说明 `sub_47B08` 没跑成。

**踩过的坑（别再犯）**

1. `COURSE_DATA.ini` / `RIVAL_DATA.ini` / 第 2 次 `media/race.afs` **都不是进比赛的信号**，
   它们在开机阶段就会打开（实测 2.5 s / 10.7 s）。要抓比赛中就按墙钟或 HUD 上屏。
2. 用 bash/python 起进程时 `AUDIO_WAV`/`AUDIO_RAW` 全是 0（guest 端口缓冲全零），
   **不能当证据**；真音频只在用户侧交互会话里才有。
3. `ID_WATCH_EA` 只打印一次，不是时间序列。

**判据纪律**：不要用“我听着像”来验；用 `AUDIO_WAV`（f32le 48k 双声道）抓混音，
对 140–360 Hz 带能量和 RPCS3 参考做同样的统计（脚本已写：见 FINDINGS 第 332 轮）。

---


## 一句话状态

| 问题 | 状态 | 证据 |
|---|---|---|
| ① 方向键不能控制（油门刹车可以） | ✅ **用户实机确认方向已通**；⚠️ 转向偏慢 | 转向/YES-NO 读模拟轴 `+0x146`；D-pad→左摇杆镜像已修 + 默认开；键盘改为有手柄时也合并 |
| ② 名字确认框 NO→YES 切不过去 | ✅ **已修并量化验证** | 金框判据：base=NO → 十字键左=YES → 右=NO → 左=YES（`work/shots/snap_box_dpad_left2.png`） |
| ③ 片头动画 | ✅ **默认播放**（第 220 轮） | 默认启动逐帧验证：cavia → 「原作 しげの秀一」→ AE86/FD → 标题；此前“0 读取”是 `ID_SKIP_OPENING` 自动 START 把片子跳了。解码偏慢（墙钟约 100 s） |
| ④ 车牌界面（第 221 轮） | ✅ **已修，待用户复测** | 该流程用原生 OSK 输入「分類番号/ひらがな/番号」；旧种子是名字（ID/ABC123）被游戏拒收 → 字段空、○ 无效。现按提示语选种子（00/あ/数字）+ 自动确认 |

### 片头：已修好，别再动“解码器”

`ID_SKIP_OPENING` 默认已经改为 **0**，`ID_SKIP_MOVIE` 默认也是 **0**（都播放）。
想快速迭代（跳过片头）就显式设 `ID_SKIP_MOVIE=1`（空文件）或 `ID_SKIP_OPENING=1`
（自动按 START）。第 111–121 轮所有“Sofdec 解码器卡死”的结论都建立在
“打开后零读取”上，而那是自动 START 造成的，已作废。

### 转向偏慢（新的主攻点）

数值是满量程（`an2=0x81/0x7F`），慢的是 `func_000D6B34` 里每帧 0.1 的逼近
（`*(TOC-0x38A0)=0.1`），60 fps 下 ~170 ms，live-draw 25–40 fps 下 0.3–0.4 s。
快路径 `func_000D642C` 仍被 `+0x191 (ready)` 挡住，因为：

```
端口表 *(TOC-0x11B4) = 0xF819F8 在 lifted 代码里只被读、从不写（BSS 恒 0）
  -> func_00427FCC 找不到端口 -> sub_D4228 在 j=0 break -> +0x191 = 0
```

下一刀：在 libpad open（0x429AA4/0x429F24）侧把端口对象登记到 `*(TOC-0x11B4)[i]`，
或让 `cellUsbd` 枚举设备走 attach 路径。补上后 `+0x191>0`，`func_000D642C` 才会跑。

## 这一轮改了什么（ps3recomp，补丁见 `patches/0039`）

1. `libs/input/cellPad.c`
   - **D-pad/方向键 → 左摇杆镜像**：块移到所有 `button[ANALOG_*]` 写入**之前**，
     默认开启。`PAD_DPAD_TO_STICK=0` 关；`=2` 连 Y 一起镜像（默认只镜像 X）。
   - **`PAD_FILE` 解析**：以前 `0x0080 40`（只有掩码）会被当成 `lx=0,ly=0`，
     每按一个键都同时把摇杆压到左上角。现在必须两个摇杆数都被消费才算带摇杆。
2. `port/main.cpp`：`[inp]` 增加 `carobj=**(TOC-0x6988)`，用来确认
   “车/确认框读的对象”和“我们观察的对象”是不是同一个。（目前实测相同。）

## 已经坐实的事实（别再重推）

### libpad 状态对象 = `0xF819C0`，而且是 OPENED

```
TOC(libpad)=0x879F7C;  *(0x879F7C-0x11BC)=*(0x878DC0)=0x00F819C0
运行时: +0x1C=4(事件队列)  +0x2C=1(端口数)  +0x34=2(OPENED)
```

> 第 195–217 轮盯的 `0x6E30A0` 是 `0x879F7C-0x11BC` 少算 0x10000 的结果
> （`0x868DC0`），那是 .rodata 里的一张整数表。**“libpad 从未 open”作废。**

### 车 / YES-NO 框的输入访问器

```
func_004DAD04: p = **(TOC-0x6988); return (int8_t)p[0x146];
```

`**(0x8636E8)` 实测 = `0x100CD7A0` = 输入管理器对象（`g_id_input_obj`）。
`+0x146` 是**有符号**转向：左 -127(0x81)、右 +127(0x7F)、居中 0。

### 轴 → 位映射（`PAD_SWEEP` 实测）

| 左摇杆 | `cur` | `+0x146` |
|---|---|---|
| 居中 | 0 | 0 |
| X=0 | 0x0080 LEFT | 0x81 (-127) |
| X=255 | 0x0100 RIGHT | 0x7F (+127) |
| Y=0 | 0x0800 R1 | 0 |
| Y=255 | 0x1000 TRIANGLE | 0 |

**方向键只写数字位，不写 `+0x146`** —— 这就是“按键有用、方向键没用”的全部原因。

## 实机验证怎么做（最省事）

用真手柄/键盘进比赛或到 YES/NO 框：

- 十字键左/右（或键盘 ←/→）应能转向 / 移动高亮；
- 若仍不动，先看 `ID_WATCH_INPUT=1` 的 `[inp]` 行：
  - `cur` 有 LEFT/RIGHT 而 `an2=00` → 镜像没生效（检查 `PAD_DPAD_TO_STICK` 是否被设成 0）；
  - `an2=81/7F` 仍不动 → 消费侧还有别的门，下一步跟 `func_004DAD04` 的调用者。

## 无头流程的两个已知障碍

1. **名字输入屏**：游戏自己的字符网格，不调 `cellKbGetData`、不调 `cellOskDialog.LoadAsync`
   （第 82 轮）。想无头走到 YES/NO 框，必须按顺序驱动网格，当前没有可靠脚本。
2. **菜单**：`新規作成/ロード` 是**竖排**两项（截图 `work/shots/snap_m0.png`），
   默认高亮在「ロード」；按 ○ 才会进读档。之前的 `RIGHT` 其实没必要。
   读档后能打开 `COURSE_DATA.ini` 进比赛，但本轮抓到的画面是夜间暗帧、HUD 未出现，
   无法从截图判断转向，留给实机。

## 片头：下一刀切在哪

复测（90 秒，`ID_SKIP_MOVIE=0`）：

```
[fs] open '.../media/movie.sfd' -> fd 150     ×2
fd=150 的 read = 0；[live-draw] movie=0
```

即卡点仍是“打开影片之后、第一次 read 之前”。第 111 轮已排除“读得慢/没申请”；
下一步应查 `cellFsOpen` 之后谁持有 fd 150（`g_id_movie_fd`）、以及 CRI 解码线程
在等哪个 SPURS 事件（`cellSpursEventFlagWait` 的 flagEA）。这是独立的深水区，
不要和输入问题混在一起做。

## 常用探针（都默认关闭）

| 环境变量 | 作用 |
|---|---|
| `ID_WATCH_INPUT=1` | 每秒 dump 输入管理器 +0x120 起 128 字节，解码 pressed/cur/an0..2/ready/analog/**carobj** |
| `PAD_RATE=2` | 每个交给 guest 的包打 `[paddump]`（含 `lx/ly`） |
| `PAD_SWEEP=<秒>` | 左/右摇杆九宫格扫掠，每档打印 |
| `PAD_STICK=lx,ly,rx,ry` | 启动即固定摇杆 |
| `PAD_FILE=<路径>` | 运行中输入：`"mask hold [lx ly [rx ry]]"`；现在只有掩码时摇杆保持 128 |
| `ID_WATCH_EA=<hex>` | 每 tick dump 96 字节 guest 内存（本轮用它看 `0xF819C0`） |
| `PS3_CALLTRACE_TO=0x…` | 间接调用追踪 |
