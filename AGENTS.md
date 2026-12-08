# AGENTS.md — Initial D × ps3recomp

> 项目入口。给 AI agent、自动化脚本、以及未来的自己。
> 工作区：`D:\GitHub\InitialD`；游戏：`E:\PS3\头文字D 极限舞台[日文].iso`（`BLAS50053`）。
> 最后更新：2026-12-08（首个可运行版本：能编译启动、画面全白）

## 0. 一句话与当前目标

用 **ps3recomp**（静态重编译框架）把 **INITIAL D EXTREME STAGE 日版** 变成 Windows 原生程序：
**不写模拟器、不 patch 游戏、不做联网**。游戏自己的 PPU/SPU 机器码被翻成 C++/C，在 PC 上直接执行，
框架的 HLE 层负责 PS3 固件 API。

当前唯一主攻目标：**让画面出来**。

| # | 目标 | 状态 |
|---|---|---|
| **G1** | **渲染**：从全白到出现游戏画面（logo/标题/菜单任一） | **✅ 达成 2026-12-08** |
| G2 | 菜单可交互 | 未开始 |
| G3 | 进一场比赛 | 未开始 |
| G4 | 音画同步、可玩 | 未开始 |

G1 现状（2026-12-08 第二轮已定位到这一段）：

游戏不用 `cellGcmSetDisplayBuffer`/`cellGcmSetFlip`，走 `cellGcmSetTile` + `cellResc` + raw FIFO。
主 surface 是 `0xA50000`（1280x720, pitch 5120），UI 先画进 512x256 离屏 RT，
再由 RSX **2D 引擎 blit** 合进主 surface。

**G1 已达成（第四十七轮）**。画面真实上屏：cavia 厂标 → 日文字体授权声明 →
「このゲームはフィクションです」，主面 `0xA50000` `nonblack=920930/921600`。
根因是三个叠在一起的 bug，各一个补丁：

| 补丁 | 内容 |
|---|---|
| `0007` | cellResc 的上下文优先 ABI + 按实测布局填 `CellRescSrc` + 把 RESC src 收编为 display buffer 0 |
| `0008` | **根因**：`frequency <= 1` 被当成 MODULO（`vertex_id % 1` 恒 0）→ 四个顶点全塌成第 0 个 → 退化三角形 |
| `0009` | `LD_VTX_TRACE` 顶点取数取证器（就是靠它抓到的） |

下一步 = **G2 菜单可交互**。

> **测量纪律**：任何来自日志的计数，先确认没有 `PS3_LOG_FIRST` 上限。
> `semaphore_post=40` / `timer_usleep=60` / `[fs] read=53` 都是上限值，
> 用它们推出的「0.5 Hz」结论错了六轮。可信的只有 `PS3_HLE_TOP=<秒>`、`GCM_RATE=1`、
> `LD_SURF_DUMP`、`LD_FRAME_DUMP`、`ID_DUMP_VRAM`。详见 `docs/NEXT.md`、`docs/FINDINGS.md` 第四十二～四十四轮。

已排除：cellResc 的 SetSrc 垃圾参数不是白屏主因（flip 不依赖它），但它确实缺
`cellRescGcmSurface2RescSrc`（NID 0x01220224）实现，迟早要补。

## 0.1 运行基线（唯一认可的配置）

| 项 | 值 |
|---|---|
| 游戏 ID | `BLAS50053`，`INITIAL D EXTREME STAGE`，APP_VER 01.00 |
| ELF | `work/eboot/EBOOT.elf`，9,049,816 B，入口 OPD `0x7D5210` → code `0x10230` / TOC `0x86A070` |
| 上游工具链 | `ps3recomp` @ `e85647a`（runtime v0.20.0），**不要就地改**，见 §2 |
| 编译器 | **clang-cl 21.1.8**（`C:\Users\River\AppData\Local\Programs\LLVM\bin\clang-cl.exe`） |
| MSVC / SDK | VS 2026 BuildTools 18.10 + MSVC 14.51 + SDK 10.0.26100 |
| 构建 | **日常迭代用 `port/build_rel`（Release，45 秒到影片）**；`port/build`(Debug，180 秒) 与 `port/build_nospu`(SPU 解释器对照) 仅作对照。Debug 会让人误判"还没到内容" |
| 运行 | `PS3_VFS_ROOT=D:\GitHub\InitialD\work\game`（**ISO 根**，不是 USRDIR） |
| 输出 | `port/build/InitialD.exe`（726 MB），1280x720 D3D12 窗口，60 FPS |
| 已知 HLE 缺口 | `[HLE] UNIMPLEMENTED` = **0**（暂时） |

## 0.2 硬约束（不可协商）

1. **绝不手改 `work/recompiled/**`、`work/spu/**`**。那是生成物，重跑 lift 会全部覆盖。
   需要改行为就改 `port/`，或者改 `ps3recomp/`（并在 `docs/FINDINGS.md` 记原因）。
