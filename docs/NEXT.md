# NEXT — 接手先读这里（2026-12-10 15:20，第 183 轮后）

## 最新状态（第 183 轮，**先读这一节**）

三个遗留问题的当前定位：

| # | 问题 | 状态 | 下一步（具体到函数/命令） |
|---|---|---|---|
| 1 | 方向键在比赛/确认框无效 | 定位完成，未修 | 管理器缓存的 `+0x130..+0x140` **没有任何读者**，消费者只能自己调 slot 9 `0x0D6FEC`。跑 `python tools/trace_calls.py menu` 与 `... race`，比较"非 poll 调用者"：比赛里没有 → 界面根本没问；一样 → 问题在 mask 之后的门（`sub_D642C` 的 `this+0x191` / `[0xED48F4]`） |
| 2 | 没有声音 | **修好两层，还剩一层** | 已修：`sys_event_find_queue_by_key` 的 key=0 特判；`cellAudioSetNotifyEventQueue` 把 key=0 映射到 SurMixer 的 `0x8000CAFE02460300`（RPCS3 同款 hack）；WASAPI 不消费时退回时钟节拍。现在混音线程 187.5/s 稳定跑、WAV 落 100 秒、峰值 0.43。**剩**：混出来的还是 denormal 静音 —— CRI ADX 的解码结果没喂进 SurMixer bus（`[audio-ring]` 几乎全 `.`），要查 SPU/ADX 解码（`_sys_spu_image_import`、`cri_adxm_*`） |
| 3 | 文字窗口闪烁 | 机制已确认，修法定了 | **呈现点不在帧边界上**：本作走立即模式 HLE（`put` 只有 0x614），draw 在 guest 线程当场执行，而 `present_guest_frame()` 在 host 线程最多晚 16 ms，于是呈现到"下一帧画了一半"的 surface（draw 计数 190→320→60 的铁证）。试过两条都不行（见下）。正解：flip 时只**记录**一条 `CopyResource(surface→snapshot)`，host 下一拍把 snapshot 拷进 backbuffer 再 Present |

### 本轮新增的工具

```bash
python tools/flicker3.py 150 120      # 窗口连拍（PrintWindow，不抢焦点）判闪烁，绿色噪点会自动丢
python tools/check_audio.py 100       # 一次短跑给出：q=2 心跳数、混音峰值、AUDIO_WAV 的 RMS/峰值
python tools/trace_calls.py menu      # 追 0x0D6FEC 的调用者（输入消费侧）
python tools/trace_calls.py race
python tools/ida_query.py --no-analyze work/eboot/EBOOT.elf "dec 0x41EF10 200" "vtbl 0x890628 12"
```

IDA 无头反编译已经打通（Hex-Rays PPC 可用，库在 `work/eboot/EBOOT.elf.i64`，秒开）；
`tools/ida_decomp.py` 是另一个批量反编译入口。

### 三个已经验证"不行"的修法（别重做）

1. `RESC_FLIP_COALESCE`（挡掉 4–6 ms 的第二次 flip）：确实在挡，但仍有单帧缺损；
2. `RESC_FLIP_IN_FIFO`（把 flip 写进 guest 命令环）：本作 ctx 的 begin/end/current 全 0，
   `gcm_ctx_room()` 永远判"没空间"，每帧回退；
3. `RESC_FLIP_PRESENT`（在 guest 线程直接 Present）：**会让游戏卡死在 frame 29**，
   交换链不能再被 guest 线程驱动。


## 一句话状态

日版 `BLJM60055` v1.01 能启动 → 标题 → 菜单 → **读档进入比赛**，
赛道/车辆/HUD/计时/导航全部正常渲染，比赛能走到 **RESULTS 结算页**；
**唯一没解决的是"方向输入"**：比赛里不能转向、角色名确认框选不动 YES。
（油门 ○ 有效，`✕` 在这个游戏里是**戻る/弃权**，不是油门。）

## 现在的构建怎么跑

```bat
call env.cmd
cmake -S port -B port/build_rel -G Ninja -DCMAKE_BUILD_TYPE=Release ^
      -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl ^
      -DPS3RECOMP_DIR=D:/GitHub/InitialD/ps3recomp
cmake --build port\build_rel -j 10
```

```bash
bash tools/run.sh 90 <日志名> [VAR=value ...]      # 自动 taskkill、写 work/run_<名>.log
python tools/g3_drive.py --seconds 200              # 看画面再决策的驱动器
python tools/confirm_probe.py 150                   # 只测"确认框会不会动"
```

