# Initial D — PS3 → PC 原生重编译（ps3recomp）

用 [ps3recomp](https://github.com/sp00nznet/ps3recomp) 把 **頭文字D エクストリームステージ
（INITIAL D EXTREME STAGE，`BLJM60055` v1.01，日版）** 从 PS3 静态重编译成 Windows 原生程序：
把 PPU 机器码翻成 C++、把 5 段 SPU 程序翻成 C、让游戏用自己的代码在 PC 上跑，而不是模拟指令。

> 状态：**G1 达成、G2 达成。** 标题画面 → 菜单 → 角色名输入都能显示并响应按键；已知瑕疵是单缓冲导致的轻微闪烁。下一步 G3（进一场比赛）。 能编译、能启动、能跑 60 FPS，厂标 / 日文字体声明 / 免责声明
> 依次真实上屏（主面 `nonblack=920930/921600`）。下一步是菜单可交互（G2）。

---

## 当前状态

| 阶段 | 结果 | 详情 |
|---|---|---|
| ISO 解包 | ✅ 232 文件 / 5.8 GB | 自写 ISO9660 解析（RPCS3 无解包、7-Zip 打不开此镜像） |
| EBOOT 解密 | ✅ `EBOOT.elf` 9,049,816 B | `rpcs3.exe --decrypt` |
| PPU 加载 | ✅ 42,521 唯一函数 / 279 导入 / 17 库 | `ppu_loader.py` |
| PPU lift | ✅ 25 chunk / 1.3 GB C++ / 49,883 函数 | `ppu_lifter.py --hle-stubs` |
| SPU lift | ✅ 5 镜像全通过 | `build_spu_workloads.py --constructor` |
| 工程编译 | ✅ `port/build/InitialD.exe`（726 MB, Debug） | clang-cl 21 + Ninja，约 3 分钟 |
| 启动 | ✅ 1280x720 D3D12 窗口、60 FPS、`[HLE] UNIMPLEMENTED` = 0 | — |
| cellResc 呈现 | ✅ flip 真正提交 | `patches/0007`：修上下文优先 ABI、按实测布局填 `CellRescSrc`、把 RESC src 收编为 display buffer 0 → `flip, 1 display buffer(s)` |
| 项 | 状态 |
|---|---|
| G1 画面（渲染） | ✅ 厂标/免责声明/标题/菜单全部正确渲染 |
| G2 菜单可交互 | ✅ 标题 → 新規作成／ロード → 角色名输入（名字能显示） |
| 片头动画 | ✅ **默认播放**（`patches/0041`）：cavia → 原作标题卡 → AE86/FD 镜头 → 标题画面逐帧验证通过。此前“0 读取/黑屏”是 `ID_SKIP_OPENING` 默认自动按 START 把影片跳过了。⚠️ 解码比真机慢（墙钟约 100 秒）。`ID_SKIP_MOVIE=1` 可恢复快速跳过 |
| 第一人称镜头 | ✅ **已修复**（`patches/0049`）：后视镜/反射 pass 用同一 RT 的缩小 viewport（实测 425,562,431,91），原实现只设整 target 的 viewport，导致后视镜几何画满全屏、第一人称主视图被后视相机覆盖（看起来“镜头朝后”）。现在逐 draw 应用 viewport/scissor，起跑与行驶的第一人称画面与 RPCS3 参考一致、后视镜显示车后 |
| 导航小地图 | ✅ **已修复（用户实机跑完两整圈确认）**：导航 pass 在 189×189 缩小视口里，识别它的矩阵判据原先只看 `c256.z≈+0.0075`——小地图随车头旋转，过弯 8° 以上就失配，于是 guest 视口变换和 D3D12 视口**同时生效**，赛道图缩成 1/3 并左下偏移，回直道又恢复。改判据为**旋转不变**的矩阵行模长+行列正交（`|c256.xz|≈|c257.xz|≈0.0075`）。日志实测 4630/4630 帧命中、`xf` 全为 1.000，旋转覆盖 0°–90°（含发夹弯）| 
| 声音 | ✅ **没有杂音了（用户确认）**：完整链路 = `_mxr000` 心跳 → SurMixer 每周期填块 → 我们每块只读一次（0% 空块）→ RPCS3 同系数立体声下混 → 48 kHz float32 直出 WASAPI；187.5 块/秒、dropped 0、underruns 0、峰值 0.41 无削顶（第 183–192 轮）|
| 名字确认框（YES/NO）/ 比赛转向 | ✅ **已修好并经用户实机确认**：两处都读输入管理器的**模拟转向轴** `+0x146`（int8，左 -127 / 右 +127），而该轴此前只由左摇杆写入；十字键/方向键只产生数字位。D-pad→左摇杆镜像已放到模拟量写入之前并默认开启，键盘也改为“有手柄时仍合并”。⚠️ 转向仍偏慢：游戏自身每帧 0.1 的速率斜坡，在 25–40 fps 下被放大。第 218–219 轮 |
| 车牌界面（ナンバープレート） | ✅ **已修**（`patches/0042`）：该流程用原生 OSK 输入「分類番号/ひらがな/番号」，此前被填了名字种子（ID/ABC123）导致游戏拒收、确认无效；现在按提示语选种子（00/あ/数字）并自动确认，分類番号已验证能前进 |；另修 `タイトルに戻りますか？` 按住方向按 ○ 被当 NO（`patches/0043`）；Xbox 布局与 RPCS3 一致：A=✕、B=○（提示里的 ○ 是 B 键）
| 跳过片头 | ✅ `ID_SKIP_OPENING`（默认开）用游戏自己的 START 跳过，实测进入「新規作成／ロード」 |
| LF 队列头 | ✅ 按 RPCS3 权威布局补齐 `m_direction/m_bs/m_v1/init`（第 121 轮，内存已核对） |
| G3 进比赛 | ✅ **能进比赛**：赛道/车辆/HUD/计时/导航/结算全部正常（`work/shots/g3_race_hud.png`、`g3_results.png`）。输入已可用（用户实机两整圈）：方向键经 `PAD_DPAD_TO_STICK` 镜像到左摇杆，油门为 ○ 长按 |
| G4 音画同步 | ✅ 声音正常（用户确认）：解码 → SurMixer → cellAudio → WASAPI 全通 |
| 文字窗口闪烁 | ✅ **已修（用户确认）**：present 前先 drain + flip 后等 ticker 取帧；窗口连拍 120 帧零丢失（第 181/185 轮）|

## 片头与主界面之间那段长黑屏

**片头数据只被读了 3.75 MB，解码根本没开始。**（第 113 轮，不封顶统计）

```
[fsread] fd=150 want=1048576 → 1048576  pos=0
[fsread] fd=150 want=1048576 → 1048576  pos=1048576
[fsread] fd=150 want=1048576 → 1048576  pos=2097152
[fsread] fd=150 want=604160  → 604160   pos=3145728   ← 之后 240 s 内再无读取
```

SPU 侧同刻的状态是 CRI 解码任务在控制块 `0x100D4D00` 上自旋：

```
[spu-spin] img=3 pc=0x0BCF0 GETLLAR ea=0x100D4D00 x4M
```

`ID_WATCH_EA=0x100D4D00` 每 10 s 抓 64 字节，6 次采样**完全不变**，它判断的状态字
（+0x24）恒为 0。也就是说：**PPU 预读完之后没有把第一个解码作业交给 SPU**，
而不是"解出来了但没显示"。

在此之前还修掉了一个更基础的问题：ISO9660 主树把文件名截断/替换（`-`→`_`、
超 30 字符截断），导致整个字体目录打不开，游戏弹「读取文件时发生错误」，
而这个对话框画不出来 → 看起来同样是黑屏。改用 **Joliet** 目录树后 `open FAIL = 0`。

## 启动时的那几秒黑屏

不是启动慢 —— `ID_BOOTTIME=1` 量出来移植层只用 **9.6 ms**（ELF 6.8 ms + 函数表 2 ms + HLE 表 0.5 ms）。
那 3–5 秒是**游戏自己的初始化**（开档案、起 SPU、载数据）之后才 present 第一帧。

`patches/0012-boot-mask.patch` 把这段时间的窗口遮成中性炭灰 `#1A1A1E`，
标题显示 `Initial D EXTREME STAGE -- loading`；渲染一开始就被每秒刷新的 FPS 标题覆盖。

## 屏幕截图

| 赛道（第三人称 + 修好的导航小地图） | 标题画面 |
|---|---|
| ![导航小地图](docs/images/nav_fixed_chase.png) | ![标题](docs/images/title.png) |

导航小地图对照（左：移植版，右：RPCS3 参考）：

![导航对照](docs/images/nav_compare.png)

## 快速开始（双击）

| 文件 | 作用 |
|---|---|
| [build.bat](build.bat) | 编译 Release（`port/build_rel/InitialD.exe`） |
| [play.bat](play.bat) | 启动游戏（设好 `PS3_VFS_ROOT` / `GCM_CTX_PUTGET` / `ID_LIVE_DRAW`，日志写到 `work/last_run.log`） |
| [setup.bat](setup.bat) | `recomplauncher.json` 的 `prepare` 步骤 / 也可单独跑 |
| [launcher/recomplauncher.json](launcher/recomplauncher.json) | 给 [RecompLauncher](https://recomplauncher.com/) 的声明式清单（ISO 输入 + 校验 + 启动环境变量） |

启动器选型见 [docs/FINDINGS.md](docs/FINDINGS.md) 第五十九轮：用新的通用
**RecompLauncher**（读清单），而不是旧的 `recomp-launcher`（从仓库下载并构建安装器）。

## 目录结构

```
InitialD/
├─ README.md              ← 你在这里
├─ AGENTS.md              ← 给 AI/协作者的工程规则（先读）
├─ env.cmd                ← 一键进 vcvars64 + ninja
├─ 打开IDA.cmd            ← 用 IDA 打开 EBOOT.elf（MCP 端口 13337）
├─ tools/                 ← 本项目自写工具（ISO/AFS 解包、截图、IDA MCP）
│  ├─ README.md           ← 工具与流水线速查
│  ├─ iso_extract.py
│  ├─ afs_extract.py
│  ├─ capture_window.ps1
│  └─ start_ida_mcp.py
├─ port/                  ← 移植工程（唯一需要手写代码的地方）
│  ├─ CMakeLists.txt
│  ├─ main.cpp            ← 运行时外壳：加载 ELF、起帧循环
│  ├─ stubs.cpp           ← 游戏 HLE 覆盖/补丁写在这里
│  ├─ port_extension.cpp  ← 可选扩展点
│  ├─ recompiled ─┐ 目录联接
│  └─ spu ────────┘
├─ ps3recomp/             ← 上游工具链（独立 git 仓库，不入库）
├─ docs/
│  └─ FINDINGS.md         ← 逆向/引擎结论沉淀
└─ work/                  ← 全部生成物（不入库，见 .gitignore）
   ├─ eboot/EBOOT.elf     ← 解密后的明文 ELF
   ├─ out/                ← 阶段1：functions/imports/image/loader json
   ├─ recompiled/         ← PPU lift 产物（1.3 GB）
   ├─ spu/                ← SPU lift 产物 + spu_workloads.c
   ├─ game/               ← ISO 解包内容（5.8 GB）
   ├─ ida/functions.json  ← IDA 交叉校验（34,513 函数）
   └─ shots/              ← 启动截图
```

## 快速开始

### 0. 前置

| 需要 | 说明 |
|---|---|
| 正版游戏 ISO | 本仓库不含任何游戏数据 |
| RPCS3 | 仅用 `--decrypt` 解 SELF（本项目实测 0.0.44-20697） |
| VS 2026 BuildTools / VS 2022 + Windows SDK | 提供 MSVC 头文件与库 |
| LLVM (clang-cl) | **必须**，`cl` 不支持 lift 产物的 `__int128` / `__atomic_*` |
| CMake ≥ 3.20、Ninja、Python 3.10+ | — |
| IDA Pro 9.x（可选） | 逆向；idalib 版本用于无头导出 |
| 上游工具链 | `git clone https://github.com/sp00nznet/ps3recomp.git`，**按 `e85647a` 检出** |

### 1. 一次性准备（生成物）

```bat
call env.cmd

:: 1) 解密 EBOOT（先解 ISO 再取 USRDIR/EBOOT.BIN）
python tools\iso_extract.py "E:\PS3\头文字D 极限舞台[日文].iso" work\game
rpcs3.exe --decrypt work\game\PS3_GAME\USRDIR\EBOOT.BIN
:: 产物 EBOOT.elf 落在输入同目录，拷到 work\eboot\ 后供后续步骤使用
copy work\game\PS3_GAME\USRDIR\EBOOT.elf work\eboot\EBOOT.elf

:: 2) 构建运行时
cmake -S ps3recomp -B ps3recomp\build -G Ninja ^
      -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl
cmake --build ps3recomp\build

:: 3) 阶段1：函数/导入表
python ps3recomp\tools\ppu_loader.py work\eboot\EBOOT.elf -o work\out

:: 4) PPU lift
python ps3recomp\tools\ppu_lifter.py work\eboot\EBOOT.elf ^
    --functions work\out\EBOOT.functions.json ^
    --hle-stubs work\out\EBOOT.imports.json ^
    --output work\recompiled -j 8

:: 5) SPU lift
python ps3recomp\tools\extract_spu_images.py work\eboot\EBOOT.elf --output work\spu\images
python ps3recomp\tools\build_spu_workloads.py --images work\spu\images ^
    --lifted work\spu --out work\spu\spu_workloads.c --constructor
```

### 2. 日常循环（改代码 → 编译 → 跑）

```bat
call env.cmd
cmake --build port\build -j 8

:: 注意：PS3_VFS_ROOT 必须指到 ISO 根，不是 USRDIR
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
port\build\InitialD.exe work\eboot\EBOOT.elf
```

改 `port/*.cpp` 只重编外壳（秒级）；改 lift 产物要重跑 lift（约 2 分钟 + 3 分钟编译）。

## 关键事实

- 盘上只有一个 SELF，没有额外 SPRX/PRX：全部代码在 `EBOOT.elf` 里。
- 固件依赖集中在 `sceNp(40)`、`sceNp2(30)`、`sys_io(27)`、`cellSpurs(26)`、
  `cellResc(16)`、`cellGcmSys(14)`、`cellAudio(11)`。
- 资源：`MEDIA/*.AFS`（CRI AFS，无文件名表）+ `INID4.YBO` + `MOVIE.SFD`(MPEG-PS)
  + `0FLIST.DIR`(资源清单文本)；`DATA/GAME/*.INI` 可读。
- 更多细节见 [docs/FINDINGS.md](docs/FINDINGS.md)。

## 已知问题

1. **画面全白 / `draws: 0`**（当前主攻）。已定位：游戏用 `cellGcmSetTile`+`cellResc`，
   主 surface `0xA50000` 有绘制，但 RSX 2D 引擎的 blit 在本运行时是 CPU 拷 guest 内存，
   源 RT 在 GPU 上，于是把零拷了进去。下一步把 blit 改 GPU 侧。
2. `PS3_VFS_ROOT` 指到 `USRDIR` 会多拼一层路径 → 找不到 `data/Shader/Shader.bin`。
   **必须指到 ISO 根**。
3. Debug 构建的 exe 有 726 MB；Release/`-O1` 会更小更快，但首次编译更慢。
4. Python 3.14 比上游 CI 的 3.12 新，目前所有工具均正常。

## 文档

| 文档 | 内容 |
|---|---|
| [AGENTS.md](AGENTS.md) | 工程规则、目录归属、工作流、完成定义（**动手前必读**） |
| [tools/README.md](tools/README.md) | 环境清单、工具用法、流水线速查 |
| [docs/FINDINGS.md](docs/FINDINGS.md) | 逆向与引擎结论 |
| [ps3recomp/docs](https://github.com/sp00nznet/ps3recomp/tree/master/docs) | 上游文档（移植指南、RSX、SPU 等） |

## 免责

仅用于自己拥有的游戏副本的技术研究。仓库不包含游戏数据、密钥或可分发资产；
`work/` 下的解包内容仅存在于本地，已在 `.gitignore` 中排除。