2. **不 patch 游戏数据**。ISO、`EBOOT.elf`、`PS3_GAME/` 只读使用。
3. **不把游戏数据放进仓库**。`work/`、`*.iso`、`*.BIN/*.elf/*.AFS` 已在 `.gitignore`。
4. **game-specific 逻辑只写在 `port/`**：`stubs.cpp`（HLE 覆盖/桩）、`port_extension.cpp`（扩展点）。
   想改框架行为优先考虑「框架通用修复」，记进 `docs/FINDINGS.md`，别在 lift 产物里打补丁。
5. 长任务（lift / 全量编译）**必须后台跑并报 job id**，不要阻塞对话。
6. **进程卫生**：`InitialD.exe` 跑起来会占一个 60FPS 的 D3D12 窗口，
   实验结束必须 `taskkill /IM InitialD.exe /F`，别让它在后台烤 GPU。

## 1. 先读什么

| 顺序 | 文件 | 为什么 |
|---|---|---|
| 1 | 本文件 §0–§4 | 目标、基线、规矩 |
| 2 | [`README.md`](README.md) | 状态表、目录结构、快速开始 |
| 3 | [`docs/FINDINGS.md`](docs/FINDINGS.md) | 已经踩过的坑与逆向结论，**别重复排查** |
| 4 | [`tools/README.md`](tools/README.md) | 工具与环境清单 |
| 5 | `ps3recomp/docs/GETTING_STARTED.md`、`GAME_PORTING_GUIDE.md`、`RSX_GRAPHICS.md` | 上游方法论 |

## 2. 目录与归属

| 路径 | 谁改 | 说明 |
|---|---|---|
| `port/main.cpp` | **我们** | 运行时外壳：加载 ELF、注册函数表、起帧循环 |
| `port/stubs.cpp` | **我们** | 游戏级 HLE 覆盖、缺函数桩。**优先在这里解决问题** |
| `port/port_extension.{h,cpp}` | **我们** | 可选扩展钩子 |
| `port/CMakeLists.txt` | **我们** | 派生自 `ps3recomp/templates/project` |
| `tools/*` | **我们** | 解包/截图/IDA 辅助 |
| `ps3recomp/` | **上游** | 独立 git 仓库，`/ps3recomp/` 已忽略。要改就 fork/分支，并记录原因 |
| `work/recompiled/`、`work/spu/` | **生成** | lift 产物，只读 |
| `work/game/` | **生成** | ISO 解包，只读 |
| `work/outs/`、`work/*.log`、`work/shots/` | **生成** | 实验证据，可删 |

`port/recompiled` 与 `port/spu` 是指向 `work/` 的**目录联接**（`mklink /J`），
所以 `port/` 里看不到 40 万行代码，git 也不会跟进去。重建方法见 README。

## 3. 每个任务的标准工作流

```
现象 → 在日志里定位到具体 HLE/syscall/地址 → 读上游实现 → 最小改动 → 重编 → 跑 → 取证 → 写 FINDINGS
```

1. **先取证**：跑一次，留 `work/logs/<日期>-<主题>.log` + 截图（`tools/capture_window.ps1`）。
2. **不要盲试**：先回答「这个现象在管线哪一段？谁写的？谁读的？」。
   - 固件调用 → `grep "\[cellXxx\]"` 日志，对照 `ps3recomp/libs/` 实现；
   - 游戏自己算错 → IDA 反编译（§4.4）定位 guest 地址；
   - 渲染 → `[RSX]` / `[D3D12]` 日志 + `ps3recomp/runtime` 的 RSX 命令处理器。
3. **最小改动**，一次只改一个假设，否则无法归因。
4. **验证**：重编 + 跑 + 对比日志/截图（前后差异要能说出来）。
5. **沉淀**：新结论写进 `docs/FINDINGS.md`（一行结论 + 证据 + 日期），并更新 README 状态表。

## 4. 构建 / 运行 / 调试（速查）

### 4.1 环境

```bat
call env.cmd        :: vcvars64 + tools\bin\ninja.exe 上 PATH
```

### 4.2 只改 `port/` 时

```bat
cmake --build port\build -j 8      :: 秒级到十几秒
```

### 4.3 重新 lift（改了 loader 参数 / 换了 ELF 才需要）

```bat
python ps3recomp\tools\ppu_loader.py work\eboot\EBOOT.elf -o work\out
python ps3recomp\tools\ppu_lifter.py work\eboot\EBOOT.elf ^
    --functions work\out\EBOOT.functions.json ^
    --hle-stubs work\out\EBOOT.imports.json -o work\recompiled -j 8
python ps3recomp\tools\build_spu_workloads.py --images work\spu\images ^
    --lifted work\spu --out work\spu\spu_workloads.c --constructor
cmake --build port\build -j 8
```

耗时基线：loader ~10 s、lift ~2 min（25 chunk / 1.3 GB）、全量编译 ~3 min。

