# NEXT — 接手先读这里（2026-12-09 20:00，第 150 轮后）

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
