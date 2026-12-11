# 引擎声缺失 —— 完整分析与交接（2026-12-12）

> 目标：INITIAL D EXTREME STAGE (BLJM60055) 的 ps3recomp 移植版里**完全没有引擎声**；
> RPCS3 里完全正常。本文汇总 30 轮排查的全部证据、排除项、剩余假设与可执行下一步。

## 1. 现象（用户实测）

| 项 | 移植版 | RPCS3 |
|---|---|---|
| 引擎声（玩家车）| ❌ 无 | ✅ 正常 |
| 引擎声（对手车）| ❌ 无 | ✅ 正常 |
| 音乐/BGM | ✅ 有 | ✅ |
| 其它声音 | 用户未逐一确认 | ✅ |

## 2. 音频架构（已实证）

```
游戏声音管理 (yabukita::CAudio::CACueSheet)
   ├─ ADXT 流式（SONG: 条目，AIXF 容器，9–16 MB 的大条目）→ 音乐/人声
   └─ ADX2 Atom cue（CUE:/SE: 条目 → ADX 采样 或 YABX cue-sheet）
         └─ cellSurMixer（guest 代码，_cellsurMixerMain 线程）→ cellAudio 端口(8ch)
               └─ 我们的下混 → WASAPI
```

- 中间件版本字符串：`ADXT/ADXF/ADXM Ver.7.69 Build:Feb 27 2008` + `CriAcDecoderAdx`；
  但资源里有 **ADX2/AtomCraft** 特征（`CACueSheet`/`Synth`/`ISAAC`/`VOICE_LIMIT_GROUP`/`TBL*`）。
- 音频归档 `media/inid4.afs`：**6732 个条目**，其中 **6621 个 ADX 采样**、
  **61 个 ADX2 cue sheet（条目 6670–6731）**、其余为其它容器。
- `car.afs` / `2d.afs` / `race.afs` / `course.afs` 里**没有 ADX**，音频只在 `inid4.afs`。

## 3. 引擎声到底是什么

- `CUE:AE86` → AFS 条目 **2920**（60,898 B，**普通 ADX 采样**，`80 00 00 24 03 12 04 01`，
  编码 3 / 44.1 kHz / 约 2.45 s）。
- 玩家车其它音源同理：`CUE:AE86_MUF`=3634、`CUE:SQUEAL_DRY`=6616、`_WET`=6617、
  `CUE:TURBO`=4558、`CUE:SUPERCHARGER`=6635，**全是 ADX 采样**。
- 对手车的 6728 是**轮胎打滑包**（`squeal_dry`、`Synth/ICS_squeal_l/skid_*`、
  `Synth/source/skid_041b.aif`），**不含引擎**。

## 4. 关键读数（同一份运行日志）

| 观测 | 值 |
|---|---|
| 玩家车 6 个音源条目（2920/3634/6616/6617/4558/6635）读取次数 | **全部 0** |
| 对手车打滑包 6728 读取次数 | 1 |
| 失败的 open / 零长度 read | **0** |
| 引擎 cue 的 active 位（`cue+0x0A`）| 每次只亮 **15–32 ms**，约 **4 次/秒**，整场数百次 |
| 引擎相关对象（EngineSound、cue 对象、参数块）| 两份相隔 5.4 s 的快照里**一个 dword 都没变** |
| `cri_adxm_vv_proc` / `CriDelegatePs3ppu`×4 | 几乎无活动、无等待 ⇒ 空闲 |

## 5. 已排除的假设（都带实测）

| 假设 | 排除依据 |
|---|---|
| 时钟跳变 / `clock_step_cap` | 该机制 opt-in 且默认关，默认即宿主时钟 |
| `cellAudio` block tag / timestamp 异常 | 27000 次调用 **errs=0**，`read_index`/返回平滑单调 |
| 空间化/距离衰减 | `sub_47480` 常数解出：衰减 = `1 − d²/3025`（3025=55²），实测 **0.9997**（d≈0.95）；`+40` 是声像不是音量 |
| 引擎电平 | 每帧 clamp 到 **997**（满） |
| `EngineLevel` 是音量 | 它是 **0–7 改装等级**（`data/GAME/RIVALSPEC_DATA.ini`）|
| 资源损坏 | AFS 完好（6732 条 / 1.29 GB）；6 个引擎相关条目都是合法 ADX |
| 采样库在别的归档 | `car/2d/race/course.afs` 里 0 个 ADX |
| 选车预览触发加载 | `MENU_DWELL=4`（菜单停 4 s）后仍 0 次读取 |
| 某个菜单触发加载 | `MENU_EXPLORE=1` 菜单游走后仍 0 次读取 |
| attract/空闲流程会加载 | 200 s 无输入，0 次 |
| SPU 死锁导致静音 | 该自旋（img=3）是**活跃轮询**（1.7 亿次 GETLLAR/PUTLLC、PUTLLC 全 OK），且 `CriSr`(img=1) 正常跑满一核 |
| SPU 浮点舍入 | `SPU_FLOAT_RZ=1` A/B：无引擎带，且音质更差 |
| 2D/Synth 无关 | ADX2 synth 体系存在但服务轮胎打滑，不是引擎 |

## 6. 当前结论（一句话）

> **引擎用的那个 ADX 循环采样（条目 2920）从未被游戏请求读取**，
> 引擎 cue 的 voice 每帧被启动后 15–32 ms 就被清掉；
> 而同一个 fs/CRI 加载器对其它 cue 工作正常，且没有任何失败迹象。

即：**游戏侧的"加载/启动引擎音源"这一步没有发生**，而移植层的读取、返回值、混音、时钟都能证明是正常的。

## 7. 尚未完成、最有价值的下一步

1. **RPCS3 侧对照**：在 RPCS3 里用同一存档跑同一段，抓它的 TTY 日志与（如可能）CRI 层行为，
   对比"引擎音源是否被请求加载 / voice 是否创建"。这是唯一能判定"guest 为什么没请求"的办法。
2. **用户听感**：轮胎打滑声（同样是 ADX2 体系）能否听到——用于判断 ADX2 是整体哑还是只有引擎。
3. **若确认 guest 逻辑无差异**：则差异在移植层某个 HLE 的返回值上，
   需要给 `cellFs*`、`cellAudio*`、`cellSpurs*` 全面加"入参+返回值"探针后逐项比对。

## 8. 可复用的工具

| 工具 | 用途 |
|---|---|
| `tools/g3_drive.py` | 自动进比赛（画面分类 + 卡死兜底 + 菜单游走 + R2 油门 + 赛前 START 跳过）|
| `ID_TRACE_EA=<hex>` | 20 ms 分辨率、变化才打印地盯 guest 内存（注意：堆地址每轮会变）|
| `ID_VM_DUMP_HI=<hex>` / `ID_VM_DUMP_GATE` | guest 内存快照（默认只到 0x14000000，声音对象在 0x192xxxxx 要调大）|
| `ID_WRITE_F32=<ea>,<val>[,<start_s>]` | 每 100 ms 覆写一个大端 float（做 A/B）|
| `SPU_ATOM_EA=<ea>` / `SPU_ATOM_FULL=1` | 记录某 128B 行上的全部锁线原子操作 |
| `FS_READ_ALL=1` / `FS_CALLER=1` | 全量读取日志（含 pos/lr/回溯）/ 打开者 |
| `work/afs_cov.py` | 把读取区间映射成 AFS 条目号 |
| `work/find_engine2.py`、`work/find_voices.py`、`work/se_look.py` | 引擎对象定位 / 推进计数器扫描 / 瞬态检测 |