## 进比赛的可靠路径（重要）

**读存档走「ロード」**，不要走「新規作成」：

1. 存档放在 `./gamedata/dev_hdd0/home/00000001/savedata/BLJM60055SAVE/`
   （已从本机 RPCS3 的 `dev_hdd0` 拷贝过来；`gamedata/` 已进 `.gitignore`）；
2. 标题按 **START** → 菜单按 **RIGHT** 切到「ロード」→ **○** → 选槽位 → **○**；
3. 进比赛后 **○ 是油门**，`✕` 是戻る/弃权（长按 ✕ 会直接变成 RETIRE）。

## 方向问题：已经确认的事实（别重复排除）

| # | 事实 | 证据位置 |
|---|---|---|
| 1 | 游戏自己的 `CellPadData` 在固定全局 `0xED5C08` | `PAD_EA=1` 打印，整局唯一 |
| 2 | 按下 DOWN 时 `+0x08` 变成 `0x00400000` 并保持 | `ID_WATCH_EA=0xED5C08` |
| 3 | 我们的包与 RPCS3 `pad_get_data` 逐字段一致 | 第 142 轮对照表 |
| 4 | 全局只有一个手柄轮询点 | host 回溯：`0x0D50A0 ← 0x0C100C ← 0x2234EC ← 0x2A6280 ← 0x10368 ← 0x10230` |
| 5 | 方向在**菜单里有效**（能切到「ロード」进读档）| 多次实测 |

→ **采集与传输层没有问题**；方向是在游戏把它分发给"比赛输入"和"确认框输入"时被丢弃/屏蔽的。

### 已知的消费侧结构

- `0x0D1F80` 是"输入设备对象"的状态机：`r3+0x1C` 处有 `{current@0, previous@4, delta@8, accum@0xC}`，
  它先调 `0x46E5C4` 取当前值（那是一个 vtable 跳转表，本作走到的分支是 `0x2A6C20`）；
- `cellPadGetData` 的调用者只有两个：`0x2A7B40`（栈缓冲）与 `0x2A841C`（raw 数据，
  对应的 `cellPadGetRawData` **本轮已补实现**，之前是 UNRESOLVED → 返回空数据）。

### 两条可执行的路

1. **读消费侧**：从 `0x0D1F80` 的 `current/previous/delta` 三个字入手，
   在比赛里按住 ← 时观察这三个字有没有变（需要先找到那个设备对象的 EA；
   它的 EA 是 `0x0D50A0` 传进去的 `r3`）。
2. **拿 RPCS3 对照**：在 RPCS3 上到确认框按 ← 然后 ○，保留 `log/RPCS3.log`，
   逐条比对我们这边的 HLE 调用序列，看那个界面是不是调了什么我们没实现的东西。

## 已排除的方向（省时间）

- 包内容（字节/位置/len 三档）—— 与 RPCS3 一致；
- 传感器模式（`PAD_NO_SENSOR=1`，len 28→24）—— 无行为变化；
- `cellPadGetRawData` 缺失 —— 已补，但还没能验证到转向；
- 键盘通道（`{ENTER}`/`N` 注入）—— 该框不读键盘；
- 存档阻塞 —— 确认框期间没有任何 `cellSaveData` 调用；
- 手柄端口 —— 整局只轮询 port 0。

## 已验证的能力（可以直接演示）

| 能力 | 证据 |
|---|---|
| G1 渲染：厂标 → 字体声明 → 免责声明 → 标题 → 菜单 | 多次截图 |
| G2 菜单可交互 | 标题 START → 菜单 → ロード → 槽位 |
| G3 进比赛 + 渲染 + HUD + 计时 | `work/shots/g3_race_hud.png`、`g3_race2.png`、`sv_08.png` |
| 比赛 → RESULTS 结算 | `work/shots/g3_results.png` |
| 片头**跳过**（不是播放）| `ID_SKIP_OPENING`（默认开），用游戏自己的 START |
| 音频初始化 | `[cellAudio] PortOpen(8ch) / PortStart / GetPortConfig READY`（环缓冲采样全是 0，未证实有声音）|

## 片头（暂时搁置）

