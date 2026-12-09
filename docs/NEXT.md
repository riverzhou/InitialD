# NEXT — 接手先读这里（2026-12-09 晚，第 121 轮后）

## 一句话状态

日版 `BLJM60055` v1.01 能启动到**标题菜单**（`ID_SKIP_OPENING` 用游戏自己的 START 跳过片头），
画面/输入/存档提示都正常。**片头影片不解码**（黑屏、无声音），**比赛还没进去过**。

## 现在的构建怎么跑

```bat
call env.cmd
cmake -S port -B port/build_rel -G Ninja -DCMAKE_BUILD_TYPE=Release ^
      -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl ^
      -DPS3RECOMP_DIR=D:/GitHub/InitialD/ps3recomp
cmake --build port\build_rel -j 10
```

```bash
bash tools/run.sh 90 <日志名> [VAR=value ...]   # 自动 taskkill、日志写 work/run_<名>.log
```

`tools/run.sh` 支持覆盖 `EXE` / `ELF` / `GAME_DIR`（亚洲版对照用：
`EXE=./port/build_asia/InitialD.exe ELF=work/eboot/EBOOT.elf GAME_DIR='D:\GitHub\InitialD\work\game'`）。

## 片头卡点的精确状态（第 113–121 轮实测）

链条与每一环的实测结论：

| 环节 | 实测 | 结论 |
|---|---|---|
| 文件打开 | `movie.sfd` → fd 150 | ✅ |
| 预读 | 4 次：1MB/1MB/1MB/604KB = **3.75 MB**（`FS_READ_ALL=1` 全量确认）| ✅ 然后**再也不读** |
| 事件标志握手 | PPU set `0xF60F80`/`0xF61200` → wait `0xF61000`/`0xF61280` 得到 `0x0002` | 跑 **5 轮**后彻底静默 |
| SPU 任务 | `taskset 0x11400080` task 0/1 每轮 `ran≈15 ms` | ✅ 真跑过 |
| SPU 消费者 | `img=3 pc=0x0BCF0 GETLLAR ea=0x100D4D00` 自旋 4M 次 | 空转 |
| 显示通路 | 每帧 720 行（5120 B/行）搬进 RSX；目标缓冲 `0x13B744B0` 被写成 `00 00 00 FF` | ✅ 通路通，**内容是纯黑** |
| 场景计时 | `[影片对象+0x50]` **冻结在 98,850**（430 秒跑测确认不再增长）| ❌ 不会自己结束 |

**结论：缺的是解码产出，不是显示。** 且"只 push 一次"这条路已经被证伪为旁路（见下）。

## 已确认修掉的两个真 bug（别回退）

1. **ISO 解包文件名**：`tools/iso_extract.py` 现在优先读 **Joliet** 补充卷。
   主树的 ISO9660 名字会把 `FiT1KMatisseV-B-U.fit` 变成 `FIT1KMATTEV_B_U.FIT`、
   `SXE10_InteriorFix_genuine_00.ini` 截成 `..._00.IN`，导致整个字体目录打不开、
   游戏弹「读取文件时发生错误」（而该对话框画不出来 → 看起来也是黑屏）。
   修好后 `open FAIL = 0`。**多区段文件（COURSE.AFS/INID4.AFS）必须按区段拼接。**

2. **LF 队列头**：`_cellSpursLFQueueInitialize` 原来从不写 `+0x24`。
   按 RPCS3 的 `CellSyncLFQueue` 布局，`+0x24` 是 **`m_direction`**、`+0x20` 是 4 字节 `m_bs`、
   `+0x28 m_v1`、`+0x2C init`。现在按 RPCS3 的初始化补齐（`m_bs=-1`、`m_direction=direction`、
   `m_v1=0`、`init=1`），`ID_WATCH_EA=0x100D4D00` 抓到的头与 RPCS3 对 direction=2 的结果逐字段一致。

## 已经排除的方向（别重复）

| 方向 | 证据 |
|---|---|
| 版本/构建差异 | 亚洲版 BLAS50053 与日版 BLJM60055 今天行为完全一致（同样 4 次读、同样自旋、同样 8 次 EventFlagSet）|
| Debug / 慢速 | `port/build_dbg` 实测也是 60 fps、也是 1 次 push |
| LF 队列 push | **RPCS3 的 `_cellSpursLFQueuePushBody` 是空函数**（`todo(); return CELL_OK;`），本作在 RPCS3 上片头正常；`ID_LFQ_PUSH_NOOP=1` 复刻后结果不变 → 这条队列是旁路 |
| 槽位种值 | `GCM_LFQ_BS24=3` 消费者能看到（h3 变 0x21），但仍自旋、仍 1 次 push |
| SPU 图像缺失 | 5 个镜像与亚洲版逐镜像函数数完全相同（2386/2333/277/1886/232）|
| 未实现指令 | 镜像 4 只有 6 条 `.word`，都在 `"bad allocation"` 字符串区，不在解码路径 |

## 最新一条硬证据（第 123 轮，从这里接）

`ID_WATCH_EA=0x11400080` 抓 taskset 位图，末态稳定在：

```
running=0   ready=0xC0000000   pending=0   enabled=0   signalled=0xC0000000   waiting=0
```

**task 0/1 同时"就绪 + 有信号"，但既没在跑（running=0）也没在等（waiting=0）。**
信号确实送进去了，卡的是"谁来把它们选起来执行"。

