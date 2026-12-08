# FINDINGS — 逆向与引擎结论

> 一行结论 + 证据 + 日期。新结论往上加。
> 未验证的猜测标 **[待证]**；已推翻的标 ~~删除线~~ 并写原因。

## 2026-12-08

### 环境/流程

- **RPCS3 不能解包 ISO**。`rpcs3.exe --help` 只有 `--decrypt <path(s)>`，无 dump/extract；
  ISO 在模拟机里虚拟挂载成 `dev_bdvd`，不落盘。→ 解包用 `tools/iso_extract.py`。
  证据：`--help` 全量选项 + 无输出目录参数。
- **7-Zip 打不开本镜像**：`ERROR = Self-linked directory`。自写 ISO9660 解析可完整遍历。
- **`PS3_VFS_ROOT` 必须指向 ISO 根**（`work/game`），不能指 `USRDIR`：
  指到 USRDIR 时 guest `/dev_bdvd/PS3_GAME/USRDIR/data/Shader/Shader.bin`
  被解成 `<root>/USRDIR/data/Shader/Shader.bin` → `open FAILED ... No such file`。
  指向 `work/game` 后 `open FAILED` 计数归零。
- **ida lib 可用**：IDA Pro 9.4 + `idapro` wheel 装在 `.venv`（Python 3.14），
  idalib 激活正常；`ida_analyze.py` 对 EBOOT.elf 导出 **34,513** 函数
  （ps3recomp loader 从 OPD 得到 42,521 唯一函数 —— IDA 没识别出的多数是不可达/数据内嵌代码，
  可用作 `find_functions.py --seed-json` 的补充而非替代）。

### 二进制画像（BLAS50053 / INITIAL D EXTREME STAGE 01.00）

- 盘上只有 1 个 SELF（`USRDIR/EBOOT.BIN`），无额外 SPRX/PRX；全部代码在这一个 ELF。
- ELF：e_type=EXEC、64-bit PPC big-endian，2 个 PT_LOAD
  （`0x10000` filesz `0x7BFFC8`；`0x7D0000` filesz `0xDE900` / memsz `0x7B1F10`，bss `0x6D3610`）。
- 入口 OPD `0x7D5210` → code `0x10230`、TOC `0x86A070`；OPD 区 `0x7D5200` 长度 `0x8CE70`。
- 72,142 个 OPD 描述符 / 42,521 唯一函数。
- 279 个固件导入 / 17 个库：sceNp 40、sceNp2 30、sys_io 27、cellSpurs 26、cellSysutil 24、
  sysPrxForUser 24、sys_net 22、sys_fs 17、cellResc 16、cellGcmSys 14、cellUsbd 12、
  cellAudio 11、cellNetCtl 6、cellSysmodule 3、cellSync 3、cellL10n 3、cellSaveData 1。
- 内嵌 5 个 SPU ELF 镜像（`0x742900`/`0x767E00`/`0x78D600`/`0x798180`/`0x89A880`，共 530 KB）。

### 资源格式

- `MEDIA/*.AFS` 是 **CRI AFS**（`AFS\0` + u32 count + count×{u32 off,u32 size}），
  **无文件名表**（末尾 8 字节为 0）：2d_asia 476、car 4499、course 959、inid4 6732、race 572、
  另 10 个 `DEMO_*.AFS`。条目需按序号索引，名字要靠 `0FLIST.DIR` / `INID4.YBO` 还原。
- `MOVIE.SFD` 是 MPEG-PS（`00 00 01 BA`），ffmpeg 可解。
- `DATA/GAME/*.INI` 可读文本：`GAME_SETTING.INI`、`RIVALSPEC_DATA.INI`、`COURSE_DATA.INI`。

### 运行现状（首次跑通）

- 启动到 1280x720 D3D12 窗口，60 FPS，`[HLE] UNIMPLEMENTED` = **0**。
- 固件初始化链完整：cellSysutil → cellSysmodule(16/30/31) → cellGcmSys.Init →
  cellVideoOut(1280x720) → cellResc.Init/SetDsts/SetDisplayMode/SetVBlankHandler → D3D12 就绪。
- `cellSpurs` 确实在跑 lifted SPU：日志 `WAIT_SIGNAL#12 enter task=0/1 taskset=0x11400080 ran=16ms`。
- 自动存档提示框（`cellMsgDialog Open2 type=0xA1`）能弹并自动 OK。
- **画面全白**：
  - 窗口标题 `draws: 0`；
  - RSX 只收到 `DRAW_ARRAYS prim=8 first=0 count=4`（4 顶点 UI 四边形）与若干
    `unknown method`；
  - `cellResc SetConvertAndFlip -> flip, 0 display buffer(s)`；
  - 主线程停在 `event_queue_receive(q=2, timeout=9000000)`，渲染线程 `semaphore_wait(sem=4)`/`post` 循环。
- **`cellResc SetSrc` 参数是垃圾**：`offset=0x2 pitch=11797136` / `offset=0xFEFFFA0 pitch=1`，
  `fmt` 逐次递增（197112 → 278236 …）。看起来是把栈上不相关内存当成 `CellRescSrc` 读。
  **待查**：`ps3recomp/libs/` 里 cellResc 的实现与 `CellRescSrc` 字段布局。

### 待验证的猜想

- [待证] `cellResc` 的 `SetDsts`/`SetSrc` 读的 guest 结构体偏移错位，导致 display buffer 数为 0，
  进而 `draws: 0`、画面不刷新。先修 cellResc 再看 RSX。
- [待证] 游戏可能停在「Now Loading」：4 顶点 quad 是 loading 圈/进度条；
  需要确认它等待的是文件、SPU 任务还是 RSX flip 完成。
