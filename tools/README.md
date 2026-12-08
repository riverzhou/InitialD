# Initial D (BLAS50053) — 工具链与流水线

ps3recomp 静态重编译工程的本地工具与产物说明。

## 1. 环境

所有编译/分析命令都先执行一次 `..\env.cmd`（等价于 VS 开发者命令提示符 + ninja 上 PATH）：

```bat
call env.cmd
```

| 组件 | 版本 | 说明 |
|---|---|---|
| CMake | 4.2.3 | 仓库要求 ≥ 3.20 |
| LLVM / clang-cl | 21.1.8 | **必须**用它，MSVC `cl` 不支持 lifted 代码的 `__int128`/`__atomic_*` |
| MSVC / Windows SDK | VS 2026 BuildTools 18.10 + MSVC 14.51 + SDK 10.0.26100 | 提供头文件与库 |
| Ninja | 1.13.2 | 位于 `tools/bin/ninja.exe`（`C:\Python314\Scripts` 无写权限，故放本地） |
| Python | 3.14.7 | 系统解释器：跑 ps3recomp 全部 python 工具 |
| Python `.venv` | 3.14.7 | 装了 `idapro`（idalib），专门跑 IDA 无头导出 |
| IDA Pro | 9.4 (9.4.260915) | `C:\Program Files\IDA Professional 9.4`，idalib 已激活 |
| IDA MCP 插件 | 用户级已装 | `http://127.0.0.1:13337/mcp`（与 GT7 同一套） |
| RPCS3 | 0.0.44-20697 | 只用于 `--decrypt` 解密 SELF |
| ffmpeg / ffprobe | E:\ffmpeg\bin | 分析 `MOVIE.SFD`（MPEG-PS） |
| 7-Zip 24.09 | 已装但**打不开本 ISO** | 报 `Self-linked directory`，所以自写解析器 |

## 2. 本目录工具

| 工具 | 用途 |
|---|---|
| `iso_extract.py` | 纯 Python ISO9660 列表/解包（RPCS3 只有虚拟挂载、无导出；7-Zip 打不开本镜像） |
| `afs_extract.py` | CRI AFS 容器（`MEDIA/*.AFS`）列表/解包，无文件名表时按序号命名 |
| `start_ida_mcp.py` | 在 IDA 里加载 MCP 插件（File > Script file），端点 13337 |
| `bin/ninja.exe` | Ninja 构建器 |

```bat
python tools\iso_extract.py "E:\PS3\头文字D 极限舞台[日文].iso" --list
python tools\iso_extract.py "E:\PS3\头文字D 极限舞台[日文].iso" work\game

python tools\afs_extract.py work\game\PS3_GAME\USRDIR\MEDIA\RACE.AFS --list --limit 5
python tools\afs_extract.py work\game\PS3_GAME\USRDIR\MEDIA\2D_ASIA.AFS work\unpack\2d_asia
```

## 3. 已完成步骤

| 步骤 | 命令/产物 | 结果 |
|---|---|---|
| ISO 解包 | `tools/iso_extract.py` | 232 个文件 / 5.8 GB → `work/game`；EBOOT 与 ISO 内 LBA 直读 md5 一致 |
| 解密 EBOOT | `rpcs3.exe --decrypt EBOOT.BIN` | `work/eboot/EBOOT.elf`（9,049,816 B，明文 ELF） |
| 运行时库 | `cmake -S ps3recomp -B ps3recomp/build -G Ninja` + `cmake --build` | `ps3recomp/build/ps3recomp_runtime.lib`（11 MB） |
| 阶段 1 加载 | `ppu_loader.py` | 42,521 唯一函数 / 72,142 OPD / 279 导入 / 17 库 → `work/out/` |
| SPU 镜像 | `extract_spu_images.py` | 5 个镜像，530 KB → `work/spu/images` |
| IDA 交叉校验 | `.venv\Scripts\python.exe ps3recomp\tools\ida_analyze.py work\eboot\EBOOT.elf -o work\ida` | 34,513 函数 → `work/ida/functions.json`（可作 `find_functions --seed-json` 种子） |
| PPU lift | `ppu_lifter.py ... --hle-stubs ... -j 8` | **25 个 chunk、1.3 GB C++、49,883 函数、18,517 调用目标** → `work/recompiled/` |
| SPU lift | `build_spu_workloads.py --constructor` | 5 个镜像全部 lift 成功 → `work/spu/<image>/` + `spu_workloads.c` |
| 工程搭建 | `cp -r ps3recomp/templates/project port`，`port/recompiled`、`port/spu` 为目录联接 | clang-cl + Ninja，Debug 配置通过 |
| 编译 | `cmake --build port/build -j 8` | **`port/build/InitialD.exe` 726 MB**（Debug/未优化），约 3 分钟 |
| 启动 | `PS3_VFS_ROOT=work/game port/build/InitialD.exe work/eboot/EBOOT.elf` | 跑到 1280x720 D3D12 窗口、60 FPS、`[HLE] UNIMPLEMENTED` = **0** |

