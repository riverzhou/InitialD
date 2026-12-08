# Initial D — PS3 → PC 原生重编译（ps3recomp）

用 [ps3recomp](https://github.com/sp00nznet/ps3recomp) 把 **頭文字D エクストリームステージ
（INITIAL D EXTREME STAGE，`BLAS50053`，日版）** 从 PS3 静态重编译成 Windows 原生程序：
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
| 画面（G1） | ✅ **出来了** | 主面 `0xA50000` `nonblack=920930/921600`；落盘帧：cavia 厂标、日文字体授权声明、「このゲームはフィクションです」。根因 = `patches/0008`：`frequency<=1` 被当成 MODULO，`vertex_id % 1` 恒 0，四个顶点全塌成第 0 个（FINDINGS 第四十七轮） |
| 菜单（G2） | ✅ **可交互** | 修掉 `len==0` 时整包被丢弃的 bug 后，标题 → 「新規作成／ロード」菜单，`新規作成` 高亮（`work/shots/g2_menu_verified.png`），按键稳定生效（FINDINGS 第七十八轮） |
| 比赛（G3） | ⏳ 流程已推进到角色名输入 | 键位是 **○ 決定 / ✕ 戻る**（之前一直按错成 CROSS=返回）。改用 CIRCLE 后：标题 → 新規作成／ロード → **角色名输入**（`work/shots/g3_name_entry.png`）。下一步是按"选字→确认→次へ"的序列操作（FINDINGS 第八十轮） |
| 画面闪烁 | 🔧 **真凶已找到并修**（待肉眼确认） | 白不是我们画的：上屏面每次都是刚画过的（`draw=60/60`），也从无"清了没画"。真凶是**窗口类背景刷是 `COLOR_WINDOW`（白色）、且 wndproc 没有 `WM_ERASEBKGND` 分支** —— 任何一次窗口失效都会先用白色擦一遍客户区，造成"两帧之间插白、静止也闪"。已改为 `hbrBackground = NULL` + `WM_ERASEBKGND` 返回 1（FINDINGS 第九十一轮） |

## 片头与主界面之间那段长黑屏

**是片头动画（CRI Sofdec），它在解码但不出画。** 证据：连续 891 帧 / 989 帧全黑
（两次独立测量）、`movie.sfd` 读取量从 8 MB 涨到 16.8–59 MB、之后能进标题画面。
`[live-draw] ... movie=0` 说明这批帧没走引擎的影片路径。
下一步区分「解码结果没上传成纹理」还是「上传了但采样是黑的」（见 FINDINGS 第六十三轮）。

## 启动时的那几秒黑屏

不是启动慢 —— `ID_BOOTTIME=1` 量出来移植层只用 **9.6 ms**（ELF 6.8 ms + 函数表 2 ms + HLE 表 0.5 ms）。
那 3–5 秒是**游戏自己的初始化**（开档案、起 SPU、载数据）之后才 present 第一帧。

`patches/0012-boot-mask.patch` 把这段时间的窗口遮成中性炭灰 `#1A1A1E`，
标题显示 `Initial D EXTREME STAGE -- loading`；渲染一开始就被每秒刷新的 FPS 标题覆盖。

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
