# NEXT — 接手先读这里

## 一句话状态（2026-12-09 晚）

移植能到 **菜单 + 角色名输入（名字能显示）+ 片头动画 + 声音**；
**进不了比赛**。两个硬卡点（下面按可查性排序）。

## 卡点 A：间歇黑屏 —— SPU 流水线不消费电影任务

**现象**：启动后画面全黑，`movie.sfd` 被 open 但 **0 次 read**，`total` 停在 2,695,242 字节；
PPU 阻塞在 `cellSpursEventFlagWait(flagEA=0x00F61000, pattern=0xFFFF)`，
而该标志**从未被设置**（实测：游戏只 set 了 0xF60F80 与 0xF61200）。

**已经排除的四层**（都有实测记录，别重复）：

| 层 | 结论 |
|---|---|
| 唤醒对象 | 原代码把 `eaSignal` 当 taskset；已改成唤醒所有 parked 任务 + 保留粘性位 |
| 粘性唤醒 | 已实现 `spu_kick_note/take`，日志可见生效 |
| 任务重派发 | `ID_TASK_REARM` 实现了，实测**无效**（返回的那个任务不是解码器） |
| 假 pop | `ID_LFQ_FAKEPOP=1` 能**解除等待**，但画面仍黑（队列只是链条一环） |

**下一步**：顺着 `func_003D0718 → func_003D0CD8 → … → func_00395E48` 这条深调用栈读 guest 代码，
确认「谁应该消费 LF 队列、消费后应该做什么」。
LF 队列在 `q=0x100D4D00`，`eaSignal@+0x70`。

## 卡点 B：角色名确认框的 YES 选不动

**现象**：名字输入成功、六个格子能显示（实测出现 `I D`），游戏弹
`キャラクター名を確定させます。よろしいですか？ YES / NO`，高亮在 NO。

**已排除**：
- 真手柄、键盘、注入四种方向键 —— **都移不动**（用户实测 + 我们扫描）；
- 但 **○ 有效**（选 NO，退回名字界面）；
- `CellPadData` 没有"按键历史位"（RPCS3 `pad_types.h` 可查，第 77 轮的猜测是错的）；
- 不是 `cellMsgDialog`（本作只调用过一次系统消息框）。

**下一步**：反编译这个确认框的处理函数（它和标题画面的「タイトル画面に戻りますか？」是同一个控件；
那一处按 ✕ 能关掉，可以从那里逆着找输入分发代码）。


## 下一个实验（机械可执行，按顺序）

### A. 谁该消费那个队列？（一次性定案）

1. 给 PPU 侧加一个 ticker：每 5 秒打印 `h1` / `h8`（`GCM_LFQ_WATCH=<ea>` 已有基础，
   或直接在 `_cellSpursLFQueuePushBody` 附近加）。**预期 h1 恒为 0** —— 已实测两次。
2. 在 SPU 侧给 `CellSyncLFQueue` 头部的**读**加探针：任何 SPU 任务读 `0x100D4D00`
   范围内的头部字，就打印 (task, 偏移, 值)。这能回答"它 pop 的是不是这个队列"。
3. 若它 pop 的是别的 EA → 追查谁把工作推错了队列；
   若是同一个 EA 但 h1 仍不动 → 说明它的 pop 路径在我们的 lifted 代码里被跳过了
   （对照 SPU 镜像里对 `_cellSpursLFQueuePopBody` 的调用点）。

### B. 确认框的 YES（独立卡点）

1. `tools/ida_decompile.py` 反编译「タイトル画面に戻りますか？」的**打开点**，
   顺着找到控件的数据结构与输入分发函数；
2. 看它的方向输入读的是 `CellPadData` 的哪个字节（DIGITAL1 还是别的）；
3. 用 `PAD_FILE` 直接构造那个字节验证。

## 已知可用的实验开关

| 开关 | 作用 | 默认 |
|---|---|---|
| `ID_LFQ_FAKEPOP=1` | push 时替消费者推进 h1（**能解除 PPU 等待，但画面仍黑**） | 关 |
| `ID_TASK_REARM=<n>` | 任务返回后重派 n 次 | 0 |
| `ID_SKIP_MOVIE=1` | 影片重定向到空文件 | 关 |
| `GCM_LFQ_NOSIG=1` | 关掉 push 后的唤醒 | 关 |
| `LD_FRAME_DUMP_EVERY` | 上屏面回读间隔（**≥300，否则游戏被拖到十几 fps**） | 300 |
| `ID_WATCHDOG=<秒>` | 定期 dump 所有 guest 线程 lr + 调用链 | 关 |
| `PS3_HLE_TOP=<秒>` | HLE 调用排行 | 关 |
| `SPU_SIG_STATS=1` | SPU 信号速率 | 关 |
| `OSK_AUTO_CONFIRM_MS=<ms>` | OSK 窗口自动按 OK（无人值守测试用） | 关 |
| `PS3_OSK_SEED=<最多6字符>` | 名字输入框预填 | `ABC123` |