### 启动现状

- `cellSysutil` / `cellSysmodule` / `cellGcmSys` / `cellResc` / `cellVideoOut` / `cellMsgDialog` 全部初始化成功，
  自动存档提示框（type=0xA1）能正确弹出并自动确认。
- `cellSpurs` 真的在跑：`WAIT_SIGNAL#12/#13 enter task=0/1 ... ran=16ms`，5 个 SPU 镜像都被调度到了。
- D3D12 后端就绪（1280x720、双缓冲、PSO 建好），`SetConvertAndFlip` 有调用。
- **但画面全白、标题栏 `draws: 0`**：只有 `DRAW_ARRAYS prim=8 count=4`（4 顶点 UI 四边形），
  没有真正的场景绘制；主线程停在 `event_queue_receive(q=2, timeout=9000)`，渲染线程在
  `semaphore_wait(sem=4)`/`post` 之间循环。
- `cellResc SetSrc` 打印出的参数是垃圾（`pitch=11797136`、`fmt` 每次递增），说明 cellResc 的
  guest 结构体读取偏移不对，是第一个要修的 HLE。

## 4. 游戏侧事实（供移植参考）

- 标题：`INITIAL D EXTREME STAGE`，TITLE_ID `BLAS50053`，APP_VER 01.00，PS3_SYSTEM_VER 02.35。
- 盘上只有一个 SELF：`USRDIR/EBOOT.BIN`；无额外 SPRX/PRX，全部代码在这一个 ELF 里。
- 主要固件依赖：sceNp(40)、sceNp2(30)、sys_io(27)、cellSpurs(26)、cellSysutil(24)、
  sysPrxForUser(24)、sys_net(22)、sys_fs(17)、**cellResc(16)**、**cellGcmSys(14)**、cellAudio(11)。
  注意 `cellResc`（视频缩放/输出）——多数移植里要单独接。
- 资源层：`MEDIA/*.AFS`（CRI AFS：2d_asia 476、car 4499、course 959、inid4 6732、race 572、10 个 demo AFS）
  + `INID4.YBO`(索引) + `MOVIE.SFD`(MPEG-PS 影片) + `0FLIST.DIR`(资源清单文本)。
- 自定义格式：`.RFO`/`.EFO`(效果)、`.AVT`(头像)、`.CFI`(赛道)、`.FON`(字体)、`SHADER.BIN`。
- `DATA/GAME/*.INI` 是可读文本（`GAME_SETTING.INI`、`RIVALSPEC_DATA.INI`、`COURSE_DATA.INI`），
  对理解引擎参数最有价值。

## 5. 待办

- 画面全白、`draws: 0`：修 RSX 路径（顶点/常量缓冲、着色器翻译），以及 `cellResc SetSrc` 的结构体读取。
- `PS3_VFS_ROOT` 必须指向 **ISO 根**（`work/game`），指到 `USRDIR` 会多拼一层路径导致找不到文件。
- 用 `templates/project` 建工程、接 `work/recompiled` + `work/spu`，clang-cl 编出 exe。← 已完成
- `PS3_VFS_ROOT=work/game/PS3_GAME/USRDIR` 跑起来，收 `[HLE] UNIMPLEMENTED` 清单再逐个补。← 已完成，清单为空
- RSX：`cellGcmSys` + `cellResc` + `SHADER.BIN` 的着色器格式需要专门适配。← 进行中
- AFS 内部无文件名表，需要结合 `0FLIST.DIR` / `.YBO` 还原资源索引。
