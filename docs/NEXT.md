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

## 突破（FINDINGS 第七十八轮）：菜单交互打通了

根因：`cellPadGetInfo` 里 `data->len = 0`（"本包无新数据"）在**注入按键之前**就定了，
于是注入的按键装在一个 `len==0` 的包里，被游戏整包丢弃。
修法：写进 guest 前，若本帧掩码与上次不同且 `len==0`，强制 `len = CELL_PAD_LEN_CHANGE_DEFAULT`。

结果：标题 → 「新規作成／ロード New Game / Load」，`新規作成` 高亮，见
`work/shots/g2_menu_verified.png`。

## 现状：卡在「角色名输入」

流程：标题 →（START）→ 新規作成／ロード →（**CIRCLE**）→ 角色名输入（停在这里）

第八十二/八十三轮排除的：
- 名字界面**不读键盘**（无 `cellKbGetData`）、**不开软键盘**（无 `LoadAsync`）；
- 存档系统正常（`AutoLoad2` 各一次，无重试）；
- 手柄的 ○/✕/START/□/△/SELECT/L1/方向键**逐个试过**，画面都不变；
- 但主线程确实在每帧跑输入连发逻辑（`sub_24D84C`）—— 输入链路没断，
  是这个界面**没有对应的处理分支**或者它在等别的线程。

## 当前状态（FINDINGS 第八十五轮）

名字界面期间：`cellPadGetInfo` 540 次/秒（游戏在轮询手柄）、`cellKbGetInfo` 60 次/秒
但**从不 `cellKbGetData`**、`cellSyncMutexTryLock` 无 BUSY（锁没泄漏）、
画面 `nonblack` 在 920514/920515 之间跳（有动画，界面是活的）。

已修：`cellPadGetInfo` 报 `status = CONNECTED|CUSTOM_CONTROLLER`（游戏包装函数要求 == 5）。
**这一改之后画面仍不推进**，所以它只是必要条件，不是充分条件。

## 闪烁：已在全速下否掉"清了没画"（FINDINGS 第八十六轮）

新增 `ID_FLASHCOUNT=1`：present 时若 `last_clear_generation > last_draw_generation`
就计一次"清了没画"。实测 **55/18181 = 0.3%**，且全部发生在早期；
**菜单/角色名界面期间为 0**。=> 白闪不是"清了没画"。

**不要再用落盘帧测白闪**：抓帧会把游戏压到 ~3 fps，现象就消失了
（实测 17 帧连续画面完全一致）。要测就用零成本计数器。

下一轮：统计上屏面 `last_write_kind` 的分布（DRAW/CLEAR/COPY/BLIT），
看菜单期间是不是大量以 COPY/BLIT 收尾 —— 那是合成路径跟 2D 引擎抢时序的证据。

## 名字界面：根因已修，待用户验证（FINDINGS 第八十九～九十轮）

两个叠在一起的 bug：
1. `cellOskDialogLoadAsync` 的 `!s_osk_initialized` 早退**在打印之前** ——
   所以「游戏从不调 LoadAsync」是假观测，游戏一直在调；
2. 从不发 `CELL_SYSUTIL_OSKDIALOG_LOADED/FINISHED` 事件 ——
   软键盘是异步的，应用**收到事件才会调 `UnloadAsync` 取文本**，实测 UnloadAsync=0。

已修：LoadAsync 隐式初始化 + 广播 `0x0501`/`0x0502` 事件。
验证方法：跑 play.bat 走到名字界面（按 ○ 进新規作成），键盘**不会弹出**（我们直接返回 "ID"），
但界面应自己往下走；`work\last_run.log` 里应出现
`queued LOADED+FINISHED sysutil events` 与 `UnloadAsync()`。

## 名字界面（旧记录）：**它会响应输入**（FINDINGS 第八十八轮）

按 ✕（CROSS）能从名字界面**退回「新規作成／ロード」菜单**，再按 ○ 又进来 ——
画面在两者之间来回切。所以这一屏不是死的，`cellPadGetData` 的掩码确实被用到了。
之前"按什么都没反应"是误判：只是 ○（次へ）因名字为空被拒绝、方向键不移焦点。

**问题收窄成一句话：怎么把名字输进去。**
- 游戏从不调 `cellOskDialogLoadAsync`（软键盘不会开）；
- 也从不调 `cellOskDialogInit`（只调了 `SetLayoutMode(5120)`）；
- 只调 `cellKbGetInfo` 从不调 `cellKbGetData`。

## 下一轮

1. 查 `cellOskDialogInit` 为什么从未被调用 —— 游戏在 Init 前做了什么
   （`cellSaveData` 那一段）；
2. 到名字界面按 ○ 之后看 `[HLE]` 调用有没有变化（有 = ○ 触发了一条走到一半失败的路径）；
3. 反查「次へ」按钮的动作表，看名字为空时走哪条分支。

## 下一轮（按信息量排序）

`cellPadGetInfo` 540 次/秒（在轮询）、`cellKbGetInfo` 60 次/秒但从不 `cellKbGetData`、
`cellSyncMutexTryLock` 无 BUSY、画面 `nonblack` 在 920514/920515 间跳（有动画）。
`sub_D37E4` 是**设备变更检查器**（只比 vendor/product_id），不是按键路径。
**按键走 `cellPadGetData`（PAD_DBG 就在它里面，确实被调用）**，但这一屏不响应。

## 下一轮（按信息量排序）

1. **查 `sub_D37E4` 的比较逻辑**：它把 `CellPadInfo` 与上一次快照比较（`v13+12`、`v13+266`），
   只有"变了"才返回 true。要确认我们的 `GetInfo` 是否让**按键变化能被看到**
   （例如它比较的是 `v13` 里的另一份数组，而不是 button 数据）。
2. **查游戏为何拿到"键盘存在"却不读数据**：可能它在等 `cellKbGetInfo` 里的
   `mkey`/LED 或某个 capability 字段；对照我们的 `CellKbInfo` 填充。
3. 如果两者都排除，那就是界面状态机本身的问题，需要读 `sub_24D354` 的动作表。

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