影片解码不产出（`movie.sfd` 只预读 3.75 MB，PPU 在 5 轮事件标志握手后停），
显示通路已证明是通的（每帧 720 行搬进 RSX，内容是纯黑）。
这条与 G3 的方向问题**互不相干**，用户已同意先放。
细节见 `docs/FINDINGS.md` 第 113–125 轮。

## 第 158 轮之后：方向问题的最新事实（覆盖前面几条旧结论）

### 已经实测到的坐标

| 项 | 值 |
|---|---|
| 游戏自己的 `CellPadData` | `0xED5C08`（固定，唯一）|
| 输入管理器对象 | `0x100CD7A0`（**单实例**，全程不变）|
| 管理器状态字 | 在 `0x100CD8C0 + 0x18` 附近；实测位映射 LEFT=`0x80` RIGHT=`0x100` UP=`0x800` DOWN=`0x1000` |
| 唯一轮询点 | `0x0D50A0`（`ID_INPUT_OBJ=1` 打印它收到的 `r3`）|
| `cellPadGetData` 调用者 | `0x2A7B40`（栈缓冲）、`0x2A841C`（raw）|

### 已经排除的（不要再试）

- 包内容 / 字节序 / 字段偏移：与 RPCS3 `pad_get_data` 逐字段一致；
- 方向"没送到"：`0xED5C08` 里出现 0x0040 并保持；管理器状态字里 LEFT/RIGHT/UP/DOWN 四个位都实测出现过；
- 第二套输入通道 / 第二个管理器实例：不存在；
- 键盘通道：那个确认框不读键盘（`{ENTER}`/`N` 注入无效）；
- 存档阻塞：确认框期间没有任何 `cellSaveData` 调用；
- 传感器模式（len 28↔24）：无行为变化；
- **压力字**：A/B 证明游戏**确实在读**压力字（填与不填会走到不同界面），
  但填了也不能让方向生效 —— 所以"压力为 0 导致方向失效"被推翻。
  压力填充现在是**opt-in**（`PAD_PRESS_FILL=1`），默认关闭以保住已验证行为。

### 方向的现状

| 界面 | 方向 |
|---|---|
| 菜单 / 角色槽列表 / 读档列表 | ✅ 有效（高亮能走、列表能滚）|
| 比赛（转向）| ❌ 无效 |
| 角色名 YES/NO 确认框 | ❌ 无效 |

### 剩下的唯一一条路

读**消费侧**代码：这两个界面在拿到同一份输入状态之后，各自做了什么判断。
建议从 `0x0D1F80` 里的 `current/previous/delta` 三元组（对象 `+0x1C` 起）入手，
或者直接在 ingame 时对 `0x100CD8C0+0x18` 采样、按住 ← 看那一位有没有留下。

### 操作提醒（血泪）

- 每次运行到目标界面的耗时波动极大（标题 24–195 秒），**不要用固定时间脚本**；
- `✕` 是戻る/弃权，不是油门；**○ 才是油门**；
- 标题菜单选「ロード」至今没成功过（DOWN/RIGHT 都不行），目前稳定路线是
  「新規作成 → 名字输入 → 确认框」或"一路 ○ 碰运气"。

## 2026-12-10 11:15 —— 自动执行一个阶段后的状态（接手必读）

### 已经能演示的

| 能力 | 证据 |
|---|---|
| 启动 → 厂标 → 声明 → 标题 → 菜单 | 多次 |
| 菜单/列表方向键有效（高亮移动、列表滚动）| `stick_down.png` 等 |
| 读档流程、角色槽列表、名字输入（OSK）| 多次 |
| **进入对战 + 赛道/车辆/HUD/计时/导航** | `g3_race_hud.png`、`g3_race2.png`、`sv_08.png` |
| 对战跑到时间上限 → RESULTS 结算 | `g3_results.png`、`g3_results2.png` |

### 两个卡点（都只差"最后一层"）

**A. 车不听玩家输入。** 已确认输入链路本身是通的：

- `CellPadData`（`0xED5C08`）里有我们发的位；
- 游戏输入管理器（`0x0D50A0` 收到的 `r3`，用 `ID_WATCH_INPUT=1` 自动跟随）里，
  **按住 ○ 会让 mask 从 `0x880` 变成 `0x130880`（差 `0x00130000`）**；
- 推左摇杆会改变管理器里的模拟量字段（float 在 1.02/0.96/0.66 与 −32..+35 之间摆动）。

但车不动。**注意**：起跑 GO 之后游戏自己会给一段加速（2→32 km/h），
那不是我们的输入，别被它误导（第 171 轮已经用对照实验排除）。

