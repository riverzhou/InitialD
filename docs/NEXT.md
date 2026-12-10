# NEXT — 接手先读这里（第 218 轮后，2026-12-10 傍晚）

## 一句话状态

| 问题 | 状态 | 证据 |
|---|---|---|
| ① 方向键不能控制（油门刹车可以） | 🟡 **根因已修，待用户实机确认** | 转向/YES-NO 读的是模拟轴 `+0x146`；D-pad→左摇杆镜像此前是空操作，已修 + 默认开 |
| ② 名字确认框 NO→YES 切不过去 | 🟡 **同一根因，待确认** | 该框的取值为 `func_004DAD04` → 同一对象的 `+0x146` |
| ③ 片头动画 | ❌ 仍未修好 | `ID_SKIP_MOVIE=0`：`movie.sfd` open×2、fd 150 read=0，卡在“打开后、第一次 read 前” |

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