所以下一步不是查唤醒，而是查**调度**：`runtime/spu/spu_workload.c` 的
`spu_taskset_signal_task`（只做 `spu_signalled_update` + 唤醒 parked）之后，
是谁、在什么条件下把 ready 位的任务真正跑起来；以及
`runtime/spu/spurs_policy.c` / `spu_lifted_thread.c` 里内核调度循环是否会重新扫描 ready。

## 下一步最值得做的两件事

1. **盯"再读一块"这个动作**：SPU 每轮确实跑了 15 ms、EventFlagWait 也被唤醒，
   缺的是 PPU 侧的 streamer 在 5 块之后不再申请读。
   工具：`PS3_FSLOG_READS=150`（只看 fd 150）、`FS_CALLER=1`（谁开的文件）、
   新增的 `PS3_CALLTRACE_RANGE=<lo>:<hi>`（只记录落在区间的间接调用，两次整数比较，
   放在昂贵的 guest 回溯**之前**）和 `PS3_CALLTRACE_AFTER=<秒>`（运行 N 秒后才开始记录）。
   **不要**用 `PS3_CALLTRACE_FROM`：它每次间接调用都做 host 回溯，实测把 60 fps 拖到 3 fps。

2. **拿 RPCS3 源码做对照**（网络需要 `curl -sk`，普通 TLS 会失败）：
   - `https://raw.githubusercontent.com/RPCS3/rpcs3/master/rpcs3/Emu/Cell/Modules/cellSpurs.cpp`
   - `https://raw.githubusercontent.com/RPCS3/rpcs3/master/rpcs3/Emu/Cell/Modules/cellSpurs.h`
   - `https://raw.githubusercontent.com/RPCS3/rpcs3/master/rpcs3/Emu/Cell/Modules/cellSync.h`
   `CellSpursEventFlag` 的权威布局在 `cellSpurs.h`（events@0x00、spuTaskPendingRecv@0x02、
   ppuWaitMask@0x04、spuTaskUsedWaitSlots@0x08、spuTaskWaitMask@0x10…）——
   下一个该逐字段核对的就是我们 `cellSpurs.c` 里的 `EF_*` 宏有没有偏移错。

## 有用的开关（全部有日志，默认关/安全）

| 变量 | 作用 |
|---|---|
| `ID_SKIP_OPENING=0` | 关掉片头自动跳过（默认开，用游戏自己的 START）|
| `ID_WATCH_EA=<hex>` | 每 `ID_WATCHDOG` 秒 dump 96 字节 guest 内存（同时开 `ID_WATCHDOG=<秒>`）|
| `PS3_FSLOG_READS=<fd>` / `FS_READ_ALL=1` | 单 fd 全量读日志 / 全部读日志 |
| `PS3_CALLTRACE_RANGE` / `PS3_CALLTRACE_AFTER` | 轻量间接调用追踪（见上）|
| `GCM_LFQ_BS24=<hex>` | push 前写 `q+0x24` 的实验（默认关）|
| `ID_LFQ_PUSH_NOOP=1` | 把 LF 队列 push 变成 RPCS3 那样的空操作 |
| `RESC_FLIP_SLEEP_MS=<ms>` | 给 guest 渲染节奏限速（做时序 A/B 用）|
| `ID_LFQ_FAKEPOP` / `ID_LFQ_WAKEALL` / `ID_SPU_KICK` / `ID_TASK_REARM` | 早期 SPURS 唤醒相关实验，均已实测无效 |

## 另一个没解决的卡点

角色名确认框「キャラクター名を確定させます。よろしいですか？ YES/NO」里 YES 选不动
（真手柄、键盘、注入四个方向都无效，○ 有效）。这条挡住 G3 的"新規作成"路径。

## 第 131 轮修掉的关键 bug（下次接手先读这条）

`cellPad.c` 的 `PAD_FILE` 分支里，`held_n` 只在 `data->len > 0` 时递减，而 `len`
由"掩码是否变化"决定 —— 按住时掩码不变，`len` 恒 0，于是**按键永远不会释放**。
实测：一次 tap 之后，110 秒内每个包都带着 CIRCLE。

这解释了长期以来的"方向键没反应 / YES 选不动"：
所有方向测试实际都在测"按住不放的 ○"。菜单接受长按（菜单项会重复触发）所以看着正常，
只认边沿的确认框则完全无反应。

**已修**（`held_n--` 改为每次轮询都递减）。修复后确认框段从"来回震荡"变为"稳定停留"。

下一步建议（比盲扫可靠）：
1. 在 confirm 屏按一次 LEFT → 等 2 秒 → 抓帧 → 与按之前逐像素比对 YES/NO 高亮；
2. 只有确认"高亮确实移动到 YES"之后，再按 ○；
3. 如果 LEFT 仍不动，再试 RIGHT / 上下 / 摇杆，每次都要等帧刷新后再比对。

## 第 132 轮之后的准确状态（确认框）

- **方向输入能到达这个框**：UP 会让按钮区域变化 1138 个采样点（同一刻屏幕其余部分无动画）。
  长期流传的"方向键完全没反应"已经被推翻 —— 之前的测试是在 `PAD_FILE` 卡死的
  前提下做的（见第 131 轮）。
- **○ 在这个框里是「NO / 取消」**：UP 之后按 ○ 仍然回到 nameentry。
- **"确认 YES"的键还没找到**：○、✕、START 都已排除。

下一步（单点、可执行）：先按 UP 让高亮停在 YES，再按顺序试
`○ → ✕ → START → □ → △ → L1 → R1`，**每按一次都要等 2 秒再判断是否离开 confirm 屏**，
不要连按。驱动器 `tools/g3_drive.py` 的 confirm 分支已经改成"按一次 → 等 → 比对"的形式，
直接改候选键即可。