## 已有工具（都能用）

| 工具 | 用途 |
|---|---|
| `play.bat` / `diag.bat` | 双击即玩 / 一键诊断（日志 `work\last_run.log`、`work\diag.log`） |
| `tools/g3_drive.py` | 反应式驱动器：看画面 → 分类 → 按键，能稳定走到名字界面 |
| `tools/dirtest.py` | 快速方向测试（`LD_FRAME_DUMP_EVERY=600`，一轮约 1 分钟） |
| `tools/ida_decompile.py` / `ida_xrefs.py` | 反编译某地址所在函数 / 查任意地址的 xref |
| `ID_WATCHDOG=<秒>` | 定期 dump 所有 guest 线程的 lr + 调用链 |
| `PS3_HLE_TOP=<秒>` | HLE 调用排行（找热点与"谁在轮询"） |
| `SPU_SIG_STATS=1` | SPU 信号速率 |
| `GCM_LFQDBG=1` / `GCM_LFQ_WATCH=<ea>` | SPURS lock-free 队列头部 dump |

## 测试速度的关键

`LD_FRAME_DUMP_EVERY` 别小于 ~300：每帧回读会把游戏压到十几 fps，
**是它让每轮迭代变成 12 分钟**。设成 600 时，片头 30 秒走完、一轮约 1 分钟。

## 已确立的事实（不要再推翻）约 10 分钟）

用 `PS3_HLE_TOP=20` 跑一次驱动器，看**停在名字界面期间** `cellPadGetInfo` 是否还在 top-10：

- **还在** → 游戏在轮询手柄却不响应 → 去查 `sub_24D354`（连发触发）调到的动作表，
  看这个界面注册了哪些动作；
- **不在** → 游戏已停止轮询手柄，它在等别的（线程/回调/同步）→ 用 `ID_WATCHDOG` 查。

软键盘这条线**已彻底排除**（`LoadAsync` 从未被调用，加了非空回退也没变化）。

## 已确立的事实（不要再推翻）1. 在名字界面按 ○ 的**同一帧**，查主线程走到哪个分支；
2. 反查 `sub_24D354`（连发触发）调到的动作表，看这个界面注册了哪些动作；
3. 或者查这个名字界面是否在等某个**线程/回调**（第八十一轮 `ID_WATCHDOG` 的方法）。

## 已确立的事实（不要再推翻）

- **○ 決定 / ✕ 戻る**（日式键位）；
- 标题 → 菜单要**短按 START**；按住只暂停 attract；
- 按键要生效，`CellPadData.len` 必须非零（第七十八轮已修）；
- LF 队列 push/signal/pop 整条链**已经通了**（第八十一轮实测 `h1=1`）；
- 电影能否开播是**竞态**：驱动器配置 2/2 成功、裸跑 6/6 卡在 2,695,242 字节；
- `ID_KB_TYPE=<text>` 可以把字符注入 USB 键盘缓冲（第八十二轮新增）。

## 工具

| 工具 | 用途 |
|---|---|
| `tools/g3_drive.py` | 反应式驱动器：看帧 → 分类 → 按键。**目前能稳定走到角色名界面** |
| `tools/g3_probe.py` | 在某个界面逐键试探（复用 g3_drive 的分类器） |
| `tools/frame_sheet.py` | 把落盘帧拼成联系表 |
| `ID_WATCHDOG=<秒>` | 定期 dump 所有 guest 线程的 lr + 调用链 |
| `ID_BOOTTIME=1` | 启动各阶段耗时（实测 9.6 ms） |
| `LD_FRAME_DUMP=<dir>` + `_EVERY` | 把上屏面回读成 PPM（`EVERY` 别小于 100，否则拖慢游戏） |
| `GCM_LFQDBG=1` + `GCM_LFQ_WATCH=<ea>` | SPURS lock-free 队列头部 dump |
| `PAD_FILE` / `PAD_DBG` | 注入按键 / 打印 guest 实际收到的掩码 |