### 4.4 运行与取证

```bat
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
port\build\InitialD.exe work\eboot\EBOOT.elf > work\run.log 2>&1
taskkill /IM InitialD.exe /F
```

截图（先跑起来，再抓）：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -File tools\capture_window.ps1 ^
    -Proc InitialD -At 8,20 -Out work\shots
```

### 4.5 逆向（IDA Pro 9.4）

- **GUI**：双击 `打开IDA.cmd` 打开 `work/eboot/EBOOT.elf`；`Edit > Plugins > MCP`（Ctrl+Alt+M）
  → `http://127.0.0.1:13337/mcp`（与 GT7 同一套 MCP，方法：`decompile_function` 等）。
- **无头导出**（交叉校验函数边界）：

  ```bat
  .venv\Scripts\python.exe ps3recomp\tools\ida_analyze.py work\eboot\EBOOT.elf -o work\ida
  ```

  已跑过：IDA 找到 **34,513** 函数（loader 从 OPD 拿到 42,521）。
- ELF 基址 `0x10000`，IDA 里看到的地址就是 guest 地址（与 `[WAIT]`/`[HLE]` 日志里的
  `lr=` / `cia=` 可直接对照）。

## 5. 当前状态与已知坑

| 坑 | 现象 | 结论/处置 |
|---|---|---|
| VFS 根 | `open FAILED ...\USRDIR\USRDIR\data\Shader\Shader.bin` | `PS3_VFS_ROOT` 指向 **ISO 根** `work/game`，不要指到 `USRDIR` |
| 白屏 | 窗口全白、`draws: 0`、只有 4 顶点 draw | **G1 主攻**：2D 引擎 blit 是 CPU 拷 guest 内存，源 RT 在 GPU 上（见 FINDINGS） |
| cellResc | `SetSrc: offset=0x2 pitch=11797136 fmt=…递增` | `cellRescGcmSurface2RescSrc` 两个实现方（本运行时 + RPCS3）都是空函数，guest 侧 src 从未被填 |
| SPU | `WAIT_SIGNAL#12 enter task=0 ran=16ms` 反复 | 这是**正常**的：cellSpurs 在调度 lifted SPU 任务 |
| Debug exe | 726 MB | 正常；Release 会小很多，但编译慢 |
| 7-Zip | `Self-linked directory` | 用 `tools/iso_extract.py`，不要用 7z |
| RPCS3 | 只能 `--decrypt`，**不能解包 ISO** | 解包一律走 `tools/iso_extract.py` |

## 6. 代码规则

- 语言/注释/文档：**中文**；标识符、日志字符串沿用上游英文风格。
- C++20 / C17；对 lift 产物不做格式化、不做 lint（40 万行机器生成代码）。
- 新增 HLE 覆盖写在 `port/stubs.cpp`，函数签名对照 `ps3recomp/include/` 与
  `ps3recomp/libs/`，不要自己发明 ABI。
- 提交粒度：一个假设一次提交；提交信息写「现象 → 改动 → 结果」。
- 不要提交 `work/`、`port/build/`、`.venv`、`ps3recomp/`。

## 7. 完成定义（DoD）

一个任务算完成，必须同时满足：

1. `cmake --build port\build -j 8` 通过；
2. 跑起来行为有可观测变化（日志行 / 截图差异，写进 `docs/FINDINGS.md`）；
3. 没有引入新的 `[HLE] UNIMPLEMENTED` 之外的崩溃/hang，或 crashing 点已记档；
4. README 状态表 / 本文件 §0 目标状态同步更新；
5. `taskkill /IM InitialD.exe /F` 收尾，没有残留进程。

## 8. 给 agent 的提醒

- **先说结论再动手**：汇报格式 = 现象 → 根因假设 → 证据 → 下一步。
- **长任务后台化**：lift/编译用后台 job，拿到 id 后继续做别的事，别干等。
- **不要重复排查**：先读 `docs/FINDINGS.md`。
- **歧义就问**：涉及改上游、换构建配置、删 `work/` 里东西时，先确认。
- **资源敏感**：`work/game` 5.8 GB、`work/recompiled` 1.3 GB，磁盘不要爆。

## 9. 文档索引

| 文档 | 内容 |
|---|---|
| [README.md](README.md) | 项目状态、目录、快速开始 |
| [docs/FINDINGS.md](docs/FINDINGS.md) | 逆向/引擎结论沉淀（带日期） |
| [tools/README.md](tools/README.md) | 工具清单与用法 |
| `ps3recomp/docs/GAME_PORTING_GUIDE.md` | 上游 12 阶段移植指南 |
| `ps3recomp/docs/RSX_GRAPHICS.md` | RSX 命令处理器与后端架构 |
| `ps3recomp/docs/SPURS_SCHEDULING.md` | SPURS 调度（本作用了 26 个 cellSpurs 导入） |