**B. 没有音频。** `cellAudio` 端口 READY（`bufEA=0x58000000`），
但 161 次采样全是 0——游戏从未写过音频环缓冲；`cri_adxm_*` 线程停在
`sys_lwmutex_lock`（`0x426E88 → 0x6CF3A0`），不是死锁（等待只有几十微秒）。

### 建议的下一步

1. **A 只能读代码**：从输入管理器 `+0x130..+0x140`（mask/pressed/released）的**读者**入手。
   目前已知全 ELF 只有 6 处访问输入系统指针（`TOC-0x3F14` = `0x86615C` → 指针变量 `0x8B7C24`），
   其中 3 处是界面对象构造（`0x475D78`/`0x475F48`/`0x476100`），3 处在每帧更新簇（`0xC0A44`/`0xC100C`/`0xC1314`）。
2. **B 可以查 CRI 初始化**：`0x426E88` 之后的调用序列，看它等的是哪个信号、谁该给。

### 工具（都已验证可用）

```bash
python tools/g3_drive.py --seconds 320     # 自动走到比赛并驾驶
python tools/ab_probe.py 360               # 同一局内 A/B 某个输入
ID_WATCH_INPUT=1 ID_WATCHDOG=1             # 自动跟随输入管理器对象 dump
ID_WATCH_EA=<ea> ID_WATCHDOG=<秒>          # 定点 dump 任意 guest 内存
PAD_FILE 支持 "mask hold lx ly"            # 一次同时给按键和左摇杆
```

抓帧用 `tools/capture_window_silent.ps1`（**不抢焦点**）；`PrintWindow` 抓 D3D12
约半数帧会是绿色噪点，`snapshot()` 已自动重抓。

## 收尾阶段：三个遗留问题的交接（2026-12-10 14:40）

### (1) 方向键在确认框 / 车辆控制里不生效

已经排除的（都做过干净对照，别重复）：包格式（与 RPCS3 逐字段一致）、输入是否送达
（`0xED5C08` 与输入管理器 `0x100CD7A0` 里都能看到位）、`len` 恒 0（`PAD_ALWAYS_CHANGE=1` 无效）、
压力值（`PAD_PRESS_FILL=1` 无效）、各按键与左摇杆四向（全部 1–2 km/h）、
十字键镜像到摇杆（`PAD_DPAD_TO_STICK=1` 已实现但未验证成功）。

→ 输入到达游戏、但驾驶逻辑/确认框不消费。**只剩读消费侧代码这一条路**：
全 ELF 只有 6 处访问输入系统指针（`TOC-0x3F14` = `0x86615C` → 指针变量 `0x8B7C24`），
其中 `0xC0A44` / `0xC100C` / `0xC1314` 在每帧更新簇里，分别调用管理器 vtable 的
slot 1/2/3（`0xD51C0` / `0xD6994` / `0x543484`）。从这三个方法往下读。

### (2) 没有声音

已修：`sys_event_find_queue_by_key()` 对 `key == 0` 直接返回"未找到"，而本作用 key=0
创建音频周期队列（`[evt] queue_create -> id=1 key=0x0 size=40`）。修复前该队列收到 0 个事件。

仍存在：音频环缓冲 `0x58000000` 全是 0，游戏不写数据。`cri_adxm_*` 线程停在
`sys_lwmutex_lock`（`0x426E88 → 0x6CF3A0`），不是死锁。下一步查 CRI 的初始化时序。

### (3) 文字窗口闪烁

已排除：高亮"呼吸"（游戏自身动画，静置 3 秒照样呼吸）、双 flip（`RESC_FLIP_COALESCE`
已挡住 4–6 ms 的第二次 flip）、多缓冲轮换（只有 1 个显示缓冲、index 恒为 0）。

定位：**单缓冲 + 呈现/绘制竞争**——`cellResc SetSrc` 3362 次始终指向同一块 `0xA50000`，
呈现线程在 vsync 读它时 guest 正在画下一帧，偶发读到"画了一半"的帧（实测消息窗亮度
50.6 → 35.3 → 50.6 单帧下陷）。

正解：**flip 时把 surface 拷一份快照**（3.6 MB memcpy），呈现线程只读快照。
需要改 `rsx_live_draw.c` 的呈现路径（`g_ld_last_present_target` 那套 surface 选择逻辑）。
