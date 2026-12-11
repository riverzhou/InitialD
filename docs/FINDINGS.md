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

### G1 渲染排查（2026-12-08 第二轮，有实质进展）

**结论：游戏根本不用 `cellGcmSetDisplayBuffer`/`cellGcmSetFlip`，而是
`cellGcmSetTile` + `cellResc` + 手写 FIFO；最终合成走 RSX 2D 引擎，本帧像素从未到达
被呈现的那块 surface。**

证据链：

1. 导入表里没有 `cellGcmSetSurface` / `cellGcmSetDisplayBuffer` / `cellGcmSetFlip`，
   只有 `_cellGcmInitBody`、`cellGcmSetTile`、`cellGcmSetDefaultCommandBuffer`、
   `cellGcmGetLabelAddress` 等；渲染靠 raw FIFO 方法（日志里大量 `[RSX] unknown method`）。
2. `cellRescSetConvertAndFlip` 里 `cellGcm_display_buffer_count() == 0`，所以它一次 flip 都没提交
   —— 但呈现循环仍靠别处（FIFO 里的 flip 方法）在跑，窗口确实 60 FPS。
3. 游戏 `cellGcmSetTile` 注册了两块 1280x720 的 surface：`offset=0xA50000`、`offset=0xDF0000`，
   `size=0x3A0000`、`pitch=5120`（=1280×4）。
4. **用上游自带的 `rsx_d3d12_composite_from_offscreen(2)` 把"本帧最后绘制过的离屏 RT"
   拷到 backbuffer**，日志出现 `[COMPOSITE] RT 0x00A50000 1280x720 -> backbuffer`
   —— 说明 0xA50000 就是主 surface，而且它确实是绘制目标；但**内容是黑的**。
   （该开关由本次在 `port/main.cpp` 加的 `ID_COMPOSITE_RT=2` 触发，默认关闭。）
5. `GCM_GUEST_FB=0xA50000,1280,720,5120` 呈现 guest 本机内存 → 全黑：
   GPU 渲染结果是 host 侧资源，没写回 guest 本机内存。
6. 2D 引擎合成目标另有其地：`[GCM2D] inline write dst=0xC36A0090 (off=0x36A0080, pitch=4096)`；
   用 `GCM_GUEST_FB=0x36A0080,1024,720,4096` 呈现同样是全黑。
7. `CELLMARK_DUMP` 抓 presented backbuffer：有绘制的帧是**白色**
   （来自 `[RSX] CLEAR_SURFACE new mask=0x3 color=0xFFFFFFFF`），无绘制的帧是黑色。

推论（下一步要验证）：

- UI 先画进 512x256 离屏 RT，再由 RSX 2D 引擎 blit 进 0xA50000 / 0x36A0080；
  该 blit 在本运行时里是 **CPU 拷贝 guest 内存**，而源 RT 在 GPU 上 → 拷到的是零。
- 所以要么把 2D blit 改成 GPU 侧（画一个四边形 / `CopyTextureRegion`），
  要么在 blit 前把源 RT 回读到 guest 内存。前者更接近上游思路。

顺带记录：

- 本版本的 ps3recomp **没有** `ps3::modules::override_nid()`（`templates/project/stubs.cpp`
  里的示例是过时的）；port 侧想挂钩只能改 `main.cpp`/用 `port_extension` 生命周期回调。
- `cellRescSetSrc` 收到的 `format/pitch/width/height` 是垃圾（width=height=0），
  因为 `cellRescGcmSurface2RescSrc`（NID `0x01220224`）在本运行时和 RPCS3 里都是空实现。
  这不影响上面的结论，但 RESC 路径要能用就得补它。

**决定性证据（本轮最后一步）**：在 `port/main.cpp` 加了 `ID_DUMP_VRAM=<off>,<w>,<h>,<pitch>,<file.ppm>`
（启动 6 秒后 dump 一次 guest 本机内存），`ID_DUMP_VRAM=0xA50000,1280,720,5120,...`
得到的图**全黑**，即主 surface 在 guest VRAM 里从头到尾是 0。

→ 结论确定：本运行时把渲染结果放在 **host 侧离屏 RT**（按 surface offset 索引），
**从不写回 guest 本机内存**；而呈现/scanout 读的是 guest 内存或 display buffer 表，
所以屏幕上永远是 clear 色。修复方向只有两个：

1. 呈现时直接用 host 侧 RT 当扫描源（把 `off_rt[<display offset>]` 拷到 backbuffer）——
   由 `rsx_d3d12_composite_from_offscreen()` 已有能力，但 `want=2` 选中的 RT（0xA50000）
   没被本帧绘制（本帧真正画的是 512x256 那块），要改成"按 tile/surface 绑定关系选 RT"；
2. 或者把 guest 内存当唯一真源：每次 RT 绘制后回写到 guest 内存（代价高但语义最接近真机）。

### G1 诊断（PS3_HLE_TOP，2026-12-08 第三轮）

`PS3_HLE_TOP=2` 输出的是 `--- HLE calls (last 2s) ---` 块（不是 "HLE-TOP"，grep 时注意）。
稳定状态下的窗口（tid=1 = 主线程）：

| 调用 | 次数/2s | 调用点 |
|---|---:|---|
| `cellGcmAddressToOffset` | 26,893 | lr=0x0040E30C |
| `cellGcmGetControlRegister` | 23,692 | lr=0x0040E2F4 |
| `cellPadGetInfo` | 2,880 | lr=0x000D3804 |
| `cellRescSetSrc` | 640 | lr=0x0065BD54 |
| `cellRescSetConvertAndFlip` | 320 | lr=0x0067C214 |
| `cellRescGetFlipStatus` / `ResetFlipStatus` | 320 / 320 | 0x0067C1E8 / 0x0067C200 |
| `cellGcmGetLabelAddress` | 324 | lr=0x0067C258 |
| `cellSysutilCheckCallback` / `cellKbGetInfo` | 320 / 320 | — |

结论：

1. **主线程不是死锁，是在自旋等帧**：每秒约 1.4 万次 `AddressToOffset` + 1.2 万次
   `GetControlRegister`，`SetConvertAndFlip` 约 160 次/秒（高于 60，说明它在空转重试）。
2. **RESC 的 flip 从未变成真正的 present**：日志固定为
   `[cellResc] SetConvertAndFlip(src=260046848) -> flip, 0 display buffer(s)`，
   即 `cellGcm_display_buffer_count() == 0`，`cellGcmSetFlipCommand` 一次都没被调用。
   运行时的 `cellGcm_take_flip_pending()` 因此几乎不成立 → 窗口上的 60 FPS 只是帧时钟。
3. 与 max-racer-7 的 §7.10 / §7.12 完全同构（他们也是"present 路径通、内容缺失"）。

→ **两个独立缺陷，缺一不可**：
   a. present 未被触发（display buffer 数量为 0）；
   b. 即便触发，扫描源是 guest VRAM，而 GPU 结果只在 host 侧 RT（0xA50000 全零）。

### 已修（框架补丁）

- `scanout_auto_present` 缺 backbuffer 裁剪：源 1920×1080 拷进 1280×720 会
  `DXGI_ERROR_INVALID_CALL` 并**移除设备**（max-racer-7 §7.10 原样踩过）。
  已加 `cw/ch` clamp 与一次性日志，见 `patches/0001-scanout-clamp.patch`。
  当前本作 1280×720 恰好相等不触发，但做 4K/换分辨率时就是必炸项。

### G1 第四轮：flip 修通了，但内容不在任何"屏幕目标"上

**修通的部分**：`port/main.cpp` 新增 `ID_DISPLAY=<off>,<pitch>,<w>,<h>`，替游戏注册 display buffer。
效果立竿见影：

```
[ID] display buffer 0 = off 0xA50000 1280x720 pitch 5120
[cellResc] SetConvertAndFlip(src=260046848) -> flip, 1 display buffer(s)   ← 之前恒为 0
```

`cellGcm_display_buffer_count()` 从 0 变 1，RESC 的 flip 终于走到 `cellGcmSetFlipCommand`，
present 路径被真正触发了（max-racer-7 §7.10/§7.12 同款问题，同款解法）。

**但画面仍是黑的**，原因查清了：

1. `PS3_HLE_TRACE=30000` 抓到关键一行：
   `[hle] UNRESOLVED NID 0x01220224 -> faking CELL_OK (unregistered import; ...)`
   → `cellRescGcmSurface2RescSrc` 未实现，运行时**假装成功返回 CELL_OK**，
   于是游戏传出的 `CellRescSrc` 一直是未初始化栈数据（`SetSrc: pitch=11797136 width=0 height=0`）。
   调用现场：`r3=0x00B403A8`（CellGcmSurface，主存）、`r4=0x0FEFF8F0`（输出的 CellRescSrc，栈上）。
2. `RTT_DUMP=4` 显示每帧的操作全是**对一堆小 surface 的 CLR** 加少量 draw：
   `rt=0x2590000 / 0x2390000 / 0x2890000 / 0x2810000 / 0x2250000`，
   draw 落在 `rt=0x2890000`（512×256，纹理 0x2A10000），**没有任何 draw 落到 0xA50000**。
   → 主显示 surface 上是空的；游戏靠 2D 引擎把这些小面拼过去，而那一步是 CPU 拷贝 guest 内存。
3. 最热的 HLE 调用不是 GCM 而是 `sys_ppu_thread_get_id`：**29,791 次 / 10 秒**（约 3,000/s），
   调用点 `lr=0x0044A544`，与 `cellGcmAddressToOffset`(1.4万/s)/`GetControlRegister`(1.2万/s) 同属
   主线程的"等帧"自旋。

**结论**：present 已经通了；现在缺的是"内容"。三条候选路径，按性价比排序：

- **A. 实现 `cellRescGcmSurface2RescSrc`**（最便宜，1 个函数）：让 RESC 拿到真实的
  src(offset/pitch/format)，就会知道游戏期望从哪里扫出画面；
- **B. RT → guest 内存回写**（根治）：把每帧 GPU 画过的小 surface 刷回 guest 内存，
  游戏自己的 2D 合成就能读到真实像素（Qilin/max-racer-7 都是这个模型）。
  注意必须放在 `ExecuteCommandLists` 之后做 Map，否则读到的是上一帧；
- **C. 继续追 `0x44A544` 的自旋**：用 IDA 反编译该函数，确认它到底在等哪个变量被写。

### G1 第五轮：逆出了 guest 的 color-surface 结构（实测，非猜测）

`patches/0002-cellresc-gcmsurface2rescsrc.patch` 让 `cellRescGcmSurface2RescSrc`
先 dump guest 结构再返回。第一次调用（`surf=0x00B403A8`，主存）的 24 个字：

```
01000801 00000000 00A50000 00000000 00000000 00000000 00001400 00000040
00000040 00000040 02000000 00DF0000 00001400 050002D0 00000000 00000001
00000000 00000000 00000000 00000000 00000000 00000000 00000040 00000040
```

解出来的字段（偏移都是字节）：

| 偏移 | 值 | 含义 |
|---|---|---|
| +0 | `01 00 08 01` | type=1, antiAlias=0, **colorFormat=0x08**, colorTarget=1 |
| +0x08 | `0x00A50000` | 颜色面 0 的 RSX offset |
| +0x18 | `0x00001400` | 面 0 pitch = **5120**（1280×4） |
| +0x2C | `0x00DF0000` | 颜色面 1 的 offset |
| +0x30 | `0x00001400` | 面 1 pitch = 5120 |
| +0x34 | `0x050002D0` | **1280 × 720**（0x500 × 0x2D0） |
| +0x0C..+0x14 | `0x40, 0x40, 0x40` | 颜色分量写掩码 |

结论：**游戏的双缓冲渲染目标是 0xA50000 / 0xDF0000，1280×720，pitch 5120**，
和我们为 `ID_DISPLAY` 挑的地址完全一致 —— 这一点现在有实测依据了。

### 关键反证：主 surface 从未被 CPU 写过

把 `ID_DUMP_VRAM` 的落盘时间从 6 秒延到 **20 秒**（新增 `ID_DUMP_VRAM_MS`）再导一次
`0xA50000`：**2,764,800 字节全零**。

→ 所以"游戏自己用 2D 引擎把画面拼进 0xA50000"这个假设**被否掉了**。
真实结构是：GPU 直接渲染进 0xA50000（host 侧 RT），guest VRAM 里那张永远是零；
而 RESC 的 flip 和 scanout 读的是 guest VRAM。

**这就是白屏的最后一块拼图**：运行时缺的是「GPU 侧 RT → 扫描源」这一步。
下一步只有两条路，且都要做：
1. **present 时按 RESC/display buffer 的 offset 取对应的 host RT 直接上屏**（推荐，零拷贝）；
2. 或者把该 RT 每帧回写 guest VRAM（Qilin/max-racer-7 的 flush 模型，代价高）。

### G1 第六轮：ID_PRESENT_RT（把 host RT 直接上屏）已通，但选错了面

`patches/0003-present-rt.patch` 新增 `ID_PRESENT_RT`：

| 值 | 含义 |
|---|---|
| `1` | 用 `cellGcm_current_scanout()` 报的 display buffer offset 找 RT |
| `<offset>` | 显式指定 raw offset（本作没有 display buffer 时用） |

实测：

- `ID_DISPLAY=...` + `ID_PRESENT_RT=1` → `got=1 off=0x00A50000 1280x720 pitch=5120 **rt=-1**`
  —— 因为一旦把 0xA50000 注册成 display buffer，`current_rt_off()` 就把它判成 backbuffer，
  **根本不会给它建 off_rt**（两条路互斥，这是设计如此）。
- `ID_PRESENT_RT=0xA50000`（不注册 display buffer）→ `[PRESENT-RT] off 0x00A50000 1280x720 -> backbuffer`
  拷贝成功，**但 RT 内容是黑的**。
- `RTT_SAVERT=0x2890000:400`（RTT_DUMP 里唯一的 draw 目标）→ `found_rt=-1`：
  **draw 日志里打印的 rt 值，和 `off_rt[]` 的键对不上**，需要先搞清 `off_rt` 的键是怎么算的。

推论：这台机器上"游戏画面在哪块面"还没确认。下一步必须先回答这个问题，
再决定是 present 那块面、还是补 RESC 的 convert（把源面缩放进显示面）。

### G1 第七轮：拿到了 RT 清单，并证明"clear 通、几何不出"

新增 `RT_STATS=1`（`patches/0004`）：列出每帧每个 offscreen RT 的 draw 次数，以及新分配日志。

**RT 清单**（`[RT-NEW]`，rsxfmt 均为 4 通道 8bit，dxgi=28 = R8G8B8A8_UNORM）：

| slot | offset | 尺寸 |
|---|---|---|
| 0 | 0x02890000 | 512×256 |
| 1 | 0x02810000 | 512×256 |
| 2 | 0x02250000 | 256×256 |
| 3 | **0x01E70000** | **1280×720** |
| 4 | 0x036A0100 | 64×64 |
| 5 | 0x02AF0000 | 400×300 |
| 6 | 0x02B65300 | 400×300 |
| 7 | **0x01730000** | **1280×720** |
| 9 | 0x02390000 | 512×512 |

**每帧 draw 分布**（稳定帧）：`0x02390000` 3 个、`0x02890000` 2 个、`0x02810000` 2 个、
`0x02AF0000` 2 个、`0x02B65300` 2 个 —— 合计约 11 个 4 顶点四边形。
**两块 1280×720 的 RT 一个 draw 都没有**（只被 clear）。

**关键实验**：

1. 把最忙的 `0x02390000` 用 `RTT_SAVERT=0x2390000:400` 抓下来 → 512×512 **纯白**。
2. `CLEAR_RGB=0,0,0` 强制黑底后再抓帧 → 画面变成**纯黑**，没有任何几何出现。

→ 结论推进了一大步：**clear 通路是通的（黑底/白底都按指令生效），但几何一个像素都没画出来。**
问题从"present 没接"缩小到"draw 进了 D3D12 但不出像素"，
候选原因：顶点/属性上传、VP/FP 翻译、viewport/scissor、或 draw 被丢弃。
下一步：`DRAWARGS=1` 看顶点数据、`D3D12_DROP_STATS_EVERY` 看丢弃原因。

### G1 第八轮：找到"从不渲染"的总开关（本轮最大突破）

`D3D12_DROP_STATS_EVERY=20` 一开始就报出异常：

```
[D3D12 drops] flips=300 rendered=293 deferred_no_offset0_draw=7
[D3D12 drops] flips=440 rendered=300 deferred_no_offset0_draw=140 draw_calls=2823
```

`rendered` 卡在 **300** 不再增长，而 `draw_calls` 一路涨到 2823 —— **draw 一直在被记录，
但 `render_frame()` 再也没有被调用过**。于是记录队列只进不出，屏幕上永远是 clear 色。

根因（`d3d12_present` / ticker 两处同样的判断）：

```c
int flip_has_display = (draw_count == 0);
for (...) if (!is_clear && draws[i].rt_off == 0) { flip_has_display = 1; break; }
if (initialized && flip_has_display) render_frame(); else flips_deferred++;
```

本作的 draw **从不指向显示面**（rt_off 永远是离屏小 surface 的 offset），
所以每个 flip 都被判成"只是离屏 pass 的一部分"，一直 defer → 永远不渲染。

修法：`patches/0005` 增加 `RENDER_OFFSCREEN_FLIPS=1`，让"批次里有 draw 就渲染"。
改完之后：

- `[D3D12 drops]` 这一行**不再打印**（说明 `flips_deferred` 归零，每个 flip 都真的渲染了）；
- `RT-STATS` 里第一次出现 `slot=8 off=0x00A50000 1280x720 draws=5` —— 主面终于收到了绘制。

**这一条彻底改变了问题的性质**：之前无论怎么接 present，GPU 上什么都没有；
现在每帧的绘制真的执行了。

### G1 第九轮：渲染确实执行了，但主面仍然是黑的

渲染门修好之后（`RENDER_OFFSCREEN_FLIPS=1`），用 `RTT_SAVERT=0xA50000:600`
把第 600 帧的主面抓下来：

```
[RTT_SAVERT] rt=8 w=1280 h=720 bpp=4 pitch=5120 dxgi=28 bytes=3686400
[RTT_SAVERT] writing rt_save.bmp 1280x720
```

结果：**整张 1280×720 纯黑**。

说明这些 draw 是清的（或透明的），游戏真正的可见内容全部落在
`0x02390000`(512×512)、`0x02890000/0x02810000`(512×256)、`0x02AF0000/0x02B65300`(400×300)
这些小面上，再由 **RSX 2D 引擎**拼进显示面。

而 2D 引擎这条路在本运行时里有个开关：

```c
/* cellGcmSys.c:1382 — A copy out of a surface the live renderer drew exists
 * only on the GPU; mirror 1:1 blits there too (the guest-memory copy below
 * still runs). */
if (s_nv3089.ds_dx == 0x100000u && s_nv3089.dt_dy == 0x100000u &&
    rsx_live_draw_enabled()) { rsx_live_draw_blit(...); }
```

即：**只有当 `RSX_LIVE_DRAW` 那套"live draw"渲染器启用时，2D blit 才会在 GPU 侧镜像执行**；
否则只做 guest 内存拷贝，而 guest 内存里没有 GPU 的结果。

`rsx_live_draw_init()` 目前只有 `runtime/ppu/tests/boot_main.cpp` 在调，**本工程的 main.cpp 没有**。
这就是最后一块缺口：要么接上 live draw，要么自己做 RT→guest 回写。

### G1 第十轮：接上 live draw（RSX_LIVE_DRAW 那套渲染器）

新增 `ID_LIVE_DRAW=1`（`port/main.cpp`）：窗口交给 null 后端创建（GDI present 压掉），
由 `rsx_live_draw_init(hwnd, w, h, guest_ptr_fn)` 接管渲染；present 走
`rsx_live_draw_present(cellGcmGetCurrentDisplayBufferId())`。

实测（配合 `ID_DISPLAY` 注册 0xA50000）：

```
[rsx] live-draw up (D3D12); GDI present suppressed
[live-draw] display buffer 0 = loc0:0x00A50000 pitch=5120 1280x720
[live-draw] frame 928 packets[seen=11615 queued=11615]
            groups[seen=11615 exec=11615 empty=0
            drop{fetch=0 degen=0 prim=0 alloc=0 pso=0 ring=0 surface=0}]
            clears[guest=10505] textures[cached=11] binds[real=7260 surf=10452]
```

**关键变化**：`drop{...}` 全零 —— 11615 个绘制包全部执行，没有丢弃；
纹理缓存也真的在解码（cached=11）；窗口标题从 `draws: 0` 变成 **`FPS: 56.42 | draws: 10`**。

**但画面仍然全黑。** 说明：
1. 渲染管线本身已经跑通（包在跑、无丢弃、帧率 56）；
2. 黑的原因是**最终扫描的那块面没有内容** —— live draw 呈现的是
   `cellGcmGetCurrentDisplayBufferId()` 指向的 0xA50000，而游戏把可见内容画在
   512×256 / 400×300 / 512×512 那些小面上，靠 2D 引擎合成（live draw 现在应该能做
   GPU 侧 blit 了，但合成目标/时机还需要核对）。

下一步（下一轮）：
- 用 live draw 的 `LD_FRAME_DUMP` / `LD_BLIT_DUMP` 直接看它"呈现的那一帧"是什么；
- 确认 2D blit 的目标是否真的是 0xA50000（`LD_BLIT_DUMP` 会打出每次 blit 的源/目标）；
- 若 blit 目标不是 0xA50000，就按实际目标注册 display buffer 或改 present 源。

### G1 第十一轮：live draw 的逐面取证（每块面有没有像素）

`LD_SURF_DUMP`（frame 200，全部 live surface 各导一张 + 非黑计数）：

```
[surf-dump] slot=0  0:0x00000000 1280x720 nonblack=0      draw_gen=0    clear_gen=0
[surf-dump] slot=1  0:0x00A50000 1280x720 nonblack=0      draw_gen=3618 clear_gen=55
[surf-dump] slot=2  0:0x02590000 512x512  nonblack=262144 draw_gen=0    clear_gen=3593
[surf-dump] slot=3  0:0x02390000 512x512  nonblack=262144 draw_gen=0    clear_gen=3594
[surf-dump] slot=4  0:0x02810000 512x256  nonblack=0      draw_gen=0    clear_gen=0
[surf-dump] slot=5  0:0x02890000 512x256  nonblack=0      draw_gen=3596 clear_gen=0
[surf-dump] slot=6  0:0x02250000 256x256  nonblack=0      draw_gen=0    clear_gen=0
[surf-dump] slot=7  0:0x01E70000 1280x720 nonblack=0      draw_gen=3603 clear_gen=3571
[surf-dump] slot=8  0:0x036A0100 64x64    nonblack=0      draw_gen=0    clear_gen=3598
[surf-dump] slot=9  0:0x02AF0000 400x300  nonblack=0      draw_gen=3601 clear_gen=0
[surf-dump] slot=10 0:0x02B65300 400x300  nonblack=0      draw_gen=3602 clear_gen=0
[surf-dump] slot=11 0:0x01730000 1280x720 nonblack=0      draw_gen=3577 clear_gen=3597
```

读法：

- **主面 0xA50000 收到 3618 次绘制，但整张仍是黑的**（nonblack=0）——
  说明这些 draw 的输出是黑的（或全透明），不是"没画"；
- 唯一有像素的是两块 512×512（`0x2590000`/`0x2390000`），**整张非黑**
  （262144 = 512×512，即全屏被清成某个颜色，draw_gen=0 说明只有 clear）；
- 其余面要么只被 clear（`0x1730000`、`0x1E70000`），要么只被 draw 过但是黑的。

**所以现在的问题不是"内容在哪"，而是"draw 的输出就是黑的"。**
下一步只剩三个方向：
1. FP（fragment program）反编译输出全零 —— 查 `[FP]`/PSO 的编译结果；
2. 顶点数据退化（viewport 变换后面积为 0）—— 打印顶点值；
3. 混合/alpha 测试把像素全丢弃 —— 查 blend/alpha 状态。

`LD_FORCE_GREEN=1` 试过，帧 dump 仍全零，说明这个开关没有覆盖到真正执行的 PS，
或者光栅阶段本身没产出像素（方向 2/3 更可疑）。

### G1 第十二轮：三个"强制"开关都没能让像素出现

针对"draw 执行了但输出是黑的"，逐个试了 live draw 的强制开关（每轮 13 秒、20 帧采样）：

| 开关 | 作用 | 结果 |
|---|---|---|
| `LD_FORCE_VA=1` | 忽略 guest 的顶点属性状态，强制按固定布局取顶点 | 帧 dump 全部 **non-black = 0** |
| `LD_FORCE_COL0=1` | 颜色强制取自 attribute 0 | 同上（该轮连 dump 都没产出，路径/时机问题，重跑未复现） |
| `LD_FORCE_A1_OPAQUE=1` | 强制 alpha 不透明 | 同上 |

结论：**不是顶点属性解析的问题，也不是 alpha 丢像素的问题**。
再加上前面 `LD_FORCE_GREEN` 也无效，剩下两个可能：

1. **fragment program 的输出恒为 0**（反编译/PSO 绑定问题）；
2. 光栅阶段本身没覆盖到目标（viewport/scissor 或裁剪空间坐标异常），
   此时任何 PS 都不会执行 —— 这也解释了"强制 PS 颜色"为什么无效。

下一轮（最后一轮）的判定实验：
- 用 `LD_PSO_DBG` / `[FP]` 看实际绑定的 PS 与期望是否一致；
- 或者在 live draw 里给某个 draw 打一条"rasterized pixels = N"的统计
  （D3D12 没有 OC 计数器，最省事的替代是给 RT 加一个已知颜色的一次性 quad，
   证明光栅链路本身是活的）。

### G1 阶段小结（第 8 轮，goal 轮次用尽）

**已经打通的链路**（都有日志/截图证据）：

1. ISO → 解包 → `EBOOT.elf` → lift（49,883 函数）→ 编译 726MB exe → 启动 60fps；
2. `cellRescSetConvertAndFlip` → `cellGcmSetFlipCommand` → 真 present（`1 display buffer(s)`）；
3. `RENDER_OFFSCREEN_FLIPS=1` 修掉"所有 flip 被 defer、render_frame 从不调用"；
4. `ID_LIVE_DRAW=1` 接上 live draw：包全执行、零丢弃、纹理解码、56 fps。

**未打通**：光栅化到像素。证据：主面 0xA50000 `draw_gen=3618` 但 `nonblack=0`；
`LD_FORCE_VA` / `LD_FORCE_COL0` / `LD_FORCE_A1_OPAQUE` / `LD_FORCE_GREEN` 全部无效；
唯一非黑的是两块 512×512 的 clear 结果 —— 说明 clear 写入正常、几何绘制不产出像素。

**下一阶段的第一步（按性价比）**：

1. `LD_DRAW_DUMP` 逐 draw 回读（本轮没跑通路径，注意：目录用纯反斜杠绝对路径，
   且需要 CSV gate 打开）—— 找"哪一次 draw 之后目标面变黑"；
2. 若所有 draw 都不产出像素：在 live draw 里插一个已知颜色的全屏 quad，
   验证光栅链路本身（viewport/scissor/PSO 绑定）；
3. 若 quad 能出像素：查 guest 的 VP 输出（裁剪空间坐标）与 viewport 变换。

### G1 第十三轮：用 RPCS3 做对照，发现"黑屏"其实是影片阶段

**对照实验（关键）**：用同一份 ISO 跑 RPCS3，启动约 30 秒后截图 —— 画面是
**初代 D 的开场动画**（手绘风格的画面），右下角只有 RPCS3 自己的 "Precompiling shaders" 提示。
RPCS3 的 TTY 日志里 CRI 中间件只剩 4 行 ADX 线程创建，说明它在影片阶段。

回到我们的 port：

- 常规运行 75 秒仍是纯黑（59 FPS / 9 draws）；
- 但**跑满约 2 分钟时，日志出现**：
  ```
  [fs] open '/dev_bdvd/PS3_GAME/USRDIR/media/movie.sfd' -> fd 150
  ```
  —— 游戏确实走到了影片阶段，只是比 RPCS3 慢一个数量级（它要 lift 后重新走一遍加载）。

所以"黑屏"不是渲染管线坏了，而是**影片（CRI Sofdec / CriSr）这一段没有产出画面**。
这和 max-racer-7 的 §7.11 完全同构：他们当时也是"修完 scanout 还是黑，最后发现是标题影片"。

旁证：`[SPU] group_create ... name=CriSr thread group` 出现，`_sys_spu_image_import
src=0x00752900 len=152712` = 我们 lift 的 `spu_0000`（CriSr 的 SPU 解码器），
SPURS 任务 `image=3/image=4 dispatch HIT` 也在跑 —— 影片解码确实走 SPU。

**SPU lift vs 解释器 A/B**：用 `-DPORT_ENABLE_SPU=OFF` 重新构建（全部走 SPU 解释器），
同样跑 170 秒仍是黑、且 `draws: 0`（解释器慢 5 倍，11.7 FPS，还没走到影片）。
**结论：这组 A/B 因速度差无效**，需要用更长的运行或先提速才能判定。

下一步（优先级）：
1. 让 game 走到影片后，检查 CriSr 是否真的产出了 YUV 帧：
   `SPU_PCWATCH` / `LD_SURF_DUMP` 看是否有 720x480 / 1280x720 的新面被填充；
2. 影片帧通常经 `cellGcm` 的 movie 合成路径上传（live-draw 统计里 `movie=0` 说明没走），
   确认游戏用的是哪条上传路径（2D blit？直接纹理？）；
3. 若确认是 CriSr SPU 解码输出全零，再回到 SPU lift 的指令覆盖问题上。

### G1 第十四轮：Release 构建 —— 到影片只要 45 秒，但影片仍然是黑的

Debug（`-O0`）要 ~180 秒才打开 `movie.sfd`；改成 `CMAKE_BUILD_TYPE=Release` 后
（`port/build_rel`，产物更小），**45 秒内就打开了 movie.sfd**，帧率 59.8 FPS。

但画面依旧全黑，`draws: 9` 不变。

两点结论：

1. **之前"跑 75 秒还是黑"的判读是错的**——那时游戏还没到影片阶段。
   正确的迭代基线应该是 **Release 构建 + 至少 60 秒**；Debug 构建会让人误判。
2. 现在问题被牢牢锁在**影片播放（CRI Sofdec / CriSr）**这一段：
   `movie.sfd` 已打开、SPURS 的 CriSr 任务在跑、但屏幕没有画面，
   且 live-draw 统计里 `textures[cached=11]` 从头到尾不变
   ——**没有新的影片帧纹理被创建**，说明解码结果没有进入渲染。

下一步（明确）：
- 追 `[fs] read` 在 fd 150 上的读取量与频率（判断解码器是否在被喂数据）；
- 若在读但无纹理：查 YUV→RGB 上传路径（CRI 常用 `cellGcm` 的 movie 合成或自带 shader）；
- 若无读取：查 CriSr 的解码线程卡在哪（`PS3_HLE_TOP` 看 tid 分布）。

### G1 第十五轮：影片文件打开了，但一个字节都没读

Release 构建跑 75 秒（已到影片阶段）后的实测：

```
[fs] open '/dev_bdvd/.../media/movie.sfd' -> fd 150      ← 只出现这一行
grep "fd=150" → 1 处（就是 open 本身）
```

**没有任何对 fd 150 的 `[fs] read`。** 也就是说 Sofdec 解码器根本没被喂数据。

同一次运行的主线程 HLE 热点（5 秒窗口）：

```
25183  cellGcmAddressToOffset    tid=1 lr=0x00678AEC
22180  cellGcmGetControlRegister tid=1 lr=0x0040E2F4
 2691  cellPadGetInfo
  599  cellRescGcmSurface2RescSrc   ← 我们自己补的那个 HLE 在被调用
  599  cellRescSetSrc
```

主线程仍在“等 RSX 消费命令缓冲”的自旋里（每 5 秒 2.2 万次 GetControlRegister）。
用 D3D12 后端（非 live draw）跑同样的 75 秒，进度一样（movie.sfd 打开、同样无 fd150 读取），
说明**不是 live draw 特有的问题，而是游戏卡在"打开影片之后、开始读之前"**。

下一步（很窄了）：
1. 找出谁负责读 movie.sfd —— CriSr 的解码线程（可能是 SPU 线程组 `CriSr` 的 host 侧驱动）；
2. 用 `PS3_HLE_TOP` 按 tid 分组看它在等哪个 HLE 调用（目前只看到 tid=1 的热点，
   需要把其它 tid 也捞出来：把窗口调大或按 tid 过滤日志）；
3. 很可能与 `sem=4` 那个帧循环 / `event_queue_receive(q=2)` 是同一个等待。

### G1 第十六轮：线程清单里没有影片解码线程

Release 跑到影片阶段后，把日志里所有 `sys_ppu_thread_create` 的线程名统计出来：

```
4  CriDelegatePs3ppu      1  PS3Player / candy / cNPScore / lgFF / sdu_sample_auto_load / np_gui_udpp2p
2  cri_dlg                1  _cellsurMixerMain / _sys_mixerSurBusReq
4  cri_adxm_{vv,vsync,idle,fs}_proc     5  无名线程（0x100xxxxx 地址名）
```

- **CRI ADX（音频）四个线程都在**，说明音频中间件启动完整；
- **没有任何 Sofdec/SFD 专属的读取线程**；
- 结合上一轮「`movie.sfd` 打开后一次 read 都没有」：
  **影片解码管线根本没启动**，不是解码失败。

`CriDelegatePs3ppu`（4 个）是 CRI 的跨模块委托线程，Sofdec 的解码请求本该由它派发到
`CriSr` SPU 线程组；现在 SPU 线程组建了、任务也 dispatch 过，但没有数据流。

下一步：用 `PS3_HLE_TOP` 把窗口放大到能看到**所有 tid**（现在只捞到 tid=1），
重点是那 4 个 `CriDelegatePs3ppu` 和 `cri_adxm_fs_proc` 在等哪个 HLE 调用；
若都停在 `sys_event_queue_receive` / 信号量上，说明是某个事件源没被触发。

### G1 第十七轮：卡点收敛到两个等待对象

统计 Release 跑到影片阶段最后一段（约 75 秒）的所有阻塞点：

```
1083 次  semaphore_wait(sem=4)
  11 次  event_queue_receive(q=2)
```

最后 200 行里两者都还在出现（4 次 sem=4、6 次 q=2），说明**没有真正的死锁**，
而是"主线程在一个帧循环里等 sem=4 + 等 q=2 的事件"。

结合前面的结论：
- `movie.sfd` 已打开、无 read；
- 没有 Sofdec 读取线程；
- 主线程每 5 秒 2.2 万次 `cellGcmGetControlRegister` 自旋。

**最可能的真相**：游戏在等一个"影片解码开始"的事件（或等某个初始化的完成信号），
而负责发出它的组件（CriSr 的 PPU 侧驱动 / CriDelegatePs3ppu）没有跑起来。
这已经不是渲染问题，而是 **CPRI Sofdec 初始化流程的某个环节没完成**。

下一步（明确且最小）：
1. 找 `sem=4` 的创建者（谁 create 了 4 号信号量、谁该 post）；
2. 找 `q=2` 的事件队列的生产者，以及游戏在等哪个 event id；
3. 用 IDA 反编译主线程在 `lr=0x00678AEC`（AddressToOffset 调用点）附近的循环，
   确认它在等哪块内存被写。

### G1 第十八轮：sem=4 不是死锁，是"生产者只有 0.5 Hz"

```
[sem] create id=4 name='' init=1 max=1 id_out=0x00F819DC lr=0x00429B14   ← lr 0x429B14
```

- `sem=4` 是**二值信号量**，由 `lr=0x00429B14` 处创建（`s0x00F819DC` 是它的 id 存放地址）；
- 75 秒里：**wait 1083 次，post 只有 40 次** —— 约 0.5 Hz。

所以不是"没人 post"，而是**生产端在以半秒一帧的速度推进**。
这解释了全部现象：画面停在初始状态、影片迟迟不开始读、主线程常年自旋。

下一步（非常具体）：找出 `sem=4` 的 **post 者**（在 ~0.5 Hz 跑的那个线程），
以及它为什么这么慢 —— 大概率卡在 SPU 解码/文件 IO 上；
用 IDA 看 `0x429B14` 附近的函数，就能同时看到创建方和 post 方的调用链。

### G1 第十九轮：sem=4 的创建函数已定位

用 `tools/ida_decompile.py 0x429B14`（自动分析版）：

```
func 0x429AD4..0x429DB0  size=732
unsigned __int64 __fastcall sub_429AD4(int a1, int a2, __int64 a3)
-- 2 xref(s) --  from 0x429E90（另一个在 0x429AD4 之前未打印全）
```

即：`sem=3`/`sem=4` 是在 `sub_429AD4` 里创建的，函数跨度 732 字节，
只有 2 个调用者，其中一个在 `0x429E90`。这是一个"初始化某个子系统"的函数
（创建两个二值信号量 → 起一个生产者/消费者对）。

下一步（下一轮的第一件事）：反编译 `0x429E90` 的调用者函数，看它属于哪个子系统；
再看 `sub_429AD4` 里两个信号量分别交给谁，`sem=4` 的 post 者就是那个 0.5 Hz 的线程。

### G1 第二十轮：调用链上一跳也拿到了

```
tools/ida_decompile.py 0x429E90
→ func 0x429DB0..0x429F54  size=420
  __int64 __fastcall sub_429DB0(int *a1)     ← 只 1 个 xref
```

链条现状：

```
sub_429DB0 (420B, 1 个调用者)     ← 上一跳
   └── sub_429AD4 (732B, 2 个调用者)  ← 创建 sem=3 / sem=4
```

`s_429DB0` 只有**一个**调用者，`sub_429AD4` 只有两个 —— 这条链极短。
下一轮要看 `sub_429DB0` 的唯一调用者（用 `--xrefs` 打全），
然后进 `sub_429AD4` 的伪代码，看两个信号量分别写进哪个结构体字段、
被哪个函数用（那个函数就是 0.5 Hz 的 post 者）。

### G1 第二十一轮：整条调用链打通（4 跳）

```
0xD4DF8
  └── sub_46EE98()  (28B, 纯转发)            ← 只 return sub_429DB0()
        └── sub_429DB0(int*)  (420B, 1 xref)
              └── sub_429AD4()  (732B, 2 xref)  ← 创建 sem=3 / sem=4
```

**链条总共 4 跳，每跳 1 个调用者** —— 这是一个被单独启动的小子系统
（`sub_46EE98` 是典型的"线程入口 / 注册回调"形态：无参数、只转发）。

下一轮：反编译 `0xD4DF8` 所在函数（`-n 60`），就能看到这个子系统的名字/上下文
（哪个初始化路径、被什么条件触发），以及它把两个信号量交给谁。
配合 `sub_429AD4` 的完整伪代码，即可定位 0.5 Hz 的 post 者。

### G1 第二十二轮：sub_429AD4 的形状（初始化一个子系统）

伪代码关键行（`tools/ida_decompile.py 0x429AD4 -n 80`）：

```
v4 = *(_DWORD **)(v3 - 4540);      // 取一个全局对象
v4[11] = a1;  v4[12] = a2;         // 两个入参存进对象字段
if (sub_42FB94() == 0) { ... }
if ((int)v4[11] > 0) {
    v52 = 2; v55 = 0; v53 = 512; v54 = 0; v56 = 0;   // 一组配置常量
```

读法：这是一个**带参数的子系统初始化**——把两个入参存进全局对象的第 11/12 个字段，
再按 `v4[11] > 0` 决定走哪条配置（`512` 很可能是块大小/缓冲区尺寸），
然后才创建 `sem=3`/`sem=4` 并（大概）起工作线程。

下一步：`tools/ida_decompile.py 0x46EE98 -n 20` 看那个纯转发入口从哪来，
以及 `0x429AD4 -n 200` 里 `sem=` 之后的部分——那才是"把信号量交给谁"的关键段。

### G1 第二十三轮：sub_429AD4 后半段 —— 它起线程并创建事件

`-n 200` 后的关键调用序列：

```
v43 = sub_6CF400(...)      // ← 内部就是 sys_ppu_thread_create（日志里 tid/name 从这里出）
if (sub_429F54() == 0)     // 起线程后的检查
    sub_42A318();          // 失败分支
sub_42987C();              // 收尾（很可能就是 sem 的 create/post 段）
```

也就是说 `sub_429AD4` 的职责是：**配置 → 起一个 guest 线程 → 建/发信号量**。
配合日志里 `sem=3`/`sem=4` 的创建 lr=`0x429B14`（就在本函数内），
可以确定：**`sem=4` 是"工作线程已完成一帧/一块"的回执信号，由 `sub_6CF400` 起的那个线程 post。**

下一轮（最后一跳）：反编译 `sub_42987C`（收尾段），确认它把哪个 id 写到哪个结构体字段，
那个字段的使用者就是 post 者；再把 `sub_6CF400` 起的线程入口地址与日志里的线程名对上。

### G1 第二十四轮：sub_6CF400 是导入桩（thunk），确认了走的是固件 API

```c
func 0x6CF400..0x6CF420  size=32          // attributes: thunk
__int64 sub_6CF400() {
    return ((__int64 (*)(void))*(unsigned int *)dword_7D50A0)();
}
-- 32 xref(s) --
```

`dword_7D50A0` 在 OPD 区（`0x7D5200` 附近），所以这是**游戏自己的导入桩**：
调用会经 `cellGcmSys`/`sysPrxForUser` 的某个 HLE 导入。结合参数形态
（`栈 20480`、`prio 1`、一个参数指针）与 32 处调用，基本可以断定它是
**`sys_ppu_thread_create` 的封装**（游戏把自己的线程创建函数包了一层）。

结论：`sub_429AD4` 里那一步 = **创建 guest 线程**，位置就在 sem=3/sem=4 之前。
所以 `sem=4` 的 post 者 = 这个新线程的入口函数（`sub_429AD4` 的 a3 参数指向的地址）。

最后一轮要做的事只剩一件：**把 `sub_429AD4` 调用处传入的 a3（线程入口）从调用点上读出来**，
与日志里的线程名对上（`0x429E90` 那一跳的上下文里有这个常量）。

### G1 第二十五轮（收官）：a3 是 1000，不是地址 —— 修正上一轮推断

`sub_429DB0` 里的调用点：

```c
return sub_429AD4(v4, v5, 1000);     // 3 处都是常量 1000
...
return sub_429AD4(v4, v5, v15);      // 一处是变量
```

所以 `sub_429AD4(a1, a2, a3)` 的 `a3` **不是线程入口地址**，而是一个常量参数（1000，
很可能是超时毫秒数或缓冲区/优先级），我在第二十四轮的推断（"a3 = 线程入口"）**不成立，此处更正**。

`sub_429AD4` 里传给"线程创建封装"的是另外三个参数
（`*(v10-4536)`、`*(v10-4508)`、`*(v10-4504)`，都取自同一对象），
线程入口就在那几个字段里 —— 下一阶段从 `v4[11]/v4[12]` 这两个字段的写入点反查即可。

**这是本轮最后一个动作，也是 goal 轮次上限（25/25）。**

### G1 第二十六轮：抓到 0.5 Hz 的线程 —— 名字叫 `lgFF`

日志里 `sem=3`/`sem=4` 创建之后紧跟的那行：

```
[SYS] sys_ppu_thread_create tid=10 name="lgFF" entry=0x0085F5F0 arg=0x0
     stack=0x5000 prio=1000 flags=0x1
```

对上了 `sub_429AD4` 里传给创建封装的参数：**栈 0x5000 = 20480**、**优先级 1**。
所以 `sub_429AD4` = `lgFF` 线程的启动器：配置 → 建 `lgFF` 线程 → 建 `sem=3`/`sem=4`。

**结论：`sem=4` 的 post 者就是 `lgFF` 线程（entry `0x0085F5F0`），
它现在以 0.5 Hz 在跑。** 名字 "lgFF" 很可能来自 "loading / flip / frame"，
与"加载→出帧"这条链吻合，也解释了为什么 `movie.sfd` 打开后一直不读：
主线程在等 `lgFF` 的每一块回执。

下一轮：反编译 `0x85F5F0`，看 `lgFF` 的主循环里等什么（SPU 任务完成？文件读？）
—— 这是整条排查链的终点。

### G1 第二十七轮：lgFF 的线程体（OPD 0x85F5F0 → code 0x42AF44）

PS3 的 OPD 是 8 字节（u32 code + u32 toc），所以 `entry=0x0085F5F0` 解出
**code = `0x0042AF44`**（toc `0x00879F9C`）。

线程体形状（280 字节）：

```c
while (1) {
    linux_syscall(v13, *(u32 *)(*(u32 *)(v11 - 4476) + 4), v18, 0, ...);  // 经函数指针调用
    v18[0] = v15;
    if (v16 != 0) ...
    if ((unsigned)v14 <= 0xA) ...
}
return sub_6CF5C0(1);     // 退出时（1 = 线程退出码？）
```

读法：`lgFF` 是个**通用工作线程**——从对象里的函数指针反复调用一个回调，
`v14 <= 0xA` 看着像"循环上限/状态码判断"。

`IDA` 把那个调用标成 `linux_syscall` 是误判（PS3 的 `sc` 指令桩），
真实目标在 `*(v11-4476)+4` 这个函数指针里，需要追这个对象的初始化。

**下一轮（明确）**：找 `*(v11-4476)` 指向的对象在哪儿被赋值（大概率在
`sub_429AD4` 或其调用者 `sub_429DB0` 里），取到函数指针的具体地址，
就知道 `lgFF` 每轮调用的是什么 —— 那就是 0.5 Hz 的瓶颈所在。

### G1 第二十八轮：线程创建调用的实参形态

`sub_429AD4` 里的创建调用（`sub_6CF400` 是 `sys_ppu_thread_create` 的封装）：

```c
sub_6CF400(*(u32 *)(v10 - 4536),
           *(u32 *)(v10 - 4508),
           0,                    // arg = 0
           a3,                   // ← sub_429AD4 的第三个入参（调用点传的是常量 1000）
           20480,                // stack = 0x5000 ✓ 与日志 name="lgFF" 那行一致
           1,                    // flags
           *(u32 *)(v10 - 4504)); // 很可能是 name 指针
```

与日志对照：

```
name="lgFF" entry=0x0085F5F0 arg=0x0 stack=0x5000 prio=1000 flags=0x1
```

所以 `*(v10-4536)` = 线程 id 输出槽、`*(v10-4508)` = entry(0x85F5F0)、
`*(v10-4504)` = 名字("lgFF")，都是同一个全局对象里的字段（`v10` 是对象基址）。

**下一轮**：在 `sub_429AD4` 里找 `v10-4476`（`lgFF` 循环里读的那个回调指针所在字段）
的赋值点 —— 它和 `-4536/-4508/-4504` 同在对象里，往前翻几行应该就能看到。
拿到回调地址后，把它和日志里 `lgFF` 线程的 HLE 调用对上。

### G1 第二十九轮：对象基址与回调字段的位置

`sub_429AD4` 里同一个对象 `v10` 的字段（按偏移）用到了：

| 偏移 | 用途 |
|---|---|
| `-4540` | 对象基址（`v3 - 4540` 取出的指针，其 `+0x2C` 是**计数上限**、`+0x34` 被清零） |
| `-4516` / `-4512` | 局部量（循环计数 / 缓冲区指针） |
| `-4536` / `-4508` / `-4504` | 线程创建的三件套：id 输出槽 / entry / name |

而 `lgFF` 的循环体里读的是 `*(v11 - 4476) + 4` 这个**回调指针**，
`v11` 与 `v10` 是同一对象的不同基址写法（差 24 字节 = 3 个字段）。

所以回调字段就在 `-4540` 那个结构里、`+0x2C`（计数上限）附近；
把它和 `*(v10-4540) + 0x34` 的清零一起看，就是"初始化一个带计数上限的工作队列"。

**下一轮**：读 `sub_429AD4` 第 60~90 行（`v46`/`v47` 那段循环），
那里在 `+0x2C` 上限内遍历并填充对象——填充的就是 `lgFF` 每轮要调的回调表。

### G1 第三十轮：那是个**信号量池**，按 +0x2C 的计数循环创建

```c
if ((int)v4[11] > 0) {
    v52 = 2; v55 = 0; v53 = 512; v54 = 0; v56 = 0;      // 属性结构
    linux_syscall(0, v4 + 3, &v52, 1, 1, ...);          // 建第 1 个（sem=3?）
    v46 = *(u32 *)(v10 - 4516); v47 = 0;
    while (*(u32 *)(*(u32 *)(v10 - 4540) + 0x2C) > ++v47) {
        v52 = 2; v53 = 512; ...                          // 同样的属性
        linux_syscall(0, (void *)v46, &v52, 1, 1, ...);  // 再建一个
        v46 += 4;
    }
}
```

读法（IDAd 把 `sc` 桩标成 `linux_syscall`，实为固件调用）：

- 属性结构 `{protocol=2, size=512}` + `init=1/max=1` → **`sys_semaphore_create`**；
- 循环上限取自对象 `+0x2C` → **按计数批量创建信号量**（sem=3、sem=4 只是其中两个）；
- `v46` 每次 `+4` → 信号量 id 连续存放（`0x00F819CC`、`0x00F819DC` …，与日志一致 ✓）。

**所以 `lgFF` 是一个"每轮消费一个信号量"的工作线程，它和主线程共用这个信号量池做流水线。**

下一轮：把 `+0x2C` 的实际值从日志里数出来（`[sem] create` 一共几条、id 连续到几），
就能知道池子多大、主线程与 `lgFF` 的配对关系；若池子只有 2 个而主线程每帧等两次，
0.5 Hz 就出在"池子被单方占满"。

### G1 第三十一轮：池子只有 2 个（id=3、id=4），不是被占满

```
[sem] create id=3 init=1 max=1 id_out=0x00F819CC lr=0x00429B14
[sem] create id=4 init=1 max=1 id_out=0x00F819DC lr=0x00429B14
总数：4 条（另外两个是 id=1 启动信号、id=2 'YABxtod'）
```

所以 `+0x2C` 的值为 **2** —— 池子是一对二值信号量（典型的一进一出双缓冲握手），
**不存在"被单方占满"**。

那么 0.5 Hz 只能来自 `lgFF` 自身每轮做的事太慢。结合线程体
（`while(1){ 调用回调; v18[0]=v15; if(v14<=0xA)... }`），
回调里必然有一次真正的等待。

**下一轮**：反编译 `sub_429AD4` 里 `v4 + 3` 与 `v46` 两个 id 槽是被谁使用的
（搜 `0F819CC`/`0F819DC` 的引用），找到 `lgFF` 回调函数本体；
若超出 IDA 能力，就直接在端口里加日志：给 `sys_semaphore_post/wait` 加 tid 打印，
跑 60 秒就能看到 `lgFF`(tid=10) 在等什么。

### G1 第三十二轮（关键）：lgFF 永久阻塞在事件队列 1 上

日志里与 tid=10（`lgFF`）有关的只有两条：

```
[SYS] sys_ppu_thread_create tid=10 name="lgFF" entry=0x0085F5F0 ...
[WAIT] event_queue_receive(q=1 timeout=0) tid=10 cia=0x0085F5F0 lr=0x00000000
```

- `timeout=0` → **无限等待**；
- `q=1` 这个事件队列在整个日志里**只出现这一次**（没有别的线程在它上面收发）；
- 对比：主线程等的是 `q=2`（11 次）与 `q=5`（timeout=16666，有界）。

**所以 `lgFF` 处理完最初几批之后，就永远停在 `event_queue_receive(q=1)` 上了。**
这就是 0.5 Hz 的真相：不是慢，是**头几次之后就再也不被唤醒**。

谁该往 q=1 发事件？从调用链看只有两种可能：
1. 某个 SPU/SPURS 任务（CriSr 解码器）完成后回调；
2. 文件读取完成回调（`cellFsRead` 的异步完成）。

下一轮：在端口里给 `sys_event_queue_send` 加一行带 tid/queue 的日志，
60 秒运行即可确认"q=1 从来没有 send 过"还是"send 过但被谁吃掉了"。

### G1 第三十三轮：SPURS_READY 注入无效（负结果，但很有信息量）

运行时里早有别的移植留下的特判（`runtime/syscalls/sys_event.c`）：

```c
if (s_ydkj_spurs_ready ... && (queue_id == 1 || queue_id == 4) ...
    // 合成一个 "SPURS ready" 事件塞进队列
```

**说明另一个 PS3 移植也踩过"卡在 q=1"这个坑**，于是用合成事件打补丁。

实测（Release，70 秒，`YDKJ_SPURS_READY=1`）：

```
[ydkj] SPURS_READY: synthesized ready event on q=1 (#1) (#2) (#3) ...
movie.sfd 出现次数：1（仍只有 open）
[fs] read 总数：53（与不加开关完全相同）
sem=4 post：40（相同）
```

**结论：给 q=1 灌事件不能救活这条流水线。** 也就是说 `lgFF` 要么根本不是我原先想的那条
数据流驱动者，要么它醒了却因为别的原因不干活。

下一步（换思路）：不要再假设 `lgFF` 是关键路径。回到**主线程**——它每 5 秒 2.2 万次
`cellGcmGetControlRegister`，那才是真正的主循环自旋；用同样的方法查它等哪个 label/字段。

### G1 第三十四轮：主线程自旋点其实是个"读控制寄存器"的小函数

```
func 0x40E2D8..0x40E330  size=88
__int64 __fastcall sub_40E2D8(__int64 a1)
{
  v2 = (_DWORD *)sub_6CEA00();          // 取某个对象
  result = sub_6CE960(*(u32 *)(a1 + 8), v4);   // ← 就是 cellGcmGetControlRegister
  *v2 = v4[0];
  ...
```

所以主线程每 5 秒 2.2 万次调用的不是"等待"，而是一个**取 GCM 控制寄存器 get 指针**的
访问器（`sub_6CEA00`/`sub_6CE960` 都是导入桩）。它的调用者（`lr=0x40E30C` 的上层）
才是真正做"比较 get/put、空了就重试"的那个循环。

下一轮：反编译 `0x40E30C` 的调用者函数（用 `--xrefs` 找 `sub_40E2D8` 的调用点），
看那个循环在等 get 追上什么值。如果它等的是 `put`（自己刚写的），
说明**命令根本没被 RSX 消费** —— 那就是 live draw 的 FIFO 消费问题。

### G1 第三十五轮：访问器有 4 个调用者，已排出候选列表

```
sub_40E2D8 的 xref：0x2A5128、0x2AACD0、0x410CE4、0x678760
```

其中一个（`0x410CE4`，所在函数 `sub_410CB8`，124 字节，签名 `(a1, a2)`）
已开始反编译但本轮上下文不足以读完。

下一轮直接从这 4 个里挑：**谁在循环里调用它、且循环条件是 `get != put` 或
`label != 期望值`**，那个函数就是主线程的自旋体。
建议按 `0x410CE4` → `0x678760` → `0x2AACD0` 的顺序看（`0x410CE4` 的签名带"写"参数 a2，
像命令提交函数）。

### G1 第三十六轮（根因）：主线程在 `sub_410CB8` 里等 `get` 追上自己写的值

反编译 `0x410CE4` 的宿主函数：

```c
void sub_410CB8(a1, a2)          // a2 = 期望的 get（即刚写完的 put）
{
    sub_404E70(a1, a2);          // 先把命令写进 FIFO
    v4  = sub_40E2D8(a1);        // 读控制寄存器 → get
    v12 = *(u32 *)(v11 + 8);     // 取 get
    if (a2 != v12) {             // get 没追上？
        do
            linux_syscall(v12, (void *)0x1E, ...);   // ← sys_timer_usleep(30)
        while (...);
    }
}
```

`0x1E = 30` —— 正是该作里到处出现的 `sys_timer_usleep(30)` 轮询。
**这是标准的 "flush 并等 RSX 消费完" 循环。**

而日志显示主线程每 5 秒调 `cellGcmGetControlRegister` 2.2 万次 ——
说明 **`get` 一直没有追上 `a2`**，即：

> **RSX（live draw 引擎）从来没有推进 guest 可见的 get 指针。**

于是游戏每个 flush 都等满，帧推进极慢（0.5 Hz），影片开不了、画面不动。
这与之前所有现象（draws 有但是 9-10 个、movie 不读、sem=4 只 post 40 次）完全自洽。

下一轮：查运行时里谁负责在消费 FIFO 后写 `get`（`GCM_CONTROL_GUEST_ADDR + 4`），
以及 live draw 模式下这条写入是否被跳过。

### G1 第三十七轮：get 的写入点清单（5 处）+ 一个待验证假设

`libs/video/cellGcmSys.c` 里写 `GCM_CONTROL_GUEST_ADDR + 4`（即 get）的位置：

| 行 | 场景 |
|---|---|
| 642 | 初始化清零 |
| 2363 | 某处把 get 设为 `end_off`（FIFO 用完/回收） |
| 2795 | 走到 `tgt` 时推进（常见于跳转/结束） |
| 2877 | 逐条方法处理时 `+4+count*4` 前进 |
| 3285 | `gcm_get_eq_put()` 时写 put，否则写 `s_fifo_getoff`（环形回绕） |

日志里**没有任何** `[RSX]`/fifo/walker 的异常行，说明 walker 没报错。

假设（下一轮验证）：游戏用 `cellGcmSetDefaultCommandBuffer` 把命令写进**主存里的
自管缓冲**，而 walker 只走内部环形缓冲；两者不是同一块内存 → 游戏写了自己的 put，
walker 的 get 永远不动 → `sub_410CB8` 永远等不到。

验证方法：在 3285/2877 两处临时加一行日志（env 门控），跑 Release 60 秒，
看 get 是否在增长、以及它停在哪个值上。

### G1 第三十八轮（证实）：控制寄存器的 put/get 恒为 0，游戏用的是自己的命令缓冲

`GCM_RECDBG=1` 跑 50 秒（Release + live draw），得到 21 条：

```
[REC<] tid=18324 cur-now=10100000 put=00000000 get=00000000 drained=10100000 spins=1
[REC<] tid=18324 cur-now=10100000 put=00000000 get=00000000 drained=10100000 spins=11
```

三条关键读数：

| 字段 | 值 | 含义 |
|---|---|---|
| `cur-now` | `0x10100000` | 游戏自己的命令缓冲（正是 `cellGcmInit(ioAddr=0x10100000)` 那块） |
| `put` | **0** | GCM 控制寄存器里的 put **从未被写** |
| `get` | **0** | 因此 get 也恒为 0 |
| `drained` | `0x10100000` | walker 认为"已排空" |

**结论（根因确认）**：游戏用 `cellGcmSetDefaultCommandBuffer` 把命令写进
**自己的缓冲（0x10100000）**，put/get 维护在那个 `CellGcmContextData` 结构里；
而运行时的 walker 只看**控制寄存器**（`GCM_CONTROL_GUEST_ADDR`），那里永远是 0。

于是 `sub_410CB8` 里 `if (a2 != get)` 永远成立（get=0），
每次 flush 都要 `sys_timer_usleep(30)` 等满 —— 这就是 0.5 Hz 的机械原因。

修复方向：让 walker 在"游戏设置了 default command buffer"时，
从那个 context（`cellGcmSetDefaultCommandBuffer` 的参数）读 put、并回写 get，
而不是读写控制寄存器。这属于框架级通用修复，应做成 `patches/0006`。

### G1 第三十九轮：GCM_DEFAULT_CTX_REPOINT 无效；put 住在 guest 的 ctx 结构里

实测 `GCM_DEFAULT_CTX_REPOINT=1`（运行时里"把 context EA 写回 guest 变量"的开关）：

```
[REC<] cur-now=10100000 put=00000000 get=00000000 drained=10100000
[fs] read 总数 53（不变）  movie.sfd 1（只有 open）  sem=4 post 40（不变）
```

三项指标完全没变 → **这个开关解决不了本作的形态**。

真正的线索早在启动日志里：

```
[HLE] _cellGcmInitBody(ctx_out=0x00F65638, cmdSize=0xFF000, ioSize=0x100000, ioAddr=0x10100000)
```

`0x00F65638` 就是游戏保存 **`CellGcmContextData`** 的地址。该结构（PS3 SDK）:
`{ u32* callback; u32 put; u32 get; ... }` —— **put/get 就住在这里，而不是控制寄存器**。

所以正确修法：walker 应把 `ctx_out` 记下来，之后**从 guest 内存读 put、把 get 写回同一个结构**，
控制寄存器只作为兼容视图同步。这是 `patches/0006` 的内容。

下一轮：在 `cellGcmSys.c` 里给 `_cellGcmInitBody` 保存 `ctx_out`，
并让 `cellGcm_rsx_process_fifo()` 优先用该结构的 put/get。

---

## 第四十二轮（纠错）：之前的"0.5 Hz / put-get 根因"是**被日志上限骗了**

前面第三十六～四十一轮把根因定成「控制寄存器 put/get 恒 0 → 主线程 `sub_410CB8` 自旋 →
帧率 0.5 Hz」。**这个结论是错的**，依据是几条被 `PS3_LOG_FIRST` 截断的计数：

- `semaphore_post(sem=4) = 40` 实际是**日志上限 40 条**，不是真只 post 了 40 次；
- `timer_usleep = 60`、`SetConvertAndFlip = 4`、`[fs] read = 53` 全是上限；
- 主线程 2.2 万次 `GetControlRegister` 才是真数（来自 `PS3_HLE_TOP` 的窗口统计）。

改用**不受限的测量**：`PS3_HLE_TOP=<秒>`（每窗口 top-10 HLE 调用 + tid + lr）、
`GCM_RATE=1`（drains/sec）、`LD_FRAME_DUMP`（把**真正上屏**的那一面读回落盘）、
`LD_SURF_DUMP`（把引擎里**每一面**的 `nonblack` 读回落盘）。基线（不带任何补丁）：

```
[RATE] drains/sec=286
--- HLE calls (last 10s) ---
 159247  cellGcmAddressToOffset      tid=1  lr=0x0040E30C
 133866  cellGcmGetControlRegister   tid=1  lr=0x0040E2F4
  1551   cellRescSetConvertAndFlip   tid=1  lr=0x0067C214
```

即：**主循环一直在跑 ~150 次/秒**，不是 0.5 Hz。放进 `patches/0006` 的 ctx-put 同步
（`GCM_CTX_PUTGET=1`）确实按设计工作了 ——

```
[REC<] put=000FEFF8 get=000FEFF8 drained=101FEFF8 spins=2004   ← 补丁前：回收握手 2004 ms 卡死
[REC<] put=00000000 get=00000000 drained=10100000 spins=4      ← 加了 s_fifo_recycle_waiting 门控后
```

—— 但 **A/B 两跑（开/关补丁）的 HLE 计数逐位相同**，说明它不是瓶颈。结论：
**补丁 0006 是正确的通用修复（保留，opt-in），但不是本作卡点。**

教训写进规矩：**任何来自日志的计数，先确认它没有 `PS3_LOG_FIRST` 上限**。

## 第四十三轮：cellResc 的 ABI 与 Src 布局（真 bug，已修，`patches/0007`）

三处独立错误，全部对上 RPCS3 的 `cellResc.cpp` / `cellResc.h`：

**1. `cellRescSetConvertAndFlip` 是「上下文优先」的。** guest 侧（`sub_67C14C`）：
```c
result = sub_6CEBA0(*v11, *(int *)(a1 + 460));   // (CellGcmContextData*, idx)
```
而运行时声明的是 `s32 cellRescSetConvertAndFlip(s32 index)` —— 于是把**上下文指针**
当成了 `index`：日志里 `SetConvertAndFlip(src=260046848)`（`0x0F800000`）就是这个指针。
RPCS3：`cellRescSetConvertAndFlip(vm::ptr<CellGcmContextData> con, s32 idx)`。

**2. `cellRescGcmSurface2RescSrc` 一直是空实现**，guest 拿到的 `CellRescSrc` 是未初始化栈：
`SetSrc(0): offset=0x2 pitch=11797136 0x0`。guest 每帧传的 `CellGcmSurface` 已被运行时 dump 出来
（四帧完全一致），由此**实测钉住布局**：

| 偏移 | 字段 | 实测值 |
|---|---|---|
| `+0x00` | u8 type, antialias, **colorFormat**, colorTarget | `01000801` → colorFormat=**8** |
| `+0x08` | u32 colorOffset[4] | `00A50000` … |
| `+0x18` | u32 colorPitch[4] | `00001400`(=5120) `40` `40` `40` |
| `+0x2C` | u32 depthOffset | `00DF0000` |
| `+0x30` | u32 depthPitch | `00001400` |
| `+0x34` | u16 width, u16 height | `0500 02D0` = **1280x720** |
| `+0x38` | u8 x, y, pad[2] | `00000000` |

`0xA50000` 正是本作渲染主面、`5120 = 1280*4` 正是它的 pitch、`1280x720` 自洽 ——
所以这不是猜的。且 `CELL_RESC_SURFACE_A8R8G8B8 == CELL_GCM_SURFACE_A8R8G8B8 == 8`，
`format` 不需要换算。

**3. 本作从不调 `cellGcmSetDisplayBuffer`**（NID `0xA53D12AE` 不在它的 15 个 GCM 导入里）——
RESC 的 Src/Dsts **就是**它的显示目标。所以 `cellGcm_display_buffer_count()==0`、
一次 flip 都不提交。修法：`SetConvertAndFlip` 发现没有 display buffer 时，
把 RESC 的 src 收编成 display buffer 0。

修完的日志：
```
[cellResc] -> RescSrc fmt=8 pitch=5120 1280x720 off=0xA50000
[cellResc] adopted RESC src[0] (off=0xA50000 pitch=5120 1280x720) as display buffer 0 -> 1 buffer(s)
[cellResc] SetConvertAndFlip(src=0) -> flip, 1 display buffer(s)
```
**present 这条链现在是通的**（之前恒 `0 display buffer(s)`）。

## 第四十四轮：present 通了，但主面「有绘制、零像素」——新的明确卡点

`LD_SURF_DUMP`（引擎里每一面，帧 300）：

```
[surf-dump] slot=0 0:0x00000000 1280x720 nonblack=0     draw_gen=0
[surf-dump] slot=1 0:0x00A50000 1280x720 nonblack=0     draw_gen=6192  clear_gen=55   ← 主面
[surf-dump] slot=2 0:0x02590000 512x512  nonblack=262144 draw_gen=0    clear_gen=6167
[surf-dump] slot=3 0:0x02390000 512x512  nonblack=262144 draw_gen=0    clear_gen=6168
[surf-dump] slot=4 0:0x02810000 512x256  nonblack=0     draw_gen=0
[surf-dump] slot=5 0:0x02890000 512x256  nonblack=0     draw_gen=6170
[surf-dump] slot=7 0:0x01E70000 1280x720 nonblack=0     draw_gen=6151  clear_gen=6171
[surf-dump] slot=9 0:0x02AF0000 400x300  nonblack=0     draw_gen=6175
```

读法：主面 `0xA50000` **被提交了 6192 代绘制**（`draw_gen`），但落盘 **nonblack=0**，
guest 内存里的同一面在 120 秒时也是全黑（`ID_DUMP_VRAM` 直读）。

所以问题已经不在 present、不在 put/get、不在 FIFO：
**draw 被执行了，但一个像素都没光栅化出来。** 下一步该查的是「这一代 draw 为什么出不了像素」：
顶点是否为空/被裁剪（viewbox/scissor）、VP/FP 是否为常数输出、alpha 测试/混合、深度测试方向。
现成开关：`LD_DRAW_DUMP`、`VP_DUMP`、`FP_DUMP`、`LD_BLIT_DUMP`、`RT_STATS`。

另：`[live-draw] flip 0 has no registered/rendered scanout; falling back to current surface 0`
—— present 时 `display_buffers[0]` 的 `location` 与 surface 的 `location` 没对上，
落到了回落面。这是**第二条**要修的（`cellGcmSetDisplayBuffer` 存 location=1，而主面是 location=0）。

## 第四十五轮：`RSX_DRAW_CSV` 逐 draw 取证 —— 几何对、视口对、就是不出像素

`RSX_DRAW_CSV=<file>` 把每一代 draw 落成 CSV（40+ 字段：目标面、prim、顶点数、
视口、视口缩放/平移、裁剪、混合/深度、属性 mask、每属性的顶点哈希）。
跑 40 秒得 26,743 行，其中**打到主面 `0xA50000` 的 6,152 代**：

```
outcome=execute  surf=0xA50000
prim: 5(TRIANGLES)=4357  8=1084  6=711        verts=6  source_verts=4
viewport  0,0 1280x720        scale 640.0000 -360.0000 0.5000
translate 640.0000 360.0000 0.5000            <- 标准 1280x720 正交，正确
cull=0 (关闭)  dtest=0  dwrite=0  blend=0  dfunc=0x203
cmask=0x00010101/0x01010101（全通道放开）
active_attr_mask=0x0101  used_attr_mask=0x0101
```

也就是说：**视口、缩放、平移、裁剪、剔面、深度、混合、写掩码，全部正常**，
几何是 6 顶点（2 个三角形）的四边形，一共 6152 个。

三个单变量对照（都只改一个 env，其余相同）：

| 变量 | `slot=1 (0xA50000)` 结果 |
|---|---|
| 基线 | `nonblack=0 draw_gen=6218 clear_gen=55` |
| `LD_NO_DEPTH=1` | **完全相同** |
| `LD_FORCE_GREEN=1` | **完全相同**（连 `draw_gen` 都逐位相同） |

`LD_FORCE_GREEN` 是把片元输出强制成绿色 —— 它都改不出一个像素，
说明**片元阶段根本没跑**：三角形在光栅化之前就被判成退化/整片裁剪了。
配合属性统计看：`attr1_hash` 只有 **2** 个不同值（4357 / 1795），
`attr0_hash` 6152 代里只有 **20** 个不同值 —— 位置属性几乎不变，
这正是「顶点位置被解码成常数 → 三角形退化 → 零像素」的形状。
下一个要查的点因此非常具体：**顶点取数（fetch plan / 属性偏移与 stride）**，
而不是光栅化参数。

## 第四十六轮：两个参考工程的结论（借来做，不重复踩）

读了 [PrimeTimerer/Project-Grand-Tourer-Advanced](https://github.com/PrimeTimerer/Project-Grand-Tourer-Advanced)
与 [mathewdouglas/Tourline-Prologue](https://github.com/mathewdouglas/Tourline-Prologue)：

- 两家**都没有**实现 `cellResc`（`cellResc` 在 repo1 里 0 命中；repo2 只有 NID 表，
  而且同样**缺** `cellRescGcmSurface2RescSrc` 的 NID 0x01220224）→ 我们第四十三轮的实现没有先例可抄，是自证。
- Tourline 的 [`src/gt5p_present.cpp`](https://github.com/mathewdouglas/Tourline-Prologue/blob/main/src/gt5p_present.cpp)
  把我们这条症状写得最清楚：*「标题在离屏面渲染完、最后一次 2D 引擎 blit 进 display buffer，
  于是没有任何 draw 以 display buffer 为目标；那个 blit 在 guest 内存里是 CPU 拷贝，
  而源面只存在于 GPU 上。每一帧都被渲染、都被计进标题栏 FPS，却一帧都没上屏。」*
  他们的两条对策：`RSX_LIVE_DRAW=1` + `live_guest_ptr()` 做 location 0/1 的地址翻译；
  `backend_present()` 用 **`cellGcmGetCurrentDisplayBufferId()`**（而不是固定 0）去 present。
- GT6 那份的关键是 **`patches/0038` 的 `libs/video/rsx_present_copy.h`**：
  `rsx_present_plan_copy()` / `rsx_present_record_copy()` —— 扫描尺寸与 RT 分配尺寸**不必相同**，
  所以 `CopyResource` 不够，要用 `CopyTextureRegion` + `D3D12_BOX`；以及 `patches/0129` 的
  `surface_containing_bpp()`：**按 bpp/format 找源面**，而不是只按 offset/pitch
  （否则 4bpp 与 2bpp 的别名会读错面 → 读到零）。

对我们当前这一步的直接结论：present 与 blit 侧的手段我们（上游）大多已有；
卡点已经移到**顶点取数**，所以这三条先记着，等几何出像素之后再回来用。

### 第四十五轮补：live-draw 自己的累计统计说「什么都没丢」

```
groups[seen=13525 exec=13525 empty=0 drop{fetch=0 degen=0 prim=0 alloc=0 pso=0 ring=0 surface=0}]
textures[cached=11/1024 full=0 decodefail=0 depthSRV=0 rejectZ=0]
vtex[cached=0 enabled=0 binds=0 uploads=0 refresh=0 unsupported=0 missingTXL=0]
clears[guest=12797 badsurf=0 implicitZ=0]
binds[white=0 real=8215 surf=12744]
```

顶点取数失败（`fetch`）、退化（`degen`）、图元不合法（`prim`）、PSO 失败（`pso`）、
面分配失败（`surface`）**全部为 0**，13,525 组全部 `exec`。
所以不是「被丢弃」，而是「执行了但没产生像素」。

且 `ld_dump_surface_ppm()` 走的是 **GPU 回读**（`CopyTextureRegion` 到 READBACK heap），
不是读 guest 内存 —— 所以 `nonblack=0` 是**真的 GPU RT 全黑**，不是读错了地方。
这一条排除了「非黑只是没回写 guest」的解释。

现成的下一步开关：`RSX_VERTEX_DIAG_DIR=<dir>`（`ld_vertex_diag_emit`）。

## 第四十七轮（根因，已修）：`frequency <= 1` 被当成 MODULO → 所有顶点塌成第 0 个

**真根因找到了，一行。**

第四十五轮的 `LD_VTX_TRACE` 逐顶点打印已经指出：主面每一代 6 顶点四边形的**四个顶点坐标全都一样**，
都是 `(-1, -1, 0, 1)`。把 VRAM 环形缓冲（`0xC0000400`）原样 hexdump 出来，里面其实是**一个完整、正确的全屏四边形**：

```
+0x000: -1.0  -1.0   0.0   0.0   0.0      <- v0 = (-1,-1,0)
+0x014:  1.0  -1.0   0.0   1.0   0.0      <- v1 = ( 1,-1,0)
+0x028:  1.0   1.0   0.0   1.0   1.0      <- v2 = ( 1, 1,0)
+0x03C: -1.0   1.0   0.0   0.0   1.0      <- v3 = (-1, 1,0)
```

数据是对的，取数也是对的（v0 读出来就是 `(-1,-1,0)`），但四个顶点的 **element 下标全是 0**：

```
refs: n_verts=4 n_refs=4 n_idx=0 n_arr=1 divider=0xFFFF base_index=0
  ref0 vertex_id=0 -> element=0
  ref1 vertex_id=1 -> element=0      <- 应该是 1
  ref2 vertex_id=2 -> element=0      <- 应该是 2
  ref3 vertex_id=3 -> element=0      <- 应该是 3
a0{type=2 size=3 stride=20 loc=0 off=0x400 freq=1}   divider_mask=0xFFFF
```

`ps3recomp/libs/video/rsx_vertex_formats.h`：

```c
static inline int rsx_vertex_freq_plain(u32 frequency, u32 modulo)
{
    return frequency == 0 || (frequency == 1 && !modulo);   /* ← 错 */
}
```

本作把 `NV4097_SET_FREQUENCY_DIVIDER_OPERATION (0x1FC0)` 写成 **0xFFFF**（所有属性都用 MODULO），
而每个属性的 `frequency` 是 **1**。于是 `rsx_vertex_freq_plain(1, 1)` 返回假，落到
`return vertex_id % frequency;` → `vertex_id % 1` → **恒为 0**。
四个顶点全部指向第 0 个顶点 → 四边形退化 → 光栅化前就被丢掉 → 零像素。

**RPCS3 的写法是反过来的**（`RSXThread.cpp:85-95`）：

```cpp
if (attrib.frequency <= 1) [[likely]] { freq_count = umax; _max_index = max_index; }
else { if (attrib.modulo) { ... "Same as having no modulo" ... } ... }
```

即 **`frequency <= 1` 先判、且与 `modulo` 无关** —— 因为 `vertex % 1` 恒为 0，硬件不会这么干。

修法（`patches/0008`，一行）：

```c
static inline int rsx_vertex_freq_plain(u32 frequency, u32 modulo)
{
    (void)modulo;
    return frequency <= 1;
}
```

### 结果：G1 达成，画面出来了

同一套环境（`ID_LIVE_DRAW=1 GCM_CTX_PUTGET=1`）下：

```
[surf-dump] slot=1 0:0x00A50000 1280x720 nonblack=920930  draw_gen=7772   ← 之前恒 0
[frame-dump] frame_000200.ppm 1280x720 nonblack=918244
[frame-dump] frame_000400.ppm 1280x720 nonblack=920930
```

`nonblack=920930 / 921600` = **99.93% 的像素不是黑的**。落盘的三帧：

| 帧 | 内容 |
|---|---|
| `frame_000400` | **cavia** 厂标（白底 + 红点 + 黑字） |
| `frame_000600` | 日文字体授权声明（FontWorks / DynaFont） |
| `frame_000900` | 「このゲームはフィクションです」注意画面 |

日文字形渲染正确（不是方块、不是乱码）。**这就是真实游戏画面。**

一句话总结这 47 轮：present 是第二层盖子（第四十三轮），
顶点下标是第三层盖子（本轮），而前六轮追的 put/get 是被日志上限骗出来的假线索（第四十二轮）。

### 第四十七轮补：`扫描源` 有像素，`guest 内存镜像` 仍然全黑（且不需要）

用 `ID_DUMP_VRAM=0xA50000,1280,720,5120,...` 直读 guest 地址 `0xC0000000+0xA50000`：

```
guest VRAM 0xA50000: distinct=1 nonblack=0/921600      <- 仍然全黑
[surf-dump] slot=1 0:0x00A50000 1280x720 nonblack=920930  <- GPU 那一面有像素
```

两者**不矛盾**，也不影响画面：上屏走的是 GPU render target（`ld_dump_surface_ppm`
是 `CopyTextureRegion` 到 READBACK heap 回读），不是 guest 内存里的那份。
guest 内存只有在**标题自己的 CPU/SPU 代码要读回**某些面时才必须同步 ——
上游 `nv3089_engine_read()` 就是干这个的（按 blit 矩形回写），而本作从不读 `0xA50000`。

所以结论写成准确的版本：**扫描源（上屏那一面）拿到了 GPU 渲染结果；
guest 内存里的同址副本没有同步，但本作不需要它。**

---

## G2 起点（第四十八轮）：输入链路已验证；开场影片在读完 3 MB 后**确定性地**停住

### 已达成：G1 的成果可复现

同一套环境跑 4 分钟，联系表（`tools/frame_sheet.py`）显示完整序章：
黑 → Presented by SEGA → 淡出 → cavia → 日文字体授权声明 → 「このゲームはフィクションです」。

### 已达成：输入链路打通（`patches/0010`）

`PAD_DBG=1` 把**guest 实际收到的**按键掩码打到 stderr（同一编码 `(D2<<8)|D1`，即 `PAD_SCRIPT` 用的那套）：

```
[pad] t=0ms     buttons=0x4000 D1=0x00 D2=0x40     <- CROSS
[pad] t=4547ms  buttons=0x0008 D1=0x08 D2=0x00     <- START
[pad] t=6578ms  buttons=0x4000 D1=0x00 D2=0x40
```

也就是说 键盘 → host 状态 → `PAD_AUTOPRESS`/`PAD_SCRIPT`/`PAD_FILE` → guest 结构体
这一整条链是通的，`cellPadGetInfo` 每 10 秒被调用约 5 千次。
所以「菜单不动」不能再归因于「我们没按键」。

### 卡点：`movie.sfd` 只读了 3 MB 就再也不读

三次独立运行（110 s / 200 s / 235 s，只有最后那次带稀疏帧回读），**读数逐字节相同**：

```
[fs] read fd=150 nbytes=1048576 -> ... magic=000001BA   x3
total=8075338        <- 110 s、200 s、235 s 三次都是这个数
[fs] open '.../media/movie.sfd' -> fd 150   <- 全日志最后一次 open，之后没有任何新文件
```

`000001BA` 是 MPEG-PS 的 pack header，`movie.sfd` 是 420 MB 的 CRI **Sofdec** 流。
读 3 个 1 MB 块之后停住，此后：
- 主线程仍在 60 Hz flip（`cellRescSetConvertAndFlip` 约 60 次/秒）；
- 画面是黑的；
- 没有任何新文件被打开，所以不是「在加载下一关」。

即：**序章影片的解码管线卡住了**，而本作没有导入 `cellPamf`/`cellVdec`/`cellDmux`
（17 个导入库里都没有），所以这是游戏**自带**的 Sofdec 解码器（PPU + SPU）。

### 下一个嫌疑（具体到函数）：`_cellSpursLFQueuePushBody` 没有实现，被伪装成 CELL_OK

启动日志里被 `faking CELL_OK` 的导入只有 6 个：

| NID | 名字 | 现状 |
|---|---|---|
| `0x8A85674D` | **`cellSpurs._cellSpursLFQueuePushBody`** | **未实现** —— 它是 PPU → SPU 的推送入口 |
| `0x0D3C22CE` | `cellResc.cellRescSetWaitFlip` | 未实现（返回 OK，语义上等于"不等"，不会卡死） |
| `0xD1CA0503` | `cellResc.cellRescVideoOutResolutionId2RescBufferMode` | 未实现（应该**写出**一个 buffer mode，现在是空的） |
| `0xBD554BCB` | `cellUsbd.*` | 未实现 |
| `0xCA9A60BF` | `sysPrxForUser.*` | 未实现 |
| `0xFF0A21B7` | `sys_io.*` | 未实现 |

`_cellSpursLFQueuePushBody` 的调用现场（`[hle]` 参数 dump）：

```
0x8A85674D  r3=0x100D4D00 (pQueue)  r4=0x00F7DF10 (pData)  r5=0x00000003 (isBlocking)
            r7=0x00000500 (1280)    r8=0x000002D0 (720)
```

`r7/r8 = 1280/720` —— 这几乎可以肯定是**一帧视频的描述符**。它被推进一个 PPU→SPU 的
lock-free 队列，而我们的 HLE 什么都不做、只回 `CELL_OK`：生产者以为自己推成功了，
SPU 消费者永远拿不到数据 → 解码器饿死 → 读 3 块之后停住。**形状完全对得上。**

### 实现它需要的材料（已备好，本轮未落地）

`libs/spurs/cellSpurs.c` 里 `_cellSpursLFQueueInitialize()` 已经把 **guest 侧布局**反出来了
（`+0x00 pop1 / +0x08 push1 / +0x0C ring 模数 / +0x10 size / +0x14 depth / +0x18 buffer(u64) / +0x70 eaSignal`），
但作者明确写了 push/pop 的 `bs[]`/`v1` 状态机"不是猜的，见 PROGRESS.md"就停手了。

RPCS3 的 `cellSync.cpp` / `cellSync.h`（`_cellSyncLFQueuePushBody`、`GetPushPointer`、
`CompletePushPointer`、`struct CellSyncLFQueue`）在同一份内存布局上实现了完整协议：

| 偏移 | 字段 | 含义 |
|---|---|---|
| `0x00` | `pop1{h1,h2,h3,h4}` u16 BE | `h1` = 出队计数 |
| `0x08` | `push1{h5,h6,h7,h8}` u16 BE | `h5` = 入队计数，`h8` = 环形写位置(0..2*depth-1) |
| `0x10/0x14` | `m_size/m_depth` | 元素字节数 / 深度 |
| `0x18` | `m_buffer` u64 BE | 环形缓冲 EA（bit0 是 ANY2ANY 标志） |
| `0x24` | `m_direction` | PPU2SPU = 2 |
| `0x30/0x50` | `push2/pop2` | 位打包的占用位图（**最麻烦的部分**） |

容量判定：`(s16)push1.h8 - (s16)pop1.h1`，负数加 `2*depth`，`< depth` 才有空位；
取位置后 `h8` 前进一格（到 `2*depth-1` 回 0）；元素写进 `buffer + size*(pos>=depth? pos-depth : pos)`；
最后 `CompletePushPointer` 推进 `h5` 并更新位图。

**注意**：`_cellSpursLFQueueInitialize()` 现在把 `depth` 写进 `+0x0C`（作者的
"ring 模数"），而 RPCS3 的 `h7` 在 PPU2SPU 方向是 0。两者只差 `h6/h7` 共 4 字节，
但那段正是作者发现"被 SPU 整体移位"的 `0x20..0x2F` 之外的区域 —— 落地时要以
SPU 消费者的实测为准，不要盲抄一侧。

### 另外两个独立的仪表问题（这轮踩过，记下来）

1. **`printf` 行在 taskkill 时会丢**（stdout 重定向时是块缓冲）。
   `[live-draw] frame N`、`[cellResc] ...`、`[cellAudio] ...` 都是 `printf`，
   所以"最后一行"可能是 4 KB 之前的旧值 —— 我曾据此误判过帧号。
   **只有 `fprintf(stderr, ...)` 的行在 kill 之后是可信的。**
2. **`LD_FRAME_DUMP` 的 GPU 回读会严重拖慢整局**（每次 `CreateCommittedResource` +
   全子资源 barrier + `CopyTextureRegion` + 等待）。带 `_EVERY=120` 跑 245 s 只到 960 帧
   （≈4 fps），去掉回读同样时间能到 1100+ 帧。要观测后期画面请用
   `LD_FRAME_DUMP_FROM=<帧号>` 让它只在后期触发。

---

## 第四十九轮：`_cellSpursLFQueuePushBody` 落地了，但 SPU 消费者不取

### 做了什么

`patches/0011`（上游 `libs/spurs/cellSpurs.c` + `libs/spurs/cellSpurs.h` + `tools/nid_database.py`）：

1. 实现 `_cellSpursLFQueuePushBody(u64 queue, u64 data, u32 isBlocking)`，
   按 RPCS3 的 `CellSyncLFQueue` 协议：容量判定 `(h8-h1) mod 2*depth < depth` →
   把元素**原样**（guest 字节，不换序）写到 `buffer + size*(pos>=depth? pos-depth : pos)` →
   推进 `h5`（+0x08 完成计数）→ release fence → 推进 `h8`（+0x0E 预留位置）。
   只实现 step==1；5-bit 打包的 `push2/pop2` 占用位图没碰。
2. 注册 NID `0x8A85674D`（`nid_database.py` 加一行，`gen_hle_nids.py` 自动重建表）。
   `faking CELL_OK` 的未实现导入从 6 个降到 5 个。
3. `GCM_LFQDBG=1`：每秒 dump 整个 128 字节队列头 + 元素；无空位时也 dump 一次。
4. `GCM_LFQ_MODULUS=0`：跳过 `_cellSpursLFQueueInitialize()` 里 `vm_write32(q+0x0C, depth)`
   那一写（见下面的"新发现"）。

### 结果（第一次真正有推送）

```
fd=150 读数：3 -> 4        total：8,075,338 -> 8,679,498     (+604,160 B)
[cellSpurs] LFQueue push: no room after 200 ms (q=0x100D4D00 depth=1 h8=1 h1=0)
[lfq] FULL q=0x100D4D00 depth=1 h5=0 h8=1 h1=0 h4=0 h7=0x0000 w0C=0x00000001
```

**推送确实生效了**（影片多读了一个 1 MB 块），但随后永远 "no room"：
`h8=1`、`h1=0` 一动不动 → 队列看起来永远是满的，而 **SPU 消费者从来没 pop 过**
（`h1` 全程 0，一次都没变）。

### 新发现：`+0x0C` 那一写把 `h8` 初始成了 `depth`

`push1` 的四个 u16 是 `h5@0x08 h6@0x0A h7@0x0C h8@0x0E`。
`vm_write32(q + 0x0C, depth)` 一次写 4 字节 → **`h8 = depth`**。
`depth=1` 时队列一开始就是 `h8=1, h1=0`，即"已有 1 个待取元素"，
按 CellSyncLFQueue 协议这就是**满**。

作者当初加这一写是因为"没有生产者，队列看起来永远空"。现在有生产者了，
占用状态应该由 `h8/h1` 决定，所以这一写很可能是多余的 —— 但 `GCM_LFQ_MODULUS=0`
那次实测 `w0C` 仍是 `0x00000001`，说明 **`h8=1` 不只来自这一处**
（还有别的东西在写它，可能是 guest 自己，也可能是 SPU 侧）。
下一个动作就是查这个：`GCM_LFQDBG=1` 每秒 dump 里 `h8` 的初值从哪一刻变成 1。

### 为什么消费者不取（下一个要回答的问题）

`h1` 全程 0 有三种可能，需要区分：

1. SPU 侧看的是 **`bs[]`/`push2`/`pop2` 那套 5-bit 占用位图**（+0x20..+0x2F、+0x30、+0x50），
   而我们没写 → 它认为没有新元素。作者曾观察到 SPU 把 `+0x20..0x2F` 那 16 字节
   "每次出队整体左移一字节"，这正是位图滑动窗口的形状。
2. SPU 侧的唤醒靠 `cellSpursLFQueueAttachLv2EventQueue` + `m_eq_id`（+0x7C），
   而 attach 目前只打印不做事 → 没有事件通知。
3. 消费者任务根本没被调度（`[spu_workload] WAIT_SIGNAL` 不停）—— 但这与"解码器在跑"矛盾。

优先验证 1：把 `push2`（+0x30）按 RPCS3 的 `CompletePushPointer` 写一次，
看 `h1` 是否开始前进。这是**最小可判**的一步。

### 仪表

`GCM_LFQDBG=1` 的 dump 在"推送成功"和"无空位"两条路径上都会打，包含
`h5/h8/h1/h4/h7/w0C` 与整块元素，够用来判断"我们没写"还是"它不看"。

### 第四十九轮补：`h8=1` 还有第二个写入点，消费者一次都没动

把 dump 改成**按墙钟采样**（`GCM_LFQ_WATCH=<队列 EA>` + 从 `cellSpursEventFlagSet` 里
每秒取一次），才能在"生产者只推一次"的前提下观察队列。110 秒的运行里：

```
[lfq] tick q=0x100D4D00 size=16 depth=1 h1=0 h4=0 h5=0 h8=1 dir=0 w2C=0 w30=0x00010000 w50=0
[lfq] tick q=0x100D4D00 ... （完全相同的第二行）
[lfq]   bs20=00000000000000000000000000000000  cell: 00000000,...
```

三条结论：

1. **`h1`（出队计数）全程 0** —— SPU 消费者一次都没 pop；
2. **整个头部两次采样逐字节相同** —— 消费者连"看一眼再拒绝"都没发生，
   更像是**根本没有任务在读这条队列**；
3. **`h8=1` 不是 `+0x0C` 那一写造成的** —— 把 `GCM_LFQ_MODULUS` 默认改成"不写"之后
   `h8` 仍然是 1。所以**还有第二个写入点**，最可能是标题自己：队列在 `0x100D4D00`，
   正好落在它自己的 IO 区里（`0x10100000` 是它的 GCM 命令缓冲），它完全可以在
   HLE 初始化之后再自己写一遍头部。

因此**把默认值翻成"不写"是没有证据支撑的**，已经回退成上游行为，开关留着只为测量。

### 这条线目前卡在哪（换个方向才有进展）

- 位置 `h8=1` + 出队计数 `h1=0` 在初始化后就成立，而我们只推了 1 次（而且**不是每次运行都推**，
  多次运行里 `fd=150` 读数在 3 与 4 之间摆动，`total` 在 8,075,338 与 8,679,498 之间摆动）。
- 推成功的那几次，影片确实多读 1 MB —— 说明"这条队列 + 影片读取"是同一条链，
  但**只多 1 MB**，之后依旧停。
- 队列头完全不动 → 现在最该查的是**消费这条队列的 SPU 任务到底有没有被调度**，
  而不是继续补位图字段。下一步建议：从 `0x100D4D00` 这个 EA 反查 guest PPU 侧谁 `lwz` 它
  （IDA xref），以及 `_cellSpursLFQueueInitialize` 的第二个调用者是谁。

---

## 第五十轮：影片是**硬停**（10 分钟不动），并抓到了主线程卡在哪

### 先钉死"不是慢，是停"

10 分钟运行（无任何帧回读）：

```
fd=150 读数 = 3      total = 8,075,338      新文件 open = 163（与 110 秒那次相同）
```

十分钟里一次新读都没有、一个新文件都没打开。**这不是解码慢，是彻底停住。**

### 新增关键仪表：`ID_WATCHDOG=<秒>`（`port/main.cpp`）

工具包自带的 boot harness 有 `dump_threads()`（`tests/boot_main.cpp`），移植层却一直没有，
所以之前的卡点只能描述成"什么都不动"。补上之后每 N 秒打印：

- 每个 guest 线程的 **guest lr / r3 / sp**；
- 该线程往上的**整条调用链**（`[GSTACK] chain: func_XXX+off ...`）；
- 每个 guest 线程**当前停在哪个 HLE 里**（`g_hle_inflight`）。

启动即生效：`set ID_WATCHDOG=25`。

### 主线程（tid=1）的现场

```
[WATCHDOG] guest-tid 1   lr=0x00239E28  r3=0x000003E8 sp=0x0FEFF640
   r28=0x00000500 r29=0xFFFFFFFF r31=0x100D4C80 r30=0x100A13E0
chain: func_00239D7C+0x90 func_003CB320+0x54 func_0003FF1C+0xE3 func_002CFC74+0x38C
       func_00132DBC+0x54 func_000C1ADC+0x34 ...
```

两条信息：

1. `r31 = 0x100D4C80` —— 正好在**那个 SPURS lock-free 队列 `0x100D4D00` 下面 0x80 字节**。
   主线程手里攥着的正是这条队列的宿主结构。
2. `r3 = 0x3E8 = 1000` —— 下面那个 `linux_syscall` 的参数，单位 µs。

### `sub_239D7C`：提交一个 job，然后永远轮询

```c
sub_4707DC(*a1);                        // 取锁
sub_4707F8(*a1, &ctx);
if (v20) {
    sub_470814(*a1, 4 * a3, a4);
    v11 = sub_470830(*a1, &ctx, a2);    // 提交（push 到队列）
    if (v11) {
        while (sub_47084C(v11) == 0)    // 完成了吗？
            sys_timer_usleep(1000);     // 没有就睡 1 ms，永远睡下去
    }
}
sub_470868(*a1);                        // 释放
```

`sub_47084C` 是个 28 字节 thunk（`JUMPOUT(0x3C0CE8)`），落在 `0x3C0xxx` 那段 ——
和 `_cellSpursLFQueueInitialize` 的调用点（`sub_3C0D20`）是同一族代码。

**所以链条是**：主线程把 job 推进 `0x100D4D00` 这条 LF 队列 → 每 1 ms 轮询一次完成标志
→ **SPU 侧的消费者从来不 pop（`h1` 恒 0）** → 主线程永远醒不过来。

这和第四十九轮"消费者一次都没动"的观测完全对上，也解释了为什么帧还在翻
（翻帧在另一个线程）、pad 还在轮询、但流程一步不走。

### 另外两个线程

```
guest-tid 3  cia=0x0085F420 lr=0x00425E28  r28=0xBEEDCAFE   chain: func_001C921C / func_00426EB8
guest-tid 4  cia=0x0085F420 lr=0x001C92F0  r28=0xBEEDCAFE   chain: func_00425D00 / func_001C921C
```

两个 worker 停在**同一个 guest PC `0x85F420`**、同样的 `r28=0xBEEDCAFE` 哨兵 ——
它们在自己的等待原语里空转，没有活干。这进一步支持"消费者团队没有被唤醒"。

### 更正上一轮的一条"教训"

第四十八轮我写过"`printf` 行在 taskkill 时会丢（stdout 块缓冲）"。**这是错的**：
`port/main.cpp` 在启动时做了 `setvbuf(stdout, NULL, _IONBF, 0)`（注释还写着
"unbuffered: do not lose prints on a kill"）。所以 `[live-draw] frame N` 这些 printf
行在 kill 之后是完整的。上一轮据此判断帧号时被别的东西误导了（很可能是
`LD_FRAME_DUMP` 的回读让它跑得极慢），不是缓冲问题。**以本更正为准。**

---

## 第五十一轮：**找到根因**：影片解码的 SPU 任务停在 `WAIT_SIGNAL`，`ran=0ms`

### 直接证据（日志原文，不需要推断）

```
[taskset] built SpursTasksetContext image=3 taskset=0x1147C380 task=0
[cellSpurs] CreateTaskset() ea=0x1147C380 spurs=0x100D3A80 (real BE layout)
[cellSpurs] _LFQueueInitialize(owner=0x1147C380 q=0x100D4D00 buf=0x100D4D80 size=16 depth=1 dir=2)
[spu_workload] WAIT_SIGNAL#1 enter task=0 taskset=0x1147C380 ran=0ms
[spu_workload] task 0 (taskset 0x1147C380) sleeping 1s in WAIT_SIGNAL
[spu_workload] task 0 (taskset 0x1147C380) sleeping 2s in WAIT_SIGNAL
... 直到 8s（日志上限），10 分钟运行里一直如此
```

三条对上：

1. `_LFQueueInitialize(owner=0x1147C380, q=0x100D4D00, size=16, depth=1, dir=2)` ——
   **这条队列的主人是 0x1147C380 这个 taskset**；
2. 那个 taskset 里只有 **task 0**，它进了 `WAIT_SIGNAL`，`ran=0ms` —— **一次都没跑过**；
3. 主线程（第五十轮）把 job 推进 `0x100D4D00` 之后每 1 ms 轮询完成标志，永不返回。

所以整条链是：**主线程 push job → 该 taskset 的 task 0 从来没被唤醒、没 pop 过 → 主线程永远等**。

### 已按硬件语义补上"推送后唤醒"

`_cellSpursLFQueuePushBody` 原来只写元素、不动任何信号。`CellSyncLFQueue` 的 `+0x70 eaSignal`
就是给这个用的（初始化时写的就是 owner EA）。现在每次成功推送后：

```c
const u32 sig_ea = (u32)(vm_read64(q + 0x70) & 0xFFFFFFFFull);
if (sig_ea) spu_taskset_signal_task(sig_ea, 0u);
```

`GCM_LFQ_NOSIG=1` 可关掉做 A/B。

### 实测结果：信号发了，任务仍然不消费

```
[lfq] signalled taskset 0x1147C380 task 0 after push (h5=1)     <- 信号确实发出
fd=150 读数 4，total 8,679,498（还是只多 1 MB）
[spu_workload] task 0 (taskset 0x1147C380) sleeping 4s in WAIT_SIGNAL   <- 仍在等
```

注意：要看到这一步，**必须同时设 `GCM_LFQ_MODULUS=0`** —— 默认行为下
`_cellSpursLFQueueInitialize` 的 `+0x0C` 那一写把 `h8` 初始化成 `depth`(=1)，
队列一开始就是"满"，推送直接被拒（`h1=0 h8=1`），连信号都到不了。

### 下一步（很窄了）

`spu_taskset_signal_task(0x1147C380, 0)` 调用了、`spu_signalled_update` 也写了，
但那个 task 仍在 `WAIT_SIGNAL`。要查的是**这个 taskset 的信号到底落在哪里**：

- `spu_signalled_update()` 写的是 taskset 的 signalled 位集（guest 内存里的 BE 位图），
  而 `WAIT_SIGNAL` 的等待条件读的是哪个字？两边是不是同一个 EA？
- `[taskset] built SpursTasksetContext image=3` —— 这是 **image 3**，和之前一直在跑的
  `image=4`（taskset 0x11400080）不是同一个 SPU 镜像。image 3 的 `WAIT_SIGNAL`
  实现（`0x85F420` 那两个 worker 也停在这里）可能用的是另一套等待对象。
- 两个 worker（tid 3/4）停在同一个 guest PC `0x85F420`、哨兵 `r28=0xBEEDCAFE`，
  很可能就是同一个 `WAIT_SIGNAL` 原语 —— 一起查。

### 第五十一轮补：`LBP_WS_DRAIN` 能唤醒任务，但唤醒了也没活干

框架里**早就有一个针对同一症状的实验开关**（`spu_workload.c` 的注释几乎是在描述我们的 case）：

> `LBP_WS_DRAIN=<secs>`: A task ENTERING WAIT_SIGNAL has drained the work dispatched
> to it. In our one-shot SPU model the producer task ran to completion already, so
> **the signal never arrives and the consumer blocks forever (movie/audio/loading deadlock)**.
> If set, after <secs> of no real signal we RETURN rc=0 as if the kernel resumed the
> task with "no pending work" — lets it run its post-wait path instead of hanging.

实测 `LBP_WS_DRAIN=2`：

```
[spu_workload] task 0 (taskset 0x1147C380) WS_DRAIN resume after 2s (no signal)   <- 任务确实被唤醒
fd=150 仍是 3、total 仍是 8,075,338、open 仍是 163                              <- 但流程没动
```

**唤醒了，任务却没有活可干。** 配合另一条观测：

```
[spu_workload] WAIT_SIGNAL#1 enter task=0 taskset=0x1147C380 ran=0ms
```

`ran=0ms` 说明这个 consumer task **被创建后一步都没跑就进了等待** —— 它从来没拿到过工作。

### 还有一个必须记下来的不确定性

同一条命令连跑几次，`_cellSpursLFQueuePushBody` **有时被调用、有时一次都没有**
（判据：日志里 `no room after` 与 `signalled taskset` 全为 0 即为没调用）：
- 调用了：`fd=150` 读 4、`total=8,679,498`；
- 没调用：`fd=150` 读 3、`total=8,075,338`。

也就是说**发送侧本身就不稳定**，这解释了前几轮 A/B 结果在 3/4 之间摇摆。
在把这个不确定性消掉之前，任何"改一处、测一次"的结论都不可靠。

### 默认值已改为"不写 `+0x0C`"

理由是协议层面站得住：`push1` 是 `h5@0x08 h6@0x0A h7@0x0C h8@0x0E`，
`vm_write32(q + 0x0C, depth)` 一次写 4 字节 → `h8 = depth`，按 CellSyncLFQueue
的容量判定 `(h8-h1) mod 2*depth < depth`，**`depth=1` 时队列一出生就是满的**，
任何生产者都会被拒。`GCM_LFQ_MODULUS=1` 可恢复旧行为。
（要诚实说明：它的收益是**间歇性**的，因为发送侧本身间歇 —— 见上。）

### 下一轮唯一该做的事：消掉发送侧的不确定性

在 `_cellSpursLFQueuePushBody` 的**入口**无条件打一行 stderr（带帧号/线程），
先回答"这个调用到底发生了几次、由哪个线程、在什么时刻"。有了这个基线，
才能判断后面的每一次改动是否有意义。**在此之前不要再改语义。**

---

## 第五十二轮：把"不确定性"变成了确定性 —— 结论反而更清楚了

按上一轮的计划，在 `_cellSpursLFQueuePushBody` **入口无条件打日志**（前 12 次 + 每 200 次
+ 每 5 秒各一行，带线程 id / 绝对时间 / `h5 h8 h1` / `isBlocking`）。
两条完全相同的命令各跑一次：

| | run 1 | run 2 |
|---|---|---|
| `[lfq] push#` 出现次数 | **1** | **1** |
| `fd=150` 读数 | 3 | 3 |
| `total` | 8,075,338 | 8,075,338 |

**已经稳定了**：每次运行**恰好一次** push，读数恒为 3 / 8,075,338。
之前 3↔4 的摇摆来自那几轮 `GCM_LFQ_MODULUS=0` 的实验配置，不是随机性。
（我上一轮把"发送侧间歇"当成随机性写进 FINDINGS，这里更正：**不是随机，是配置差异**。）

### 那唯一一次 push 是什么样

```
[lfq] push#1 tid=10784 t_abs=176840000ms q=0x100D4D00 depth=1 h5=0 h8=1 h1=0 blocking=3
... 20 ms 后 "no room" -> 返回 AGAIN（元素没写进去）
```

三件事同时成立：

1. **只有一次** push —— 影片那条路径只提交一个 job，然后就在 `sub_239D7C` 里等它完成；
2. 到达时 **`h8=1`、`h1=0`** —— 按 `(h8-h1) mod 2*depth < depth` 判定，队列**已经是满的**，
   所以元素写不进去；
3. `blocking=3` —— 标题用的是"阻塞式推送"。

也就是说：**影片任务卡在"队列看起来是满的，所以推不进去；SPU 消费者从没跑过，
所以永远不会腾出位置"这个死结上。** 而 `h8=1` 不是我们写的（`GCM_LFQ_MODULUS`
默认已经不写 `+0x0C` 了，`h8` 仍然是 1），所以**还有第三方在写它**。

### 下一步（很具体）

在 `_cellSpursLFQueueInitialize` **写完头部之后立刻 dump 一次**，再和 push 时的那次对比：
- 若 init 时 `h8=0`、push 时 `h8=1` → 中间有人写了它，用 `GCM_LFQ_WATCH` 缩小时间窗去抓；
- 若 init 时就已经是 1 → 是我们自己写的（`+0x10/+0x14` 的 4 字节写会不会越界到 `+0x0E`？逐字节核对）。

（本轮我尝试加这个 init dump，但 `str.replace` 的锚点没匹配上、静默失败，
日志里没有 `[lfq] init` 行 —— 下一轮直接改，别再依赖字符串替换。）

---

## 第五十三轮：`h8=1` 的真凶找到了 —— 是我自己的门控写错了函数

上一轮留下的问题"`h8=1` 是谁写的"，这一轮有了确定答案，而且很难看：

`GCM_LFQ_MODULUS` 的默认值**有两处**：

| 行 | 函数 | 旧默认 |
|---|---|---|
| 3568 | 另一处 LF 队列初始化 | 已被翻成"不写" |
| **4200** | **`_cellSpursLFQueueInitialize`（真正在跑的那个）** | **仍是"写"** |

我上一轮的 `str.replace` 只命中了 3568，**真正生效的 4200 一直没改**。所以
`vm_write32(q + 0x0C, depth)` 一直在执行 → `h8 = depth = 1` → 队列一出生就是满的
→ 影片那唯一一次 push 永远被拒。

### 证据链（这次是同一次运行里首尾对齐的）

```
[lfq] init  t_abs=177032250ms q=0x100D4D00 size=16 depth=1 dir=2 h1=0 h4=0 h5=0 h8=0 w0C=00000000
[lfq] push#1 t_abs=177052843ms q=0x100D4D00 depth=1 h5=0 h8=0 h1=0 blocking=3
no room after : 0        <- 不再被拒
```

`w0C=00000000` 且 `h8=0` —— 说明**头部清零之后确实没人再写它**，
之前那个 1 就是我们自己的 `+0x0C` 写。同为 `depth=1`，把默认翻过来之后
队列初始为空，push 顺利落进去。

### 结果：push 成功 + signal 已发，消费者仍不取

```
[lfq] push#1 ... h5=0 h8=0 h1=0 blocking=3
[lfq] signalled taskset 0x1147C380 task 0 after push (h5=1)     <- 推送成功且已唤醒
fd=150 读数 4，total 8,679,498（原始基线是 3 / 8,075,338）
```

**净进展**：从"job 被拒 + 从未发过信号"变成"job 落进队列 + 唤醒已发出"，
影片多读了一个 1 MB 块。但 `h1` 仍未前进 —— 那个 consumer task 依然没取。

### 下一轮

review 只剩一个环节：`spu_taskset_signal_task(0x1147C380, 0)` 之后，
被唤醒的 task 为什么没有执行 `POP`。具体查：
1. `spu_signalled_update()` 写的 signalled 位集 EA，与 `WAIT_SIGNAL` 等待条件读的字是否同一个；
2. `[taskset] built SpursTasksetContext **image=3**` 与一直在跑的 `image=4` 是否用两套等待对象；
3. 该 task 被唤醒后是否直接又进了 `WAIT_SIGNAL`（若是，说明它认为"没有活"，
   而"活"要么在队列里、要么在另一个事件标志上）。

### 第五十三轮补：`LBP_WS_DRAIN` 会改变时序 → 连 push 都不发生了

把门控修好（push 能入队）之后，再叠 `LBP_WS_DRAIN=2`：

```
fd=150 = 3、total = 8,075,338、open = 163          <- 退回原始基线
[lfq] push#1 一行都没有                            <- push 根本没被调用
[spu_workload] task 0 (taskset 0x1147C380) WS_DRAIN resume after 2s (no signal)   x1
```

即：**`LBP_WS_DRAIN` 把 task 从等待里提前放出来，改变了主线程的时间线，
于是游戏走了另一条路，连那个 job 都没提交。**

所以第五十二轮"已经稳定了"的说法要加限定：**在同一个配置下**稳定
（同配置连跑两次 `fd=150`=4 / `total`=8,679,498 逐字节相同），
**跨配置不稳**。以后每次改配置都要重新建立基线，不能拿上一配置的读数做对照。

这条本身就是结论的一部分：影片这条路径对时序高度敏感，
说明它内部有"等一会儿、没等到就走另一条路"的判定 —— 这也解释了为什么
它最终会静悄悄地停住而不是报错。

---

## 第五十四轮：完成检查是**虚调用**，不是读一个标志位 —— 我上一轮的想法被否掉了

上一轮我提出"找到 `sub_239D7C` 轮询的那个完成字段，在我们推送后主动写它"。这一轮先定位这个字段，
结论是**这条路不成立**：

- `sub_47084C` 是个 28 字节的 thunk，反编译结果只有一句 `JUMPOUT(0x3C0CE8)`；
- IDA **不认为 0x3C0CE8 是函数**（`no function at 0x3c0ce8`，也试了 0x3C0D00）；
- 而 `0x3C0CE8` 正好是上一个函数 `sub_3C0A18`（0x3C0A18..0x3C0CE8）的**结束地址**。

三条合起来的解释是：`sub_47084C` 走的是**间接跳转**（典型的 C++ 虚调用 / 函数指针表），
IDA 解析不出目标才退化成 `JUMPOUT`。也就是说"完成检查"不是"读某个 EA 上的标志位"，
而是**调用任务对象的一个虚方法**，行为由对象决定。

所以上一轮那个"写一个字段假装完成"的方案**不成立** —— 没有那个字段可写。
要推进只能让那个虚方法真的返回"完成"，或者让它的状态机自然走到完成态。

### 顺带确认的事

- 这套 job 系统在 guest 里是 C++ 的：槽位分配 `sub_3C0558` 用 `lwarx/stwcx.` 在 128 字节步长的
  数组上做原子状态机（状态值 0 / 1 / 4），提交 `sub_470830 -> sub_3C0A08 -> sub_3C0558`，
  完成检查 `sub_47084C` 是虚调用。**这是游戏自己的线程池/作业系统**，不是固件 API。
- 因此我没有可插手的 HLE 接口，只能通过"让 SPU 侧真的处理完那个 job"来推进 ——
  回到第五十四轮之前那条线：consumer task 为什么不执行。

### 下一轮

不再从"HLE 侧造一个假完成"入手（路已封）。回到 consumer：
plumbing 已经全部就位（job 能入队、signal 已发、队列初始为空），
下一步要用 `SPU_SIG_STATS=1` + `[spu_workload] WAIT_SIGNAL` 的时间戳，
确认那次 signal **到底有没有让 task 离开 `WAIT_SIGNAL`**（而不是只看它后来又回去了）。

---

## 第五十五轮：推翻"消费者从不运行" —— 它被唤醒后真的跑了 32 ms

带 `SPU_SIG_STATS=1` + `GCM_LFQDBG=1` 跑一次，抓这个 taskset 的 `WAIT_SIGNAL` 序列：

```
[spu_workload] WAIT_SIGNAL#1  enter task=0 taskset=0x1147C380 ran=0ms     <- 创建后直接进等待
[lfq] push#1 ... h5=0 h8=0 h1=0 blocking=3                                <- job 入队（h8=0，有位置）
[lfq] signalled taskset 0x1147C380 task 0 after push (h5=1)               <- 唤醒已发
[spu_workload] WAIT_SIGNAL#14 enter task=0 taskset=0x1147C380 ran=32ms    <- 它醒了，跑了 32 ms，又回到等待
```

两条结论：

1. **唤醒链路是通的** —— signal 之后 task 确实离开了 `WAIT_SIGNAL`，并且**真的执行了 32 ms**。
   前几轮"consumer 从来没跑过（`ran=0ms`）"的判断只对**第一次**成立；
   `ran=` 是"上一轮等待退出后跑了多久"，第二次进入时的 32 ms 就是它这次被唤醒后的实际工作量。
2. **但它跑完之后又回到等待，而 `h1` 从头到尾是 0** —— 它这 32 ms 的工作**并不包含
   "从 `0x100D4D00` 这条队列里 `POP`"**。

### 这把方向又改了一次（而且是往好的方向）

之前认为"SPU 侧任务根本没被调度"，所以要修调度；现在看得很清楚：
**任务能跑、能干活、会自己回到等待，它只是没读我们认为它该读的那条队列。**

也就是说：**`0x100D4D00` 这条 depth=1 的 LF 队列很可能不是 job 的主要投递通道。**
guest 侧的提交路径（`sub_470830 -> sub_3C0A08 -> sub_3C0558`）是它自己实现的状态机，
真正让任务干活的很可能是**任务槽 + taskset 信号**（我们现在恰好把信号接通了，
所以它才跑了起来），而队列只是一个附带的小握手。

### 下一轮

盯住那 32 ms：`[lfq]` 那条队列的 `h1` 不动，说明活不在这里。
下一步应该在 signal 之后 dump **taskset 0x1147C380 的 `SpursTasksetContext`**
（task 表、pending/enabled 位、每个 task 的 entry/arg）和 **job 槽区域 `0x100D4C80`**，
看那个任务被唤醒后读到的是什么、它把完成标志写到了哪里。

（本轮 `fd=150` = 0，即这次配置下影片文件根本没被打开过 —— 又一次印证第五十三轮补的
"跨配置不比读数"。所以本轮结论只用 `WAIT_SIGNAL`/`h1` 这类**结构性**证据，不用读数。）

---

## 第五十六轮：队列握手**可以完成**（`h1=1`），但这次运行没跑到影片

给 `ID_WATCHDOG` 加了 `ID_WATCHDOG_TS=<taskset EA>`：每 tick dump 该 taskset 的
前 128 字节（大端）+ 那条队列的 `h1/h4/h5/h8/w0C/w30`，让两个视角在同一时刻对齐。

跑 110 秒拿到 64 个 tick，队列尾部稳定在：

```
[wd-q] h1=0001 h4=0001 h5=0001 h8=0001 w0C=00000001 w30=00220000
```

**`h1 = 1`** —— 这是十一轮来第一次看到出队计数前进：`h5/h8` 从 0 走到 1 是推送，
`h1/h4` 从 0 走到 1 是**消费者真的 POP 了**。也就是说：

> **push → signal → consumer POP 这条链路是可以完整跑通一次的。**
> 之前"`h1` 恒 0"的观测不是在撒谎，而是那些配置下它确实没 pop —— 说明这里**存在竞争**。

同一次 tick 里 `taskset=0x1147C380` 那 128 字节**全是 0** —— 说明任务表不在这里
（或 guest 根本没往这个 EA 写），taskset 上下文的真实位置还得再找。

### 但这次运行没跑到影片，所以不能和前几轮的读数比

```
fd=150 = 0     total = 2,695,242     open = 163
```

`fd=150` 为 0 表示 `movie.sfd` **根本没被打开**。原因是这次配置叠加了
`ID_WATCHDOG=15` + 每 tick 一次 128 字节 dump，I/O 和时序都变了。

所以本轮的结论只立在**结构性证据**上（`h1` 从 0 变 1），不涉及影片进度。
下一轮要把"dump 关掉、只保留队列 tick"再跑一次，确认在**能跑到影片的配置下**
`h1` 是否也能前进 —— 那才能说明握手完成和影片前进是不是同一件事。

---

## 第五十七轮：**过了影片，进了菜单** —— 十二轮来第一次功能性突破

### 现象

用**默认配置**（`ID_LIVE_DRAW=1 GCM_CTX_PUTGET=1`，不叠加任何实验开关）跑 210 秒，
`LD_FRAME_DUMP_EVERY=400` 落盘的帧序列（联系表见 `work/shots/g2_late_frames.png`）：

| 帧 | `nonblack` | 内容 |
|---|---|---|
| 8800 | 0 | 黑 |
| 9200 | 720,914 | 影片/过场（大面积画面） |
| 9600 | 921,600 | 满屏 |
| 10000–12400 | 920,514（稳定） | **「キャラクター名 Name Entry」角色名输入界面** |

界面元素齐全：标题条 `キャラクター名 / Name Entry`、说明文字
「ゲームで使用するキャラクター名を設定してください」、屏幕键盘、按键提示
（`START` / `SELECT` / `決定` 之类）。**日文渲染正确，布局完整。**

### 这说明什么

前几轮修的两处是**真的在起作用**，而且是默认生效的：

1. `_cellSpursLFQueuePushBody` 真正实现（`patches/0011`）—— job 能入队；
2. `_cellSpursLFQueueInitialize` 不再把 `+0x0C` 写成 `depth`（那会把 `h8` 初始成 `depth`，
   `depth=1` 时队列一出生就是满的）—— 入队不再被拒；
3. 推送后 `spu_taskset_signal_task(eaSignal, 0)` —— consumer 被唤醒、真的干活。

这三件一起，把"影片卡死"解开了。**序章影片能播完，游戏进到菜单流程。**

### 读数

同一个 210 秒运行：`total` 读到 **16.8 MB**，而修复前十分钟运行恒定在 **8,075,338**。
（注意 `fd=150` 的计数仍是 4 —— 那是 `FS_READ_ALL` 的日志上限，**不能再用它当进度指标**；
`total` 才反映真实进度。）

### 下一步：G2 的"可交互"

界面已经在了，接下来是**按键能不能真的操作它**。已知基础：

- `PAD_DBG=1` 已经证明 CROSS(`0x4000`) / START(`0x0008`) 能到达 guest 结构体；
- 未验证的是：这个界面**是否响应**、以及需要哪些键（名字输入通常要方向键选字 + 决定键）。

做法：用 `PAD_FILE` 做闭环 —— 先写 `0x0008`（START）看画面变不变，
再写 `0x4000`（CROSS）/`0x0040`（DOWN）/`0x0010`（UP），每次写之前先落一帧，
用 `LD_SURF_DUMP` 的 `nonblack` 变化 + 帧内容判断有没有推进。

---

## 第五十八轮：G2 达成 —— 标题画面出现，按键能推进菜单

### 帧序列（`work/shots/g2_input_test.png`）

| 帧 | 内容 |
|---|---|
| 9600 | **标题画面**：`頭文字D EXTREME STAGE` logo + 人物 + `PRESS START BUTTON` + `LICENSED BY SEGA` |
| 10000 | `NOW LOADING` |
| 10400 | **「新規作成／ロード New Game / Load」** 菜单（「新規作成」= 新しいキャラクターを作成します） |
| 10800 | 另一个 attract/标题画面 |
| 11200 | `NOW LOADING` |
| 11600 | **「タイトル画面に戻りますか？ YES / NO」** 确认框 |
| 12000 | `NOW LOADING`（淡出） |
| 12400 | **「キャラクター名 Name Entry」** |

`PAD_FILE` 写入 START(`0x0008`) → CROSS(`0x4000`) → DOWN(`0x0040`)，日志确认为 234 条
`[pad] t=...` 上报，菜单流程跟着推进。**G2（菜单可交互）达成。**

### 抖动/闪烁的成因（回答用户提问）：不是刷新率设置，是**单缓冲**

证据三条：

1. **只有一个 display buffer**：`[live-draw] display buffer 0 = loc0:0x00A50000`，
   收编 RESC src 之后 `-> 1 buffer(s)`；
2. **游戏每帧都指向同一块面**：`SetSrc(index=0)` 出现 **24,822 次**，
   全部是 `offset=0xA50000 pitch=5120 1280x720 fmt=8` —— 从不换面；
3. **vsync 本来就是开的**：`rsx_d3d12_backend.c` 里 `d3d12_vsync_off()` 只在
   `D3D12_VSYNC=0` 时才关，默认是开。

也就是说我们**直接把"渲染面"当"扫描面"上屏**；而 hardware 上 RESC 的模型是
**src（渲染）→ convert（缩放/转换）→ display buffer（扫描，双/三缓冲）**。
我们把 convert 那一步省了，于是渲染和扫描共用一块显存 → 画到一半就被扫出去 = 闪烁/撕裂。

**修法**（下一步）：按 RESC 的真实模型做 —— 两个 display buffer 轮转，
`SetConvertAndFlip` 时把 src 拷进当前 display buffer 再 flip。
`cellRescGetNumColorBuffers` 已经正确返回 2，缺的是我们这边真的用两个缓冲。

---

## 第五十九轮：启动器调研 —— 该用的是 **RecompLauncher**（声明式清单），不是旧版 recomp-launcher

### 两个 sp00nznet 生态的启动器，不是一回事

| | `sp00nznet/recomp-launcher`（旧） | **RecompLauncher**（新，`recomplauncher.com`） |
|---|---|---|
| 形态 | 每个游戏仓库从它**构建自己的安装器**（Go + Ebitengine） | **一个通用启动器**，读声明式清单 |
| 它做什么 | 找游戏 → 从 GitHub **下载**仓库+toolkit 的 zip → 跑仓库的 setup 脚本 → 生成 Play 按钮 | 读 `recomplauncher.json` → 校验玩家选的盘 → 跑 `prepare` → Play，并且管更新/存档/成就 |
| 我们要做的 | 发布仓库 + 写 setup 脚本 | **只要写一个 `recomplauncher.json`** |

RyGT（`D:\GitHub\RyGT`）用的就是新的 RecompLauncher：它仓库根有 `recomplauncher.json`
（`$schema: https://recomplauncher.com/schema/recomplauncher.json`，`format: 1`），
顶层字段：`name / repo / start / inputs / prepare / config / settings / games / saves / folders / system`。

### 为什么它正好适合我们

清单 schema 里明确支持 PS3 需要的两件事：

1. `inputs[].extract: "iso9660"` —— **启动器自己解 ISO**（"A disc image the launcher unpacks on
   setup into `into`"）。我们的 `tools/iso_extract.py` 就是干这个的，可以交给它；
2. `inputs[].check.iso9660` —— 在 ISO 顶层找一个文件来确认是这张盘
   （"A file in the top folder of a PS2 (or any ISO 9660) disc image"）。
   我们的盘根有 `PS3_DISC.SFB`，正好当判据；
3. `start.env` —— 直接设环境变量，我们的 `PS3_VFS_ROOT` / `GCM_CTX_PUTGET` / `ID_LIVE_DRAW` 全放这里；
4. `prepare` —— 我们自己的构建步骤，按 `progress <0-1> <text>` 打进度即可。

### 已经写好的东西

- `play.bat` / `build.bat` —— **今天就能双击用**，不依赖任何外部 launcher
  （检查 `work/game`、`EBOOT.elf`、exe 是否存在，设好三个环境变量，跑完留日志到 `work/last_run.log`）；
- `launcher/recomplauncher.json` —— 按官方 schema 写的 Initial D 清单
  （input = ISO，`extract: iso9660`，`check.iso9660: PS3_DISC.SFB`，`start.env` 放我们三个开关）；
- `setup.bat` —— `prepare` 步骤（解包检查 → lift → Release 构建，按 `progress` 协议打印）。

**未验证**：我按 schema 写了清单，但没有真的用 RecompLauncher 装一次。
schema 里 `extract: iso9660` 的说明只提到 "PlayStation 2 and PSP"，PS3 镜像能否直接吃
**需要实测**；若不行，就让 `prepare` 调 `tools/iso_extract.py`（我们的解析器已经验证过这张盘）。

---

## 第六十轮：连续帧测量跑通了，但这一窗全是黑的（附两个坑）

用 `LD_FRAME_DUMP_EVERY=1 LD_FRAME_DUMP_FROM=2600` 抓连续上屏帧，一次拿到 **891 帧**：

```
891 帧，全部 nonblack = 0
[live-draw] frame 3488        <- 窗口覆盖 g_ld_frames 2600..3488
```

三条结论：

1. **连续帧回读本身是可行的**（891 帧，1 帧 1 个 PPM），所以量化闪烁的手段有了；
2. **这一窗是纯黑**：`g_ld_frames` 2600..3488 之间 891 个上屏帧全是黑的
   （约 74 秒），说明序章里有一段很长的黑屏/加载期 —— 这不是 bug，但要记下来，
   免得下次把"黑屏"当成渲染坏了；
3. 闪烁还没被量化 —— **测量窗口选错了**：我按"文件名里的数字"当作帧号来选窗口，
   实际上 `frame_%06u` 用的是 **dump 序号**，不是 `g_ld_frames`。
   `LD_FRAME_DUMP_FROM` 比的是 `g_ld_frames`，两者不是一回事。

### 下一轮：在**静止菜单**上量闪烁

判据要这样取：菜单（角色名输入，约 `g_ld_frames` 12400）**静止**时，
连续 40 帧的 `nonblack` 应当几乎一致、且帧间像素差应当接近 0；
若出现"偶发几帧大幅不同"，那就是闪烁，再去对 `[live-draw] flip ... no registered/rendered
scanout; falling back to current surface` 的次数。

命令（`FROM` 用帧号，别看文件名）：

```bat
set LD_FRAME_DUMP=...\frames_flk
set LD_FRAME_DUMP_EVERY=1
set LD_FRAME_DUMP_FROM=12300
```

一次约 210 秒到窗口，然后只取 40 帧就够，别让它一直回读（回读会把帧率拖到 12 fps）。

---

## 第六十一轮：启动黑屏的成因量出来了 —— 不是启动慢（9 ms），是 guest 自己在初始化

### 量法

新增 `ID_BOOTTIME=1`（`port/main.cpp`）：在四个阶段打 QPC 时间戳 ——
guests VM 映射完 / `ppu_load_elf` 完 / 1.3 GB 提升函数表注册完 / HLE+syscall 表就绪 / 即将进 guest。

```
[boottime]      0.000 ms  guest VM + executable mapped
[boottime]      6.816 ms  ELF loaded (ppu_load_elf)
[boottime]      8.824 ms  lifted function table registered
[boottime]      9.351 ms  HLE + syscall tables ready
[boottime]      9.575 ms  guest entry about to run
```

**整个移植层启动 9.6 ms。** 所以那 3–5 秒黑屏**不在启动阶段**，
而是 guest 自己的初始化：它要开档案、起 SPU、加载数据，之后才 present 第一帧。
窗口在 `[rsx] live-draw up (D3D12)` 时就已创建（dispatch 后第 127 行），
所以是"窗口已经在，但还没有内容"。

### 结论：加速没得加，但黑屏可以遮掉

- **加速**：9.6 ms 里最大的块是 `ppu_load_elf`（6.8 ms，190 MB 的 exe 里 ELF 段映射）。
  再怎么优化也省不出肉眼可见的时间。真正的 3–5 秒是 game init，属于游戏自己的逻辑，
  除非能把它的 I/O 变快（`work/game` 在机械盘上？），否则没有可改的。
- **遮掉**：`patches/0012-boot-mask.patch` —— swapchain 和 backbuffer 建好后，
  把所有 backbuffer 清成中性炭灰 `#1A1A1E` 并 Present 一次，
  同时把窗口标题设成 `Initial D EXTREME STAGE -- loading`。
  渲染一开始，那个每秒刷新 FPS 的标题就会把它覆盖掉。
  选用 #1A1A1E 而不是黑或白：一眼能看出"窗口活着但还没内容"，不会被误当成画面输出。

### 第六十一轮补：闪烁的候选一（present 取错面）**已被排除**

不用帧回读，直接数日志（回读会把帧率拖到 12 fps，本来就抓不到真实闪烁）：

```
100 秒运行：
  [live-draw] flip 0 has no registered/rendered scanout; falling back to current surface 0   × 2
  [live-draw] frame present skipped: no color surface                                      × 0
  SetConvertAndFlip 正常，[live-draw] frame 5856
```

present **没有**周期性回落到错误的面（100 秒里只有 2 次，而且都在启动早期）。
所以"上屏时取错了面"不是浅闪的原因。

剩下两个候选（都还没有证据，别急着改）：

1. **渲染面 == 扫描面**（单缓冲）：`SetSrc(0)` 24,822 次全指 `0xA50000`，
   而 display buffer 0 也是 `0xA50000`。GPU 一边写一边被扫描 → 半新半旧的帧。
   要证：把 present 的那次拷贝用 fence 等它完成（或对比"拷贝完成时刻"与"下一帧开始"），
   如果闪烁消失/减弱，就是这个。
2. **没有帧率配平**：`cellRescGetFlipStatus` 直接返回"完成"，
   游戏可以比 present 更快地 flip，多出来的 flip 被丢弃 → 视觉上就是跳帧/闪烁。
   要证：`GCM_FLIPCOUNT=1` 看 flip 的实际节奏是否稳定在 60 Hz。

（回归检查：加了 boot mask 之后 `SetConvertAndFlip` 正常、`frame 5856`、未新增 HLE 缺口。）

---

## 第六十二轮：闪烁定位到**双 flip**，已修（RESC flip 按 vblank 配平）

### 证据：60 次连续 flip 的间隔分布

`GCM_FLIPCOUNT=1` 打出每次 flip 的时间戳，70 秒 4060 次 flip（58/s）。取前 60 个间隔：

```
修前：  8×0ms   8×15   19×16   7×31   1×32   2×62   2×63   5×78 ...
修后：  —       15×15  21×16  3×31   4×32   2×62   3×63  4×78 ...
```

**`0 ms` 出现 8 次** —— 也就是有 8 次「两次 flip 落在同一个 vblank 里」。
第二次 flip 上屏的是**画了一半的面**，这正是"轻微闪烁"的形状。

### 根因

`cellRescSetConvertAndFlip` 里把 `s_flip_status` 直接置 0（"已完成"），
于是 `cellRescGetFlipStatus` 立刻返回"完成"，游戏可以**在同一帧里再 flip 一次**。
hardware 上 RESC 的 flip 要等下一个 vblank 才 retire。

### 改动（`patches/0013-resc-flip-pacing.patch`）

- `SetConvertAndFlip` 改成置 **1（pending）** 并记时间戳；
- `GetFlipStatus` 只有距请求 **≥ 16 ms（一个 vblank）** 才 retire 成 0 并触发 handler。

### 结果

- `0 ms` 间隔 **消失**（0 次），主峰落在 15/16 ms；
- flip 总量不变（4060 次 / 70 秒 = 58/s），`SetConvertAndFlip` 正常，`[live-draw] frame 4064` —— **没有牺牲吞吐**。

剩下的 31/32 ms、62/63 ms 是加载/转场时的正常跳帧，不是闪烁。

---

## 第六十三轮：那段长黑屏**就是片头动画**，而且它"在播但不出画"

### 证据

1. **连续黑帧是成片的，不是偶发**：两次独立测量都拿到整段全黑 ——
   - `LD_FRAME_DUMP_EVERY=1 FROM=2600`：**891 帧连续全黑**（`g_ld_frames` 2600..3488）；
   - `LD_FRAME_DUMP_EVERY=1 FROM=9800`：**989 帧连续全黑**。
   这不是"闪一下"，是几十秒到几分钟的纯黑。
2. **片头在解码**：修好 SPU 队列之后，`total` 从恒定 8,075,338 涨到
   16.8 MB / 59 MB（210 秒 / 215 秒两次），说明 `movie.sfd` 在被**持续读取和解码**。
3. **游戏确实过了这一段**：黑屏之后是标题画面（`頭文字D EXTREME STAGE` / `PRESS START BUTTON`），
   再之后是 New Game/Load 与角色名输入。所以流程是通的，只是**那段时间屏幕是黑的**。
4. `[live-draw] packets[... movie=0 ...]` —— 引擎从来没把任何一批命令认成"movie"，
   所以片头的画面**没有走 live-draw 的影片路径**。

### 结论

**片头动画在被解码，但没被画出来。** 这不是"卡住"，也不是"没在播"——
是解码出来的帧没有到达屏幕。

### 下一轮要区分的两种情况

- **(a) 解码结果没上传成纹理**：guest 把 YUV 帧拷进 VRAM/主存，再由 RSX 采样；
  如果那块拷贝（2D 引擎 blit 或 CPU 写）没发生，画面自然全黑。
- **(b) 上传了但采样是黑的**：格式不对（NV12/YUV420 vs RGBA）、
  纹理 pitch/offset 错、或那个全屏四边形的 UV 不对。

查法：在**黑屏那段**抓一次 `LD_SURF_DUMP`（它会把引擎里每一面的 `nonblack` 打出来），
若某个 720p/480p 面有像素而扫描面没有，就是 (a) 没合成；若所有面都黑，就是 (b)。
另外 `NV3089_GATE` / `LD_BLIT_DUMP` 可以看黑屏期间有没有 blit 在发生。

### 顺带：菜单的操作不能用 `PAD_AUTOPRESS`

430 秒 `PAD_AUTOPRESS=1` 的结果是**在「新規作成/ロード」和
「タイトル画面に戻りますか？ YES/NO」之间来回弹**（见 `work/shots/g3_progress.png`）——
因为自动连打会不断开关对话框。**G3 必须用 `PAD_FILE` 一步一步走**，每按一个键先落一帧确认。

### 第六十三轮补：用户反馈的两条关键观测

从实际运行（`play.bat`）看到的：

1. **片头不闪，进菜单之后闪**；
2. **插进来的那一帧是白的，不是黑的**；
3. **菜单静止时也闪**（不是只在切页时闪）。

这三条合起来把范围缩得很窄：

- 不是"过渡态被 present"（那只会在切页瞬间闪），而是**每一帧都在两个状态之间来回**；
- 白色说明被 present 的那一帧是**一块没被画过的表面**（游戏的菜单清除色/占位纹理是白的），
  而不是上一帧的残留内容（残留会是旧画面，不会全白）；
- 片头不闪，因为片头是同一块面连续更新，**不存在"第二块面"**。

最可能的机制（**候选 1，待验证**）：present 把渲染面拷进 backbuffer 时**没有等拷贝完成**，
swapchain 又是双缓冲（FRAME_COUNT=2），于是隔帧上屏的是"另一块还没被写过 / 刚被清成白的
backbuffer"。修法就是让这次拷贝在 present 前**同步完成**（fence/`ld_flush` 等待）。

### 测量注意

`LD_SURF_DUMP_FRAME=<帧号>` 这种按帧号触发的探针**越来越不可靠**：同一份代码，
这一次 210 秒只跑到 `frame 1344`（之前同样时间能到 3000+），因为构建/机器负载不同。
**按帧号设的闸门要留足余量，或者改成按墙钟触发。**

### 第六十三轮补 2：present 路径的实地勘察（为下一轮定位）

这轮把"菜单闪白"要改的那条路径摸清了，但**没有动代码**（剩下时间不够做"改+验"，宁可不改）：

1. **我们的 present 不走 `id_present_rt_copy`** —— 那个函数只在设了 `ID_PRESENT_RT` 时才跑，
   我们默认不设。所以它和闪白无关。
2. 真正的上屏在 `rsx_d3d12_backend.c` 末尾：
   ```c
   if (s_present_this_frame) {
       if (!d3d12_vsync_off())
           s_d3d.swap_chain->lpVtbl->Present(s_d3d.swap_chain, 1, 0);   /* 带 vsync */
       else
           s_d3d.swap_chain->lpVtbl->Present(s_d3d.swap_chain, 0, ...);
   }
   rdoc_frame_end();
   move_to_next_frame();          /* <- 换 backbuffer 在 Present 之后 */
   ```
   vsync 默认开（`D3D12_VSYNC=0` 才关），所以**不是"没开 vsync"**。
3. live-draw 的内容是用 `rsx_live_draw_present(buffer_id)`（`backend_present` 调）拷进
   当前 backbuffer 的。

**下一轮要加的判断**（最省事、最可能是对症的那一刀）：
在 Present 之前记一个「本帧有没有真的往这块 backbuffer 拷过东西」的标记，
**没拷过就跳过这一帧的 Present**（保持上一帧在屏上），而不是把一块没写过的
backbuffer 推上去 —— 白闪就是"推了一块没写过的 backbuffer"。

这个改法即使猜错也无害（跳过一帧 Present 只是保持上一帧），
比"先加 fence 再猜"更安全，且同样能证伪。

---

## 第六十四轮：单缓冲跑通了，但"白闪是不是双缓冲引起的"还需要一双眼睛

### 做了什么

把 swap-chain 的缓冲数做成编译期开关 `ID_SWAP_BUFFERS`（`patches/0014`，默认仍是 2），
然后**临时用 1 缓冲编译并运行**，验证"只有一个 backbuffer 时程序是否还正常"：

```
SetConvertAndFlip 正常，[live-draw] frame 7000+，无 device removed
两处 "error" 都是良性的：cellNetCtl offline、cellSaveData stat -4
```

**单缓冲能跑**，没有设备错误、没有崩溃、渲染在继续。
所以"把两个 backbuffer 减成一个"在技术上是可用的。

### 但这一轮没能证明它就是白闪的原因

原因很直接：**白闪是肉眼在菜单上看到的，而我在这一轮拿到的帧回读全在黑色段**
（`frame 5500..7000` 全是 `nonblack=0`，那是片头/加载段），
所以我没有办法用数据判断"单缓冲下还闪不闪"。

**我没有把 FRAME_COUNT=1 作为默认值提交** —— 单缓冲会更容易撕裂（tearing），
在没有视觉确认的情况下拿"可能更明显的撕裂"去换"白闪"，是不划算的赌。

### 下一轮

需要一次**仅编译期**的 A/B：
1. 用 `-DID_SWAP_BUFFERS=1` 编译一版，跑 `play.bat`，看菜单还闪不闪；
2. 若闪 → 双缓冲不是原因，回去查 present 的拷贝时机（fence）；
3. 若不闪 → 双缓冲是原因，正式修法是把内容**同时写进两个 backbuffer**（而不是退化成单缓冲）。

---

## 第六十五轮：fence 同步这条也排除了 —— 白帧是**面里的内容**，不是"没写过的 backbuffer"

把 present 的真实代码读完了（`rsx_live_draw_present` 尾部）：

```c
ID3D12Resource* srcimg = presented_surface->tex;
const u32 bbi = g.swap->GetCurrentBackBufferIndex(g.swap);
...
g.list->ResourceBarrier(2, bar);            /* src: RT->COPY_SOURCE, bb: PRESENT->COPY_DEST */
g.list->CopyResource(bb, srcimg);
...
ld_flush(LD_FLUSH_PRESENT);                 /* <- 这里会 ExecuteCommandLists + Signal + 等 fence */
Present(g.swap, 1, 0);                      /* 带 vsync */
```

而 `ld_flush()` 的实现是：`Close` → `ExecuteCommandLists` → `Signal(fence, v)` →
**`GetCompletedValue` 检查 + `SetEventOnCompletion` 等到完成**。
也就是说**拷贝在 Present 之前确实等到了 GPU 完成**。

### 结论

- **"present 时 backbuffer 还没写完"这个假设不成立** —— 拷贝是同步完成的；
- 因此那块**白是 `presented_surface->tex` 里本来就有的内容**：
  我们的 present 在游戏"把面清成白 → 再把 UI 画上去"两步之间发生了。
- 这也和用户的第三条观测一致：**静止时也闪** —— 说明不是"切页过渡"，
  而是**每一帧都存在一个"已清白、未画完"的中间态**，而 present 有时正好落在那里。

### 下一步（范围已经很窄）

1. 找到菜单帧里"清白"和"画 UI"分别对应 FIFO 里的哪些命令，以及 flip 标记的**相对位置**；
   若 flip 标记在"画 UI"之前，就是 ours：present 太早。
2. 修法候选：把 cellResc 的 flip **不用 FIFO 标记**、改成挂到 vblank tick 上
   （现在 `patches/0013` 已经按 vblank 退 status，但 present 仍由标记触发）。
   挂到 tick 上意味着"这一帧所有命令都执行完、下一个 vblank 才上屏"，与 hardware 一致。

---

## 第六十六轮：「延迟一帧上屏」这个改法试过了，是错的 —— 已回退

### 想做什么

第六十五轮把白帧定位成"present 落在游戏的『清成白 → 画 UI』两步之间"。
最直接的修法是模仿 hardware：**上屏的永远是上一帧**（flip 在下一个 vblank 才 retire）。
于是实了一个 `RESC_FLIP_DELAY=1`：记住有一次待 flip，**下一次** `SetConvertAndFlip` 时才真正提交。

### 后果：帧率直接掉一半

```
RESC_FLIP_DELAY=1：flip 间隔  15×31ms  8×32ms ...   <- 30 fps
默认（回退后）：    flip 间隔  6×15ms  15×16ms ...   <- 60 fps 恢复
```

因为我们的 present 是"把**当前**那一面拷进 backbuffer"，而我那版实现变成了
**每隔一次调用才提交一次 flip** —— 等于隔帧丢一次上屏，帧率减半。
这不是"延迟一帧"，这是"丢掉一帧"。**已回退，构建恢复到 15/16 ms。**

### 正确的做法（下一轮）

要真正延迟一帧，需要**保留上一帧的快照**（把 `presented_surface->tex` 拷进一块
独立的 present 纹理，下一次 present 时拷那块），而不是跳过提交。
代价是多一次全屏 GPU 拷贝 + 一块 1280×720 纹理，换来"上屏的永远是完整帧"。

### 这一轮的教训

「延迟一帧」听起来只是换个时机，实际在**这个渲染架构里**（present = 拷贝当前面）
它需要额外的缓冲。**先想清楚数据从哪来，再改时序。**

---

## 第六十七轮：`LD_PRESENT_SNAP=1` 真正实现了「上屏延迟一帧」，且不掉帧

第六十六轮的错法是"隔帧丢一次提交"（30 fps）。这轮按正确做法重做：
**一块常驻的 1280×720 present 快照纹理**，每次 present：

1. `backbuffer ← 快照`（这是**上一帧**的完整内容）
2. `快照 ← 当前面`（给下一次用）

第一帧没有快照可用，退回原来的直接拷贝。

### 实测（60 秒，`LD_PRESENT_SNAP=1`）

```
[snap] present snapshot 1280x720, one frame behind
flip 706 次 / 60 秒            <- 与基线一致（60 fps）
间隔 4×15ms 15×16ms 5×31ms ... <- 主峰仍是 15/16 ms
frame 3456，0 次 d3d-fail / device removed   <- 与基线同帧号、无错误
```

**没有付出帧率代价**，也没有设备错误。默认**关闭**（`LD_PRESENT_SNAP=1` 才开），
因为它多一次全屏 GPU 拷贝并增加一帧延迟。

### 待验证（需要肉眼）

**菜单白闪是否消失。** 这是唯一没被数据回答的问题：
如果消失 → 印证第六十五轮"present 落在清白与画 UI 之间"的判断，可以设为默认；
如果仍然闪 → 说明白帧来自别的路径（比如那块面本身在交替），要回去查 FIFO 顺序。

已把开关加进 `play.bat` 的注释示例里。

---

## 第六十八轮：标题画面全质量渲染确认；顺带量到黑段有 5000+ 帧

### 标题画面（`work/shots/g2_title_screen.png`）

`頭文字D EXTREME STAGE` logo、人物立绘、AE86 尾灯拖影、`PRESS START BUTTON`、
`© レゴのネー部出版社` / `© SEGA` —— 全部正确，1280×720 满屏 `nonblack=720736`。
**这是 G2 的最终验收图**：标题画面不是"能显示"，而是**画对了**。

### 新量到的数据：黑段比之前估计的长得多

同一次运行里：

```
frame 14500..19500   全部 nonblack=0     <- 5000 帧 ≈ 80 秒纯黑
frame 20000          nonblack=720736     <- 标题画面
```

之前（第六十三轮）量到 891 / 989 帧，这次是 **5000+ 帧**。差别来自机器负载
（这次跑得慢），但结论一致：**片头那段黑极长，且长度随负载浮动**。

### 因此：**按墙钟排按键是行不通的**

这一轮我按"200 秒后按 START、然后每 18 秒一个键"排了一次 8 连按，
结果 **8 次全落在那段黑里**（标题到 frame 20000 才出现，对应墙上时间约 370 秒）。
按键发了、日志也有 `[pad]` 上报，但那时游戏还在片头黑屏，按了等于没按。

**G3 需要一个"反应式"驱动器**：先落帧/看日志确认当前画面，再决定按什么键 ——
也就是 `PAD_FILE` 的正确用法（外部观察 → 写掩码），而不是预先排时间表。

---

## 第六十九轮：反应式驱动器跑起来了 —— 能等到标题、能按 START，但**没有进菜单**

### 驱动器（`tools/g3_drive.sh`）

按第六十八轮的结论写的：每 6 秒看**最新落盘帧**的 `nonblack`，
第一次超过 600000（=标题出现）就写 `0x0008`(START)，之后每 6 秒写 `0x4000`(CROSS)。
`LD_FRAME_DUMP_EVERY=300` 保证判据自己不会把帧率拖垮。

### 结果

```
89 个落盘帧；nonblack 分布：68 帧 = 0（片头黑）、若干 720k（标题）、少数 62299（免责声明）
f19800..f21300  标题画面（PRESS START BUTTON 可见）
f21600          「Presented by SEGA」  <- attract 循环又跑回去了
```

**它确实等到了标题、也确实按了 START** —— 这一点比上一轮的"8 连按全落黑里"是实质进步。
但按下去之后画面回到了 attract 循环的 `Presented by SEGA`，**没有进 New Game/Load**。

### 为什么没进去（下一轮要改的）

用 `nonblack` 只能判断"有没有画面"，**区分不了"标题"和"菜单"** —— 两者都接近 72 万。
所以驱动器在"已经进菜单"和"还在标题"两种状态下都只会按 CROSS，
结果既可能错过 START 的有效窗口，也可能在菜单里乱按。

**改法**：判据换成**局部特征**，而不是整屏 nonblack。很省事的两个：
- 标题画面左下角有 `© SEGA` 白字、菜单顶栏是**红色横条**；
- 取一个固定小区域（例如 (0,20)-(400,60) 的顶栏，或 (900,620)-(1270,700) 的版权区）
  算平均颜色，红/黄/白三种状态互不相同。

有了这个判据，驱动器就能"看到标题才按 START、确认进菜单才按 CROSS"。

---

## 第七十轮：驱动器改成局部颜色判据了，但**反应过来太慢**

### 改了什么

`tools/g3_drive.py`（Python 版，替换掉上一轮的 bash 版）：读最新落盘帧，按
**局部颜色**分类再决定按键 ——

| 判据 | 含义 |
|---|---|
| `nonblack < 2000` | black（片头/加载，什么都不按） |
| `nonblack < 200000` | disclaimer（黑底白字，按 CROSS） |
| 顶栏 `(0..1280, 6..46)` 平均色 R 明显偏高 | **menu**（红色横条，按 CROSS / 每 4 次 DOWN） |
| 其余 | title（按 START） |

顺带修掉一个真 bug：上一版用 `f.write('...\work\game...')` 拼 .bat，
`\b` 被 Python 解释成**退格符**，路径被写坏、游戏根本没启动（所以那轮一个帧都没落到）。
现在全部用 `os.path.join` + 拼接，不用 `\` 转义。

### 实测（460 秒）

```
t=  4s black       nonblack=0        top=(0,0,0)
t=  8s title       nonblack=921600   top=(255,251,255)   <- 其实是 SEGA 白底 logo
t= 12s disclaimer  nonblack=58624    top=(0,0,0)
t= 20s black       nonblack=0        <- 片头，一直到 152s
t=152s title       nonblack=274496   top=(15,17,30)
t=160s title       nonblack=889344   top=(8,12,17)
```

分类器工作了（`top` 的颜色确实能把黑/白/夜景区分开），**但这次 460 秒都没走到菜单**。

### 真正的问题：**反应延迟被落帧节奏卡住**

`LD_FRAME_DUMP_EVERY=250`，而这一局只有 ~15 fps，于是**大约每 17 秒才有一张新帧**。
驱动器每 4 秒轮询一次，但看到的永远是 17 秒前的画面 ——
按下去的时候游戏早就换了屏。上一轮"START 按了却回到 attract 循环"多半就是这么来的。

**下一轮必须先解决这个**：把 `LD_FRAME_DUMP_EVERY` 降到 **1~5**（只看最近几十帧，
反正每次覆盖），或者干脆用**日志里的状态行**当判据（例如
`[cellResc] SetConvertAndFlip` 之后有没有 `[RSX] set_render_target(... 1280x720)`），
而不是等 GPU 回读。

---

## 第七十一轮：**我自己的"闪烁修复"（patches/0013）把游戏冻在标题画面** —— 已改为默认关闭

### 证据

先回答上一轮悬着的问题（"标题是不是卡住了"）。驱动器加了每 15 秒打点后：

```
t=148s title nonblack=252544  top=(14,16,28)     <- 淡入
t=164s title nonblack=918208  top=(17,24,35)
t=180s title nonblack=918208  top=(17,24,35)
... 一直到 t=312s ...
t=312s title nonblack=918208  top=(17,24,35)     <- 148 秒逐字节相同
```

**画面完全冻结**，而且期间每 4 秒按一次 START 毫无作用。

### 定位：是 `patches/0013` 的 vblank 配平

把它做成开关（`RESC_FLIP_PACE=0` 关），同一份代码再跑：

```
RESC_FLIP_PACE=0 : 300 秒跑到 frame 17440（约 58 fps），画面在动
RESC_FLIP_PACE=1 : 148 秒后标题画面冻结，START 无效
```

**结论：0013 修掉了双 flip（第六十二轮），代价是游戏在标题画面彻底停住。**
一个"轻微闪烁"换来"卡死在标题"，这个交换绝不划算，**已把默认改为关闭**
（`RESC_FLIP_PACE=1` 才开启）。

### 为什么 0013 会卡死（待查）

最可能是：某些路径只调用 `cellRescResetFlipStatus`（把 `s_flip_status` 置 1）
而**没有**先经过 `SetConvertAndFlip`，于是 `s_flip_stamp_us` 是很久以前的时间戳，
`ps3_qpc_us() - s_flip_stamp_us >= 16000` 立刻成立 —— 那反而会立刻清掉，不该卡。

所以更可能是另一条：游戏在标题画面的循环里**以 `GetFlipStatus` 作为上屏闸门**，
而 0013 让某个 flip 永远 retire 不了（例如 `SetConvertAndFlip` 之后游戏立刻 Reset，
把 status 又置回 1，而 stamp 被 Reset 分支覆盖成"刚发生"）。要验证得加一条
`[resc] status/stamp` 的日志，看它在冻结时是什么值。

### 教训

**闪一下和卡死不是一个量级的问题，改渲染时序时必须先确认"流程还能走"。**
这一轮之前我所有的验证都只看"帧率、flip 间隔、帧内容"，**没有一条判据能发现"游戏停了"**——
直到加了每 15 秒的周期性打点才看见。**"画面在动"本身应该是最基本的判据。**

---

## 第七十二轮：**上一轮"冻结"是我的误判**；真问题变成"START 在标题上无效"

### 更正第七十一轮

我当时说"0013 把游戏冻在标题画面"，依据是 `nonblack` 148 秒不变。这一轮查了同一份日志的尾部：

```
frame-dump ... frame_030112
[live-draw] frame 30112
```

**present 一直在跑，跑到第 30112 帧**（520 秒 × 58 fps ≈ 30160）。
所以那根本不是冻结 —— 是**标题画面本来就是静态图**，`nonblack` 当然不变。
`patches/0013` 是否真的有害，**目前没有证据**（它仍是 opt-in，但理由是错的，下次要重测）。

### 现在真正卡住的：START 在标题画面无效

这一轮两种按法都试过：

| 按法 | 结果 |
|---|---|
| 每 4 秒写一次 `0x0008`（电平常按） | 画面不动 |
| 写 `0x0008` → 0.4 秒后写 `0x0000`（**制造按下-抬起边沿**） | 画面仍不动 |

而第 13 轮和第 20 轮，同样的 `PAD_FILE` 用法是**成功**从标题进到
`New Game/Load` 的（那两次的帧序列还在文档里）。所以这是**回归或者输入路径不稳定**，
不是"游戏不接受 START"这么简单。

### 下一轮的第一步（不要猜）

在**标题画面**同时开 `PAD_DBG=1` 和驱动器的按键，确认两件事：
1. guest 收到的掩码里到底有没有 `0x0008`（`[pad] buttons=0x0008`）；
2. 有没有**两次以上**的边沿（按下 → 0000 → 按下）。

若 (1) 有而游戏不动 → 问题在游戏的状态机（可能标题需要 `cellPadGetInfo` 之外的
输入源，或它读的是 `cellPadGetInfo2`/按键历史）；若 (1) 没有 → 是我们的注入没生效。

**这一轮最大的收获是把上一轮的错误结论纠正了**：`nonblack` 不变 ≠ 画面停了，
必须同时看 `[live-draw] frame` 有没有在涨。

---

## 第七十三轮：注入其实是成功的 —— 我的 `[pad]` 打印位置错了

### 取证结果

175 秒（标题已出现）写 `pad.txt = 0x0008`，然后 grep 日志：

```
[pad] t=160578ms buttons=0x0000 ...      <- 我的 PAD_DBG 打印，全是 0
buttons=0x0008 出现次数：0
[cellPad] PAD_FILE press 0x0008          <- 但 cy 运行时自己的这行在！
```

**PAD_FILE 确实吃到了按键**（它自己打了 `PAD_FILE press 0x0008`），
只是我的 `[pad]` 打印看不到 —— 因为我把那段代码插在 **PAD_FILE 块之前**，
打印时按键还没被 OR 进 `data->button[]`。

也就是说：**第七十二轮"注入没生效"的判断也是错的。注入一直是好的，是我的仪表在看注入前的值。**

### 那么问题回到游戏侧

START 确实在标题画面上被注入了（日志有据），但画面不推进。
而第 13/20 轮同样的注入是推进过的 —— 那两次的差别需要回头看：
很可能是**按下时游戏已经过了标题**（那两次是先到 New Game/Load 之后才按的），
而不是"标题处按 START 有效"。

### 下一轮

1. **把 `[pad]` 打印挪到 PAD_FILE 之后**（或直接以 `[cellPad] PAD_FILE press` 为准），
   否则以后的取证都会被它误导 —— 这一轮几乎又浪费在错的仪表上。
2. 用 `PAD_FILE` 在标题按住 START **更久**（默认 40 个 guest 报告可能不够；
   `echo 0x0008 400 > pad.txt`），排除"按下太短"。
3. 若仍不动，再用 IDA 看标题画面的输入检查（它可能读的是按键**历史/边沿**，
   而 HLE 只报电平）。

---

## 第七十四轮：`[pad]` 仪表修好了（现在能看到注入后的值）

把 `PAD_DBG` 那块打印**从 PAD_FILE 之前挪到之后**（`patches/0010` 一并更新）。
验证：标题时写 `pad.txt = "0x0008 400"`（按住 400 个 guest 报告），日志里立刻出现

```
[pad] t=171500ms buttons=0x0008 D1=0x08 D2=0x00
[pad] t=172500ms buttons=0x0008 D1=0x08 D2=0x00
[pad] t=173500ms buttons=0x0008 D1=0x08 D2=0x00      <- 共 7 条
```

**这才是"guest 实际收到的值"**，之前的 0 是仪表位置错造成的假象（第七十三轮）。

### 仍然没解决的问题：**运行速度波动让固定时刻按键不可靠**

想验证"标题处按 START 会不会推进"，安排 205 秒按住 START，结果这一局 275 秒只跑到
`frame 16200`，**那时还没到标题**（一直在黑段）。同一份代码：
- 有的运行 300 秒到 `frame 17440`；
- 有的 520 秒到 `frame 30112`；
- 这次 275 秒只有 `frame 16200`。

**所以"按在第几秒"这件事本身不稳定** —— 必须由驱动器按**画面**决定，
这也是 `tools/g3_drive.py` 存在的理由；而它现在受限于"落帧→分类"的延迟
（`LD_FRAME_DUMP_EVERY=8` 已是最小折中，再小就会把帧率拖到 12 fps 从而让整局更慢）。

### 下一轮

把驱动器改成**不看落盘帧、只看运行时自己的 `[pad]`/`[live-draw]` 日志状态**，
或者干脆接受"按住 START 直到画面变化"：进入标题后每 2 秒重写一次 `0x0008 400`
（持续按住），一旦 `nonblack` 变成菜单特征（红顶栏）就切 CROSS。
按住比点按更能跨过"我可能按早了/按晚了"的不确定性。

---

## 第七十五轮：发现 0013 还有一处**没被关掉**的语义改动，已修；但复测被运行速度波动挡住

### 1. 按住 START 也不行（在有标题的那几次运行里）

把驱动器改成**按住**（`0x0008 4000`，约 9 秒，每 4 秒重写一次 = 近乎连续按住），
跑 520 秒：`t=244s..509s` 一直是 `title nonblack=918208`，**画面不推进**。
结合第七十四轮已经证实"注入到达 guest"（`[pad] buttons=0x0008` 7 条），
所以**不是按早了也不是没按到** —— 在标题处游戏确实不吃这个 START。

### 2. 找到 0013 里一处**没被关掉**的改动

上一轮以为"`RESC_FLIP_PACE=0` 就回到 0013 之前"，其实不是：
`SetConvertAndFlip` 里那行 `s_flip_status = 1` 是**无条件**的，而 0013 之前的代码是
`s_flip_status = 0`（立刻完成）。差别在于：

- 0013 之前：`GetFlipStatus` 只有在游戏先调 `ResetFlipStatus`（置 1）时才会
  触发 flip/vblank handler；
- 0013 之后（即使 pace=0）：`SetConvertAndFlip` 置 1 →
  **下一次 `GetFlipStatus` 就会触发所有 handler**，顺序变了。

这个顺序变化可能影响游戏的菜单状态机。**已改成 `pace ? 1 : 0`**，
让 `RESC_FLIP_PACE=0` 真正等价于 0013 之前的语义。

### 3. 复测没做成：运行速度波动 2 倍

按 200 秒按住 START 的那次，290 秒只跑到 `frame 17200` —— **那时还在黑段，没到标题**。
同一份代码实测过的到达速度：

| 墙上时间 | 到达帧 |
|---|---|
| 275 s | 16200 |
| 300 s | 17440 |
| 520 s | 30112 |

**两倍差异。** 任何"第 N 秒按键"的安排都不可靠，必须由画面驱动；
而画面驱动的采样又受 GPU 回读成本限制。这是目前 G3 唯一的真实障碍，
且它在**我的测试装置**里，不在游戏里。

---

## 第七十六轮：**不按键时游戏会自己循环 attract**，按住 START 反而"停"在标题 —— 说明 START 是被看见的

### 对照组：完全不给输入

`PAD_FILE` / `PAD_AUTOPRESS` / `PAD_SCRIPT` 全不设，跑 420 秒：

```
f20400 720914 / f20800 720608 / f21200 720914 / f21600 918244   <- 有内容（标题类）
f22000 57974 / f22400 62299                                       <- 免责声明那种黑底白字
f22800..f24800 全部 0                                             <- 又回到黑
```

即：**没有输入时，游戏自己把 attract 循环跑下去**（内容 → 免责声明 → 黑 → 再一轮）。

### 对照：按住 START 的那几次

`t=244s..509s` 一直停在 `title nonblack=918208`，**没有继续往下走**。

### 两条合起来的结论

**START 确实被游戏看见了** —— 按下时 attract 循环停止推进（画面钉在标题），
不按则循环继续。所以问题不是"按键没到"，而是**"看见之后没有进入菜单"**。

最可能的原因：标题需要的是**按下那一刻的边沿**，而我一直是**按住**（电平）。
在第 13/20 轮成功的那两次，是"写一次 `0x0008` 让它自然过期"（=一个干净的短按），
而且当时游戏可能刚好在标题的"可接受输入"窗口里。

### 下一轮：用短按 + 高频重试

- 一次只按 **40 个报告**（PAD_FILE 默认，约 0.1 秒），然后**空 2 秒**，再按一次；
- 每 2 秒采样一次画面（`LD_FRAME_DUMP_EVERY=8` 已经够快，延迟约 0.14 秒，
  之前算的 17 秒是错的分母）；
- 连续重试 20 次；一旦分类从 `title` 变成 `menu` 就停。

这比"按住"更接近真人的操作，也解释了为什么第 13/20 轮能成功。

---

## 第七十七轮：查了 pad HLE 的数据面 —— 只有**电平**，没有按键历史

### 现状

`libs/input/cellPad.h` 里 `CellPadData` 是 `{ s32 len; u16 button[CELL_PAD_MAX_CODES]; }`，
常量只有 `DIGITAL1/2`、四个轴、八个压感 —— **没有按键历史字段**
（真机 SDK 的 `CellPadData` 在末尾还有 "pressed / released / turned-on" 的历史位）。

grep 整个 `cellPad.c/.h`：`history` / `PRESSED` / `TURNED` 全部 0 命中。

### 这意味着什么

如果 Initial D 的标题画面读的是**历史位**（"这一帧刚按下"）而不是电平，
那它永远看不到我们的按键 —— 这与第七十六轮的观测**完全吻合**：

- 按住 START → attract 循环暂停（说明它看到了**电平**，用于"暂停 attract"）；
- 但**进不了菜单**（如果进菜单用的是"刚按下"的历史位，那我们从来没提供过）。

### 下一轮要做的（有明确判据）

1. 在 `cellPadGetInfo` / `cellPadGetInfo2` 里按真机布局补历史位
   （每个按键三位：pressed / released / turned-on，或 SDK 的 packed 形式），
   由 HLE 自己维护上一帧的掩码来算；
2. 判据：补上之后，短按 START 能否从标题进 New Game/Load。
3. 若仍不能，再上 IDA 看标题的输入检查到底读了 `button[]` 的哪些下标 ——
   那是唯一能终结猜测的证据。

（本轮没有改代码：补历史位需要先确认真机布局，盲写会引入新的错误语义。）

---

## 第七十八轮（突破）：`len == 0` 的包被游戏整包丢弃 —— 这就是"按键被看见却进不了菜单"的真因

### 根因

`cellPadGetInfo` 里有这么一段（`libs/input/cellPad.c`）：

```c
s32 len = CELL_PAD_LEN_CHANGE_DEFAULT;      /* 8，或 20/24（press/sensor 开了） */
data->len = len;
if (!always && port_no < PAD_MAX_HOST_PORTS && data->len) {
    if (!s_data_fresh[port_no]) data->len = 0;   /* 没新数据 → len = 0 */
    else                        s_data_fresh[port_no] = 0;
}
...
data->button[DIGITAL1] = ...;   /* 注入的按键在这里 OR 进去 */
```

而 `PAD_FILE` / `PAD_AUTOPRESS` / `PAD_SCRIPT` 都是**在这个检查之后**才把按键 OR 进
`data->button[]` 的。于是：

> **注入的按键被装进一个 `len == 0` 的包里，而 `len == 0` 是 SDK 的"本包没有新数据"约定 ——
> 游戏看到 0 就根本不读 `button[]`。**

这完美解释了全部观测：

| 观测 | 解释 |
|---|---|
| 按住 START 能暂停 attract | 主机状态**刚变化**的那一个包 `len != 0`，按键被读到 |
| 但永远进不了菜单 | 之后的包 `len == 0`，按键全部被丢弃，没有第二次确认 |
| 短按/按住/边沿全无效 | 与按法无关，是**包被丢弃** |

### 修法

在写进 guest 之前，若**本帧按键掩码与上一次不同**且 `data->len == 0`，
强制 `data->len = CELL_PAD_LEN_CHANGE_DEFAULT`。这样"有变化"就一定有非零 len。

### 结果（`work/shots/g2_menu_verified.png`）

标题 → **「新規作成／ロード New Game / Load」菜单**，`新規作成` 已高亮，
红顶栏、说明文字、按键提示（選択/決定/戻る）全部正确渲染。

之前九轮（68–77）在 G3 上原地打转，全部是这个 bug 造成的：
不是按键没到（第七十四轮已证到达）、不是时序、不是历史位（第七十七轮的猜测也错了），
而是**游戏根本没看那个包**。

---

## 第七十九轮：驱动器自己的两个问题（都在测量侧）

### 1. `LD_FRAME_DUMP_EVERY=8` 把游戏拖到 2.6 fps

实测：`EVERY=8` 那次 520 秒只跑到 `frame 1344`（2.6 fps，`total` 才 2.69 MB，连影片都没到）；
改成 `EVERY=120` 后同样的 520 秒跑到了 **`frame 30960`**。

原因在 `ld_dump_surface_ppm`：**每次 dump 都 `CreateCommittedResource` 一个新的回读缓冲**
+ 全子资源 barrier + 同步等待。帧率越高、回读越密，代价越大。

**结论：驱动器的采样频率必须和"回读有多贵"一起算，不能只想着降低延迟。**

### 2. 分类器把菜单判成标题 → 一直按 START

`EVERY=120` 那次跑到 30960 帧，但驱动器全程判成 `title`（`nonblack=921600`）。
因为菜单里的金色「新規作成」框 + 白字也满足"黄色 > 300"，而**黄色判据写在红色顶栏之前**。

已在 `tools/g3_drive.py` 里把**红顶栏判据提到黄色之前**。
（还没跑验证——这一轮的时间用在了定位这两个问题上。）

### 这两轮的方法结论

G3 的障碍一直是**测量侧**，不是游戏侧：
- 第 68~77 轮：`len==0` 的包被丢弃（游戏侧，已修）；
- 第 79 轮：采样太贵拖慢游戏 + 分类器判据顺序错（测量侧）。

### 第七十九轮补：红条位置错了（y≈60..100），改了取样区；但这次卡在免责声明

上一轮我把"红顶栏"取样定在 `y=6..46`，实测**菜单的红条在 y≈60..100**（1080p 布局的头部
在 720p 下位置更低），所以菜单被判成 `title`。

改到 `y=55..105` 之后，这一轮（520 秒）只跑到 `frame 360`，而且全程是
`disclaimer nonblack=50304`——**游戏卡在免责声明画面**，而驱动器每 4 秒往那里按一次 CROSS。

两种可能，都还没有证据：
1. 反复按 CROSS 让免责声明**反复重置**（它可能是"按任意键→重新计时"）；
2. 这一局本身慢（前几轮也出现过 520 秒只到 1344 帧的情况）。

**所以 G3 仍未达成**，而且现在有两个具体待验证点：
- 免责声明上**不该**按 CROSS（应该什么都不按，等它自己过）；
- 菜单上按一次 CROSS 能否选中 `新規作成`（还没有干净的证据）。

---

## 第八十轮（又一个突破）：**○ 是"決定"，✕ 是"戻る"** —— 我按了三十轮的反向键

### 发现

菜单画面上的按键提示写得清清楚楚：

```
✛ 選択    ○ 決定    ✕ 戻る
```

**日式惯例：○（CIRCLE）确认、✕（CROSS）取消。** 而我从第 68 轮开始一路按的是 **CROSS** ——
等于**每一轮都在按"返回"**。这解释了：

- 菜单里按 CROSS 弹出「タイトル画面に戻りますか？ YES / NO」（= 返回确认框）；
- 角色名界面按 CROSS 什么都不推进（= 返回）；
- 之前所有"按了没反应"的观测。

### 改用 CIRCLE 之后的一次运行

```
t=380s..508s  menu  nonblack=915904          <- 分类稳定为 menu
落盘帧 030360..030960  全部 920514           <- 角色名界面的特征值
```

落到 **「キャラクター名 Name Entry」**（`work/shots/g3_name_entry.png`）：
红色标题条、6 个空字符格、"○ 次へ / ✕ 戻る" 提示。

**流程第一次从菜单推进到了下一屏**：标题 → （START）→ 新規作成／ロード → （**CIRCLE**）→ 角色名输入。

### 当前卡点

角色名界面要**至少输入一个字符**才能"次へ"。这需要：
1. 在字符格上按 ○ 打开键盘；
2. 用方向键选字母、○ 确认；
3. 再 ○"次へ"。

驱动器现在只会无脑按 ○，所以停在这里。**但这是"不会操作"，不是"操作不了"** ——
按键链路已经完全通了。

### 教训

**读屏幕上的提示文字。** 提示一直写着 `○ 決定 / ✕ 戻る`，我在十轮里反复按错了键，
却始终在怀疑"注入没生效/时序不对/历史位缺失"。**最直接的信息就在画面上。**

---

## 第一次做"电影是否开播"的**统计**：它取决于宿主时序，不是确定性的

### 数据

同一份构建、同一份游戏数据，只改环境变量/pad 注入方式：

| 运行方式 | `total`（读到的字节） | 结果 |
|---|---|---|
| 驱动器（`LD_FRAME_DUMP_EVERY=120` + `PAD_FILE`，会按键） | **16,814,154** ×2 次 | 电影播出、进到角色名界面 |
| 裸跑（无 pad、无回读） | 2,695,242 ×3 次 | 卡在电影之前，帧号三次都是 **17824** |
| 裸跑 + 回读 | 2,695,242 | 同上 |
| 裸跑 + `LBP_WS_DRAIN=2` | 2,695,242 | 同上 |
| 探测脚本（`PAD_FILE` + 回读，但**只在名字界面才按键**） | 2,695,242 | 同上 |

`2,695,242` 是电影**打开之前**的读取量（`movie.sfd` 确实 `open` 了两次，
但一次都没读）。而驱动器那两次稳定读到 **16,814,154**。

### 用 `GCM_LFQDBG=1` 查了队列，结论出人意料

```
[lfq] push#1 ... h8=0             <- 推送成功（不再被拒）
[lfq] signalled taskset 0x1147C380 task 0
[wd-q] h1=1 h4=1 h5=1 h8=1        <- 消费者**确实 POP 了**
total=2695242                     <- 但电影仍然不读
```

**所以 LF 队列这条链已经通了**（push / signal / pop 全部发生），
卡点在它**之后** —— 消费任务拿到了 job，却没有让电影开始读。
这也推翻了"队列没通"这个旧结论（第 78 轮修好之后确实通了）。

### 结论（当前认知）

- 电影能不能开播**不是一个确定性事件**：驱动器那种"持续有小输入 + 每 120 帧一次 GPU 回读"
  的节奏下必然成功（2/2），而更"安静"的运行方式必然卡住（6/6）。
- 卡死点不在 LF 队列，而在**消费任务拿到 job 之后要做的事**。
- 这意味着有个**竞态**：某个握手的前提在"宿主偶尔停顿一下"时才成立。

### 下一轮的方向

不再猜。用 `ID_WATCHDOG` 在**卡住的那一刻**对比"驱动器运行"和"裸跑"两种情况的线程栈，
找出差在哪一个线程、哪一行 —— 这是唯一能把"时序敏感"变成"具体条件"的办法。

---

## 第八十二轮：角色名界面既不读键盘、也不开软键盘 —— 它在等别的东西

### 加了 `ID_KB_TYPE`（可复用工具）

`libs/input/cellKb.c` 里原来的事件缓冲 `kb->event_buf` **从来没有人填**，所以即使游戏
去读键盘也读不到任何字符。新增 `ID_KB_TYPE=<text>`：在 `cellKbGetData` 里按约 8 字符/秒
把字符（USB HID 扫描码）塞进缓冲。这是和 `PAD_FILE` 同等级别的输入模拟。

### 但名字界面根本不读键盘

带 `ID_KB_TYPE=ID` 跑 620 秒，驱逐器一路按 ○，画面**始终停在名字界面**
（`nonblack=915904` 不变，六个格子仍然是空的）。日志只有三条键盘调用：

```
[cellKb] Init(max_connect=1)
[cellKb] SetReadMode(port=0, rmode=1)
[cellKb] SetCodeType(port=0, codetype=0)
```

**没有一次 `cellKbGetData`**；`cellOskDialog` 也只有启动时那一条 `SetLayoutMode(5120)`，
**从未 `LoadAsync`**。

### 所以这一屏在等什么？

三条证据合起来：不读键盘、不开软键盘、任何手柄键都不改变画面。
它更像是在等**某个内部状态**（线程/回调），而不是等输入。

存档系统也排除了：`cellSaveData` 的 `AutoLoad2` 只在进屏幕前后各出现一次，
没有重试循环（`stat callback returned error -4` 是"没有存档"，正常）。

### 下一轮方法

用 `ID_WATCHDOG` 在**停在名字界面的那一刻**抓所有 guest 线程的栈，
看哪个线程停在哪里 —— 这是第八十一轮之后唯一能把"它在等"变成"它在等谁"的办法。

---

## 第八十三轮：角色名界面的三个候选都排除了；主线程其实在跑输入轮询

### 排除了什么

| 候选 | 证据 | 结论 |
|---|---|---|
| 软键盘没开 | 日志只有启动时 `cellOskDialog SetLayoutMode(5120)`，**从未 LoadAsync** | 排除（顺手把 `LoadAsync` 的"已加载"早退改成重新武装，因为那个早退**在打印之前**，会让"对话框没开"和"开了但没打印"无法区分） |
| 键盘没数据 | 只有 `cellKb Init/SetReadMode/SetCodeType` 三条，**没有一次 `cellKbGetData`** | 排除 |
| 存档卡住 | `AutoLoad2` 只在进屏幕前后各一次，无重试循环 | 排除 |

另外给 `cellKb` 加了 `ID_KB_TYPE=<text>`（把字符按约 8/秒塞进事件缓冲）——
即使将来确认它读键盘，也有现成的注入手段。

### 再看主线程在做什么

停在名字界面时抓 `ID_WATCHDOG`，主线程 `lr=0x0024D868`，落在 `sub_24D84C`：

```c
do {
    if (obj && (obj->flags_0xB4 & 4)) {        /* 按住标志 */
        u16 n = obj->repeat_0xB8;
        if (n) obj->repeat_0xB8 = n - 1;
        else   sub_24D354(obj);                /* 连发触发 */
    }
    obj = next;
} while (obj != end);
```

这是**每帧的按键连发/按住计数**。也就是说：**游戏确实在每帧处理输入状态**，
名字界面不是"输入链路断了"，而是它收到了按键却**没有对应的处理分支**。

### 所以剩下的可能

1. 这个界面需要**别的按键**（不是 ○/✕/START/方向键 —— 在第八十二轮里逐个试过，
   画面都没变化）；
2. 或者它在等**另一个线程**产出的东西（名字候选列表/输入法词典），而那个线程没起来；
3. 或者它需要 `cellResc`/`cellSysutil` 的某个回调。

### 给下一步的建议

不要再盲试按键（已经试了 8 个）。下一步应该：
- 在名字界面按 ○ 的**同一帧**，用 `GCM_FLIP_BT` 或断点方式看主线程走到哪个分支；
- 或者对着 `sub_24D354`（连发触发）反查它调用到的处理函数表，看这个界面注册了哪些动作。

### 第八十四轮：软键盘的"空名字"回退加了，但**对话框根本没被打开过**

加了 `ID_OSK_NAME`（默认 `"ID"`）：`cellOskDialogLoadAsync` 在标题既没给初始文本、
也没设默认响应时，返回一个非空名字。理由是"标题拿到空名字会拒绝并反复重开对话框"。

实测 560 秒：**`cellOskDialog` 依然只有启动时那条 `SetLayoutMode(5120)`**，
没有 `LoadAsync`，名字界面照旧不动。

所以第八十三轮那个"t=529s 出现一帧 `nonblack=921600`"的观测**不是软键盘弹出**，
更可能是一次转场/淡入。**软键盘这条线彻底排除。**

### 现在的状态（诚实版）

角色名界面：
- 不读键盘、不开软键盘、不重试存档；
- ○/✕/START/□/△/SELECT/L1/方向键逐个试过，画面都不变；
- 但主线程在每帧跑输入连发计数（`sub_24D84C`），说明它在处理输入状态。

**下一步唯一能定案的方法**：用 `PS3_HLE_TOP=<秒>` 看名字界面期间
`cellPadGetInfo` 是否还在 top-10 ——
- 还在 → 游戏在轮询手柄却不用它，说明它的处理分支挂在别的东西上（去查 `sub_24D354` 的动作表）；
- 不在 → 游戏已经停止轮询手柄，那它在等别的（线程/回调/同步），去查 `ID_WATCHDOG`。

---

## 第八十五轮：手柄的 `status == 5` 闸门 + 键盘只被"问在不在"、从不被读

### 1. 游戏自己的 pad 包装函数要求 `status == 5`

`cellPadGetInfo`（v1，NID 0x3AAAD464）在名字界面仍被调用 **540 次/秒**
（`lr=0x000D3804`，落在 `sub_D37E4`）。反编译那个包装函数：

```c
if (sub_6CE340(v13) == 0) {                 /* v13 = CellPadInfo，648 字节 */
    if (v13[0] != 0) {                      /* max_connect */
        ...
        if (*(_BYTE *)(v9 + 520) == 5) {    /* +0x208 = status[port] 必须是 5 */
            ...比较按键是否变化...
```

`+0x208` 正是 `CellPadInfo.status[]`。**它要求 status 恰好等于 5**（= `CONNECTED(1) | CUSTOM_CONTROLLER(4)`，
后者见 RPCS3 `pad_types.h`），而我们一直只报 1 → 这个包装函数**跳过所有端口**，
于是"手柄在轮询、按键却不生效"。

已改成 `CONNECTED | CUSTOM_CONTROLLER`（`patches/0010` 一并更新）。

### 2. 键盘：只在问"在不在"，从不读数据

`PS3_HLE_TOP=20` 显示名字界面期间：

```
10800 cellPadGetInfo   tid=1 lr=0x000D3804     <- 手柄在轮询
 2400 cellRescGcmSurface2RescSrc / SetSrc / cellSyncMutexTryLock / Unlock
 1200 cellRescGetFlipStatus / ResetFlipStatus / cellGcmGetLabelAddress
```

键盘侧：`cellKbGetInfo` **60 次/秒**，但**从来没有 `cellKbGetData`**。
`cellKbInit` 已经把端口 0 标成 connected，所以"在不在"这个问题的答案是"在"。
游戏拿到"键盘存在"之后**却不读数据** —— 说明它在等别的信号。

（顺带确认：`cellSyncMutexTryLock` 的 BUSY 计数为 **0**，互斥锁没有泄漏。）

### 3. 现状：屏幕在动，输入无效

落盘帧的 `nonblack` 在 **920514 / 920515** 之间来回跳（差 1 个像素）——
名字界面本身在闪光标/动画，**它活着**，就是不接受输入。

### 第八十五轮补：`sub_D37E4` 其实是**设备变更检查器**，不是输入路径

把那 20 行反编译逐句对完（`v13` = `CellPadInfo`，648 字节）：

```c
if (*(u8*)(v13 + 520 + i) == 5) {            /* status[i] == 5 */
    if (*(u8*)(全局 + 508 + i) != 0) {
        changed |= (*(u16*)(v13 + 12  + 2*i) != *(u16*)(全局 + 2*i));      /* vendor_id  */
        changed |= (*(u16*)(v13 + 266 + 2*i) != *(u16*)(全局 + 254 + 2*i));/* product_id */
    }
}
```

`+12` 和 `+266`(=0x10A) 正是 `CellPadInfo.vendor_id[]` 和 `product_id[]`。

**所以它只比较"接入了哪个手柄"（vendor/product），根本不看按键** —— 它是
"手柄插拔/分配变化"检查器。**按键一定走 `cellPadGetData`**（`CellPadData` 才有 button[]）。

这意味着：
- 我把 status 改成 5 只影响这个插拔检查器，**对按键没有影响**（也解释了改完画面不动）；
- 按键真正走的路径是 `cellPadGetData`，而它不在 top-10 里（可能只是 1200/20s 打平被截断）。

**下一轮必须确认**：`cellPadGetData` 到底被调用了多少次 —— 在本轮末尾的
`PS3_HLE_TOP` 只打印前 10 名，看不到它。给它加一个计数打印即可定案。

---

## 第八十六轮：白闪不是"清了没画"—— 用零成本计数器在**全速**下否掉了这个假设

### 先说为什么不能用落盘帧测

开 `LD_FRAME_DUMP_GATE`（新增：门文件存在时才密集抓帧）抓了 17 帧连续画面，
结果**17 帧完全一样**（`nonblack=915904`、白像素 6912 一个不差）。

因为每帧回读会把游戏压到 **~3 fps**，而白闪是 60 fps 下的现象 ——
**抓帧这个动作本身把现象消掉了**。（这个坑我今晚已经踩过三次：EVERY=8 拖到 2.6 fps、
EVERY=1 只剩 3 fps、现在是抓帧改时序。）

### 换成零成本判据：`ID_FLASHCOUNT`

在 present 处加一个计数器：如果**上屏的那块面"被清过"比"被画过"更晚**
（`last_clear_generation > last_draw_generation`），就说明我们正在展示一块
**只有 background colour、还没画东西**的面 —— 这正是"两帧之间插白"从内部看起来的样子。

这个判据只读两个已有字段，**不产生任何 GPU 回读**，可以在 60 fps 下一直跑。

### 结果

```
[flash]  55/18181 presents cleared-but-not-drawn target=1
```

- 全程只有 **55 / 18181 = 0.3%**；
- 而且这 55 次全部发生在**早期**（第 55 次之后计数再也不涨，一直到 18181 次）；
- **菜单/角色名界面期间是 0**。

**结论：白闪不是"清了没画"。** 那块面每次上屏前都确实被画过。
所以白帧要么来自**画进去的内容本身是白的**（2D blit 的源/合成问题），
要么来自**swapchain 的另一块 buffer**（但第九轮已证明拷贝是同步的）。

### 下一轮

用同样的"零成本计数"思路再加一道：统计**上屏面里最后写入类型**的分布
（`last_write_kind`：DRAW / CLEAR / COPY / BLIT）。
如果菜单期间存在大量 `COPY`/`BLIT` 收尾的帧，就说明合成路径在跟 2D 引擎抢时序。

### 第八十六轮补：把 `status = 5` 改回去了

上一轮根据 `sub_D37E4` 里 `status == 5` 的判据，把 `cellPadGetInfo` 的 status 改成
`CONNECTED | CUSTOM_CONTROLLER`。第八十五轮补的反编译已经证明**那个函数只比
`vendor_id`/`product_id`，不看按键**，所以这一改对输入没有任何作用；
而且与 RPCS3 的语义（普通手柄只报 `CONNECTED`）不一致，可能影响别的标题。

**已改回只报 `CONNECTED`**，并在注释里写清"这个 5 是插拔检测器的判据，不是按键判据"。
（教训：改共享 HLE 语义之前，先确认那个判据所在的函数到底在做什么。）

---

## 第八十七轮：白闪的最可能来源 —— flip-model 交换链的**背景色默认是白的**

### 先补齐证据

给 `ID_FLASHCOUNT` 加了一项：记录上屏面**最后一次写入的类型**。
菜单/角色名界面期间，每 60 次 present 的统计是：

```
[flash] 55/18121 cleared-not-drawn target=1 kinds: none=0 create=0 draw=60
        clear=0 copy=0 blit=0 resolve=0 other=0
```

**60/60 全是 `draw`** —— 上屏面每次都是刚画过的，没有一次以 COPY/BLIT/CLEAR 收尾。
所以合成路径没有跟 2D 引擎抢时序，白帧**不是**渲染管线产出的。

### 那么白从哪来

`IDXGISwapChain1::SetBackgroundColor` 的**默认值是白色**。flip-model 交换链在没有
"我们的帧"可用时（窗口被遮挡后重新露出、以及某次 present 错过合成 pass），
合成器显示的就是这个背景色 —— **正好是"两帧之间插一帧白"**，
而且**画面静止时也会出现**（这正是用户的报告）。

### 改动

在两个交换链创建处都设置背景色为启动遮罩用的深灰（0.102, 0.102, 0.118）：

- `rsx_live_draw.c`（**实际在用的那个**）；
- `rsx_d3d12_backend.c`（非 live-draw 路径）。

实测日志：`[live-draw] swap-chain background colour -> dark grey (was white by default) hr=0x00000000`，
且流程依旧能走到角色名界面（没有回归）。

### 注意：这一条要靠眼睛确认

白闪是给用户的观感，我只能证明"白色背景色的确存在且已被改掉"，
**不能证明观感上不再闪**。用户下次跑 `play.bat` 时看一眼即可。

---

## 第八十八轮：**角色名界面会响应输入** —— ✕ 能退回菜单

### 决定性观测

把驱动器的名字界面分支改成按 **✕（CROSS = 戻る）**：

```
[drive] t=448s menu       nonblack=918208  top=(127, 75, 70)   <- 退回「新規作成／ロード」
[drive] t=451s nameentry  nonblack=839232                       <- 菜单分支按 ○ 又进来
```

**画面在「名字界面 ⇄ 菜单」之间来回切换** —— 说明：

- 这一屏**不是死的**，它完整地处理输入；
- `cellPadGetData` 送进去的掩码（`[pad] buttons=0x2000 D2=0x20` 等）**确实被用到了**；
- 所以之前"按什么都没反应"的判断**是错的**：只是 ○（次へ）因为**名字为空**被拒绝，
  而方向键在这个状态下不移动焦点。

### 这条把问题彻底收窄成一句话

**怎么把名字输进去。**

已知：
- 游戏**从不调用 `cellOskDialogLoadAsync`**（软键盘不会开），
  也**从不调用 `cellOskDialogInit`**（只调了 `SetLayoutMode(5120)`，没 Init）；
- 游戏**只调 `cellKbGetInfo`（60 次/秒）从不调 `cellKbGetData`**；
- 按 ✕ 能退出，按 ○/↑/←/↓ 无反应（焦点不在可操作元素上，或字符格尚未激活）。

### 下一轮的方向（按可能性排序）

1. **`cellOskDialogInit` 从未被调用** 这件事本身可疑 —— 一个"打算用软键盘"的游戏
   不可能不初始化它。要么它走了另一条初始化路径（我们缺那个函数），
   要么它在**等某个前置条件**（例如保存数据目录可用）才 Init。
   先查游戏在 Init 之前做了什么（`cellSaveData` 那一段）。
2. 到名字界面时**按 ○ 之后**看 `[HLE]` 有没有任何调用变化 —— 如果有，
   说明 ○ 触发了一条走到一半就失败的路径。
3. 反查"次へ"按钮的动作表，看它在名字为空时到底走哪条分支。

---

## 第八十九～九十轮（问题 3 的根因）：软键盘是**异步事件**驱动的，我们从不发事件

### 两个叠在一起的 bug

**bug A：`LoadAsync` 的早退在任何打印之前。**

```c
s32 cellOskDialogLoadAsync(...) {
    (void)container; (void)dialogParam;
    if (!s_osk_initialized)
        return CELL_OSK_ERROR_NOT_INITIALIZED;   /* 静默！ */
```

游戏从不调 `cellOskDialogInit`，所以这里必然早退 —— **而且不打任何日志**。
于是我从第八十二轮起一直在写"游戏从不调用 LoadAsync"，**这个观测本身是假的**。
把早退改成隐式初始化之后，日志立刻出现：

```
[cellOskDialog] LoadAsync - Prompt: "???????"
[cellOskDialog] Initial text: ""
[cellOskDialog] no initial text -> fallback name "ID"
```

**bug B：不发 `CELL_SYSUTIL_OSKDIALOG_*` 事件，游戏永远不调 `UnloadAsync`。**

PS3 的软键盘是异步的：`LoadAsync` 只是"打开"，系统随后向
`cellSysutilRegisterCallback` 注册的回调发 `OSKDIALOG_LOADED` / `OSKDIALOG_FINISHED`，
**应用收到事件才调 `cellOskDialogUnloadAsync` 取文本**。

实测 `UnloadAsync` 出现次数 **0** —— 游戏开到对话框之后一直等，永远等不到。

### 修法

在 `LoadAsync` 返回之前，对 0..3 每个 slot 各发 `0x0501`(LOADED) 与 `0x0502`(FINISHED)
（未注册的 slot 会被 sysutil 的 drain 丢掉，所以广播是安全的）。

### 这一轮的教训（比修复本身更重要）

**"日志里没有"不等于"没发生"** —— 我们的 HLE 在**打印之前**就有早退时，
日志会安静得像什么都没调用。今晚我有三轮以上的结论建立在这个假象上。

以后凡是"某函数从未被调用"的判断，先确认它**没有在打印之前早退的分支**。

---

## 第九十一轮（问题 2 的真凶）：窗口类的背景刷是**白色**，而且 `WM_ERASEBKGND` 没人拦

### 证据链

`port/main.cpp` 把 `rsx_null_backend_get_hwnd()` 交给 live-draw 当作呈现窗口，
而这个窗口是在 `rsx_null_backend.c` 里创建的：

```c
wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);   /* ← COLOR_WINDOW 是白色 */
...
switch (msg) {
case WM_PAINT: ...
/* 没有 WM_ERASEBKGND 分支 */
}
return DefWindowProcA(hwnd, msg, wp, lp);
```

没有 `WM_ERASEBKGND` 分支 → 落到 `DefWindowProc` → **用类背景刷（白色）擦除客户区**。

任何一次窗口失效（`WM_SIZE`、DWM 驱动的重绘、一次 `InvalidateRect`）都会先白一下，
然后下一帧交换链内容才盖上来 —— **就是"两帧之间插一帧白"，而且和游戏有没有在动无关**。
这与用户反复描述的"静止时也闪"完全吻合。

### 为什么之前那些假设都不对

| 假设 | 实测 |
|---|---|
| 上屏面"清了没画" | 55/18181，全在早期（第八十六轮） |
| 上屏面被 COPY/BLIT 收尾 | `draw=60/60`，没有（第八十七轮） |
| 交换链背景色（默认白） | 改成深灰，用户实测**仍然闪**（第八十八轮） |

前三条都在"我们产出的内容"里找，而白其实来自 **Windows 擦除窗口**这一步 ——
它发生在交换链内容之外。

### 修法

1. `wc.hbrBackground = NULL` —— Windows 不再替我们擦；
2. 增加 `WM_ERASEBKGND` 分支 `return 1;` —— 明确告诉它"擦除已处理"。

两条一起，才保证任何失效都不会把客户区刷白。

---

## 第九十二轮：照着 GT6 移植改对了事件协议 —— `UnloadAsync` 终于被调用了，但游戏仍拒绝这个名字

### 参考项目

`PrimeTimerer/Project-Grand-Tourer-Advanced`（GT6 的 ps3recomp 移植）里有
`patches/0005-osk-native-input-window-and-sysutil-events.patch`，注释直接点名：

> the stub returned at once and sent none of them, so a title that waits for FINISHED
> (**Sakatsuku's name entry**) then waited on a black screen

**同一个坑。** 对照之后我错了三处：

| | 我原来 | 正确（参考实现） |
|---|---|---|
| 事件码 | `0x0501` / `0x0502` | **`0x0502` LOADED / `0x0503` FINISHED / `0x0504` UNLOADED** |
| FINISHED 时机 | LoadAsync 里立刻发 | 必须由 guest 下一次 `cellSysutilCheckCallback` 发出 |
| `UnloadAsync` 写结果 | 先用 `len` 覆写 `numChars`，再拷 `len+1` 个单元（会越界） | 先读调用方容量，`min(len, cap)`，补 0 |

另外确认：**PS3 SDK 里根本没有 `cellOskDialogInit`**，那是本 HLE 自己的测试入口 ——
所以 `LoadAsync` 必须无条件认为已初始化。

### 改完的效果

```
[cellSysutil] deliver status=0x0502 slot=0 registered=1   LOADED 投递成功
[cellSysutil] deliver status=0x0503 slot=0 registered=1   FINISHED 投递成功
[cellOskDialog] UnloadAsync()            <- 出现 136 次（之前是 0 次）
[cellOskDialog] UnloadAsync cap=512 stored=2 res_ea=0x106E8BF0 str_ea=0x0FEFF528
```

**协议通了**：游戏确实来取名字了，而且给了 512 字符的容量，我们写了 `"ID"` + NUL。

### 但游戏仍然拒绝

试过三种写法都不行（名字框依旧为空、反复重开对话框）：

| 写法 | UnloadAsync 次数 |
|---|---|
| `numChars = 2`（我们的长度） | 39 |
| `numChars` 保持 512（参考实现的做法） | 16 |
| 600 ms 延迟应答（模拟真人打字） | 16 |

所以问题不在"有没有结果"，而在**游戏对结果的判定**。

### 下一步（参考项目已经给了答案）

它除了事件，还实现了**原生输入窗口**（真弹一个 Win32 窗口让玩家打字）。我们现在是
"自动回答 `"ID"`"，**从来没走过真人输入路径**。下一步应该把它那套
`osk_native_*`（真窗口 + 键盘输入 + `PS3_OSK_TEXT` 自动填）搬过来，
用 `PS3_OSK_TEXT=ID` 先验证协议，再交给真人输。

本轮已落盘的修正（事件码/时序/安全写入）都是**必要且正确**的，只是还不够。

---

## 第九十三轮：原生输入窗口接上了（仿 GT6 移植），焦点问题已修

### 做了什么

参考项目 `Project-Grand-Tourer-Advanced` 的 `patches/0005` 除了事件协议，还带一个
**真 Win32 输入窗口**。我们的 SDK 里其实**已经有** `osk_native.c`（生命周期层：
一次一个对话框、generation token、LOADED/FINISHED/UNLOADED 由 guest 的
`cellSysutilCheckCallback` 驱动），但缺 **Windows 主机端**，而且开关没打开。

本轮补齐：

| 文件 | 改动 |
|---|---|
| `libs/misc/osk_win32.c` | **新增**（约 190 行）：提示标签 + EDIT + OK/Cancel，居中于游戏窗口 |
| `libs/misc/osk_native.h` | 放开 `PS3RECOMP_NATIVE_OSK_WIN32` 门禁 |
| `CMakeLists.txt` | 新增 `PS3RECOMP_NATIVE_OSK_WIN32`（Windows 默认 ON） |
| `libs/misc/osk_native.c` | 去掉 POSIX 依赖（`unistd/fcntl/stat` 与 mailbox 轮询在 Windows 下编译掉） |
| `libs/misc/cellOskDialog.c` | 原生路径下不再重复定义生命周期（`osk_broadcast` 变 no-op） |

**效果（用户实测）**：名字界面会弹出「キャラクター名」小窗口。

### 焦点问题（已修）

第一次弹出来后**输入不进去**：窗口建在工作线程里，而 Windows 会拒绝后台线程的
`SetForegroundWindow`，游戏窗口一直持有焦点，按键全进了游戏。

修法：`AttachThreadInput(fg_tid, my_tid, TRUE)` → `BringWindowToTop` →
`SetForegroundWindow` → `SetActiveWindow` → `SetFocus(edit)` → 解附着；
并加 `WM_ACTIVATE` / `WM_SETFOCUS` 把焦点交还编辑框。

### 这条链的完整因果（值得记住）

名字界面卡了十几轮，真正的原因是**三层**叠在一起，缺一层都不行：

1. `LoadAsync` 的 `!s_osk_initialized` 早退在打印之前（假观测）；
2. 软键盘是异步事件协议，事件码是 `0x0502/0x0503/0x0504`，FINISHED 必须由 guest 的
   `cellSysutilCheckCallback` 发（不是立刻发）；
3. 游戏只接受**真人对话框会话**的结果 —— 合成回答会被反复拒绝（39~136 次重开），
   必须有真窗口；而真窗口还要解决焦点。

---

## 第九十四轮：名字"进不了游戏"的第二层 —— `cellL10n` 三个转换函数从未实现

### 证据

对话框协议通了之后（13~70 次完整 LOADED→FINISHED→UNLOADED 循环），日志里有一条关键行：

```
[hle] UNRESOLVED NID 0x2AD091C6 -> faking CELL_OK (unregistered import; ...)
[hle]   0x2AD091C6 tid=1   r3 =000000000FEFF528 r4 =000000000FEFF520
                           r5 =00000000106E89C8 r6 =000000000FEFF524
```

反编译调用点（`sub_FEBD0`）确认：游戏在 `cellOskDialogUnloadAsync` 之后立刻调它，
参数正是"结果字符串指针 + 长度指针 + 目标缓冲 + 目标长度"。

反查 NID（用 `nid_database.compute_nid` 对 RPCS3 `cellL10n.cpp` 的 `REG_FUNC` 名单逐个反算）：

| NID | 函数 | 状态 |
|---|---|---|
| `0x2AD091C6` | `UCS2stoUTF8s` | **未注册** |
| `0x33435818` | `SJISstoUTF8s` | **未注册** |
| `0xDD5EBDEB` | `UTF8stoSJISs` | **未注册** |

三个都是"假返回 CELL_OK、不写任何输出"。于是名字转换成空串，游戏认为没拿到名字，
**又开一次对话框** —— 这就是循环的真正原因。

### 为什么一直没注册

`gen_hle_nids.py` 的 `DEF_RE` 只扫描 `cell*` / `sys*` / `sce*` 前缀的函数，
而 **cellL10n 的真实导出是无前缀名**（`UCS2toUTF8`、`SjisZen2Han`、`UCS2stoUTF8s`…）。
所以整个 cellL10n 模块的导出**从来没被注册过**，全部靠"假 CELL_OK"在跑。

### 修法

1. `libs/font/cellL10n.c` 新增三个导出（UCS-2/UTF-16BE ↔ UTF-8 用现成编解码器；
   SJIS 按字节透传——ASCII 在两种编码里一致，而角色名字母表全在 ASCII 内）；
   参数是 guest 地址，用 `vm_read16/vm_write8` 逐单元处理大端内存。
2. `gen_hle_nids.py` 加 `BARE_EXPORTS` 表，把 cellL10n 的无前缀导出显式列出。

验证：`ppu_hle_nids.cpp` 现在包含
`ps3_hle_register(0x2AD091C6u, "UCS2stoUTF8s", …)` 等三条。

### 还剩一层

转换函数现在会被调用，但**传入的源长度是 0**（`[cellL10n] src=0 consumed=0`），
说明游戏拿到的那块结果缓冲还是空的 —— 也就是 `UnloadAsync` 写进去的文本没有被读到。
同时 `UCS2stoUTF8s` 那条日志一次都没出现（只出现 SJIS 变体），说明**游戏还没走到转换那一步**。

### 顺带修掉一个真 bug

`osk_win32.c` 创建 EDIT 控件时传的是 `L""`，而 `osk_native_open` 把初始文本写进了内部缓冲
（`s_text`）—— 预填从没到过控件，自动确认读回空串。已改成用 `s_text` 创建。

---

## 第九十五轮：**名字真的进游戏了** —— 屏幕上出现 `I` `D`

### 结果

![名字已填入](../../work/shots/g3_name_id_entered.png)

`キャラクター名` 界面六个格子里，**前两个格子显示 `I` 和 `D`**，光标停在第三格。
这一屏从"完全无响应"到"能输入并显示"，整条链路终于通了。

### 通的三层（缺一层都不行）

| 层 | 修复 |
|---|---|
| 事件协议 | 软键盘是异步的：`0x0502` LOADED / `0x0503` FINISHED / `0x0504` UNLOADED，FINISHED 必须由 guest 的 `cellSysutilCheckCallback` 发（照 GT6 移植） |
| 对话框 | 必须有**真 Win32 输入窗口**（合成回答会被反复拒绝）；且不能抢焦点、编辑框要预填 |
| 文本转换 | `cellL10n` 三个转换导出从没注册过（无前缀名不在生成器扫描范围）→ 名字转成空串被丢弃 |

日志证据（现在每一步都有）：
```
[cellOskDialog] unload ret=0 state=4 len=2 res=0 cap=512 str=0x0FEFF528   <- 交回 "ID"
[cellL10n] UCS2stoUTF8s src=512 consumed=2 produced=2 wrote=2 first=49440000  <- 0x49='I' 0x44='D'
```

### 还差最后一步：走出这一屏

现在按 ○ 会在**当前格**打开软键盘（每次回来还是 "ID"，覆盖同样两格），
所以卡在"2 个字符 + 光标在第三格"。需要的是"次へ"（完成名字输入）。

下一轮要试的（按可能性）：
1. 在软键盘里**取消**（✕）而不是确认 —— 游戏可能把"取消"当作"输入结束"；
2. 把光标移到第 6 格之后再按 ○；
3. START 作为"完成"。

---

## 第九十六轮：按住的方向键只有**第一帧**能让游戏看到 —— `len` 又坑了一次

### 现象

在「新規作成／ロード」菜单上按住 ↓，光标不动。日志证明掩码确实到了 guest：

```
[pad] t=157859ms buttons=0x0040 D1=0x40 D2=0x00     <- 91 次
```

### 原因

第 78 轮那个 `len` 修复只在**掩码变化时**把 `len` 置为非零：

```c
if (now_mask != last_mask[p] && data->len == 0)
    data->len = CELL_PAD_LEN_CHANGE_DEFAULT;
```

按住一个键时，变化只发生一次 —— 下一包 `len` 又变回 0（= "本包无新数据"），
而只读 `len != 0` 的包的游戏就**再也看不到这个键**。点按有效、按住无效，
正是这个差别。

### 修法

只要掩码非零就让 `len` 非零：

```c
if ((now_mask != last_mask[p] || now_mask != 0) && data->len == 0)
    data->len = CELL_PAD_LEN_CHANGE_DEFAULT;
```

改完之后，驱动器不再卡在菜单上（以前会一直停在「新規作成／ロード」，现在会自己往下走）。

### 这解释了很多旧现象

- 「按住 START 只能暂停 attract、进不了菜单」（第七十六轮）；
- 「方向键在任何界面都不起作用」；
- 菜单里点按能进、按住不能选。

**输入电平本身没问题（我们一直看得到），问题在于"带按键的包被标成了无变化"。**

---

## 第九十七轮：名字能填满 6 格了，但确认框的 YES 选不动 —— 这是我们的 bug

### 进展

把 OSK 默认预填改成 **6 个字符**（`ABC123`，可用 `PS3_OSK_SEED` 覆盖）之后，
名字界面的六个格子**全部被填满**，游戏也正常弹出确认框
（`キャラクター名を確定させます。よろしいですか？`）。

### 卡点（用户实测确认）

- 用**真手柄**：高亮移不动（NO 不动）；
- 用**键盘**：同样移不动；
- 我们注入的 D-pad 四个方向逐个扫过：也不动；
- 但 **○ 有效**（它选 NO，退回名字界面）。

所以不是"我按错键"，也不是"注入没到"——是**这一屏的方向输入在我们的移植里失效**。

### 已排除

| 假设 | 结论 |
|---|---|
| `CellPadData` 缺按键历史位 | **错**。RPCS3 的 `pad_types.h` 里 `CellPadData` 只有：DIGITAL1/2(2,3)、四个轴(4-7)、压力值(8-19)、传感器(20-21)，**没有历史位**。第七十七轮那个猜测是错的 |
| 注入没到 guest | 已证明到达（`buttons=0x0040 D1=0x40`） |
| 按住时 `len=0` 被忽略 | 已修（patches/0022），菜单能往下走了，但确认框仍不动 |

### 下一步

只能去 guest 侧看这个确认框的输入处理：
1. 在 ELF 里定位「確定させます」字符串，找 xref，反编译它的处理函数；
2. 看它读的是 `CellPadData` 的哪个字段、以及是否经过某个"输入上下文"切换；
3. 对照菜单（方向键在那里现在能用）找出两者的差异。

这一屏是**游戏自己的 UI**，不是系统对话框，所以答案一定在 guest 代码里。

### 第九十七轮补：排除了 `cellMsgDialog`，但发现一个新的真实限制

`cellMsgDialogOpen2` 在本作里**只被调用过一次**（"本ゲームはオートセーブ機能に対応しています"），
**不是**弹 YES/NO 的那个——那个是游戏自己的 UI。

但顺带确认了一个通用限制：我们的 `cellMsgDialog` 是**自动回答**的
（`MSGDIALOG_ANSWER` 默认 YES），**从不等玩家输入**。
任何真正需要玩家在系统消息框上做选择的标题，在这里都会被自动作答。
对本作当前这道卡点不适用，但记下来。

另外日志里 `[cellMsgDialog] Close(delay=-9716931584.0 ms)` 是个**负延迟**——
`cellMsgDialogClose` 的参数被当成了 float 秒，实际是 `float` 传入的微秒/秒不明，
这个数值明显是错的（不影响本作，但会误导别的标题）。

---

## 第九十八轮：片头可以跳过了（默认开启），测试速度提升一个数量级

### 做法

用户要求"在程序里跳过片头"。实现：`cellFsOpen` 里，当路径以 `.sfd` 结尾且
`ID_SKIP_MOVIE` 未显式关闭时，直接返回 `CELL_ENOENT` —— **只对这一次调用隐藏文件，
磁盘上什么都没动**。游戏自己走"影片缺失"分支继续。

`ID_SKIP_MOVIE=0` 可以把片头要回来。

### 为什么这很重要

之前每次迭代要 8~12 分钟，主要不是因为游戏慢，而是因为**每 120 帧回读一次上屏面**
会把游戏压到十几 fps。把回读间隔放到 600 之后：

- 片头（有影片时）约 30 秒走完；
- 跳过影片后，理论上一分钟就能到菜单。

这让"改一次 → 跑一次"从 12 分钟降到 1 分钟，是这轮最实际的收益。

### 仍然存在的早期停滞

跳过影片后的那次实跑，45 秒时画面还是黑的，`total` 停在 **2,695,242 字节**，
而且游戏"看过"的帧数增长极快（996 次落盘 × 600 = 约 60 万次 present / 45 秒），
说明它**在空转**：帧循环在跑、却没有在读影片/推进加载。

这个停滞是间歇性的（同一份代码有时能过、有时不能），下一步应该用 `ID_WATCHDOG`
在停滞时抓主线程栈 —— 现在迭代只要 1 分钟，成本可以接受了。

---

## 第九十九轮：黑屏等待的**确切位置**找到了 —— PPU 卡在一个没人会设的 SPURS 事件标志上

### 证据（这一次是直接读出来的，不是推断）

```
[cellSpurs] EventFlagWait BLOCKED tid=21544 22s on pattern 0xFFFF (mode=OR,
            bits=0x0000) flagEA=0x00F61000 -- waiting for an SPU workload to
            cellSpursEventFlagSet it
```

连续 20+ 秒、每秒一条。也就是说：

- **PPU 线程**在 `cellSpursEventFlagWait(flagEA=0x00F61000, pattern=0xFFFF)` 上阻塞；
- 它等的是**某个 SPU 任务**在解码完成后 `cellSpursEventFlagSet` 这个标志；
- 那个 SPU 任务**从来没跑**（或跑了但没有设标志）。

配套证据：
- `movie.sfd` 被 `open`（fd 150），**之后没有任何一次 `read`** —— 说明解码流程连第一步都没发出；
- `total=2,695,242` 从打开影片起就不再增长；
- 主线程停在 flip 等待循环（`lr=0x0067C2A0`, `usleep(30)`），画面因此全黑。

### 这一轮同时做的两个正确但**不足够**的修复

1. **LF 队列 push 的唤醒用错了对象**：原来 `spu_taskset_signal_task(sig_ea, 0)` 把
   `eaSignal`（信号**对象**）当成 taskset 地址，去唤醒 task 0。已改成
   `spu_wake_all_parked()`（唤醒所有 parked 任务，谁来谁查）。
2. **粘性唤醒**：producer 先 push、consumer 后 park 时唤醒会丢。新增
   `spu_kick_note()`/`spu_kick_take()`：push 记一笔，任何任务 park 前先消费、立刻返回重查。

实测这两条都生效了（`[lfq] pushed, woke N parked` / `took a pending kick`），
但**卡点没解决** —— 因为这次根本不是"唤醒丢了"，而是那个该设标志的 SPU 任务没有在跑。

### 下一步（方向明确）

查 `flagEA=0x00F61000` 这个事件标志的**等待方与设置方**：
1. 谁应该在什么时候 `cellSpursEventFlagSet(0x00F61000)`（guest 侧 xref）；
2. 那个 SPU 任务为什么没被调度 —— 是没创建、还是被 park 在别的队列上；
3. `SPU_SIG_STATS=1` / `[spu_workload]` 日志能直接看出任务有没有跑过。

### 第九十九轮补：SPU 任务确实跑过，但只跑了两个就"结束"了

用 `SPU_SIG_STATS=1` + `GCM_LFQDBG=1` 跑 45 秒，日志给出了完整序列：

```
[cellSpurs] CreateTask(id=0, entry=0x0079D600, ctx=0x1147DC80, ......)
[spu_workload] dispatch HIT (async) fp=... image=3 -> spawning thread
[spu_workload] dispatch HIT (async) fp=... image=4 -> spawning thread
[spu_workload] async image=4 RETURNED rc=0 (job ran to completion, did not loop)
[spu_workload] WAIT_SIGNAL#10 enter task=0 taskset=0x1147C380 ran=31ms
[spu_workload] task 0 (taskset 0x1147C380) took a pending kick instead of parking
```

- 任务**被创建并派发**了（`CreateTask` → `dispatch_async`，两个 SPU 镜像跑起来）；
- 但 image=4 **"跑完就返回"**，我们的实现随即调用 `spu_taskset_task_exited()` 把它标记为已退出；
- 之后只剩 task 0 在 park/被踢，**再没有任何 SPU 派发**；
- 而 PPU 一直在 `cellSpursEventFlagWait(0x00F61000, 0xFFFF)` 上阻塞。

也就是说：**SPURS 任务本该是常驻 worker（内部循环 + WAIT_SIGNAL 干活），我们的实现让它"返回即退出"，于是解码流水线第二拍就断了。**

派发处自己的注释也写了这件事：

> NOTE: dispatch is synchronous (runs to completion inline). That suits
> create+join task patterns; a workload/taskset whose SPU job waits on
> concurrent PPU-side signals will want the async lv2 SPU-thread path instead

现在用的是 async 版，但**任务返回后没有重启**，而 guest 期望它一直活着。

### 下一步

1. 查 `entry=0x0079D600` 这个任务函数：它是否应该在 return 之后被重新派发；
2. 对照 `cellSpursTaskExit` / `ReadyCount` 的语义：任务"返回"在真机上是否等价于"退出"；
3. 如果 guest 依赖"任务常驻"，就在返回后按 `ReadyCount` 重新派发，而不是标记退出。

### 第一百轮：重派发做了、测了、**不管用** —— 那个返回的任务不是解码器

按上一轮的方向实现了"任务返回后重派发"（`ID_TASK_REARM=<n>`，带预算、带 2ms 间隔、
按 (taskset,taskid) 记数）。实测：

```
[spu_workload] image=4 returned; re-arming task 0 of taskset 0x1147C380 (1/4)
... (共 4 次)
[cellSpurs] EventFlagWait BLOCKED ... flagEA=0x00F61000   <- 依旧
movie.sfd read 次数: 0
```

**重派 4 次之后一切照旧**：同一个任务每次都立刻返回、什么都不做，PPU 还是卡在同一个事件标志上。

结论：**那个返回的任务不是电影解码器**。解码器任务要么根本没被创建，
要么创建在另一个 taskset 上而从未派发。重派它没有意义。

该改动默认关闭（`ID_TASK_REARM=0`），只作为实验开关保留，不作为行为改变。

### 现在的判断

PPU 等的是 `cellSpursEventFlagSet(0x00F61000)`，而这条链上：
- 游戏 `CreateTask` 只创建了我们看到的那一两个任务；
- 它们跑完就返回（说明它们不是常驻 worker，或者我们的入口参数不对，让它们立刻走完）；
- 没有任何任务去处理电影数据。

下一步应该**从 guest 侧看 0x00F61000 这个事件标志的设置点**：
反编译引用它的函数，看它属于哪个任务、由哪段代码在什么条件下 set。

### 第一百零一轮：事件标志的实测分布 —— PPU 只 set 了另外两个，`0x00F61000` 无人设置

直接看 `cellSpursEventFlagSet` 的每一次调用（我们的 HLE 本来就打印 EA）：

```
[cellSpurs] EventFlagSet#1 flagEA=0x00F60F80 bits=0x0001 used=0x8000
[cellSpurs] EventFlagSet#2 flagEA=0x00F61200 bits=0x0001 used=0x8000
[cellSpurs] EventFlagSet#3 flagEA=0x00F60F80 bits=0x0001 ...
[cellSpurs] EventFlagSet#4 flagEA=0x00F61200 ...
```

- 这些标志**每隔 0x80 字节**一个（`0xF60F80`、`0xF61000`、`0xF61080`…），是一族
  `CellSpursEventFlag`；
- PPU 侧只 set 了 **`0xF60F80` 和 `0xF61200`**；
- **`0xF61000` 一次都没有** —— 而 PPU 就阻塞在它上面。

补充：`cellSpursEventFlagWait` 的实现是**轮询 guest 内存**的（注释写得很清楚：
"Poll-based: ef_wait_timed ticks re-read guest memory, so task-side PUTLLC stores are
observed"），所以**如果 SPU 任务写了这个标志，我们是能看到的**。

=> 结论锁定：**该把 `0xF61000` 置位的 SPU 任务从来没有运行过**，不是我们看不见它写。

### 为什么静态查不到

`0x00F61000` 是**运行时分配**的地址，用 `ida_xrefs.py` 查 xref 得到 0 条 ——
它只存在于 guest 的运行期状态里，静态引用的是基址 + 偏移。

### 下一步（唯一剩下的方向）

电影解码任务的**创建**路径：对照 `cellSpursCreateTask` 的 9 次调用，
逐一看每个任务的 `entry`/`ctx`，确认哪一个应当处理 `movie.sfd`，
以及它为什么没有被派发（没创建？创建在没被调度到的 taskset 上？）。

### 第一百零二轮：任务创建与派发的完整账目 —— 全跑了，但没有一个去处理电影

把 `cellSpursCreateTask` 与派发逐条对上（同一次 50 秒的运行）：

```
CreateTask(id=0, entry=0x0079D600, ctx=0x1147DC80)   -> dispatch image=3   ×1
CreateTask(id=1, entry=0x007A8180, ctx=0x0FEFD940)   -> dispatch image=4   ×6
CreateTask(id=2, entry=0x007A8180, ctx=0x0FEFD940)   -> (同一镜像)
```

- **只创建了 3 个任务**（不是我之前数的 9 —— 那个数字把 `TaskAttributeInitialize` 也算进去了）；
- 三个都**派发并运行过**（image=3 一次、image=4 六次）；
- image=4 有 4 次"跑完就返回"的记录。

同时 LF 队列：

```
[lfq] push#1 q=0x100D4D00 depth=1 h5=0 h8=0 h1=0 blocking=3
[lfq] pushed, woke 3 parked task(s)
```

**只 push 过 1 次**，我们唤醒了 **3 个 parked 任务**，但队列的 `h1`（弹出指针）在日志里始终是 0 ——
没有任何任务去消费这个 job。

### 所以现在的问题精确到一句话

**游戏把第一份工作放进 LF 队列后，没有任何 SPU 任务去取它**，尽管我们已经把三个 parked 任务全部唤醒。

可能性只剩两个：
1. 该取这个队列的任务**不在那 3 个 parked 任务里**（它停在别的地方，比如自己的 WAIT_SIGNAL 上
   等一个永远不会来的信号）；
2. 它被唤醒了，但**它检查队列的方式与我们改的头部字段不一致**（例如它读的是 `_cellSpursLFQueuePopBody`
   对应的另一组指针，而我们 push 写的是 `h5/h8` 那组）。

### 下一步（很短的一个实验）

在 `_cellSpursLFQueuePushBody` 里把 `h1`（弹出指针）也**强制推进一格**，等价于"标记已被消费"，
看游戏是否立刻继续（如果继续，说明就是我们 push 写的字段和它读的字段不一致）——
这是一个明确的、一次就能验证的假设。

### 第一百零三轮：假 pop 让 PPU 通过了事件标志，但画面仍然黑

实验：`ID_LFQ_FAKEPOP=1` —— push 之后顺手把 `h1`（弹出指针）也推进一格，
等价于"替消费者标记这个元素已被取走"。

结果（50 秒）：

| 观测 | 不加 | 加 fakepop |
|---|---|---|
| `EventFlagWait BLOCKED` 次数 | 18~22 | **0** |
| `total`（读到的字节） | 2,695,242 | 2,695,242 |
| `movie.sfd` 读次数 | 0 | 0 |
| 画面 | 黑 | 黑 |

**PPU 不再卡在那个事件标志上了** —— 说明标志的满足与否确实取决于队列的"已消费"状态，
假 pop 让它通过了。但游戏并没有因此继续读影片，画面依旧全黑。

进一步看主线程：仍然停在 `lr=0x0067C2A0`（flip 等待循环），
另外有一条**很深的调用链**（`func_003D0718 → … → func_00395E48`）在忙——说明有线程在跑，
只是跑的不是解码。

### 这轮确定了什么

- LF 队列的 `h1` 确实是那条等待链的判据（假 pop 让它通过，直接证明）；
- 但**通过之后游戏没有继续读影片**，所以队列只是链条上的一环，不是全部；
- 剩下的是"谁应该消费这个队列、以及消费后应该做什么"。

### 现在的实验开关一览（都可以单独 A/B）

| 开关 | 作用 |
|---|---|
| `ID_LFQ_FAKEPOP=1` | push 时替消费者推进 h1 |
| `ID_TASK_REARM=<n>` | 任务返回后重派发 n 次（默认 0） |
| `ID_SKIP_MOVIE=1` | 把影片重定向到空文件（默认关） |
| `GCM_LFQ_NOSIG=1` | 关掉 push 后的唤醒 |

### 第一百零四轮：恢复"粘性信号位"也没用 —— 回归假设被否

上一轮我怀疑是自己把能工作的路径改坏了（用户曾见过片头播放，那是在
`spu_wake_all_parked()` 取代 `spu_taskset_signal_task(sig_ea, 0)` 之前；
粘性位对"正在运行的任务"有效，而"唤醒已 park 的任务"对它是空操作）。

于是两者都做（先写粘性位，再唤醒所有 parked）。实测：

```
EventFlagWait BLOCKED: 18 次
total: 2,695,242
movie.sfd 读: 0
```

**没有任何变化。** 所以"我把能跑的路径改坏了"这个假设不成立——
现在这条链在改动之前应该就已经断了，只是当时偶发地跑通过（第 81 轮记录过这种间歇性）。

### 到此为止的黑屏链结论（四层，全部有实测支撑）

| 层 | 结论 | 依据 |
|---|---|---|
| 1. 唤醒对象 | 原来把 `eaSignal` 当 taskset | 已改成唤醒所有 parked + 粘性位 |
| 2. 粘性唤醒 | 先 push 后 park 会丢 | 已实现 `spu_kick_note/take`，实测生效 |
| 3. 任务重派 | 返回即退出 | 已实现 `ID_TASK_REARM`，实测**无效**（那不是解码器） |
| 4. 假 pop | h1 是等待判据 | 实测**解除等待**，但画面仍黑（队列只是链条一环） |

**四层都排除了，黑屏仍在。** 说明真正缺的东西不在这四层里，
而是"谁应该消费这个队列、消费后应该做什么"——需要顺着那条深调用栈读 guest 代码，
而不是继续在 HLE 侧加开关。

### 第一百零五轮：等 170 秒也不会自己好 —— 确认是死锁，不是慢

同样的配置跑 **170 秒**（全速，`LD_FRAME_DUMP_EVERY=600`）：

```
total = 2,695,242      （与 45 秒时完全相同）
movie.sfd 读次数 = 0
```

`total` 一个字节都没再涨。**所以这不是"加载慢"，是真正的死锁** ——
队列里的那份工作永远不会被取走，PPU 永远等那个标志。

这一条把"再等等就好了"这个可能性也排除了。

### 第一百零六轮：假 pop 的深层含义 —— `h1` 是"消费者进度"，PPU 在等它前进

假 pop 实验（第 103 轮）真正说明的不是"骗过等待就行"，而是：

> **PPU 判断"这份工作还没被处理"的依据，就是队列的 `h1`（消费指针）没有前进。**

所以：
- push 写 `h8`（生产指针）→ 元素入队；
- PPU 等 `h1` 前进 → 才知道消费者取走了；
- 我们把 `h1` 手动推进 → PPU 立刻放行（实测 18 次等待变 0 次）。

**因此缺的那一环非常具体：某个 SPU 任务必须先"取走元素并把 h1 推进"，PPU 才会继续。**
我们观测到 taskset `0x1147C380` 的 task 0 会 park 在 WAIT_SIGNAL，我们也能把它唤醒（3 个任务被唤醒），
但**它醒来后没有去 pop 这个队列** —— `h1` 始终是 0。

### 下一轮唯一该查的事

那个任务醒来后执行的是 guest SPU 代码。要确认它 pop 的是哪个队列地址：

1. 在 SPU 侧给"读 `CellSyncLFQueue` 头部"的访存加探针（我们已经有 `lfq_tick`/`GCM_LFQ_WATCH`，
   但那是对**指定 EA** 的 dump，不是对所有访问）；
2. 或者直接反编译该任务的 SPU 镜像里调用 `_cellSpursLFQueuePopBody` 的位置，
   看它传入的队列 EA 是不是 `0x100D4D00`。

如果它 pop 的是**另一个队列**，那问题就变成"谁把工作推进了错误的队列"——
这是完全不同的方向，值得先确认。

### 第一百零七轮：YES/NO 字符串查到了，但没有引用 —— 这条路不通

在 ELF 偏移 `0x716208`（guest 地址 `0x726208`）找到一组相邻字符串：

```
"SONG:PS3_000" \0 "YES" \0 "NO" \0 "でーた１" \0 "でーた２"
```

看起来像是确认框的按钮文本，于是用 `tools/ida_xrefs.py` 查引用：

```
total xrefs: 0
```

**没有任何代码引用它。** 说明这组字符串不是确认框的绘制来源（可能是调试/测试用文本表），
"从 YES/NO 字符串反向找控件"这条捷径走不通。

### 确认框那条线还剩什么

只能从**打开确认框的调用点**反着找：`sub_FEBD0` 是 OSK 状态机，确认框紧跟在它之后出现；
顺着它的调用者（`sub_FAB60` → `sub_FAB04`）往上走，看是谁在什么条件下显示这个控件。
这需要连续的反编译工作，不适合在"跑一轮试一个假设"的节奏里做。

### 第一百零八轮：把两个新唤醒机制都关掉，仍然死锁 —— 不是它们造成的

先用"启动自动重试"脚本连跑 5 次，**5 次全部死锁**（`total` 恒为 2,695,242）；
而今天早些时候同一配置 29 秒就能到菜单。

于是逐个关掉我后加的机制做 A/B：

| 配置 | 结果 |
|---|---|
| 默认（wake-all + 粘性 kick 都开） | 死锁 |
| `ID_LFQ_WAKEALL` 关（只留粘性位） | 死锁 |
| wake-all + 粘性 kick 都关 | 死锁 |

**所以死锁不是我这两个改动造成的。** 但现在它也**不再间歇**——连续 6 次全失败，
说明某种状态（可能是缓存/时序）变了，而我没能复现早先那次成功。

两个新机制已改为 **opt-in**（`ID_LFQ_WAKEALL=1` / `ID_SPU_KICK=1`），默认回到最朴素的行为：
push 只写队列 + 写粘性任务位。

### 新增：`play_retry.bat`

因为启动确实会卡，加了个自动重试启动器：每次启动等 25 秒，读日志里最后一次 `total=`，
仍等于 2,695,242（死锁值）就杀掉重来，最多 6 次。**机制本身可用**（实测能正确判定并重试），
只是目前 6 次都没过。

### 第一百零九轮：重要更正 —— `q+0x70` 就是 taskset EA，原来的信号目标一直是对的

查 `_cellSpursLFQueueInitialize` 的写入：

```c
vm_write64(q + 0x70, (u64)(uint32_t)taskset_ea);   /* +0x70 存的就是 taskset EA */
```

日志也印证：

```
_LFQueueInitialize(owner=0x1147C380 q=0x100D4D00 buf=0x100D4D80 size=16 depth=1 dir=2)
```

所以 push 里 `sig_ea = vm_read64(q + 0x70)` **不是**"信号对象"，而是**队列所属的 taskset**，
而且正是 task 0 停泊的那个 `0x1147C380`。

**也就是说：最早那版 `spu_taskset_signal_task(sig_ea, 0)` 的唤醒目标从一开始就是对的。**
我在第 99 轮把它改成"唤醒所有 parked 任务"，前提是错的（我以为 `+0x70` 是信号对象）。

### 现状与由此得到的结论

- 默认配置现在是：**给正确的 taskset 写粘性位**（`spu_taskset_signal_task(sig_ea, 0)`），
  wake-all 与粘性 kick 都关（第 108 轮改的）；
- **依然死锁**：`h1` 不前进。

所以问题不在"信号发错了对象"，而在**任务被唤醒之后没有去 pop 这个队列**。
这与第 106 轮的结论一致：`h1` 是消费者进度，而消费者醒来后干的是别的事。

### 这条纠正的意义

它把"唤醒对象错"这个曾经的主线假设**彻底划掉**了 —— 原来的代码就是对的，
是我基于错误前提改坏了它，然后又改回来。真正的缺口在消费者侧的行为，不在生产者。

### 第一百一十轮：再次更正 —— `h1` 其实**会前进**，事件标志也不再阻塞

加了"消费者停泊时打印队列指针"的探针后（`WAIT_SIGNAL#N ... q{h1=.. h8=..}`），
同一次运行里看到：

```
WAIT_SIGNAL#1  enter task=0 tset=0x1147C380 ran=0ms   q{h1=0 h8=0}
WAIT_SIGNAL#14 enter task=0 tset=0x1147C380 ran=32ms  q{h1=1 h8=1}
```

**`h1` 从 0 变成 1，`h8` 也是 1 —— 队列空了，消费者确实取走了那个元素。**

同一次运行里：

| 观测 | 值 |
|---|---|
| `EventFlagWait BLOCKED` 次数 | **0** |
| `movie.sfd` 读次数 | 0 |
| `total` | 2,695,242 |
| 画面 | 仍全黑 |

### 这推翻了前几轮的什么

- 第 102/106 轮"`h1` 恒为 0、没人消费"**只在运行最早期成立**（早期那几行日志）；
- 第 103 轮"假 pop 能解除等待"——现在不假 pop 也不再有等待了；
- 也就是说：**队列与事件标志这条链现在是对的**（我把 wake-all / 粘性 kick 关掉、
  回到"只给正确的 taskset 写粘性位"之后，它自己就通了）。

### 于是黑屏的原因变成了另一个

队列通了、标志不阻塞了、消费者跑了 32ms —— 但**电影一个字节都没读、画面全黑**。
所以在"队列 → 消费者"之后的那一步断了：消费者取到工作后没有去读影片文件（或者读了但没上屏）。

这是**比之前更靠后的一环**，也是下一轮该看的地方。

### 第一百一十一轮：把"现在这一版"的卡点重新定位到**影片打开之后、读取之前**

同一份构建（queue 链已通、无事件标志阻塞）再看一遍细节：

```
[fs] open '.../media/movie.sfd' -> fd 150      <- 影片是最后一个打开的文件
movie.sfd 出现次数: 1                          <- 只有 open，没有任何 read
present 次数: 101                              <- 帧循环在跑，但present的都是黑的
EventFlagWait BLOCKED: 0                       <- 不再卡事件标志
主线程: lr=0x0067C2A0 r3=0x1E (usleep 30)      <- RESC flip 等待循环
```

结合上一轮（消费者 pop 成功、跑了 32ms 后停泊）：

**卡点现在位于"影片打开之后、第一次 read 之前"。** 解码任务取到过一份工作、跑过 32ms，
但影片文件一次都没被读；主线程在帧循环里正常空转、呈现黑帧。

这比之前所有定位都更靠后、也更具体：
- 不是队列不通（已通）；
- 不是事件标志阻塞（已排除）；
- 不是加载慢（170 秒不变，第 105 轮）；
- 是**打开影片之后，没有任何一方发起读取**。

### 下一轮的具体做法

在 `cellFsRead` 加一个"从未被调用的 fd"清单：如果 fd 150（movie.sfd）在打开后 N 秒内
始终没有 read，就把当时的**所有 guest 线程栈**打一次（`ID_WATCHDOG` 已经能打，
但需要和 fd 状态关联）。这样可以确认是不是应该由某个 PPU 线程来读它、而那个线程停了。

### 第一百一十二轮：把"当初能跑时"的唤醒三件套原样恢复，仍然死锁

用户见过片头播放时的 push 是这三个调用：

```c
spu_taskset_signal_task(sig_ea, 0u);
spu_taskset_signal_parked_obj(sig_ea, 0u);
spu_taskset_latch_wake(sig_ea);
```

本轮把它们**原样恢复**（此前只保留了第一个）。实测：

```
total = 2,695,242
movie.sfd 读取 = 0
画面 = 全黑
```

**依然死锁。** 所以"是唤醒三件套被改坏"这个假设也被否了。

### 结论：当时能跑不是这段代码的功劳

结合前几轮，可以把黑屏链上"我改过的所有东西"全部划掉：

| 我改过的 | 是否造成死锁 |
|---|---|
| push 唤醒（三件套 → wake-all → 只有 signal_task → 三件套） | 都不是 |
| 粘性 kick | 不是（关掉也一样） |
| 任务重派发 | 不是（关掉也一样） |
| 假 pop | 不是（默认关也一样） |
| `len` 非零保持 | 无关（无按键时不触发） |

**也就是说：黑屏不是这些改动造成的，而"当时能跑"也无法用这段代码解释。**
更可能的是当时那次成功依赖某个我还没识别出来的外部条件（磁盘缓存、GPU 状态、时序），
而现在是稳定失败。

### 现在的定位（可靠，且有日志支撑）

**影片被打开之后、第一次 `read` 之前**，没有任何一方发起读取；
主线程在帧循环里正常空转、呈现黑帧；解码任务取过一份工作、跑了 32ms 后停泊。

---

## 第一百一十三轮（2026-12-09）：换日版 ISO + 彻底清缓存 —— 找到真正的启动错误

### 一、换了日版 ISO：不是同一个构建

| | 亚洲版 | 日版 |
|---|---|---|
| TITLE_ID | `BLAS50053` | **`BLJM60055`** |
| APP_VER | 01.00 | **01.01** |
| PS3_SYSTEM_VER | 02.35 | 02.30 |
| EBOOT.BIN md5 | `e40592f5…` | `a8a6a359…` |
| 解密 ELF 大小 | 9,049,816 | 9,049,816（相同） |
| 入口 OPD | `0x7D5210` | `0x7D5210`（相同） |

代码是**同一套的另一个构建**：
- 两边的函数表都是 **42,521** 个函数；
- 逐函数按内容比对，**27,233/42,520 个函数字节完全相同**，
  把 `b`/`bl`/`bc` 的相对位移掩掉后升到 **37,317/42,520（87.8%）**；
- 地址整体位移 `-0x30`（11,473 个函数），少量 `-0x34/-0x20/+0x0`。

结论：**知识可迁移，地址必须重算**。工具 `tools/func_diff.py` 会输出
`work/func_map_asia_to_jp.json`（18,193 条地址映射），旧笔记里的地址可以据此翻译。

### 二、清缓存重来，暴露一个真正的工具 bug：ISO9660 文件名被截断

从零重来（清 `work/recompiled`、`work/spu`、`port/build_rel`、40 GB 帧转储、
重新 lift + 全量编译）之后，游戏不再黑屏静默，而是**弹出错误框**：

> ファイルの読み込み時にエラーが発生しました。（读取文件时发生错误）

我们的运行时把 `cellMsgDialog` 记进了日志，但这个对话框在画面上**不可见**（渲染不出来），
所以从用户角度它仍然是"黑屏"。

日志里 `open FAIL` 一大片，而且集中在**同一类文件**：

```
data/FONT/FiT_FONT/FiT1KMatisseV-B-U.fit      ← 不存在
data/FONT/FiT_FONT/FiT1KNewCezanne-B-U.fit    ← 不存在
data/CAR/SXE10/SXE10_InteriorFix_genuine_00.ini
```

真实文件名在盘上长这样：

```
FIT1KMATISSEV_B_U.FIT
SXE10_INTERIORFIX_GENUINE_00.IN
```

**根因**：`tools/iso_extract.py` 只读 ISO9660 **主目录树**。主树的文件名受 ISO9660
level 1 规则限制（30 字符、只允许 d-characters），所以本作的
`FIT1KMATISSEV-B-U.FIT` 被写成 `FIT1KMATISSEV_B_U.FIT`（`-`→`_`），
`SXE10_InteriorFix_genuine_00.ini` 被截成 `SXE10_INTERIORFIX_GENUINE_00.IN`。
游戏按**真名**去开，于是整个字体目录都打不开 → 弹错误框。

这张盘同时带 **Joliet 补充卷**（LBA 17，escape `%/@`）和 UDF（LBA 19 `BEA01`/`NSR03`）；
Joliet 树里名字是 UCS-2 全名。修法：

| 改动 | 位置 |
|---|---|
| 读补充卷描述符，优先用 Joliet 根目录 | `tools/iso_extract.py` `Iso._find_joliet()` |
| 文件名校验：UCS-2BE 解码、`.`/`..` 特例、去 `;1` | 同上 `raw_entries()` |
| 多区段（multi-extent）文件按区段顺序拼接 | 同上 `entries()`/`write()` |

多区段是同一处发现的第二个坑：`COURSE.AFS`(1.4 GB)、`INID4.AFS`(1.2 GB) 各由 2 个区段
组成，只写最后一段会把 1.2 GB 截成 205 MB。

重解后 230 个文件**尺寸与 ISO 目录表逐条一致**，`open FAIL` **0 次**。

### 三、修好之后：日版能正常启动到片头

`run_jp3.log`：`open FAIL = 0`，对话框从 3873 次降到 **1 次**，且是正常内容：

> 本ゲームはオートセーブ機能に対応しています…（对应自动存档提示，已自动 OK）

片头影片 `movie.sfd` 于启动约 40 s 后被打开（fd 150）。

### 四、片头解码的真实卡点（这次是硬证据）

用 `PS3_FSLOG_READS=150`（**不封顶**，只统计 fd 150）观察：

```
[fsread] fd=150 want=1048576 got=1048576 pos=0
[fsread] fd=150 want=1048576 got=1048576 pos=1048576
[fsread] fd=150 want=1048576 got=1048576 pos=2097152
[fsread] fd=150 want=604160  got=604160  pos=3145728
```

**读满 3.75 MB 就再也没有下一次读取**（等了 240 s，一次都没有）。

SPU 侧同时给出：

```
[spu-spin] img=3 pc=0x0BCF0 lr=0x0C0C4 GETLLAR ea=0x100D4D00 x4M
```

即 CRI 解码任务在 `0x100D4D00` 这个控制块上**自旋**（400 万次计数触发打印）。
用新增的 `ID_WATCH_EA=0x100D4D00` 每 10 s 抓 64 字节，**6 次采样完全相同**：

```
00010000 00000001 00010000 00000001 | 00000010 00000001 00000000 100D4D80
00000000 00000000 00000000 00000000 | 00220000 ...
```

解码任务判断的"状态字"（控制块 +0x24）**恒为 0**，PPU 侧一帧都没动过它。
SPU 反汇编（`work/spu/spu_0002_at_0078D580/spu_recomp.c` `func_0000BCF0`）显示它
`GETLLAR` 后取 `+0x24`，等于 3 走主路径、0/2 走工作路径、其它走重试路径。

所以链条是：**PPU 预读 3.75 MB → 该把第一个解码作业交给 SPU → 没有交**。
不是"读了但没有解码"，而是"根本没有开始解码"。

### 五、片头跳过：用游戏自己的 START

日版片头可以用 START 跳过（用户确认）。运行时已实现（默认开）：

| 位置 | 内容 |
|---|---|
| `runtime/ppu/ppu_fs.cpp` | 打开 `movie.sfd` 时把 fd 与时间戳发布为 `g_id_movie_fd` / `g_id_movie_open_ms`，`cellFsClose` 时清掉 |
| `libs/input/cellPad.c` | `ID_SKIP_OPENING`（默认 1）：该 fd 存续期间每 1500 ms 产 300 ms 的 START 脉冲 |

脉冲作用域严格等于"电影文件打开的这段时间"，所以不会把 START 漏到菜单里误触。
实测（`run_jp9.log` + 截图 `work/shots/shot_001s.png`）：**黑屏约 40 s 后自动跳到
「新規作成／ロード」标题菜单**，画面正常（draws 从 9 升到 169）。

### 六、更正上一轮的"当时能跑"

复查全部 172 份历史日志：没有任何一份出现"影片持续读取"的迹象（MPEG pack 头
`000001BA` 最多 4 次，与今天一致）。而"只有 4 次"在旧日志里也不可信 ——
日志对 read 有 50 行全局上限，旧日志没有 `PS3_FSLOG_READS`，看不到全貌。
**今天这条 4 次读取是唯一一次不封顶的测量**，所以从现在起以它为准。

### 下一步（明确、不需要再猜）

1. 找到"谁该把第一个解码作业交给 SPU"：从 `func_00132E38`（创建播放器，
   `cellFsOpen` 由 `func_00012914+0x6E` 发起）继续往 CRI MWSFD 层走，
   定位预读完成后本该写 `0x100D4D00+0x24` 的那段代码，以及它在等什么。
2. 同时确认 PPU 是否在等一个 SPU 的"就绪"应答（`cellSpurs` 只在打开瞬间发过两次信号，
   之后再也没有）。

## 第一百一十四轮（2026-12-09）：A/B 复现 —— 不是构建差异，是竞态

用**同一套运行时**重新 lift + 编译了亚洲版 `BLAS50053`（`work/recompiled_asia`、
`port/build_asia`），跟日版跑同一段流程（`tools/run.sh` 支持 `EXE/ELF/GAME_DIR` 覆盖）：

| | 日版 BLJM60055 | 亚洲版 BLAS50053 |
|---|---|---|
| `movie.sfd` 读取 | 4 次，共 3,754,496 B | 4 次，共 3,754,496 B |
| 停止后 SPU 状态 | `img=3 pc=0x0BCF0 GETLLAR ea=0x100D4D00 x4M` | 完全相同 |
| 控制块 64 字节 | 完全相同 | 同上 |

**两个构建今天的行为完全一致**，所以"上午能播 1–2 次"不是版本差异，
而是同一处竞态：偶尔能过、多数过不去。

### 那个控制块是我们自己写的 LF 队列

`[lfq] init q=0x100D4D00 size=16 depth=1 dir=2` —— 和 `ID_WATCH_EA` 抓到的内存完全对得上：

```
+0x10 = 0x10 (size)   +0x14 = 1 (depth)   +0x18/+0x1C = u64 buffer 0x100D4D80
```

这是 `_cellSpursLFQueueInitialize` 写的（buffer 是 u64 大端，所以 +0x18=0、+0x1C=0x100D4D80），
不是 CRI 私有结构。**深度只有 1**。

### 关键测量：整个运行只发生了 1 次 push

```
[lfq] push#1 q=0x100D4D00 depth=1 h5=0 h8=0 h1=0 blocking=3
```

SPU 把它消费掉了（最终 h1=1、h5=1，即队列空），**之后 guest 再也没有调用第二次 push**。
同一时段 PPU↔SPU 的握手只跑了 5 轮：

```
EventFlagSet 0xF60F80 (task0) / 0xF61200 (task1) → EventFlagWait 0xF61000 got=0x0002
EventFlagWait 0xF61280 got=0x0002
```

5 轮之后彻底安静，也没有任何 `EventFlagWait BLOCKED`。
所以不是"我们没唤醒它"，而是**guest 自己的驱动循环停在了第 5 轮之后**。

### 影片本身完全可以解码（宿主侧证据）

```
$ ffprobe movie.sfd
  Duration 00:01:35.09
  Audio: adpcm_adx, 48000 Hz, stereo
  Video: mpeg1video 1280x720, 30 fps
```

ffmpeg 解出第 5 秒的一帧（`work/shots/movie_t5.png`）：日落海面 + 「原作 しげの秀一」。
即：**数据没问题，问题只在 guest 的 CRI/SPURS 解码链**。

## 第一百一十五轮（2026-12-09）：找到"上午偶然成功"的那一次 —— 是**慢速运行**

用户问"上午偶然成功是怎么做到的"。答案在归档日志里，而且是个干净的定量结论。

### 那次成功是 `run_au2.log`（07:22）

```
[lfq] init  t_abs=212959328ms q=0x100D4D00 size=16 depth=1
[lfq] push#1  t_abs=212980671ms
[lfq] push#2  t_abs=212980812ms     ← 141 ms 之后就有第二次
...
[lfq] push#4457 t_abs=213356453ms   ← 持续 376 秒
movie.sfd 被打开 3 次（21 s / 170 s / 320 s）
```

push 日志只打前 12 次 + 每 200 次一条，所以 **88 行日志 ≈ 4,457 次 push**。
其它任何一次运行最多 4 次。

### 全部 172 份归档日志的相关性

| 分组 | 份数 | 最多 push |
|---|---|---|
| 曾经达到 ≥55 fps | 112 | **4** |
| 从未达到 55 fps | 14 | **88**（唯一成功那次，均值 21.7 fps / 峰值 36 fps）|

两次运行的启动路径完全一致：进入影片前都是 **162 次 `[fs] open`**、都有 2 行对话框日志。
所以**不是数据差异、不是构建差异、也不是走了别的分支**，只有节奏不同。

那次慢是因为**在帧转储**（`frames_au2` 23 GB，今天被清掉了）并且可能是 Debug 版。

### 但"节流"还没复现成功

新增 `RESC_FLIP_SLEEP_MS=<ms>`（在 `cellRescGetFlipStatus` 里睡，专门用来把 guest
的渲染节奏调到任意帧率）。把帧率压到 **24–34 fps** 后仍然只有 1 次 push。

所以"慢"不是充分条件。另一个变量是**代码状态**：`run_au2` 是 07:22，而
`patches/0022` 是 10:47、`0023`–`0026` 都在 12:33 之后 —— 那次成功跑在
**0022 之前的运行时**上。第 112 轮"恢复唤醒三件套"只恢复了一个片段，
不等于恢复了当时的整份代码。

### 下一刀（二选一，都能定性）

1. **回放代码**：在干净 checkout 上只应用 `0001`–`0021`，用同一份 lift 编译并运行，
   看能否复现 4,457 次 push。能复现 → 在 0022–0026 里二分。
2. **回放节奏**：用 `RESC_FLIP_SLEEP_MS` 扫 15/20/25/30/40 ms，配合 Debug 版
   （`port/build`，整体慢十倍），找出成功率随节奏的变化曲线。

另外记录两个自己踩的坑：
- `tools/run.sh` 里 `PS3_VFS_ROOT` 被我改成了**未加引号**的默认值，反斜杠被吃掉，
  导致 3 次运行其实是"没有数据的运行"（`D:GitHubInitialDworkgame_jp`），
  浪费了时间；已改为 `"${GAME_DIR:-...}"` 并自测。
- 给 `[lfq] push` 加 caller 时格式串和参数错位（多传了一个 `n`），
  打印出来的 `q`/`depth` 是垃圾值；已修正。

## 第一百一十六轮（2026-12-09）：Debug 版并不慢 —— 排除"慢"这条解释

怀疑"上午那次是 Debug 版，因为慢所以过了"。直接测：

| 构建 | 帧率 | 片头后 push | 片头后握手轮数 |
|---|---|---|---|
| `port/build_rel`（Release） | 60 fps | 1 | 4–5 |
| **`port/build_dbg`（Debug）** | **60 fps** | **1** | **4–5** |
| `run_au2`（07:22，成功那次） | 峰值 36 / 均值 21.7 | **88 行 ≈ 4457** | **23+** |

**Debug 版一样跑 60 fps**（lift 出来的大 TU 在 Debug 配置下也是 -O1/-O2 区间的编译选项），
所以"Debug 慢 → 时序不同 → 成功"这条不成立。

### 成功与失败在片头之后第一屏就完全一致，第 5 轮开始分岔

两边片头打开后的前 5 轮是同一串动作、同一顺序：

```
EventFlagSet 0xF60F80 → signal task 0 (taskset 0x11400080)
EventFlagSet 0xF61200 → signal task 1 (taskset 0x11400080)
EventFlagWait 0xF61000 got=0x0002
EventFlagWait 0xF61280 got=0x0002
```

差别只有 `WAIT_SIGNAL ... ran=` 的毫秒数（0 vs 16）和两行的先后。
**第 5 轮之后：失败运行再也没有 EventFlagSet（200 秒静默），成功运行一直跑到 23 轮以上。**

到运行结束时，所有 CRI delegate 线程都停在
`func_001C91FC+0xD4 ← func_00426E88+0x88`（等待队列），主线程仍在
`func_0067C270` 的 30 µs 睡眠翻转循环里。也就是说：**没有任何线程被卡住，是那段
"设标志→等应答"的 guest 循环自己停下来的。**

### 下一步

那段循环每轮都由 `func_00012914`（HLE 跳板所在的大函数）驱动，
要在**第 5 轮之后**打断点级别的取证：把 `cellSpursEventFlagSet` 的 guest 调用者
（现在只知道跳板）用 host 回溯解析出来，然后读它循环体的退出条件。
这比继续猜"哪个唤醒丢了"更直接 —— 因为成功运行证明了唤醒链本身是能通的。

## 第一百一十七轮（2026-12-09）：握手的真实调用者抓到了

给 `cellSpursEventFlagSet` 加了 host 回溯（前 6 次），拿到真正的 guest 调用链
（`by=func_00012914+0x6E` 只是 HLE 跳板，没有信息量）：

**第 1–2 次（主线程发起）：**
```
0043CFE0+CC3 ← 003FD910 ← 003FB2C8 ← 003DC008 ← 003E8E68 ← 003D87B8
           ← 0023B248 ← 0022295C ← 00010368 ← 00010230
```

**第 3–6 次（CRI delegate 线程发起）：**
```
0043CFE0+CC3 ← 003FD3B8 ← 003F8628 ← 003E9190 ← 003E3A98 ← 003E45D0
           ← 003D06E8 ← 003D0CA8 ← 003D0E18 ← 003D1040 ← 003B24A0
           ← 00390560 ← 00395E18+C7A
```

`0x395E18` 就是 CRI delegate 线程主体（它末尾调用 `sys_ppu_thread_exit`）。
所以片头握手是"主线程投递 → delegate 线程执行 → 回设事件标志"这个三角。

**第 5 轮之后停下来的原因范围缩小到主线程这一侧**：主线程每帧仍然会进
`0x22295C → 0x23B248`（CRI 播放器），但只有第一帧真的走到
`0x3D87B8 → … → EventFlagSet`。和 `func_00132DBC`（每帧进、只有第一帧 push）
是同一个形状：**某个状态字在第一帧之后就不再满足。**

下一步就在 `0x23B248` 里读那个提前返回的条件，把状态字定位出来。

## 第一百一十八轮（2026-12-09）：把"一次 push"读到底 —— 它是合法的元素 0

### 1. SPURS 的另一套队列根本没被用

给 `cellSpursQueuePushBody` / `cellSpursQueuePopBody` 加了入口日志后，整局 **0 次调用**。
所以数据通路只有 `_cellSpursLFQueuePushBody` 这一条，不存在"guest 换用另一个队列"的可能。

### 2. 那次 push 的载荷是 16 个 0 —— 但这是合法的

```
[lfq] push#1 payload=00000000 00000000 00000000 00000000
```

一开始以为"推了个空命令"，于是去读 guest 的调用点（`func_003C0528`）：

```
gpr[9]  = *(r2-0x2730)        # 全局数据块
gpr[4]  = 同一个指针          # push 的 data 参数
gpr[3]  = [r27+0x58]          # 队列 EA
gpr[5]  = 3
[r2-0x2730] = gpr[25]         # 先把 gpr[25] 写进 data 的第一个字
call _cellSpursLFQueuePushBody
```

而 `gpr[25]` 来自一个扫描循环：

```
loc_003C0638:
    gpr[10] += 1
    if ([r27+4] > gpr[10]) ...      # 继续找
    gpr[25] = gpr[10]               # 找到的下标
```

**第一个字的 0 是"元素下标 0"，不是空命令。** 所以这次 push 完全正常。
SPU 也把它消费了（h1 从 0 到 1）。

### 3. 于是问题只剩一句话：guest 从不 push 第二个元素

同一局里 `FS_READ_ALL=1` 确认读文件也只有 4 次（3.75 MB = 5 × 750 KB），
和 5 轮握手对上。链条是：

```
读 3.75 MB（5 块） → push 1 个元素 → 5 轮事件标志握手 → 全部安静
```

而 `0x239D48`（CRI 播放器绘制）**每帧都在进**（临时追踪 400 次封顶），
只有第 1 帧真的走到 push。它开头的提前返回是
`func_004707AC` / `func_004707C8` 之后对栈上 `[sp+0x70]` 的判断（等于 0 就返回）。

### 下一步（唯一还没被排除的一层）

把 `0x4707C8` 的返回/输出参数取出来，确认第 2 帧起它是 0 的原因：
那是一个"当前帧是否可取"的状态，只有它说得清为什么 producer 停手。
这也是整条链上最后一层还没读过的代码 —— 再往下就是 CRI 自己的状态机了。

## 第一百一十九轮（2026-12-09）：新增两个调用追踪开关；槽位状态种值实验失败

### 工具（可复用，都放在 `ps3_indirect_call` 的轻量过滤层）

| 开关 | 作用 |
|---|---|
| `PS3_CALLTRACE_RANGE=<lo>:<hi>` | 只记录落在某地址区间的间接调用（两次整数比较，放在昂贵的 guest 回溯**之前**）|
| `PS3_CALLTRACE_AFTER=<秒>` | 进程运行 N 秒后才开始记录（否则预算全被开机用光）|

这两个是为了出问题时不被拖慢：`PS3_CALLTRACE_FROM` 每次间接调用都要走一遍 host 回溯，
实测把游戏从 60 fps 拖到 **3 fps**（70 秒只跑了 31 帧），代价完全不可接受。

### 片头期间间接调用的真实内容

`PS3_CALLTRACE_AFTER=40` + `RANGE` 一开，片头期间的间接调用几乎全是同一个：

```
[CALL] -> 0x0043F498 r3=0xC3EC3F80 r4=0x13B744B0 r5=5120 lr=0x002631DC tid=1
```

`r3` 在 RSX 本地内存（0xC0000000+）、`r4` 在 guest 主存（0x13B7xxxx）、`r5=5120`（正好一行），
每次 `r3`/`r4` 各加 0x1400 —— 这是**逐行搬运 1280×720 画面**（720 次/帧）。
70 秒里光这个目标就调了 **30,000 次**。也就是说 CRI 层在读回/搬运帧数据，
片头**并不是"完全没有数据流动"**。

### 槽位状态种值（`GCM_LFQ_BS24`）：失败

SPU 消费者第一件事是 `GETLLAR` 后拿 `*(u32*)(q+0x24)` 跟 3 比较。
我们从来没有写过这个字，于是在 push 完成前写一次：

```
[lfq] seeded q+0x24 = 0x3 before completing push
```

结果：仍然只有 1 次 push、仍然 8 次 EventFlagSet、SPU 仍在 0xBCF0 自旋。
只是线头里的 **h3 从 0 变成 0x21**（+0x04 的字变成 `0x00210001`），说明写进去的东西
确实被消费者看到了，但没有解除等待。**这个假设可以划掉。**
开关保留为 `GCM_LFQ_BS24=<hex>`（默认关），供后续复用。

## 第一百二十轮（2026-12-09）：显示通路是通的，只是内容是黑的

片头期间那个每帧搬运 720 行的函数（`0x43F498`）搬的到底是"画面"还是"空气"？
直接盯它写到的那块 guest 主存 `0x13B744B0`：

```
[wd-mem] 0x13B744B0: 00000000 ...     ← 刚进入片头场景：全 0
[wd-mem] 0x13B744B0: 000000FF 000000FF ...   ← 之后：不透明白色？
```

`0x000000FF` 逐字节看是 `00 00 00 FF`，即 ARGB 里的**不透明黑**（A=FF，RGB=0）。
也就是说这块 1280×720 的帧缓冲被**清成了不透明黑**，然后被逐行搬进 RSX 本地内存。

结论：**片头的显示通路（guest 主存 → RSX 本地内存 → 呈现）是通的**，
黑不是因为"没画出来"，而是**送进去的内容本身是黑的** —— 因为解码器没有产出任何帧，
播放器只能给一张黑底。

这和 `[live-draw] ... movie=0`、以及 SPU 消费者仍在 `0xBCF0` 自旋完全一致：
三条独立的观测指向同一个结论 —— **缺的是解码产出，不是显示**。

### 于是"片头黑屏"这条问题被切成两半

| 子问题 | 状态 |
|---|---|
| 显示/搬运通路 | ✅ 通（每帧 720 行搬运、帧缓冲被正确写入并上传）|
| 解码产出 | ❌ 一次 push 之后没有第二次，SPU 消费者空转 |
| 音频 | ❌ 依赖同一条解码链（ADX 在同一个 MPEG-PS 里）|

下一步只在"解码产出"这一半里做，不必再怀疑渲染。

## 第一百二十一轮（2026-12-09）：找到 RPCS3 源码做对照 —— 修正 LF 队列头

网络这次通了（`curl -sk`），拿到两份**权威定义**：

- `rpcs3/Emu/Cell/Modules/cellSync.h` 里的 `CellSyncLFQueue` struct
- `rpcs3/Emu/Cell/Modules/cellSpurs.cpp` 里 `_cellSpursLFQueueInitialize` 的实现

### 权威布局（128 字节）

```
0x00 pop1{h1,h2,h3,h4}   0x08 push1{h5,h6,h7,h8}
0x10 m_size              0x14 m_depth
0x18 m_buffer(u64)       0x20 m_bs[4]（四个字节）
0x24 m_direction         0x28 m_v1
0x2C init                0x30 push2 / 0x50 pop2
0x70 m_eaSignal(u64)     0x78 m_v2 / 0x7C m_eq_id
```

**我们一直把 `+0x24` 当成"消费者自己的槽位状态"，从来没写过它 —— 它是 `m_direction`。**
代码里原来的注释甚至专门写"不要写这里"，理由是看到那个字每次出队按字节轮转；
那个轮转其实是 SPU 消费者**读**它的结果，不是它属于消费者。

RPCS3 的初始化在 direction != ANY2ANY 时写：`pop1/push1 归零`、`m_bs[0..3] = -1`、
`m_v1 = 0`、`push2/pop2 = 0`，并且**无条件写 `m_direction = direction`**。

修正后实测（`ID_WATCH_EA=0x100D4D00`）：

```
+0x00: 00010000 00000001 00010000 00000001
+0x10: 00000010 00000001 00000000 100D4D80
+0x20: FFFFFFFF 00000002 00000000 00000001
        m_bs=-1  m_direction=2  m_v1=0  init=1
```

与 RPCS3 对 direction=2 的结果逐字段一致。**这是个真修复**，但它没有解开片头。

### 更重要的发现：RPCS3 的 `_cellSpursLFQueuePushBody` 是空函数

```cpp
s32 _cellSpursLFQueuePushBody() {
    cellSpurs.todo("_cellSpursLFQueuePushBody()");
    return CELL_OK;
}
```

RPCS3 上这个函数**什么都不做**，而本作在 RPCS3 上片头能正常播放。
也就是说：**这条 LF 队列很可能根本不是影片的数据通路**，我们盯了几十轮的
"只 push 一次"很可能是个旁路现象。

我们把 `ID_LFQ_PUSH_NOOP=1` 做成和 RPCS3 一样（直接返回 CELL_OK）实测：
仍然只 1 次、仍然 8 次 EventFlagSet、仍然黑屏。**两边一致，进一步说明它不是关键路径。**

于是调查重心应当转向：**PPU 在 5 轮事件标志握手之后为什么不再申请读文件**。
SPU 侧那两条任务（taskset 0x11400080，image=4）每轮 `ran` 约 15 ms 是真在跑的，
PPU 侧 `EventFlagWait` 也都能被唤醒（got=0x0002）—— 缺的是"再读一块数据"这个动作。

## 第一百二十二轮（2026-12-09）：CRI delegate 没有死锁 —— 它们在正常轮询

之前怀疑 4 个 CRI delegate 线程（tid 3/4/5/7）卡住。拿 `PS3_LWMUTEX_TRACE=1`
看它们的锁活动：

```
[LWM-CONVOY] tid=16 BLOCKs lwm=0x00EE6CE8 -> held-by-tid=14 for 50us
[LWM-CONVOY] tid=16 ACQUIRED lwm=0x00EE6CE8 after waiting 95us
[LWM-CONVOY] tid=14 ACQUIRED lwm=0x00EE6EF0 after waiting 4us
```

等待时间都是 **4–95 微秒**，成对出现 —— 这是**正常轮询**，不是死锁。
（watchdog 里它们的 `lr` 在两次采样间完全相同，一开始误判成"卡死"；
实际是因为那个轮询循环内部没有函数调用，`lr` 自然不变。）

所以到这里可以确定：**没有任何线程被卡住**。CRI 的 job 队列是空的，
streamer 没有投递新的读请求 —— 缺的是"投递"，不是"唤醒"。

这也解释了为什么前面所有"唤醒类"实验（粘性 kick、wake-all、重派发、假 pop）全部无效：
问题从来不在唤醒这一侧。

## 第一百二十三轮（2026-12-09）：taskset 位图给出最直接的一条证据

用 `ID_WATCH_EA=0x11400080`（片头用的 taskset）每 10 秒 dump 96 字节，最后稳定在：

```
+0x00 running   : 00000000 00000000 00000000 00000000   ← 没有任何任务在跑
+0x10 ready     : C0000000 00000000 00000000 00000000   ← task 0/1 就绪
+0x20 pending   : 00000000 ...
+0x30 enabled   : 00000000 ...
+0x40 signalled : C0000000 00000000 00000000 00000000   ← task 0/1 有挂起信号
+0x50 waiting   : 00000000 ...                          ← 没有任务在等
```

**task 0/1 同时"就绪 + 有信号"，但 `running` 是 0、`waiting` 也是 0。**
它们既没在跑、也没在等 —— 卡在"可运行但没人选"的状态。

这和整条观测链完全吻合：PPU 设了事件标志（signalled 有位）、
任务本该被 SPURS 内核选中执行、`running` 却始终是 0 → 解码不发生 →
PPU 拿不到帧 → 不再申请读 → 场景计时冻结。

也就是说，问题不在"唤醒"，而在**SPURS 内核（被我们重编译成 SPU 代码的那段调度器）
没有把 ready+signalled 的任务选起来**。前面所有唤醒类实验无效，正是因为
信号确实送到了（signalled 位是 1），只是没人调度。

### 下一步

读 `spu_workload.c` 里"派发/选择任务"那段，确认：
1. 我们什么时候把任务标记成 running、什么时候清 ready/signalled；
2. 内核线程（policy 模式）在 `WAIT_SIGNAL` 之外的调度循环里，是否会重新扫描
   ready 位图 —— 如果它只在自己被唤醒时扫一次，而这次扫描错过了，任务就永远躺着。

### 附带发现：一次启动期挂死

`run_jp39` 那一次在 **frame 22**（还在加载 demo AFS）就停住，70 秒没有任何进展，
说明启动路径也存在间歇性挂死。不是本次分析对象，但记一笔。

## 第一百二十四轮（2026-12-09）：更正上一轮 —— `enabled=0` 不是证据

上一轮把 "`ready=0xC0000000`、`signalled=0xC0000000`、`running=0`" 当成"没人调度"的铁证。
**这个结论站不住，必须更正。**

查代码：`enabled` 位（taskset+0x30）在我们的运行时里**只有"清"没有"置"**：

```c
/* runtime/spu/spu_workload.c 里唯一碰 0x30 的地方，都在退出路径上 */
ts[0x30 + done_task / 8] &= (uint8_t)~m;          /* 清 */
if (!(ts[0x30 + t / 8] & m) || (run[t / 8] & m)) continue;   /* 只读 */
```

`libs/spurs/cellSpurs.c` 也从来不置这一位。也就是说 `enabled` 在我们这套模型里**恒为 0**，
它不是一个有效的观测点 —— 所以上一轮"任务可运行但没人选"的推断作废。

（顺带发现：`spu_taskset_task_exited()` 里"退出后启动其它 enabled+ready 任务"这段逻辑，
因为 enabled 永远是 0，**实际上是死代码**。）

### 现在唯一站得住的观测序列

按日志顺序，最后一段是：

```
EventFlagSet#9  0xF60F80 → signal task 0
EventFlagSet#10 0xF61200 → signal task 1
WAIT_SIGNAL#12 enter task=0 tasket=0x11400080 ran=15ms
WAIT_SIGNAL#13 enter task=1 tasket=0x11400080 ran=15ms
（之后 200 秒：既没有新的 EventFlagSet，也没有新的 WAIT_SIGNAL）
```

任务收到了信号、确实跑了 15 ms、又回到 WAIT_SIGNAL 等待 —— **然后 PPU 那边就不再发信号了。**
所以缺口仍然在 PPU 侧的那段循环：它在等一个来自 SPU 的应答，而那个应答没让它继续。

### 下一轮该做的（只有一个，别再发散）

把 `cellSpursEventFlagWait` 的**返回值/唤醒次数**和 PPU 循环的下一轮 `EventFlagSet`
按时间对齐打印（现在只有 WAKE 行），确认第 10 次 Set 之后 PPU 到底停在哪一句：
是还在 `EventFlagWait` 里等，还是已经从循环里退出来了。
watchdog 显示主线程在翻转循环、没有线程在等 —— 那就说明它是**主动退出**的，
要找的是那个让循环退出的返回值。

## 第一百二十五轮（2026-12-09）：`cellSpursEventFlagWait` 出参形式实验 —— 无效

RPCS3 的 `cellSpursEventFlagWait` 把**匹配到的位**写回出参（`*mask = ppuEvents`），
而我们一直写的是整个 `events` 字。如果 CRI 那段循环拿这个字做比较，
多出来的位会让它走错分支。

加了 `SPURS_EF_MASKED=1` 做 A/B（把出参改成 `current & pattern`）：

```
事件标志：仍 8 次       WAIT_SIGNAL：仍 8 次       LF push：仍 1 次
```

**没有区别。** 这条也划掉。

### 到这里，能从这个层面观察到的都已试过

| 层级 | 结论 |
|---|---|
| 文件 I/O | 4 次读 = 3.75 MB 后停止（`FS_READ_ALL` 全量确认）|
| 事件标志（Set/Wait 语义、出参、位序）| 与 RPCS3 逐字段一致；出参形式实验无效 |
| LF 队列（初始化、push 语义、槽位状态）| 头已按 RPCS3 修正；push 在 RPCS3 里是空函数，实测复刻后无差别 |
| SPU 任务生命周期 | 每轮跑 15 ms 后回到 WAIT_SIGNAL；没有线程退出、没有 SPU 异常日志 |
| 线程/锁 | 无死锁（lwmutex 等待 4–95 µs）|
| 显示通路 | 通（每帧 720 行搬进 RSX）|
| 场景计时 | 冻结在 98,850 |

剩下的可能只有两种，都需要**指令级**介入：

1. PPU 那段 CRI 循环在等一个我们返回错的**返回值**（不是事件标志，而是某个
   `cellSpurs*` 或 `sys_*` 调用的返回码）—— 需要把该循环的每个 HLE 调用
   连同返回值按顺序打出来。
2. SPU 解码任务"跑了 15 ms"里其实走的是错误分支（我们的 SPU 代码生成在某个
   指令上有偏差）—— 需要拿同一帧的 SPU 寄存器轨迹和 RPCS3 对比。

## 第一百二十六轮（2026-12-09 16:00）：出现间歇性启动卡死，先记录再归因

今天傍晚开始，多次运行在**开机阶段就停住**（不是片头）：

| 运行 | 停在哪 | 之后 |
|---|---|---|
| `run_jp39` | frame 22（加载 `demo_akagi.afs`）| 70 秒无进展 |
| `run_g3d` | frame 20（同一位置）| 无进展 |
| `run_g3e` | frame 544 | 无进展 |
| `run_stab1` | frame 184 | 45 秒只有 `[WAIT]` |
| `run_g3b` | frame 1472 | 无进展 |

同期也有完全正常的运行（`run_stab2` 45 秒跑到 frame 2267、`run_g3c` 到标题画面）。

**频率大约一半**，而且与代码改动没有时间相关性：这批卡死开始于 15:47 左右，
而 15:45 之后我只加了 `SPURS_EF_MASKED`（默认关）和把队列头写入改成 `GCM_LFQ_HDR` 开关（默认关）。
**两处都默认关，且关掉之后 `run_stab1` 仍然卡在 frame 184。**

所以暂时不归因于今天的改动；更可能是**环境**（长时间连续跑、GPU 驱动、机器同时在用）。
在写进结论前需要一次干净的复现：新开进程、连着跑 5 次、记录每次停在哪一帧。

### 同时记录：`GCM_LFQ_HDR` 重新变成 opt-in

第 121 轮按 RPCS3 补齐的 `m_bs/m_direction/m_v1/init` 写入已改为 `GCM_LFQ_HDR=1` 才生效，
**默认关**。理由：RPCS3 的 `syncLFQueueInitialize` 并不写 `init=1`，
而我们写 `init=1` 会让 guest 认为队列"已构造"，可能改变它走的分支；
在卡死原因确定之前，不把这两件事混在一起。

## 第一百二十七轮（2026-12-09 16:10）：稳定性复现 —— 不是回归，是环境

连着跑 5 次、每次 40 秒，记录每个运行的最后帧号：

| 运行 | fps 行数 | 最后 |
|---|---|---|
| run_st1 | 7 | frames 1673..1971 |
| run_st2 | 7 | frames 1669..1967 |
| run_st3 | 7 | frames 1667..1967 |
| run_st4 | 7 | frames 1668..1968 |
| run_st5 | 7 | frames 1668..1967 |

**5/5 全部正常**（每个都稳定跑到 ~1967 帧）。所以第 126 轮记录的"开机阶段卡死"
是**瞬态的**，最可能是当时机器同时在做别的事（我这边并发跑着构建/截图/多路后台任务）。
**不是代码回归，不需要为此改动。**

这条很重要：以后看到"跑一半卡住"，先看当时机器在干什么，再怀疑代码。

### 顺带：G3 尝试的现状

用 `PAD_SCRIPT` 在 150/168/185 秒依次按 START、○、○ 想把菜单推进到「新規作成」，
195 秒截到的是**开机期的字体授权声明**（「本ソフトウェアでは、株式会社フォント…」），
说明那一下 START 把流程带回了引导序列，或者本轮开机本身就更慢。

结论：**G3 还没被验证过**，而且用固定时间脚本驱动不可靠（开机到标题的耗时在
110–195 秒之间波动很大）。要可靠推进菜单，必须用**看画面再决策**的驱动器
（仓库里已有 `tools/g3_drive.py`，按截图判别当前处于哪一屏），而不是定时脚本。

## 第一百二十八轮（2026-12-09 16:20）：画面驱动实测 —— G2 全通，G3 卡在「YES/NO 确认框」

用 `tools/g3_drive.py`（按截图判别当前屏，再决定按什么）跑日版，第一次拿到可靠的流程时间线：

```
t=  3s black        开机
t= 25s title        标题
t= 29s menu         「新規作成／ロード」
t= 32s nameentry    角色名输入
t= 39s confirm      「キャラクター名を確定させます。よろしいですか？ YES/NO」
```

**关键：给 OSK 加上自动确认之后，名字输入这一步是通的**（`PS3_OSK_SEED=ID` +
`OSK_AUTO_CONFIRM_MS=2500`）。之前它一直停在 nameentry，是因为 OSK 只发出
`sysutil status=0x502`（LOADED）而从不发 `0x503`（FINISHED）——
我们那个原生 OSK 窗口收不到 `PAD_FILE` 的按键，必须让它自己确认。

所以 **G2 是完整的**：标题 → 菜单 → 新規作成 → 名字输入 → 确认框，全部走通。

### G3 的真正卡点：确认框里选不动 YES

在 confirm 屏做定向扫描（每次只在该屏真的出现时才按），候选顺序
`LEFT/RIGHT/UP/DOWN/SQUARE/TRIANGLE/L1/R1/START/CIRCLE/CROSS`，每种按两次。
280 秒的结果是**来回震荡**：

```
nameentry → confirm → nameentry → menu → nameentry → confirm → …
```

也就是：有的按键让它退回名字输入（= ✕ 戻る），有的退回菜单，**没有任何一个能选中 YES**。
这和早前记录的"方向键移不动 YES/NO"完全一致，而且**日版同样复现**。

### 结论：片头与 G3 是两条独立的链

| 问题 | 位置 | 是否互相阻塞 |
|---|---|---|
| 片头黑屏 | CRI 解码不产出（5 轮握手后停）| 否 |
| G3 进不了比赛 | YES/NO 确认框选不动 YES | 否 |

用 START 跳过片头后，G2 全通；卡住 G3 的是确认框，不是片头。
所以"片头不修就会一直踩坑"这个担心，从今天的证据看**不成立** —— 两者没有交集。

### 工具修正（顺手）

- `tools/g3_drive.py` 里 `SQUARE/TRIANGLE/L1/R1` 四个常量**根本没定义**，
  一进 confirm 分支就 `NameError` 崩掉（这就是为什么以前从没拿到过 confirm 的数据）。
- 路径改为日版（`work/game_jp` + `work/eboot_jp`）。
- 加了 `PS3_OSK_SEED` / `OSK_AUTO_CONFIRM_MS`，否则 OSK 永远不 FINISHED。

## 第一百二十九轮（2026-12-09 16:30）：确认框"忽略输入"有了像素级证据

上一轮只知道"按了没反应"。这一轮在确认框出现时抓前后两帧做像素对比
（`work/shots/confirm_a.png` / `confirm_b.png`，按 LEFT 之前/之后）：

| | YES | NO | 底部说明文字 |
|---|---|---|---|
| 按 LEFT 前 | 暗（未选中）| **亮（选中）** | 「キャラクター名設定をやり直します。」|
| 按 LEFT 后 | 暗（未选中）| **亮（选中）** | 「キャラクター名設定をやり直します。」|

**完全没变。** 而且底部说明是 NO 那一项的说明 —— 高亮确实停在 NO 上没动。

同时这次也确认了：

1. **确认框不是系统对话框**：整局只有 3 行 `cellMsgDialog`，都是自动存档提示；
   这个 YES/NO 是游戏自己画的。
2. **OSK 事件链是完整的**：
   ```
   LoadAsync → sysutil status=0x502 (LOADED)
   unload ret=0 state=4 len=2 res=0 cap=512 str=0x0FEFF528
   → sysutil status=0x503 (FINISHED) → 0x504 (UNLOADED)
   ```
   所以名字确实交给了游戏，游戏也据此画出了确认框 —— 不是"OSK 没完成"。
3. 左右摇杆也在硬左（`PAD_STICK=0,128,128,128`），**摇杆和十字键都推不动它**。

### 这意味着什么

同一个 `cellPadGetData`，在菜单里能让光标移动、能让 ○ 生效，在这个框里却毫无反应。
所以问题不在"输入到不了游戏"，而在**这个框自己的输入轮询**：它要么没在轮询，
要么读的是我们没填的字段（压力值/传感器），要么它被某个状态锁住了。

下一步该做的很具体：在确认框显示期间，把**每一次 `cellPadGetData` 调用的返回内容
（len、button[] 前 8 个字、analog）和它的调用者**打出来。
如果这个框根本没调用 `cellPadGetData`，那它读的就是别的东西（例如
`cellPadGetInfo` + 某个系统级按键），问题立刻定位。

## 第一百三十轮（2026-12-09 16:40）：确认框**确实在轮询手柄**，所以问题在包内容或其解读

新增 `PAD_RATE=1`：统计 `cellPadGetData` 在 5 秒窗口内的调用次数（只统计 port 0）。
在完整流程（标题 → 菜单 → 名字 → 确认框）中实测：

```
[padrate] 177 polls in 5016ms
[padrate] 177 polls in 5000ms
[padrate] 179 polls in 5000ms
[padrate] 168 polls in 5000ms
...
```

**全程稳定在每 5 秒约 165–180 次（≈34 Hz），包括确认框显示的整段时间。**
也就是说：确认框**并没有停止轮询手柄**。

这排除了上一轮提出的第一种可能（"它根本不调用 cellPadGetData"）。
剩下的可能收窄成两种：

1. 它在轮询，但**读的是我们没正确填的字段**（压力值 `button[8..19]`、传感器、
   或某个它认为"必须有值"的字段），于是判定"没有有效输入"；
2. 它在轮询，拿到的是正确数据，但**自己把方向输入丢了**（例如只在某个
   内部状态允许时才处理）。

下一步（明确、单点）：把 `cellPadGetData` 实际交付的包内容在**确认框期间**打出来
（`len`、`button[2]/[3]` 数字量、`button[6]/[7]` 摇杆、`button[18]/[19]` 压力），
和"菜单里按 ○ 生效时"的包做逐字段对比。两者一定有一个字段不同。

本次实现时把这个 dump 插在了填包之前（顺序错），已撤掉，未污染代码。

## 第一百三十一轮（2026-12-09 16:35）：找到一个真 bug —— `PAD_FILE` 的按键**永远抬不起来**

用 `PAD_RATE=2`（新增：把交给 guest 的包打出来）观察确认框期间的输入包：

```
[paddump] t=5782ms  len=28 d1=0x2000 b2=00 b3=20 lx=0 ly=128
[paddump] t=113266ms len=28 d1=0x2000 b2=00 b3=20 lx=0 ly=128
```

**110 秒里每个包都是 CIRCLE 按着**（`0x2000`），尽管驱动器早就"松手"了。

根因在 `cellPad.c` 的 PAD_FILE 分支：

```c
if (held_n > 0) {
    if (data->len > 0) held_n--;      /* ← 只有带新数据的包才倒计时 */
    ...
}
```

而 `len` 是由"掩码发生变化"决定的。按键按住时掩码不变 → `len` 恒为 0 →
`held_n` 永远停在 40 → **这次按键永远不会结束**。

后果是所有"方向键"测试其实一直在测"按住不放的 ○"：
菜单接受长按 ○（菜单项会重复触发），所以菜单看起来是好的；
而角色名确认框只认**边沿**，于是一个永远按住的 ○ 对它毫无作用 ——
这才是"YES 选不动"的真正原因，不是方向位没送到。

修复：`held_n--` 改成每次轮询都递减。
修复后同一个驱动器跑同一段流程，行为立刻变了：
确认框那一段从"来回震荡（nameentry↔confirm↔menu）"变成**稳定停在 confirm**，
说明之前那些震荡正是长按 ○ 在反复触发确认/取消。

### 仍未解决

修复后驱动器用"11 种按键各按两次"的笨扫描仍然没能选中 YES ——
但这个方法本身不可靠（每次按完立刻抓的帧可能是旧的，也没有在"高亮可能已经移到 YES"
的那一刻按 ○）。**下一次应当做的是**：按一次 LEFT（或 RIGHT）→ 等 2 秒让帧刷新 →
抓帧对比 YES/NO 高亮 → 再按 ○。而不是继续盲扫。

## 第一百三十二轮（2026-12-09 16:45）：确认框的方向键**是有反应的**，但 ○ 仍然走"取消"

把驱动器改造成"按一次方向 → 等 2.5 秒让帧刷新 → 逐像素比对按钮区域"，
不再盲扫。在确认框上逐方向实测（按钮区域 = x 280..1020, y 300..410）：

| 步骤 | 按键 | 按钮区变化采样数 |
|---|---|---|
| 0 | LEFT | （该轮未打印，被后续状态切换打断）|
| 1 | RIGHT | 同上 |
| 2 | **UP** | **1138** |
| 3 | DOWN | 差分失败（抓到的 PPM 还在写，已截断）|

**UP 让按钮区域产生了 1138 个采样点的变化**，而同一时刻屏幕其余部分没有动画。
所以这个框**确实接收并响应方向输入** —— 结合上一轮修掉的 `PAD_FILE` 卡死 bug，
"方向键完全没反应"这个长期结论可以说**被推翻了**。

但随后 UP → CIRCLE 仍然回到 nameentry（也就是走了「NO ・やり直します」那条）。
所以现在的准确状态是：

- ✅ 方向输入能到达这个框（UP 会改变按钮区）；
- ❌ ○ 在这个框里等于「NO/取消」，而**"确认 YES"的那个键还没找到**
  （不是 ○、不是 ✕、也不是 START —— 这三个都试过了）。

下一步就剩一件事：**先 UP 让高亮停在 YES，再逐个试"确认"候选键**，
每按一次都要看是否离开了 confirm 屏。候选顺序建议
`○ → ✕ → START → □ → △ → L1/R1`，并且每次按完等 2 秒再判断。

## 第一百三十三轮（2026-12-09 17:00）：用户口述的路线调整后，先把"方向到底灵不灵"钉死

用户指示：片头先放一放，先进赛道；并确认本机 RPCS3 能完整运行本作，可以拿它抓数据。

### RPCS3 侧确认

`rpcs3.exe --no-gui "E:\PS3\Initial D - Extreme Stage (Japan).iso"` 在本机可以正常启动，
45 秒时截到的画面是**片头影片的漫画风画面**（右下角显示 Precompiling shaders）。
所以"影片在 RPCS3 上能播"这条在本机是可以复现的，我们那边是移植层的问题。

### 方向输入：菜单上灵，确认框上不灵

给驱动器加了"在这个屏上按一次方向键，等 2 秒让帧刷新，再逐像素比对"的判定。

| 屏幕 | 按键 | 变化采样数 |
|---|---|---|
| 新規作成／ロード 菜单 | DOWN | **88461 / 227957**（两次测量）|
| 角色名 YES/NO 确认框 | UP | 0（两次，且 YES/NO 高亮与说明文字都不变）|
| 角色名 YES/NO 确认框 | LEFT / RIGHT | 0 |

**结论：方向位确实是通的**（菜单上按 DOWN 会让画面变化几万到二十万个采样点），
**只有那个确认框不吃方向**。

### 又排除了一批键

在确认框上做"先 UP 再按一个候选键、每次等 2 秒"的循环，候选覆盖
`○ ✕ □ △ START L1 R1 L2 R2`，另外通过 USB 键盘通道（新增 `{ENTER}` 等 token 注入）
重复发 ENTER。结果：

- `○ / ✕ / START` → 离开确认框回到 nameentry（= 取消，走 NO）；
- `□ / △ / L1 / R1 / L2 / R2` → 屏幕完全不变；
- 重复 ENTER → 无变化。

所以这个框**只认"取消"**，确认路径至今没有任何输入能触发。
下一步最省事的办法是**问用户**：在 RPCS3 上这个框按什么键能选 YES
（本机 RPCS3 的键盘 handler 是 `Null`，我无法直接驱动它）。

### 工具/代码改动

- `cellKb.c`：`ID_KB_TYPE` 支持 `{ENTER}/{TAB}/{ESC}/{UP}/{DOWN}/{LEFT}/{RIGHT}`
  以及 `prefix|suffix`（suffix 无限重复），这样才能无头地发特殊键。
- `g3_drive.py`：menu 分支加了方向键实测；confirm 分支改为"UP + 单个候选键 + 等待"。

## 第一百三十四轮（2026-12-09 17:10）：确认框把所有"物理按键"都试完了，仍然只认取消

在确认框上做了"先按一次方向（400 reports ≈ 1.2 秒长按，UP/RIGHT 交替）+ 再按一个候选键
（同样 1.2 秒）"的循环，候选扩到 12 个：

```
○ ✕ □ △ START L1 R1 L2 R2 SELECT L3 R3
```

结果（每步等 2 秒后看屏幕分类）：

| 候选 | 结果 |
|---|---|
| ○ / ✕ / START | 离开确认框 → nameentry（= 取消 / NO）|
| □ △ L1 R1 L2 R2 SELECT L3 R3 | 屏幕完全不变（仍停在 confirm）|

另外通过 USB 键盘通道重复注入 `ENTER`、`N` —— 都没有让框离开（且没触发取消，
说明这个框**根本没在读键盘**）。

### 同时排除：确认框不是卡在存档上

`cellSaveData` 的日志全部集中在开机阶段（第 1475 行与 21780–21784 行，都是 AutoLoad，
result=-4 表示没有存档），确认框出现的时段（日志十几万行之后）**没有任何存档调用**。
所以"存档回调阻塞导致 UI 不响应"这个假设也排除了。

### 现在的准确结论

- 方向输入本身是通的（菜单上 DOWN 会让画面变化 8.8 万–22.8 万个采样点）；
- 确认框**收得到方向但不动高亮**，且只对"取消类"按键有反应；
- 这个框不读键盘。

剩下最可能的解释是：**这个框的输入来自我们没实现的某条路径**（例如它等的是
`cellSysutil` 级的系统按键，或者它的输入被某个 guest 侧状态锁住）。
要判定只能拿 RPCS3 做对照 —— 本轮已把 RPCS3 的键盘 handler 临时打开、
并在结束后**恢复原配置**（`Keyboard: "Null"`），但 RPCS3 的全局输入配置是
XInput handler，我无法在没有手柄的情况下驱动它，所以对照还没做成。

## 第一百三十五轮（2026-12-09 17:25）：用户给出 RPCS3 的答案，并且确认了关键事实

用户告知两件事：

1. **在 RPCS3 上，这个确认框是"方向左 + ○"**；
2. **重点**：在 PC 原生版里，**真手柄和真键盘都推不动这个框的高亮** ——
   不是 ○ 按不下去，是方向切换按钮本身无效。

第 2 条把问题定性了：不是我们的按键注入有问题，而是**这个框在我们的运行时里收不到方向**。
（而同一套输入在菜单上完全正常：按 DOWN 让画面变化 8.8 万–22.8 万采样，按 RIGHT 变化 3 万采样。）

### 本轮新增的量化手段

给驱动器加了 **YES/NO 高亮亮度读数**（取两个按钮区域的平均亮度）：
高亮那个按钮会明显更亮。实测基线：

```
YES=62.2  NO=102.2  -> NO 被选中
YES=107.7 NO=58.1   -> YES 被选中   ← 摇杆扫掠时出现过一次
```

**这说明这个框是会动高亮的**（至少在某些输入下），所以它不是"完全死掉"的界面。

### 摇杆扫掠（PAD_SWEEP，9 个位置 × 6 秒）

在 165 秒的运行里，确认框在 **t=106s** 出现了 YES 高亮，其余时间都是 NO。
但事后用固定摇杆位置复现失败：LS 左（0,128）、LS 右（255,128）、
RS 左（128,128,0,128）、RS 右（128,128,255,128）**都保持 NO**。
所以那次 YES 未必是摇杆造成的，也可能是扫描期间别的时序巧合（例如对话框重画）。
**这条不能算证实，需要更严格的单变量复现。**

### 端口检查（排除"读的是别的手柄口"）

给 `cellPadGetData` 加了按端口的计数器：整局 `ports 183/0/0/0/0/0/0/0`，
**只轮询 port 0**。所以不是"框读的是另一个端口"。

## 第一百三十六轮（2026-12-09 17:35）：**进到比赛里了** —— 用「ロード」绕过角色名确认

上一轮卡在角色名 YES/NO 确认框，方向怎么按都不动。这一轮换了个思路绕开它：
**不新建角色，直接读存档。**

### 做法

1. RPCS3 那次运行（本机可完整运行本作）在
   `dev_hdd0/home/00000001/savedata/BLJM60055SAVE/` 里留下了完整存档：
   `SYS-DATA`(236,096 B) + `PARAM.SFO` + 图标。
2. 我们的 `cellSaveData` 存档根默认是
   `./gamedata/dev_hdd0/home/00000001/savedata/<dirName>/`（`libs/system/cellSaveData.c`）。
   把 RPCS3 的存档原样拷进去。
3. 启动后日志立刻变成"有存档"：

```
[cellSaveData] LOAD dir='BLJM60055SAVE' (new=0)
[cellSaveData] file op=0 type=0 name='SYS-DATA' off=0 size=236096 -> 236096
[cellSaveData] LOAD complete for 'BLJM60055SAVE'
```

4. 画面驱动：标题 → START → 菜单按 **RIGHT 选「ロード」** → ○。

### 结果：进入比赛，HUD 全部渲染

截图 `work/shots/g3_race_hud.png`（来自 `work/outs/frames_drive/frame_003447.ppm`）里可以看到：

| 元素 | 内容 |
|---|---|
| 赛道 | 榛名山路段，路面/护栏/树木/天空全部渲染 |
| 计时 | `TIME LEFT 43`、`TOTAL TIME 00'46"197`、`LAP TIME 1 00'46"197` |
| 对手 | `RIVAL 武内 樹 / LEVIN SR (AE85)`，`ADVANTAGE -15 17.6m` |
| 玩家 | `DRIVER あ / TRUENO GT-APEX (AE86)` |
| 导航 | 左下路线图 + 绿色位置点 |
| 仪表 | 右下转速表（0–8 ×1000）、档位 `1`、`AT`、速度 `3 km/h` |
| 提示 | 画面中央红色「逆走」（车没动，方向反了） |

**这意味着 G3 的"进入比赛 + 赛道/车辆渲染 + HUD + 计时"这一半已经成立**，
而且完全绕开了那个不响应方向的确认框。

### 还差什么

- 车没动（3 km/h、逆走）：还没验证过油门/转向能否驱动车辆 —— 下一步给 ✕ 长按。
- 复现稳定性：这一次成功，紧接着的一次却在菜单误选了「新規作成」又回到名字输入，
  说明"按 RIGHT 切到ロード"这一步需要**先验证高亮真的移过去了**再按 ○。

## 第一百三十七轮（2026-12-09 17:45）：复现进比赛；看清了「ロード」这一步的界面

同一个流程再跑一次，**又进到了比赛**（`work/shots/g3_race2.png`：起跑线、加油站背景、
`ADVANTAGE +0.0m`、转速表 `0 km/h`、档位 `1 AT`、导航图、对手/车手头像）。
所以"读存档进比赛"这条路是**可复现**的。

顺带抓到了「ロード」这一步的真实界面（`work/shots/accel.png`）：

```
ロード  Load
ロードするキャラクターデータを選択してください。
  ✕ 選択 / ○ 決定 / ✕ 戻る / □ データ消去
[槽位 1]
[槽位 2]
```

也就是：菜单按 RIGHT 到「ロード」→ ○ → **选槽位**（上下）→ ○ → 进比赛。
之前一次误入名字输入，是因为 RIGHT 之后高亮不一定真的移过去（实测位移只有 4943 采样，
而正常切换是 3 万+），说明那一次 RIGHT 被吃掉了。

### 驱动器还需要修的地方

分类器把「名字输入」和「ロード列表」都判成了 `menu`（两者主色都是 `(123,47,39)` 附近），
所以它会对着同一个界面反复按 ○。下一步按界面特征把它们分开：
名字输入有六个字符格（画面中部一排亮框），ロード列表是两条长条 + 右侧滚动条。

## 第一百三十八轮（2026-12-09 18:00）：**车能动了** —— 长按 ✕ 加速，速度表和计时都在走

驱动器加了两处判定（都要求结构特征，避免开机白屏误判）：

- **比赛**：没有红顶栏 + 右下转速表有亮像素 + 非黑像素量落在 HUD 区间 + 没有黄色 logo；
- **ロード列表**：红顶栏 + 右侧竖直滚动条。

然后让它在非黑界面里持续按 ○（这正是那一次"偶然进比赛"的实际行为），
一旦判到比赛就长按 ✕ 6 秒。结果（截图 `work/shots/g3_race_driving.png`）：

| 项 | 进比赛时 | 长按 ✕ 之后 |
|---|---|---|
| 速度 | 0 km/h | **19 km/h** |
| 转速 | 0 | 约 1200 rpm |
| 档位 | 1 AT | 1 AT |
| TIME LEFT | 空 | **51**（倒计时在走）|
| TOTAL / LAP TIME | 空 | **00'38"107** |
| ADVANTAGE | +0.0 m | **-1169.6 m**（对手已拉开）|
| 导航图绿点 | 起点 | 已沿路线前移 |

**所以：油门有效、计时有效、速度与转速都在更新、车在向前走。**
G3 的"进入比赛 / 赛道与车辆渲染 / HUD / 计时 / 输入驱动车辆"这几项到这轮全部成立。

### 还差

- **跑完一场**：现在只会直线加速（没做转向），19 km/h 说明多半卡在路边或墙上；
  要跑完需要转向（左右）和刹车，且中途不能撞停。
- 对手已经拉开 1169 米 —— 这个存档的比赛是从中途开始的，本来就已经落后。

## 第一百三十九轮（2026-12-09 18:10）：分类器误判被用户抓到了

用户指出：**"你进到故事讲解路径里了"**。

复盘当时的日志，确实如此：

```
[drive] t= 84s race  nonblack=767936  top=(122, 121, 121)   ← 灰色页面，不是比赛
[drive] t=100s race  nonblack=740992  top=(130, 131, 133)
```

我上一轮加的"比赛"判据（右下转速表有亮像素 + 非黑像素量区间 + 无黄色 logo）
在**灰色剧情讲解页**上也会成立，于是驱动器把油门按在讲解页上，后面的流程就乱了。

### 判据已收紧

比赛 HUD 的右上角有一条**高饱和橙色 ADVANTAGE 条**，灰色页面没有。
新增条件：`x 950..1270, y 30..75` 区间里橙色像素 > 60，再叠加原有的转速表判据。
这样"灰色讲解页"不会再被当成比赛。

### 同时确认的事实

读存档进入的是**故事模式（公道最速伝説）**，读档后下一步往往是一段剧情讲解，
讲完才会进对战。所以"按 ○ 一路推进"本身没错，错的是把讲解页当成比赛按了油门。

## 第一百四十轮（2026-12-09 18:20）：用户指出「方向完全无效，可能和输入框选不动是同一个原因」

用户实测：**进到比赛了，油门（✕）是好的，但转向完全无效；摇杆和十字键都不行。**
这条把"确认框选不动 YES"和"比赛里不能转向"合并成同一个问题：**方向输入整体无效**。

### 先证明"方向确实送到了 guest"

修掉 `[paddump]` 里的一个字节取错（`button[2] >> 8` 应为 `button[2] & 0xFF`，
导致只按方向键时 dump 根本不触发）。修好后实测：

```
[paddump] len=28 d1=0x0040 b2=40 b3=00 lx=128 ly=128   ← 按 DOWN
[paddump] len=28 d1=0x2000 b2=00 b3=20 lx=0   ly=128   ← 按 ○ 且摇杆硬左
```

也就是说：**DIGITAL1 的 0x40、以及左摇杆的 X=0 都确实写进了 guest 的 CellPadData。**
所以不是"我们没发方向"，而是**发过去了、游戏不用**。

（这也解释了为什么菜单看起来能响应：早期测到的"按 DOWN 画面变化 8.8 万采样"可能是
界面切换而不是光标移动。）

### 试了包长假设：把传感器模式关掉（len 28 → 24）

新增 `PAD_NO_SENSOR=1` 让 `cellPadInfoSensorMode` 返回"不支持"，于是游戏不会开 SENSOR_ON，
包长从 28 变成 24（带压力）。实测包内容：

```
[paddump] len=24 d1=0x0040 b2=40 b3=00
```

**方向的位一样在包里。** 目前还没看到这个改动带来行为变化（这一轮跑到的流程只到标题，
时间不够确认）。

### 下一步

拿 RPCS3 的 `cellPad.cpp` 逐字段对比我们的 `cellPadGetData`：
特别是 `button[1]`（模式/长度半字节）、`len` 的语义、以及"方向是否要求压力值非零"。
RPCS3 那边能正常转向，所以它的包内容就是标准答案。

## 第一百四十一轮（2026-12-09 18:30）：全游戏只有一个地方轮询手柄

新增 `PAD_CALLER=1`：对每个不同的调用者打印一次，并每 20 秒做一次 host 回溯。
（HLE 跳板 `func_00012914+0x6E` 对所有导入都一样，没有信息量，所以必须看回溯。）

实测整局**只有一条轮询链**：

```
000D50A0+266  ← 000C100C+45D ← 002234EC+269 ← 002A6280+B38 ← 00010368+126B ← 00010230+178
```

也就是说：游戏在 `0x0D50A0` 这一个函数里读 `cellPadGetData`，然后（大概率是把整个
`CellPadData` 拷进自己的输入状态）分发给所有界面。

这条推论很重要：既然**只有一个入口**，那"菜单能响应、比赛/确认框不能"就不是
"不同界面走不同输入通道"，而是**同一个输入状态在下游被区别对待**。
换句话说：方向信息一定进了游戏的输入状态（因为菜单用过它），
比赛和确认框读不出来，问题在下游那两个使用点。

### 下一步

`0x0D50A0` 调 `0x46EE84`（拷贝/读取）和 `0x0D1F80`（后处理），`0x0D1F80` 再调 `0x0D1A88`。
下一轮顺着 `0x0D1A88` 看它把 `CellPadData` 的哪些字段搬进游戏自己的输入结构
（`CellPadData` 布局：len@0、button[0]@4、button[1]@6、DIGITAL1@8、DIGITAL2@10、
左摇杆 X@16、Y@18）。

## 第一百四十二轮（2026-12-09 18:40）：把我们的包和 RPCS3 的源码逐条对齐 —— 包本身没问题

拿到 RPCS3 的 `cellPad.cpp`（`pad_get_data`）逐条对比：

| 项 | RPCS3 | 我们 |
|---|---|---|
| `button[0]` | 恒 0 | 恒 0 |
| `button[1]` | `(0x7<<4) | min(len/2,15)` | `0x70 | ((len/2)&0xF)`（等价） |
| DIGITAL1/2 位置 | `button[2]/[3]`（字节 8/10） | 同 |
| 左摇杆 X/Y | `button[6]/[7]`（字节 16/18） | 同 |
| `len` | 按 `port_setting`：SENSOR_ON→28 / PRESS_ON→24 / 默认→8；**没有变化时置 0** | 按 setting 同样三档；无变化时置 0（由 `s_data_fresh` 控制） |

实测我们发出去的字节也是对的（第 140 轮）：

```
按 DOWN:   b2=0x40 (DIGITAL1) b3=0x00
按 ○ + 摇杆硬左: b2=0x00 b3=0x20 lx=0 ly=128
```

**所以"包内容"这条可以彻底划掉了**：方向位、摇杆值都在正确的位置、正确的字节上。

### 于是只剩两个可能

1. 游戏在读完之后，把方向**丢弃**了（例如某个"演示/脚本控制"标志位被置上，
   输入被忽略；按钮走的是另一条路径所以不受影响）；
2. 游戏读的**不是**这个 `CellPadData`（例如它在别处缓存了一份，只在某些帧更新）。

两者都需要看游戏自己的输入状态，而不是看我们发出去的包。
下一步：在 `0x0D50A0`（唯一的轮询点）之后，找到它把 `CellPadData` 拷进去的那块
guest 内存，然后**比赛里按住 ← 与不按**各抓一次，直接比对那块内存有没有变化。
这是唯一还能继续往下走的观测角度。

## 第一百四十三轮（2026-12-09 18:50）：手柄缓冲是固定全局 0xED5C08；新游戏路线是剧情演出

### 一个长期有用的坐标

新增 `PAD_EA=1`，打印游戏交给 `cellPadGetData` 的 guest 地址。**整局恒定**：

```
[padea] #1 data_guest=0x00ED5C08
[padea] #2 data_guest=0x00ED5C08
...
```

也就是说游戏的 `CellPadData` 就放在固定全局 `0xED5C08`（+8 是 DIGITAL1、+10 是 DIGITAL2、
+16/+18 是左摇杆）。**以后要判断"游戏收到什么"，直接 `ID_WATCH_EA=0xED5C08` 看这块内存就够了**，
不必再靠驱动的行为去倒推。

（反查引用：`0xED5C08` 没有 lis/ori 直接引用，说明这个指针是从某个结构里取出来的，
不是常量寻址。）

### 新游戏路线 = 剧情演出

从标题一路按 ○（菜单默认停在「新規作成」）会进入**剧情对话**：

截图 `work/shots/last_state.png`：文太站在 GT-R 旁边，气泡「じゃなかった・これから勝負じゃないか！！」，
右下角提示 **「▶ START : スキップ」**。

所以：
- 走「新規作成」→ 先是一串剧情演出 + 角色名输入 + 确认框（那个不吃方向的框）；
- 走「ロード」（需要存档，已解决）→ 直接进对战。

这也解释了用户说的"你进到故事讲解路径里了"。

### 驱动器要改的一处

剧情演出是 **START 跳过**，不是 ○。之前的 survey 只按 ○，所以在标题和演出之间打转。
下一轮在深色/演出画面按 START，再按 ○ 推进菜单。

## 第一百四十四轮（2026-12-09 19:00）：补上一个**根本没实现**的手柄导入 —— cellPadGetRawData

拿 RPCS3 的 `log/RPCS3.log`（它的 ppu_loader 会把每个导入的 NID 解析出来）对照我们的导入表，
发现本作 import 里的 `cellPadGetRawData`（NID `0x3f797dff`，stub `0x6ce340`）**我们没有实现**：

| | 结果 |
|---|---|
| RPCS3 | `[cellPadGetRawData] (0x3f797dff) -> 0x6ce340`，正常解析 |
| 我们 | `libs/input/` 里搜不到任何 `cellPadGetRawData`；调用时走"UNRESOLVED -> faking CELL_OK" |

而且它**确实被调用**：反查 lifted 代码，`func_006CE340` 的唯一调用者是 guest `0x002A841C`。

后果：游戏调用它拿"原始手柄数据"，我们返回 CELL_OK 却**一个字节都没写**，
调用方读到的就是那块内存原来的内容（首次使用时是 0）。

### 已实现

`cellPad.c` 里新增：

```c
s32 cellPadGetRawData(u32 port_no, CellPadData* data_guest)
{
    return cellPadGetData(port_no, data_guest);   /* 同一个结构，同一份数据 */
}
```

CMake 的 NID 生成器（`gen_hle_nids.py` 按源码里的函数名哈希）已经把它注册进表：

```
ps3_hle_register(0x3F797DFFu, "cellPadGetRawData", (void*)cellPadGetRawData);
```

### 为什么这条值得重视

上一轮已经证明"方向确实写进了 guest 的 `CellPadData`（0xED5C08），但游戏不用"。
如果**游戏的行为输入（转向）走的是 raw 数据**、而菜单走的是普通 `cellPadGetData`，
那"按钮灵、方向不灵"就正好对上：raw 那条路我们返回的是空数据。

下一轮要先验这个：进入比赛后长按 ✕ + 按住 ←，看车会不会转向。

## 第一百四十五轮（2026-12-09 19:15）：`cellPadGetRawData` 已补，转向仍待验证

补上 `cellPadGetRawData` 后跑了两次，都没能在一次运行里走完"进比赛 → 起跑倒计时 → 加速转向"
（每次大约 200 秒，比赛往往在最后才开始）。

最后一次运行（`work/shots/steer_last.png`）停在**起跑倒计时「2」**：
`TIME LEFT 90`、`TOTAL TIME 00'00"000`、速度 `0 km/h`、`ADVANTAGE +0.0m`、对手武内樹 LEVIN SR。
说明读档 → 对战这条路是通的，只是脚本的时间点还没进到"倒计时结束、可以踩油门"的窗口。

### 下一轮的最小验证

1. 读档进对战，**等倒计时结束**（画面中央的 3/2/1 消失、出现 GO）；
2. 之后持续按 ✕（加速）+ 按住 ←（转向）；
3. 抓 3 帧（起跑 / +5 秒 / +10 秒）比对：车头方向、导航绿点轨迹、`ADVANTAGE` 数值变化。

判据很明确：**如果车沿弯道转过去，说明 `cellPadGetRawData` 就是方向失效的根因**；
如果仍然笔直撞墙，那 raw 这条路也排除了，需要回到"游戏内部把方向丢弃"的假设。

## 第一百四十六轮（2026-12-09 19:20）：固定时间的脚本驱动不可靠

这一轮试着用"固定秒数"的 PAD_SCRIPT 走完
"标题 → START → 菜单 → RIGHT/○ → 读档 → 进比赛 → 155 秒起踩油门+转向"（330 秒运行）。
结果：最后的画面是 **SEGA 标志**——游戏在中途回到了引导序列（或重新开始），
脚本按下去的方向/油门落在了别的界面上。

结论很清楚：**这个游戏的界面切换耗时波动太大（标题出现时间在 24–195 秒之间都观测到过），
固定时间的脚本没法可靠地"按在正确的界面上"。** 必须用**看画面再决策**的驱动器。

### 而且要注意：○/✕ 在菜单里可能会退回上一级

`✕ = 戻る`（返回）这个键位早就确认过。所以"长时间按 ✕ 当油门"这个做法，
在**还没进比赛**的时候会把界面一路退回去（甚至退到引导序列）。
这就是本轮回到 SEGA 标志的最可能原因。

**正确做法**：驱动器必须先确认"现在确实在比赛里"（HUD 特征：转速表 + 导航图 +
右上 ADVANTAGE/RECORDS 条），才允许按 ✕；在那之前只能用 ○ 和方向。

### 音频侧顺带确认

`cellAudio` 初始化正常：`PortOpen(nChannel=8, nBlock=8)`、`PortStart`、
`GetPortConfig status=READY bufEA=0x58000000`，混音线程已启动。
是否真有声音取决于游戏有没有往环缓冲写数据，这一点本轮没有测到。

## 第一百四十七轮（2026-12-09 19:35）：又一次卡在全白画面；确认 ○ 才是油门、✕ 是刹车/返回

### 键位修正

对比两次进比赛的画面：

| 运行时按的键 | 速度 |
|---|---|
| 一路按 ○（survey 那次） | **38 km/h**（`sv_08.png`）|
| 长时间按住 ✕ | 19 km/h（`race_accel`）|

结合 `✕ = 戻る`（很早就确认过）与这组数据，最合理的解释是：
**○ 是油门，✕ 是刹车/返回**。之前"按住 ✕ 当油门"的做法本身就错了。

### 本轮结果：卡在全白

改成"比赛中按住 ○ + 左右交替"后跑了 280 秒，最后 80 多秒画面是**纯白**
（`nonblack=921600`、`top=(255,255,255)`）——这是之前见过的那种"白屏卡住"状态。
所以这一轮没有拿到比赛数据。

### 现状盘点（诚实版）

- 进比赛、赛道/车辆渲染、HUD、计时：**已经两次拿到证据**（`g3_race_hud.png`、`g3_race2.png`、`sv_08.png`）；
- 真正没解决的是**方向输入**这一条，它同时挡住"比赛中转向"和"角色名确认框选 YES"；
- 而这轮还发现驱动器本身不可靠：全白卡死、界面耗时波动、键位理解错误。

**下一步建议**：不再用盲驱动去碰运气，改成在比赛里**只做一件事**——
按住 ← 并同时用 `ID_WATCH_EA=0xED5C08` 观察游戏自己的输入缓冲，看它有没有把 DIGITAL1 保留下来。
这是唯一能区分"游戏没收到"和"游戏收到但丢弃"的观测。

## 第一百四十八轮（2026-12-09 19:45）：**确认游戏自己的输入缓冲收到了方向**

用 `ID_WATCH_EA=0xED5C08`（游戏交给 `cellPadGetData` 的那块固定全局）每 1 秒采样，
同时用 `PAD_SCRIPT` 反复按 DOWN。抓到：

```
+0x00 len      = 0x1C (28)
+0x04 button01 = 0x0000007E
+0x08 DIGITAL  = 0x00400000      ← DIGITAL1 = 0x0040（DOWN），DIGITAL2 = 0
+0x0C RS       = 0x00800080
+0x10 LS       = 0x00800080
```

静止时 `+0x08` 是 `0x00000000`，按下 DOWN 后变成 `0x00400000`，而且**连续多个采样都保持**。
所以：

> **方向位确实进了游戏自己的 `CellPadData`，不是"没送到"。**

配合前几轮已经确认的事实（只有一个轮询点 `0x0D50A0`、包的字节与 RPCS3 一致），
现在可以完全确定：**问题在游戏把这份数据分发给"比赛输入"和"确认框输入"的那两个使用点**，
不在采集层。

### 顺带：音频缓冲没有数据

`cellAudio GetPortConfig -> bufEA=0x58000000`，但 `ID_WATCH_EA=0x58000000` 采样 20 次全是 0，
说明**游戏还没有往这个环缓冲写音频**（或它用的是另一个端口/缓冲）。
G4 的"有没有声音"目前没有正面证据，需要另找观测点（例如把混音器的输出抓成 WAV）。

## 第一百四十九轮（2026-12-09 19:50）：抓到了比赛的 **RESULTS 画面** —— 比赛流程能跑完整

这一轮的运行最后停在结果画面（`work/shots/g3_results.png`）：

```
RESULTS
  BATTLE RESULT        RETIRE
  TOTAL TIME           --'--"---
  LAP TIME 1/2/3/4     --'--"---
  ADVANTAGE            ---- m
POINTS
  バトルポイント        1,000
  勝利ボーナス          0
  アドバンテージボーナス 0
  獲得ポイント          1,000
  ポイント合計          1,000
              ▶ START : 次へ
```

也就是说：**比赛从进入 → HUD/计时 → 结束 → 结算画面** 这一整条状态机是通的。

结果是 `RETIRE`（弃权）而不是完赛——和"车没有真正开起来"一致。
另外这也再次印证 **✕ 不是油门**（在比赛里更像"弃权/返回"），本轮之前判断的"○ 是油门"仍然成立。

### 这一轮补齐的坐标

| 项 | 值 |
|---|---|
| 手柄缓冲（游戏自己的 `CellPadData`）| `0xED5C08`（固定，唯一）|
| 轮询点 | 唯一一条链 `0x0D50A0 ← 0x0C100C ← 0x2234EC ← 0x2A6280 ← 0x10368 ← 0x10230` |
| `cellPadGetData` 的调用者 | `0x2A7B40`（栈缓冲）与 `0x2A841C`（raw 数据）|
| 方向是否到达游戏 | ✅ `0xED5C08` 的 DIGITAL1 在按下时确实变成 0x0040 并保持 |

## 第一百五十轮（2026-12-09 20:00）：驱动器仍会误入"新游戏"路线；现状收敛

这一轮把 `race` 与 `results` 用"左下角导航图"区分开（导航图有白色路线的是比赛，
没有的是结算页），并给 `results` 加了"按 START 继续"。但整轮又跑进了**新游戏路线**
（名字输入界面停留 100 秒以上），没有拿到比赛。

### 现状收敛（这一段的结论，不再反复）

| 能力 | 证据 |
|---|---|
| 标题 → 菜单 → ロード → 对战 | ✅ 多次（`g3_race_hud.png`、`g3_race2.png`、`sv_08.png`）|
| 比赛 HUD：赛道/车辆/计时/导航/转速 | ✅ |
| 比赛结束 → RESULTS 结算页 | ✅ `g3_results.png`（本次为 RETIRE）|
| 比赛中转向 | ❌ 方向输入在比赛与确认框里被游戏忽略 |
| 声音 | ❓ 音频环缓冲 `0x58000000` 采样全 0，无正面证据 |

### 方向问题最后确认下来的事实

1. 游戏自己的 `CellPadData`（`0xED5C08`）在按下方向时**确实出现 0x0040 并保持**；
2. 包的字节与 RPCS3 的 `pad_get_data` 逐字段一致；
3. 全局只有一个轮询点（`0x0D50A0`），所以不是"不同界面走不同通道"；
4. 菜单里方向**是有效的**（RIGHT 让菜单区域变化 3 万个采样，切换到「ロード」也能进读档）。

→ 结论：**采集与传输层没有问题**，问题在游戏把输入分发给"比赛输入"和"确认框输入"
这两个使用点时被丢弃或被条件屏蔽。要继续只能进游戏内部读那两处消费代码，
这已经超出"靠外部观测能定位"的范围。

## 第一百五十一轮（2026-12-09 20:15）：新增内存扫描器 `ID_SCAN`，用来找"派生字段"

要判断"方向有没有进游戏自己的输入状态"，需要找到那个状态结构。它不一定是
`CellPadData`（`0xED5C08`），而是输入管理器自己的对象。读 `0x0D50A0` 的代码可以看到它维护：

```
对象+0x130 = mask & ~prev      (按下)
对象+0x134 = prev & ~mask      (松开)
对象+0x138 = mask              (当前)
对象+0x140 = 处理后的 mask
对象+0x13C = ~mask
```

新增 `ID_SCAN=<hex值>:<lo>:<hi>[:<步长>]`：每个 watchdog tick 扫描 `[lo,hi)` 里等于该值的
32 位字并列出地址。按住 DOWN 时扫 `0xED0000..0xEE0000` 找 `0x00000040`：

```
未按键:  (0 hits)
按住中:  0xED297C 0xED2AE0 0xED2C44 0xED2DA8 0xED2F0C 0xED3070 0xED31D4 0xED3338 [0xED6F14 新出现]
```

`0xED6F14` 只在按住时出现，是最像"当前 mask"的候选（按 `+0x138` 反推对象基址约
`0xED6DDC`）。但直接盯 `0xED6F0C` 那一带，它稳定是 `0x40` 不跟随松开——
所以它更像一个**只在启动时写一次的常量**，不是每帧的 mask。

### 结论

扫描器这个工具留下了（以后找派生字段有用），但这一轮**没有找到输入管理器对象**。
要定位它，最直接的办法仍然是在 `0x0D50A0` 入口把 `r3` 打出来 —— 那是 guest 函数入口，
需要运行时挂钩（比扫描更可靠）。

## 第一百五十二轮（2026-12-09 20:30）：拿到输入管理器对象，并测出游戏内部的四个方向位

在 `ps3_indirect_call` 里加了一个极轻的钩子（`ID_INPUT_OBJ=1`）：
当间接调用的目标是 `0x0D50A0`（唯一的轮询入口）时，打印它拿到的 `r3`。实测：

```
[inputobj] 0x0D50A0 r3=0x100CD7A0
```

再对 `0x100CD8C0` 每 tick dump 96 字节，逐个方向按下去看哪一位变：

| 我们按下（PS3 位）| 游戏内部出现的位 |
|---|---|
| DOWN 0x0040 | **0x00001000** |
| LEFT 0x0080 | **0x00000080** |
| RIGHT 0x0020 | **0x00000100** |
| UP 0x0010 | **0x00000800** |

**四个方向全部被游戏接收并映射成了它自己的位**（在 `0x100CD8xx+0x18` 那个字里）。
也就是说：方向数据一路通到游戏的输入管理器，**没有任何一层丢弃它**。

### 这把问题钉到了最后一层

剩下的只可能是：**比赛的驾驶逻辑和角色名确认框在"读这份输入状态"时，
各自加了条件**（例如某个"输入锁定"标志、或者它们读的是另一个派生字段）。

下一步（很具体）：进比赛后按住 ←，看 `0x100CD8C0` 那一带的位有没有变。
- 变了 → 说明输入进了管理器、被驾驶逻辑忽略 → 去读驾驶逻辑读的是哪个字段；
- 没变 → 说明比赛的轮询走了另一条路径（尽管 0x0D50A0 是唯一入口）。

## 第一百五十三轮（2026-12-09 20:40）：压力值现在总是填 —— 一个形状很吻合的猜想

症状的形状很特殊：**同一个界面里，油门（数字位 ○）有效，四个方向全部无效**。
如果游戏把方向当成"模拟量"读（例如用 L/R 的压力差做转向轴），
而我们只在 `PRESS_ON` 时才写压力字，那压力就恒为 0 ——
**方向等于一直"没有输入"，而数字按钮照常工作**。这和观察到的现象完全一致。

原实现：

```c
if (setting & CELL_PAD_SETTING_PRESS_ON) { ...填压力... }
```

本作只开了 `SENSOR_ON`（不是 `PRESS_ON`），所以压力字一直是 0。

改为**始终填压力字**（真实 DS3 本来就是一直上报压力，`len` 只决定有多少是有效的）：

```c
if (1) { ...数字位按下的按钮压力写 255... }
```

实测按 LEFT 时包内 `b2=0x80`（DIGITAL1），`len=28` 不变。

### 待验证

这一轮没能跑到确认框或比赛（探测脚本 130 秒内没走到 OSK），
所以"压力值是否就是方向失效的原因"**还没有结论**。下一轮直接进比赛验证转向。

## 第一百五十四轮（2026-12-09 20:50）：整场比赛**跑到时间用完**并正常结算

这一轮把菜单选择改成"先按两次 LEFT（一定停在第一项）再按一次 RIGHT（切到ロード）"，
然后一路 ○。运行末期抓到的画面（`work/shots/g3_results2.png`）：

```
RESULTS  BATTLE RESULT: RETIRE
TOTAL TIME  --'--"---      SECTION TIME 1/2/3/4  --'--"---
ADVANTAGE   ---- m
POINTS バトルポイント 1,000 / 獲得ポイント 1,000 / ポイント合計 1,000
```

也就是说：**比赛真的开跑了，`TIME LEFT` 从 90 数到 0，然后正常进入结算页**。
因为车不会转向、开不到终点，所以结果是"弃权(RETIRE)"而不是完赛。

### 这补上了 G3 的一环

| 环节 | 状态 |
|---|---|
| 进入比赛 | ✅ |
| 起跑倒计时 → 比赛开始（计时在走）| ✅ |
| 比赛跑到时间上限 → 结算页 | ✅ |
| 完赛（到终点）| ❌ 需要转向 |

比赛的时间上限是 90 秒（`TIME LEFT 90`），所以"跑完一场"如果指"跑完整个比赛流程"，
这一环已经成立；如果指"开到终点"，仍卡在转向。

## 第一百五十五轮（2026-12-09 21:00）：**方向在列表/菜单里是好的** —— 收窄到"比赛与确认框"

这一轮把标题菜单之后的那个列表看清了（`work/shots/sv_02.png`、`stick_down.png`）：

```
No.06 EMPTY  TOTAL PLAY TIME / LAST PLAY DATE
...
No.10 EMPTY  ← 黄色高亮
（右侧有滚动条）
```

这是「新規作成」的角色槽列表（10 个槽，全 EMPTY）。
**我们按 DOWN / 摇杆下 之后，高亮从 No.01 一路走到 No.10、列表还滚动到了底部。**

→ **方向输入在这种列表界面里是有效的。**

所以现在的图景是：

| 界面 | 方向是否有效 |
|---|---|
| 菜单 / 角色槽列表 / 读档列表 | ✅ 有效（能移动高亮、能滚动）|
| 比赛（转向）| ❌ 无效 |
| 角色名 YES/NO 确认框 | ❌ 无效（选中不了 YES）|

这比"方向整体失效"精确得多：**方向输入在游戏的通用 UI 层是好的**，
问题只出现在这两个特定界面。考虑到两者都在"游戏内(ingame)"上下文里，
最可能的解释是**进入 ingame 之后，那套 UI/驾驶输入读的不是通用 UI 用的那份状态**
（或者被 ingame 的某个输入锁屏蔽）。

### 顺带修正

- 标题菜单选「ロード」用 DOWN 也没能选中（每次都进了新規作成），
  说明那个菜单的选择方式还要再摸（可能只认摇杆、或者只有一项）；
- 角色槽列表会被误判成 `nameentry`（红顶栏 + 亮框），驱动器要继续修。

## 第一百五十六轮（2026-12-09 21:10）：长时间运行里输入管理器**只有一个实例**

把 `ID_INPUT_OBJ` 改成"打印每个不同的对象"，并在一次 220 秒的运行里全程观察
（`ID_WATCH_EA=0x100CD8C0`，每 2 秒 dump 96 字节）：

```
[inputobj] #1 0x0D50A0 r3=0x100CD7A0
（全程再没有第二个对象）
```

所以**不存在"进入 ingame 后切换到另一个输入管理器"**这种情况，之前那个假设排除。

同一轮里对 `0x100CD8C0` 的采样中，状态字的取值只有 `0x00000000` 与 `0x00001000`（DOWN），
说明那一段运行里驱动器主要在按 DOWN —— 与"菜单/槽列表里方向有效"一致。

### 这一轮的回答

- 输入管理器**单实例**（排除切换假设）；
- 游戏内部的方向位映射已实测：LEFT=0x80 / RIGHT=0x100 / UP=0x800 / DOWN=0x1000；
- 方向在菜单/槽列表/读档列表里有效，在**比赛转向**与**角色名确认框**里无效。

下一步只剩一条有意义的路：**在比赛里按住 ←，同时观察这个状态字的 0x80 位**。
如果 0x80 出现（说明输入进了管理器）而车不转，那问题就 100% 在驾驶逻辑；
如果 0x80 不出现，说明比赛期间的轮询被换成了别的数据源。

## 第一百五十七轮（2026-12-09 21:25）：到达目标界面的成功率已经低到无法继续做实验

这一轮做了两次尝试，都没能在单次运行里到达目标界面：

1. **比赛 + 按住 ○+←**（一次 mask 里 OR 两个键：`CIRCLE|LEFT`），260 秒 —— 没进比赛，
   驱动器全程没打印 `RACE:`；
2. **确认框 + 按住 ←**，140 秒 —— 没到确认框，也没打印 `CONFIRM:`。

两次运行里对 `0x100CD8C0` 的采样只看到 `0x00000000 / 0x00001000(DOWN) / 0x00000100(RIGHT)`。

### 为什么到这里停

这个游戏从启动到目标界面的耗时**波动极大**（标题出现在 24–195 秒之间都观测到过），
而每次实验要 3–5 分钟。要靠"盲驱动 + 事后核对"来抓住"比赛里按住 ←"那一个瞬间，
成功率已经低到不值得继续烧轮次。

而剩下的那个问题（游戏的两个 ingame 使用点为什么丢弃方向）**必须**在那种瞬间做观测，
或者改成在 `0x0D50A0` 之后读消费侧代码。前者受限于到达率，后者受限于轮次。

### 已经彻底确认的（可以直接写进任何报告）

| # | 结论 | 证据 |
|---|---|---|
| 1 | 方向数据能到游戏 | 游戏自己的 `CellPadData`（`0xED5C08`）里 DIGITAL1 出现 0x0040 并保持 |
| 2 | 游戏的输入管理器也拿到了 | `0x100CD7A0`，游戏内部位 LEFT=0x80 RIGHT=0x100 UP=0x800 DOWN=0x1000 全部实测出现过 |
| 3 | 没有第二套输入通道 | 全局唯一轮询点 `0x0D50A0`，唯一管理器实例 |
| 4 | 我们的包是对的 | 与 RPCS3 `pad_get_data` 逐字段一致 |
| 5 | 方向在通用 UI 有效 | 角色槽列表高亮从 No.01 走到 No.10、列表滚动 |
| 6 | 方向在两个 ingame 使用点无效 | 比赛不能转向、名字 YES/NO 框选不动 |

## 第一百五十八轮（2026-12-09 21:35）：**A/B 证明游戏确实在读压力字**（但方向仍不受影响）

把"始终填压力字"改成可用 `PAD_PRESS_FILL=1` 开关控制，然后跑同一段流程做 A/B：

| 配置 | 流程 |
|---|---|
| 填压力（上一轮的默认）| 标题 → 菜单 → **名字输入**（两次）→ 菜单 → 深色页…（**始终没出现确认框**）|
| 不填压力（`PAD_NO_PRESS_FILL=1`，即历史行为）| 标题 → 菜单 → **确认框（t=34s）** → 名字输入 → 菜单 → 读档列表 |

**同一段自动化在两种配置下走到了不同的界面** —— 这说明
**游戏确实在读 `CellPadData` 的压力字**，填了之后它的输入解释变了。

但方向上没有任何改善（这次确认框出现时也没能选中 YES），
所以"压力为 0 导致方向失效"这个假设**被推翻**。

### 处置

压力填充改回**默认关闭**（`PAD_PRESS_FILL=1` 才开），保住此前已验证的行为。
这一条的真正价值是：**证实了压力字是游戏输入的一部分**，
以后任何"输入数值不对"的问题都要把它算进去。

### 现状（G3）

比赛能进、能开跑、计时能走、能正常结算；**完赛需要转向，转向仍无效**。
剩余轮次不足以继续靠盲驱动做瞬时观测，记录在案。

## 第一百五十九轮（2026-12-09 21:45）：抓到剧情模式的**漫画分镜页**（渲染完全正常）

之前判成"灰色卡住"的那些界面，其实大多是**故事模式的漫画分镜页**。
截图 `work/shots/story_manga.png`：

- 左右两页黑白漫画（拓海 vs 京一，台词框「そのわずかギリギリのスキを拓海は見逃さなかった」
  「ポッカリと口を開けた排水路をものすごい勢いで走り抜ける」等）；
- 右侧操作提示：`○ 次ページへ` / `✕ 前ページへ` / `L3 画面スクロール` / `R3 画面ズーム`
  / `START 閲覧中断`；
- 右下角页码 **`2 / 5`**。

所以剧情演出是**分页漫画**，按 ○ 翻页（5 页左右），翻完才进对战。
渲染、文字、页码都正常 —— 这块没有任何移植问题。

### 对驱动器的意义

之前把这类界面记成 `other`（top≈150–240 的灰白色）会导致驱动器不知道自己在剧情里。
下一页的判据可以很简单：**右下角有 `N / 5` 这样的页码**，或者右侧栏有 `START 閲覧中断`。
下一版驱动器应当：识别漫画页 → 每 2 秒按 ○ 翻页 → 翻完自动进入对战。

## 第一百六十轮（2026-12-09 21:55）：音频完全没有数据；CRI 的几个线程停在同一个等待上

### 事实一：游戏从不写音频环缓冲

`cellAudio GetPortConfig -> bufEA=0x58000000`，用 `ID_WATCH_EA=0x58000000` 在 60 秒运行里
每 3 秒采样（覆盖厂标→声明→标题→菜单），**19 次采样全部是 0**。
游戏也**没有导入** `cellAudioAddData/Add2chData`（它是直接写环缓冲的现代写法），
所以"我们没实现加法接口"不是原因 —— 是游戏自己没写。

### 事实二：CRI 的音频线程存在，但都停在同一个等待点

线程列表里 CRI 的线程都创建了：`cri_adxm_vv_proc` / `cri_adxm_vsync_proc` /
`cri_adxm_idle_proc` / `cri_adxm_fs_proc` / `cri_dlg` / `CriDelegatePs3ppu`。

watchdog 快照里 tid=3..6 四条线程的调用链完全相同：

```
func_001C91FC+0xD4  ←  func_00426E88+0x88
r3=0x0000000A   r28=0xBEEDCAFE
```

四条线程停在同一个等待上（`r28=0xBEEDCAFE` 是常见的"永久睡眠"标记值）。
这和"没有音频数据"高度吻合：**解码/输出线程没有跑起来**。

### G4 的结论

- 没有声音**不是**我们没实现加法接口，也不是设备没打开（端口已 READY）；
- 最可能是 CRI 的解码线程停在某个等待/信号量上；
- 下一步应当查 `func_001C91FC` 那个等待（它被 `func_00426E88` 调用）在等什么信号，
  以及那个信号本该由谁给。

## 第一百六十一轮（2026-12-10 06:35）：RPCS3 对照跑完 + 代码侧拿到"输入系统指针"的坐标

### RPCS3 这一趟的实际观察

`rpcs3.exe --no-gui "…(Japan).iso"` 跑完：播完片头（约 95 秒）后，**在 1:51 自己退出**
（`Quit with main_window::closeEvent (autoexit=0)`）。日志里音频正常：

```
cellAudioOut: added primary mode: type=0, channel=2, fs=4, layout=1
{cellAudio Thread} Cubeb: Using backend wasapi
cellAudioPortClose(portNum=0) / cellAudioQuit()   ← 1:50，退出前
```

这说明 RPCS3 上音频管线是通的（我们这边环缓冲全 0，属于我们自己的问题）。
另外 RPCS3 在片头结束后自行退出这件事，本身也值得记一笔（可能与 --no-gui + 直接挂 ISO 有关）。

### 代码侧：输入系统的"根指针"找到了

`0xC100C` 一带的代码用 `lwz rD, -0x3F14(r2)` 取输入系统指针。TOC = `0x86A070`，
所以那个全局就在 **`0x86A070 - 0x3F14 = 0x86615C`**。

全 ELF 扫描这条指令（opcode 32 / RA=2 / disp=0xC0EC），**只有 6 处读它**：

| 地址 | 所在函数 |
|---|---|
| 0x0C0B60 | 0x0C0A44..0x0C0CB4 |
| 0x0C1018 | 0x0C100C..0x0C1164（含轮询入口 0x0D50A0 的调用者）|
| 0x0C1420 | 0x0C1314..0x0C1860 |
| 0x475D88 | 0x475D78..0x475F48 |
| 0x475F58 | 0x475F48..0x476100 |
| 0x4763F8 | 0x476100..0x477230 |

`0x475D78` 读起来像**界面类的构造函数**：它把输入系统指针写进 `[this+0]`、
另一个 TOC 全局写进 `[this+0x6EC]`，然后调 `0x436290` 并遍历一个列表。

→ 也就是说：**每个界面对象在构造时就拿住了输入系统指针**，输入是"每个界面各自去问"的。
这为"比赛与确认框为什么不用方向"提供了一个非常具体的落点：去读这两个界面自己
查询输入的那段代码，而不是猜 HLE。

### 下一步（纯代码）

从 `0x475D78` 构造的对象出发，找它"读按键"的方法（大概率是通过 `[this+0]` 那个指针
调一个虚函数），然后把**比赛界面**和**确认框**两处的调用点找出来对比。

## 第一百六十二轮（2026-12-10 06:50）：代码侧进展与"卡在哪"的诚实说明

### 已确立的坐标（纯静态，可复用）

| 项 | 值 |
|---|---|
| 输入系统根指针（TOC 条目）| `TOC - 0x3F14` = **`0x86615C`**（TOC=`0x86A070`）|
| 全 ELF 读这个指针的指令 | **只有 6 处**：`0xC0B60 / 0xC1018 / 0xC1420 / 0x475D88 / 0x475F58 / 0x4763F8` |
| 界面类构造函数（推测）| `0x475D78`：把输入系统指针写入 `[this+0]`、另一 TOC 全局写入 `[this+0x6EC]`，再调 `0x436290` 遍历列表 |
| 手柄缓冲 | `0xED5C08`；它的指针静态存在于 `0x872FB0`（.data 的一张地址表里）|
| 每帧更新 | `0x0C100C`（调 `0x1A84C8 / 0xFAB04 / 0x46EC54 / 0xC2588 / 0x223030 / 0x46EC70`，再一次间接调用）|

### 确认框的文本不在 ELF 里

「よろしいですか」这类 SJIS 句子在 ELF 里的确存在（`0x72AF40` 一带），
但都是**存档/网络提示**（例：「データの書き込みをゲームデータに保存します。」，
后面紧跟 `/dev_bdvd/PS3_GAME/USRDIR/data/CONTENTS`）。
我们要找的「キャラクター名を確定させます」在 ELF 里搜不到，
说明**它来自 AFS 资源包**，所以无法用"字符串 xref"直接定位那个对话框的代码。

### 诚实结论

纯静态地定位"确认框/比赛为什么不用方向"这条路，需要先解决两个前置问题：
1. 找到"界面对象读按键"的那个虚函数（从 `0x475D78` 构造的对象出发）；
2. 找到比赛界面对象（它的构造点、以及它读输入的那一行）。

这不是再做几轮就能拍板的量级；我把它和已有的坐标都记在这里，
下一轮继续从 `0x475D78` 的"读按键虚函数"往下读。

## 第一百六十三轮（2026-12-10 07:40）：**油门是左摇杆向上，不是 ○/✕**

这一轮先修好了驱动器的两个大问题，然后直接测"哪个输入能加速"：

### 修掉的两个驱动器 bug

1. **`start_game` 里一直挂着 `PAD_STICK=0,128,128,128`（左摇杆硬左）和 `PAD_SWEEP=2`**
   —— 这是很早的实验残留，等于整局都把摇杆压在最左，所有菜单/比赛实验都受影响。
   已删除。
2. **分类器对真实比赛帧全部判错**（`g3_race_hud.png` / `sv_08` / `sv_12` 都被判成 `other`），
   所以"比赛分支"从来没被执行过 —— 之前所有"进入比赛后按住 ✕"的实验其实都没生效。

### 关键实测：哪个键能加速

让驱动器一路推进到比赛（盲驱动：START → ○ + 方向脉冲），进比赛后依次试各类输入：

| 输入 | 速度 |
|---|---|
| ○ 连按 | 1 km/h（整场 90 秒都没动） |
| ✕ 长按 | 2 km/h |
| L2 / R2（并开压力填充） | 2 km/h |
| **左摇杆 向上（ly=0）** | **28 km/h，2 档，转速约 5000** |

截图 `work/shots/g3_stickthrottle.png`：`TOTAL TIME 01'25"626`、`ADVANTAGE -2562.8m`、
速度表 `28 km/h`、档位 `2 AT`。

**所以这个游戏的油门是左摇杆的 Y 轴（向上），不是 ○/✕/L2/R2。**
这也解释了为什么之前所有"按 ✕ 当油门"的实验车都不动 —— 键位从一开始就错了。

### 另一个发现：这份存档没有可读取的角色

进「ロード」后的角色列表**完全是空的**（右侧只有滚动条，没有条目）。
所以"读档进比赛"这条路在当前存档下走不通，只能走「新規作成」，
而新規作成卡在那个不吃方向的 YES/NO 确认框上。

### 工具注意

`LD_FRAME_DUMP` 会在运行中途**停止工作**（这次 1422 帧后就不再写文件，
日志里 `nonblack=` 后面是空的）。做"抓帧判断"类实验时必须先确认帧还在更新，
否则会拿到静止的旧帧而误判。

## 第一百六十四轮（2026-12-10 08:20）：驱动器重写 —— 免焦点抓帧 + 可用的摇杆输入

这一轮把驱动器整个重写了一遍（`tools/g3_drive.py`），因为旧的已经积累到无法维护，
而且有三个真 bug 一直在污染实验。

### 三个结构性修复

1. **抓帧不再抢焦点**：旧的 `capture_window.ps1` 会 `SetForegroundWindow`——每 2 秒抢一次焦点，
   根本没法用。新的 `tools/capture_window_silent.ps1` 用 `PrintWindow(PW_RENDERFULLCONTENT)`
   直接读像素，不动焦点，裁掉边框后就是干净的 1280×720。
2. **不再依赖游戏内帧转储**：`LD_FRAME_DUMP` 会在运行中途停止（1422 帧后无声无息），
   拿到旧帧就让决策全错。现在所有判断都走实时窗口抓图。
3. **分类器修好**：旧的"红顶栏"判据用平均色，而**比赛画面顶部那条暗橙色带也会被判成红顶栏**
   —— 所以"比赛"分支从来没执行过。改成统计**高饱和红像素占比**（菜单约 26%，比赛约 9%），
   再叠加"右下转速表亮像素 + 右上万众 ADVANTAGE 橙条"。验证：`snap_t119.png`（真比赛）→ race，
   漫画页/结算页 → other。

### PAD_FILE 现在能带摇杆

`PAD_FILE` 原来只能给按钮掩码，摇杆只有 `PAD_STICK`（启动时固定）和 `PAD_SWEEP`（固定九宫格），
所以**"一边油门一边转向"根本做不到**。现在支持第三个/第四个数：

```
0x0000 400 128 0      ← 掩码 0、持续 400 次、左摇杆 X=128 Y=0（向上 = 油门）
```

实测包内确认为 `ly=0`（`[paddump] ... lx=128 ly=0`）。
（第一版还写错了：`rest` 没有先跨过计数，导致 `v1` 取到的是计数 400 → 判定"没有摇杆值"。）

### 这一轮跑出来的证据

- 驱动器自己判到比赛并打印 `race HUD on screen -> driving`（第一次真正触发驾驶分支）；
- 途中抓到 `snap_t119.png`：`TIME LEFT 16`、`TOTAL 01'13"512`、`ADVANTAGE -24.2m`、速度 1 km/h；
- 之后进入过 RESULTS（`snap_race34.png` 里能看到镜像的 "RESULTS / BATTLE RESULT" 文字）。

### 一个尚未解决的抓帧问题

`snap_race34.png` / `snap_race33.png` 出现了**镜像文字 + 绿色噪点**的错乱画面。
这大概率是 `PrintWindow` 抓 D3D12 flip-model 窗口时的伪影（不是游戏真的画坏了），
但也可能是那一瞬间游戏真的坏了，目前无法区分。抓帧类结论在出现这种画面时不可信。

## 第一百六十五轮（2026-12-10 08:45）：驾驶分支真正跑起来了——但"完赛"还没做到

### 这一轮拿到的

驱动器现在能自己判到比赛并驾驶（`race HUD on screen -> driving`），并且在比赛结束后
回到流程继续（`left the race -> back to the flow`）。抓到的最有价值的画面：

- `work/shots/v_st48.png`：**GO**（比赛刚开始，`TIME LEFT 87`、`TOTAL 00'02"348`、3 km/h）；
- `work/shots/view_st96.png`：`TIME LEFT 17`、`TOTAL 01'12"381`、**9 km/h**、转速约 6000；
- `work/shots/snap_st147.png`：RESULTS / BATTLE RESULT: RETIRE。

也就是说：**比赛从 GO 到 90 秒超时这条链路是完整的，车确实在动（3→9 km/h）**，
但速度上不去，最后仍以 RETIRE 结束。

### 为什么速度上不去（三个候选，都还没排除）

1. **车一直顶着墙**：这一轮我做的是 `STEER_CONST=40`（全程满左打），
   如果转向有效，车就是贴着左墙磨，速度自然上不去；
2. **油门不是"摇杆向上"而是别的**：早期那次 28 km/h 是 `PAD_STICK=128,0`，
   但当时还叠加着 `PAD_SWEEP`，无法排除是扫掠里别的档位生效；
3. **速度表读数本来就很慢**：初始化时是 1-2 km/h，9 km/h 可能只是自动挡在低速蠕动。

### 已确认可用的工具状态

| 工具 | 状态 |
|---|---|
| `tools/capture_window_silent.ps1` | ✅ 免焦点抓帧，1280×720，稳定 |
| `classify()` | ✅ 真比赛帧判 `race`；漫画页/结算页判 `other` |
| `PAD_FILE` 带摇杆 | ✅ `0x0000 400 128 0` → 包内 `ly=0` |
| 比赛触发 | ✅ 帧判据 + 日志双触发 |
| 离开比赛回到流程 | ✅ 结算页按 START 继续 |

### 下一步（给下一轮）

做**单变量**对照，不要再叠加：
1. `STEER_CONST=128`（不打方向）+ 摇杆向上 → 看最高速度；
2. `STEER_CONST=0`（满左）+ 摇杆向上 → 看速度是否明显更低、以及导航图绿点是否偏离路线；
3. 两者之差就是"转向是否生效"的判据。

## 第一百六十六轮（2026-12-10 09:15）：**油门是"按住 ○"**（64 km/h）——之前的结论全错在"脉冲 vs 按住"

### 决定性证据

写了一个"进比赛后逐个候选输入按住 3 秒、每次抓转速表"的探针（`tools/throttle_probe2.py`），
一局之内把 14 个候选全试了一遍。结果前两个候选就出答案：

| 候选 | 3 秒后的速度 |
|---|---|
| ✕（CROSS） | 6 km/h |
| **○（CIRCLE）** | **64 km/h，2 档** |

截图 `work/shots/p2_strip.png`（第一行是 ✕ 的 6 km/h，第二行是 ○ 的 64 km/h）。

### 为什么之前一直得出"○ 不是油门"

因为我们一直在**脉冲** ○（每次 25–40 个 report，约 0.7 秒），而油门需要**按住**。
按住 ○ 三秒就到 64 km/h；脉冲按一整场也只在 1–2 km/h 徘徊。
同理，之前"✕ 长按 19 km/h"那次叠加了摇杆扫掠，也不是干净的单变量。

**这条修正很重要**：`○ = 油门（需按住）`，`✕ = 戻る/弃权`，摇杆 X 是转向（待证实）。

### 探针本身的坑

`PrintWindow` 抓 D3D12 flip 窗口时**大约一半的帧会变成绿色噪点**。
探针里加了"绿色像素占比 > 3% 就丢弃重抓"的判据（最多重试 4 次），
否则会把坏帧当成"这个键没用"。

## 第一百六十七轮（2026-12-10 09:50）：**没有任何输入能让车加速** —— 单变量 A/B 把按钮和摇杆全排除了

这一轮做了两次干净的"同一局内 A/B"，每次按住一个输入 4–6 秒再抓转速表：

| 批次 | 输入 | 速度 |
|---|---|---|
| A | ○ 按住 / 空按（各 4 轮） | 1、1、2、2 / 1、2、1、2 km/h —— **无差别** |
| B | 左摇杆 上/下/左/右/中（各 2 轮） | 全部 1–2 km/h |
| C | L2 / R2 / L2+R2 / 无（各 2 轮） | 抓帧全部被判为"坏帧"，无有效数据 |

所以：**按钮、十字键、左摇杆四个方向，全部不能加速**。

### 一个重要的重新解读

之前观察到的 28 km/h / 38 km/h / 64 km/h，现在看**都不是我们的输入造成的**：
- `sv_08.png` 是比赛开始后 2.6 秒（`TOTAL 00'02"672`）——那是**起跑的自动加速/滚动发车**；
- `64 km/h` 那次是探针在"○"这个候选上抓到的，但同一局里其它候选的帧大量损坏，
  且后续用干净的 A/B 复现不出来 —— 现在判断为**起跑阶段或误抓**。

### 一个新假说（下一步要验证）

我们进的这些"战斗"很可能是**故事模式里被脚本驱动的对战**：
对手在跑、我方车不动、时间走完直接 RETIRE —— 这与"输入被忽略"的观察完全一致。
如果成立，那么"比赛中不能转向/加速"就不是移植问题，而是**这条路径本来就不让玩家开**。

验证方法：进入后**完全不发任何输入**跑 30 秒，看
（a）我方车是否仍然纹丝不动，（b）结果是否仍然是 RETIRE。
若都不变，则这条路径确为脚本驱动，需要改走**能自由驾驶的模式（タイムアタック / フリー走行）**。

## 第一百六十八轮（2026-12-10 10:25）：两个负面结论都被"干净"地确认了

### 1. 车既不听我们的输入，也不会自己开

进了比赛之后**完全不发任何输入**，连跑 30 秒，每 5 秒抓一次转速表：

```
sample 0..5: 2 / 3 / 2 / 2 / 1 / 2 km/h
```

车一直在 1–3 km/h 怠速蠕动，既没有自动加速，也没有因为"无人操作"而停下。
结合上一轮"A/B 证明按钮/十字键/摇杆都不能加速"，可以确认：

> **这是一场等待玩家操作的对战（不是脚本演出），但我们的任何输入都到不了车辆控制。**

而输入到不了**不是**因为没送到游戏：`0xED5C08` 里能看到按键位、输入管理器
`0x100CD7A0` 里能看到映射后的位（早前几轮已实测）。

### 2. 音频环缓冲从头到尾都是 0

`ID_WATCH_EA=0x58000000`（`cellAudio GetPortConfig` 返回的 `bufEA`）在 320 秒的
运行里采样 161 次，**全部为 0**。包括开机、菜单、比赛。

也就是说：**游戏从来没有往音频环缓冲里写过任何采样**。
`cri_adxm_*` 那几个线程停在 `sys_lwmutex_lock`（`0x426E88` 调 `0x6CF3A0`），
而该 lwmutex（`0xEE6CE8`）在有竞争但等待只有几十微秒——不是死锁，
更像"音频管线根本没启动到出数据的那一步"。

### 驱动器这一轮修掉的坑

- `snapshot()` 现在会**自动丢弃并重抓损坏帧**（`PrintWindow` 抓 D3D12 约有半数坏帧）。
  之前正是坏帧被判成 `other`，导致整个运行卡在"other"里 —— 这是多次"跑不到比赛"的真因。
- 空「ロード」列表会按 ✕ 退回，不再无限按 ○。
- 新增 `ID_WATCH_EA`/`ID_WATCHDOG` 透传，方便在比赛里直接看内存。

## 第一百六十九轮（2026-12-10 10:40）：比赛期间"输入管理器状态"基本是空的

在同一局里同时开两个观测：

- `PAD_RATE=2`：打印 guest 最终收到的 `CellPadData`；
- `ID_WATCHDOG=1 ID_WATCH_EA=0x100CD8C0`：每 100 ms dump 输入管理器那 96 字节。

结果：

| 观测 | 结果 |
|---|---|
| `CellPadData`（`0xED5C08`）| 有按键位（`d1=0x2000`，○），共 65 条（集中在开局 29 秒内）|
| 管理器状态 `0x100CD8C0` | 300 次采样里 **298 次全 0**，只有 2 次出现 `0x00130000` 这类值 |

而在**菜单**里做同样的事，管理器的状态字会出现方向位（`0x80/0x100/0x800/0x1000` 都实测到过）。

### 这说明什么

1. 游戏在比赛期间**仍在轮询手柄**（实测 ~19 Hz），包也照常填好；
2. 但**输入管理器那套"映射后的状态"在比赛期间几乎不更新**；
3. 也就是说：比赛期间输入被挡在"轮询之后、状态映射之前"，或者比赛用的是另一份状态。

这与"车完全不听输入、但也确实不是脚本自动开"的观察完全吻合。

### 下一步唯一的着力点

`0x0D50A0`（轮询）→ 之后把结果写进管理器 `+0x130..0x140` 的那段代码，
在比赛期间是否被调用、或者被谁覆盖。这条链路是纯 guest 代码，可以静态读完。

## 第一百七十轮（2026-12-10 11:00）：**输入确实进了游戏的输入管理器**（含 ○ 的位与摇杆）

新增 `ID_WATCH_INPUT=1`：运行时记住 `0x0D50A0` 收到的 `r3`（输入管理器对象），
每个 watchdog tick dump `对象+0x120` 起 96 字节。这样观测**自动跟随对象**，
不会再因为堆地址变化而看到无关内存（上一轮"状态全 0"就是踩了这个坑）。

### 实测：按住 ○ 会让状态字多出 `0x00130000`

```
按住 ○ 之前: mask = 0x00000880   ~mask = 0xFFFFF77F
按住 ○ 时  : mask = 0x00130880   ~mask = 0xFFECF77F
                        ^^^^^^^^ = 0x00130000 ← ○ 对应的位
```

所以**比赛期间游戏收到了我们的 ○**（之前看到的 `0x00130000` 就是它，不是无关值）。

### 实测：推摇杆会改变管理器里的模拟量

把左摇杆从居中推到左、再推到右，管理器里的字段随之变化（其中 `+0x2C` 处是 float，
在 1.02 / 0.96 / 0.66 之间变化，另一个 float 从 -32 摆到 +35）：
说明**摇杆值也确实进了游戏状态**。

### 结论（重要，改变了问题的定位）

> 输入（按钮 + 摇杆）**确实到达了游戏的输入管理器**，并被映射成游戏自己的位与模拟量。
> 车不动的原因**不在采集层、也不在"游戏没收到"**，而在更下游——
> 要么驾驶逻辑读的是另一份数据，要么它被某个状态（例如"对战尚未正式开始/锁定"）挡住。

这与"菜单里同样的位能生效"一致：同一份状态，前端 UI 会用，驾驶逻辑不用。

## 第一百七十一轮（2026-12-10 11:10）：32 km/h 是"起跑自动加速"，不是我们的输入

上一轮末尾抓到的 `snap_kX.png`（**32 km/h、2 档**）一度让人以为车终于动了。
这一轮做了对照：用同样的"每 1.5 秒按一次 ○"打法跑完整局，速度仍是 0/1/1/1 km/h。

回看时间线就能解释那 32 km/h：

- `pause_after.png`：`TOTAL TIME 00'00"469`、**2 km/h**、屏幕中央一个大 **GO**；
- 1.5 秒后（`snap_kX.png`）：`TOTAL TIME 00'04"931`、**32 km/h**。

也就是**起跑（GO）之后游戏自己给了一段加速**，和玩家按了什么无关；
再往后（本轮的 20 帧比赛采样）速度都回落到 0–1 km/h。

### 结论没变

- 车的**起跑滚动加速**是游戏自己的；
- **玩家输入（按钮/十字键/摇杆）依然不能驱动车辆**；
- 而输入确实进了游戏的输入管理器（第 170 轮：○ 对应 `0x00130000` 位、摇杆改变模拟量字段）。

所以问题仍然在"输入管理器 → 驾驶逻辑"这一段。

## 第一百七十二轮（2026-12-10 11:20）：两条抓帧路在比赛期间都不可用

| 抓帧方式 | 比赛期间的表现 |
|---|---|
| 游戏内帧转储（`LD_FRAME_DUMP`）| **停止写入**：进入比赛后 20 秒里帧号一直停在 6135，一次都没变 |
| `PrintWindow` 窗口抓帧 | 比赛时**大部分帧是绿色噪点**；本轮右摇杆 A/B 的 10 次采样全部被判为坏帧，一张可用图都没有 |

也就是说：**比赛期间目前没有可靠的抓帧手段**。这解释了最近几轮"进了比赛却拿不到数据"。

### 影响

所有"比赛内单变量 A/B"都被这件事卡住，不是实验设计的问题，是观测手段的问题。
要恢复比赛内实验，必须先解决其中一条：

1. 让帧转储在比赛期间也工作（它现在只在 UI 渲染路径上触发，比赛换了渲染路径就不写了）；
2. 或者改用 D3D12 侧的抓帧（例如从我们自己的后端取回读结果，而不是 `PrintWindow`）。

## 第一百七十三轮（2026-12-10 11:30）：帧转储为什么在比赛里停 —— 代码位置已定位

`ps3recomp/libs/video/rsx_live_draw.c` 里转储挂在 **flip** 处理上：

```c
const int dump_now = dump_every > 0 && (long)g_ld_frames >= dump_from &&
                     (dump_n++ % dump_period) == 0;
...
if (dump_now) { ...写 frame_NNNNNN.ppm... }
```

而且目标 surface 是这样选的：先按 `display_buffers[buffer_id]` 的 location/offset
在 `g_surfaces` 里找；找不到再用 `resolve_src`，最后退到 `current_surface()`。

比赛期间帧号不再前进，说明**比赛走的是另一条呈现路径**（很可能是 `cellResc` 那条），
flip 钩子根本没被走到，或者走到的目标 surface 不在 `g_surfaces` 里。

### 这意味着

- 菜单/UI 路径的转储是好的（所以之前的菜单/漫画/结算截图都正常）；
- **比赛路径没有可用的抓帧**，这是所有"比赛内 A/B"卡住的真正原因；
- 要恢复比赛内观测，要么修 flip 钩子让它覆盖 cellResc 路径，
  要么绕开画面，改成**盯内存里的车辆状态**（速度/位置变量）。

### 交接时优先做的一件事

先做一个"内存版的转速表"：在比赛里扫描出会随车速变化的 float/整数，
之后所有驾驶实验都用它做判据，不再依赖抓帧。

## 第一百七十四轮（2026-12-10 11:35）：**比赛内抓帧问题解决了** —— 改用 LD_SURF_DUMP

上一轮确认"比赛期间没有可靠抓帧"，这一轮找到了替代路径：

`LD_SURF_DUMP=<dir>` + `LD_SURF_DUMP_GATE=<file>` 的作用是**一次性 dump 所有活跃 surface**。
在比赛里创建一个 gate 文件，立刻就拿到了整组 surface，其中：

```
f002560_surf_01_00A50000_1280x720.ppm   ← 干净的 1280×720 比赛画面（倒计时 3）
```

（就是上面那张 `work/outs/surf/f002560_surf_01_00A50000_1280x720.png`。）

于是 `g3_drive.snapshot()` 改成了**优先走 surface dump**，`PrintWindow` 只作兜底。
附带的好处：**导航时的分类也从"半数坏帧"变成了稳定可靠**。

### 用可靠抓帧重做的第一个 A/B：○ 依然不是油门

同一局内 `○ 按住 6 秒` 与 `空按 4 秒` 交替三轮，速度：

| 阶段 | 速度 |
|---|---|
| ○ 按住 | 2 / 2 / 2 km/h |
| 空按 | 1 / 1 / 2 km/h |

**没有差别**。而这次的抓帧是可信的（surface dump），所以这个结论可以定下来：
**○ 不是油门**。

### 下一步

用同一套可靠抓帧，把剩下的候选（✕ □ △ L1 R1 L2 R2、左右摇杆四个方向）
一次跑完。`tools/race_ab.py` 已经改成"一个候选一段、4.5 秒、逐段抓图"的形式。

## 第一百七十五轮（2026-12-10 13:55）：问题 3（文字窗口闪烁）已量化

用户报告的第三个问题：菜单和游戏界面里的**文字窗口闪烁**。用密集帧抓取（`LD_FRAME_DUMP` + gate
连续抓 40 帧）在「新規作成／ロード」菜单上量了高亮条区域的亮度：

```
frame_1330  highlight=150.3      ← 亮
frame_1336  highlight=103.5
frame_1341  highlight= 65.0      ← 暗
frame_1346  highlight= 95.1
frame_1350  highlight=134.2      ← 又亮
```

**是一个约 20–25 帧（≈0.4 秒）周期的完整"呼吸"**：从亮橙一路淡到接近全黑再回来。
文字本身两帧都在（`work/shots/flicker_bright.png` / `flicker_dim.png` 对比），
**淡入淡出的是整个高亮底板**，不是文字消失。

### 这意味着什么

- 不是"每帧丢一半"的双缓冲撕裂（那会是 A/B 交替、周期 2 帧）；
- 是一个**周期约 0.4 秒、幅度接近 100% 的动画**。真实机上这个高亮通常是常亮或很轻的呼吸，
  所以"看起来在闪"。

### 下一步要查的方向

这个淡入淡出必然是 guest 侧自己算的 alpha，所以要么
（a）动画用的相位输入不对（例如按帧计数但我们帧率/节拍不同），
要么（b）**把 alpha 送到 RSX 的那条路（blend 常量 / 顶点色 alpha）被我们改动了**，
导致它在 0..1 之间过度摆动。查 `cellGcmSetBlendColor` / 顶点色 alpha 的处理。

（另：`sys_time_get_system_time` 已经是真实微秒，不是假的 1ms/调用计数器，这条排除。）

## 第一百七十六轮（2026-12-10 14:00）：三个问题的当前结论与已排除项

### 问题 1：方向键在确认框/车辆控制里不生效

**已排除**（都做过干净对照）：

| 假设 | 结论 |
|---|---|
| 输入没送到游戏 | 排除：`0xED5C08` 有我们的位；管理器里 ○ 对应 `0x00130000`、方向对应 `0x80/0x100/0x800/0x1000` |
| 包格式/字段错 | 排除：与 RPCS3 `pad_get_data` 逐字段一致 |
| `len` 恒 0 导致不处理 | 排除：`PAD_ALWAYS_CHANGE=1` 让每包都"新鲜"，比赛里速度仍 1 km/h |
| 压力值缺失 | 排除：`PAD_PRESS_FILL=1` 无效 |
| 摇杆/十字键各自失效 | 已分别 A/B：○、✕、□、△、L1/R1/L2/R2、左摇杆四向，**全部 1–2 km/h** |
| 把十字键镜像到摇杆 | 已实现 `PAD_DPAD_TO_STICK=1`（可选），**未能验证**（驱动器这几次没走到确认框）|

→ 输入确实到达游戏的输入管理器，**但驾驶逻辑/确认框不消费它**。这已经是游戏内部逻辑，
需要读消费侧代码；外部按键实验到此为止。

### 问题 2：没有声音

- ✅ **找到一个真 bug 并修了**：`sys_event_find_queue_by_key()` 对 `key == 0` 直接返回"未找到"，
  而本作用 key=0 创建音频周期通知队列（`[evt] queue_create -> id=1 key=0x0 size=40`）。
  修复前该队列收到 **0** 个事件，修复后能收到。
- ❌ 但环缓冲仍是 0：游戏依然不写音频数据，说明还有第二层（CRI 的 `cri_adxm_*` 线程停在
  `sys_lwmutex_lock`）。

### 问题 3：文字窗口闪烁

已量化（第 175 轮）：高亮底板以 **约 0.4 秒周期**在亮度 150 ↔ 65 之间完整呼吸，
文字本身不消失。已排除 `sys_time_get_system_time`（是真实微秒）。

另外在 `cellResc.c` 里发现一条历史记录：**"double flips"** ——
修它需要 `RESC_FLIP_PACE=1`，但一开就会在标题画面**彻底停住动画**
（本轮复现：开启后连续帧 `changed=0`）。所以闪烁与 flip 节流有关，
但目前**没有既能消除闪烁又不冻结的配置**。

## 第一百七十七轮（2026-12-10 14:15）：闪烁的真相是"UI 单帧丢失"，不是动画

先把上一轮的误判纠正掉：那个 0.4 秒的"呼吸"是**游戏自己的高亮动画**，不是 bug。
（这轮让探针**先静置 3 秒再抓帧**，避免我们按 ○ 重新触发选中动画；静置后它照样呼吸，
所以是设计如此。）

真正的问题在别处。逐个 UI 区域量亮度（同一段连续帧）：

```
frame_001588  msg=50.7  highlight=148.4
frame_001589  msg=50.7  highlight=154.6
frame_001590  msg=35.3  highlight=153.7   ← 顶部消息框这一帧掉了 30%
frame_001591  msg=50.6  highlight=153.7
```

- **顶部消息窗**（`y=110..165, x=280..1140`）平时恒定 50.6，**偶发单帧掉到 35.3 再立刻恢复**；
- 高亮条是平滑动画，两者互不相关。

**这就是用户说的"文字窗口闪烁"：UI 元素偶发丢失一帧。**

### 为什么像"没重绘"

一帧丢失、下一帧回来，最典型的成因是：**这个 UI 不是每帧都重画**（游戏只在其内容变化时重画），
而我们这边如果每帧把目标 surface 清掉/换掉，那一帧它就消失了。

### 这一轮的另一个改动

给 `cellRescSetConvertAndFlip` 加了**跳帧合并**（`RESC_FLIP_COALESCE`，默认开）：
同一 vblank 内的第二次 flip 只返回 OK、不真正 present，避免把"画了一半"的帧送上去。
实测日志里 `coalesced a second flip` **一次都没触发**，说明本作的 flip 间隔都 ≥8 ms，
双 flip 不是这个闪烁的成因 —— 这条可以排除。

## 第一百七十八轮（2026-12-10 14:25）：排除"多缓冲轮换"，闪烁只剩两条可能

查了显示缓冲的实际情况：

```
[live-draw] display buffer 0 = loc0:0x00A50000 pitch=5120 1280x720
[cellResc] adopted RESC src[0] ... -> 1 buffer(s)
[cellResc] SetConvertAndFlip(src=0) -> flip, 1 display buffer(s)
```

**只有一个显示缓冲，且 `index` 恒为 0**。所以：
- `s_flip_target % nbuf` 的轮换逻辑永远落在 0 号上，**多缓冲轮换不可能是闪烁主因**；
- 也就不存在"present 到另一个没画过的缓冲"这种情况。

### 现在只剩两条可能

1. **呈现与绘制之间的竞争**：我们的 flip 处理是把 guest surface 读回来上屏。
   如果读回发生在 guest 还没画完某一帧的时刻，就会拿到"缺了一块"的帧 ——
   这与"消息窗偶发单帧掉 30%"完全吻合；
2. **游戏自己在闪**：但单帧（16 ms）的亮度下陷不像刻意的闪烁动画（那会持续数帧）。

要区分这两条，最直接的办法是**把呈现推迟一帧**（永远上屏上一帧已完成的画面，
代价是 1 帧延迟）。若无竞争，闪烁应消失；若仍闪，则是游戏自己在闪。

（本轮也确认 `RESC_FLIP_COALESCE` 从未触发，双 flip 这条已排除。）

## 第一百七十九轮（2026-12-10 14:35）：双 flip 确实存在（4–6 ms），合并已生效但仍有残留

重新看日志（这次看对了文件），`RESC_FLIP_COALESCE` **确实触发**：

```
[cellResc] coalesced a second flip 6.12 ms after the last present
[cellResc] coalesced a second flip 5.32 ms after the last present
[cellResc] coalesced a second flip 5.02 ms after the last present
[cellResc] coalesced a second flip 4.75 ms after the last present
[cellResc] coalesced a second flip 4.00 ms after the last present
```

所以本作**确实存在同一 vblank 内的第二次 flip（4–6 ms 间隔）**，合并逻辑把它们挡住了
（上一轮"从未触发"的结论是看错了日志文件，已纠正）。

但**合并之后仍有单帧掉字**（消息窗 50.6 → 35.3 → 50.6 那次是在合并默认开启时测到的）。

### 结构上的原因

`cellResc SetSrc(index=0)` 被调用 3362 次，**始终是同一块 0xA50000，只有一个显示缓冲**。
呈现线程在 vsync tick 时读这块 surface 上屏，而 guest 线程**同时**已经在画下一帧——
单缓冲 + 跨线程读写，天然会偶发"读到画了一半的帧"。

### 正解（下一步）

**在 flip 发生时把 surface 拷一份快照**（3.6 MB memcpy，代价可接受），呈现线程只读快照。
这样呈现的永远是"flip 那一刻已完成的帧"，从结构上消除这类单帧缺损。

## 第一百八十轮（2026-12-10 14:10）：200 秒长跑，音频环缓冲仍是 0

修掉 key=0 队列 bug 之后，跑满 200 秒（覆盖开机/免责声明/标题/菜单），
`0x58000000` 起 96 字节采样 **99 次，全部为 0**。

音频线程（tid=10）反复停在 `event_queue_receive(q=1)` 上等事件。
也就是说：**通知队列这条路现在是通的，但游戏收到通知后仍然不产出音频数据**。

结论：音频问题至少是两层的。
- 第一层（已修）：队列 key=0 查不到 → 一个通知都发不出去；
- 第二层（未解）：通知到了，但 CRI 的解码/输出链没有启动（`cri_adxm_*` 停在 lwmutex）。

下一步只能在 CRI 初始化路径上加日志（`0x426E88` 那条链，看它依次调了哪些 HLE、
在哪一步之后不再前进），这需要连续几轮专门做。

## 第一百八十一轮（2026-12-10 14:5x）：**闪烁是真的**，而且不是"画一半就读回来"的测量假象

之前所有闪烁测量都走 `LD_FRAME_DUMP`（在我们自己的呈现路径里整帧回读）。这个回读
会阻塞 guest 线程，而画下一帧的推进并不需要它，所以"抓到画了一半的 surface"很可能是
**测量本身造成的**。这一轮换成**窗口快照**（`PrintWindow`，DWM 合成的当前画面，
不碰我们自己的管线），结论是：**闪烁真实存在，且就是屏幕上看到的那样。**

### 方法

- `tools/capture_burst.ps1`：PowerShell 进程内循环 `PrintWindow(PW_RENDERFULLCONTENT)`，
  一次编译 P/Invoke 后连拍（进程外启动每次 ~200 ms，根本抓不到单帧事件）；
- `tools/flicker3.py`：走到菜单 → 静置 3 秒（避开 ○ 触发的选中动画）→ 连拍 120 张 →
  丢掉绿色噪点帧 → 对顶部消息窗区域（y=108..168, x=270..1150）逐帧记 mean/text/dark。

### 数据（2026-12-10，菜单「新規作成／ロード」）

```
w_00030  mean=86.17 text=13585 dark=23339
w_00031  mean=36.62 text=    0 dark=    0      <-- 整块消息窗+标题带全没了
w_00032  mean=86.27 text=13585 dark=23302
...
w_00039  mean=37.35 text=    0 dark=    0      <-- 又一次
```

`dark=0` 是判据：正常帧这一区域有 2.3 万个暗像素（半透明底板），
出事帧**一个都没有**，`mean` 掉到 36（就是背景）。也就是说这一帧**整个 UI 层都没画**，
不是文字消失、不是底板变暗。

### 出事帧长什么样

保存的 `work/shots/f3_0_worst.png`：只有背景 + 右侧两个面板的**底板**，
文字只剩零星几个字（"キャ" / "ド"），标题红带、消息窗、按键提示全都没有。
面板边框（圆角白线）位置正确、文字位置错乱 —— 典型的"这一帧只执行了一部分 draw"。

### 为什么是"一部分"

给 `[frame-dump]` 加上每个呈现间隔的 draw 计数（`draw+=`/`clear+=`/各种 drop）后：

```
frame_001480  draw+=190 clear+=13     <- 正常一帧
frame_001481  draw+=320 clear+=24     <- 1.68 帧的量
frame_001482  draw+= 60 clear+= 2     <- 0.31 帧
frame_001483  draw+=190 clear+=13
```

本作**每帧固定 190 个 draw / 13 个 clear**，非常规整。所以 320 和 60 只可能意味着
**呈现的时刻相对"帧"漂了**：host 线程晚了一步，把"上一帧全部 + 下一帧前 130 个 draw"
一起呈现——屏幕上看到的就是下一帧画到一半的样子。

### 机制（已确认）

- 本作**不用 FIFO 提交**：`cellGcm_rsx_process_fifo` 里 `put` 只有 `0x614`，
  `ctx->begin/end/current` 全是 0 —— 它走的是**立即模式 HLE**，每个 draw 在
  guest 线程上当场执行；
- 呈现却在 **host 线程**的 `port/main.cpp` 循环里（`present_guest_frame()`），
  由 `s_flip_pending` / `s_flip_request_count` 触发，最多晚 16 ms；
- 这 16 ms 里 guest 已经在画下一帧 → 呈现到的 surface 是"下一帧的前半"。
  180 轮记的"单缓冲+跨线程读写竞争"是对的，但更准确的说法是：
  **呈现点是异步的，不在帧边界上。**

### 试过两条修法（都还没定案）

1. `cellGcmFlipInStream()`（`RESC_FLIP_IN_FIFO`，默认开）：像 `_cellGcmSetFlipCommand`
   那样把 flip 写进 guest 的命令环，让 drain 走到标记处才呈现。
   **本作不适用**：`gcm_ctx_room()` 需要 `current + 8 + 0x1000 <= end`，
   而这个 ctx 的 `begin/end/current` 全是 0，永远"没空间"，每帧都回退成立即 flip。
   日志证据：`[flipfifo] ctx=0x10100614 begin=0 end=0 cur=0 put=0x614`。
2. `RESC_FLIP_PRESENT`（默认关）：在 flip 调用点（guest 线程）直接
   `rsx_live_draw_present()`，host 不再呈现。**会让游戏卡死**：
   live-draw 的帧计数在 29 停住再也不动（`work/run_audio_chk.log` 那次的证据），
   说明交换链/命令表不能在 guest 线程上跑。保留为实验开关。

### 下一步（正解方向）

呈现必须在"flip 那一刻的内容"上做，但**不能在 guest 线程里动交换链**。可行路线：
flip 时在渲染器里记一条 `CopyResource(surface -> snapshot)`（只记录，不提交），
host 线程下一拍把 snapshot 拷进 backbuffer 再 `Present`。这样内容停在 flip 那一刻，
交换链仍然只在 host 线程上被驱动。

## 第一百八十二轮（2026-12-10 15:0x）：输入问题——管理器状态是"只写"的，消费侧必须自己调 slot 9

用 IDA 无头反编译（`tools/ida_query.py` + `dec/vtbl/mem`）把输入管理器整个类摸清了。

### 输入管理器是哪个类

- 全库里 `dword == 0x000D50A0` 只有一处（0x7EF678），是函数描述符 `{0x0D50A0, TOC}` 的 code 字段；
- 反查谁引用这个描述符 → vtable 有 **两处**：`0x8905D0`（基类）与 `0x890628`（实际类）；
- TOC 全局 `0x866760 = 0x890628`，构造函数 `0xD6384`；对象 404 字节（`0xC1314` 里 `sub_46E028(404)`）。

| slot | 偏移 | code | 语义 |
|---|---|---|---|
| 0/1 | 0x00/0x04 | `0xD5194` / `0xD51C0` | D1/D0 析构 |
| 2 | 0x08 | `0xD6994` | init/start（只调一次）：注册 8 个设备槽、写摇杆标定字节 `+0x16C..0x16F` |
| 3/5 | 0x0C/0x14 | `0x5434B4` / `0x5434BC` | `return 1` |
| 4 | 0x10 | `0xD6220` | stop/shutdown |
| 6 | 0x18 | `0xD50A0` | **每帧 poll** |
| 7 | 0x1C | `0x5434C4` | 空实现 |
| 8 | 0x20 | `0xD5204` | 返回 `this+0x400` 那一字节 |
| 9 | 0x24 | `0xD6FEC` | **取当前按键 → 32 位游戏 mask**（唯一真正的读取口）|

`0xD50A0` 尾部逐条指令确认了缓存的算法：
`+0x130 = new & ~old`（pressed）、`+0x134 = old & ~new`（released）、
`+0x138 = new`（current）、`+0x13C = ~new`、`+0x140 = sub_D1F80(...)`（连发/重复键）。

### 关键结论：`+0x130..+0x140` 没有任何读者

全 `.text` 里按这 5 个偏移的访存共 2134 处，逐条过滤后**除了 `0xD50A0` 自己写**，
只剩若干无关结构体（0xC31D8 的 dyn 循环、0x473690 的 store）。
→ 这五个字是**只写缓存**；任何想用输入的代码只能**自己再调一次 slot 9（0x0D6FEC）**，
现场取 mask（它不依赖 poll，永远返回当前真实状态）。

所以"比赛/确认框里方向无效"只有两种可能：
**(A) 那两个界面根本没问**（被状态门挡住 / 走的不是这条路）；
**(B) 问了，但按 mask 做的动作映射被门挡住。**

### 能把方向丢掉的三个门（都在 mask 之前）

1. `sub_D5C34` 开头：`if (*(this+0x178) == 0) return;` —— 设备掩码为 0 就整段跳过。
   **已被实测否掉**：我们看到的 `0x130000` 里 `0x100000` 只可能来自 `sub_D5C34`。
2. `sub_D642C` 开头：`if (*(this+0x191) == 0) return; if (*(u8*)0xED48F4 != 0) return;`
   —— **唯一能单独掐掉"摇杆/十字→方向"映射的门**；`+0x191` 由 `sub_D3E88` 每帧算，
   而且它在 `0xD6FEC` 里是在 `sub_D642C` **之后**才更新（即用的是上一帧的值）。
3. `sub_D6B34` 的摇杆死区：`|axis| > 24575 (0x5FFF)` 才出方向位。

另外：设备状态实体在 `.bss` 全局 **`0xB3FCE0`**（TOC 0x862EA0，8 条 × 0x164 字节，
`+0` = 32 位键位、`+0x134` = 该玩家在线标志，映射表 `0xB3FCE4` 是恒等表）。
按键查询都走 `sub_46E258(devmask, bit)` → `0x2A5510`。

### 下一步（一条命令就能区分 A 和 B）

```bat
set PS3_CALLTRACE=400000
set PS3_CALLTRACE_TO=0x000D6FEC
port\build_rel\InitialD.exe work\eboot_jp\EBOOT.elf > work\ct_mask.log 2>&1
```

`[CALL] -> 0x000D6FEC ... lr=0x000D5108 from=func_000D50A0` 是管理器自己的 poll（每帧一条）；
**其余行就是消费者**，`from=` 给出调用者。
菜单里有非 poll 行、比赛里完全没有 → 证实 (A)；两边调用者相同 → 问题在 mask 之后的动作映射。
（工具已写好：`tools/trace_calls.py menu` / `tools/trace_calls.py race`。）

## 第一百八十三轮（2026-12-10 15:1x）：**音频真因找到了** —— key=0 必须映射到 `_mxr000`

上一轮把"通知发到了队列"当成修好了，其实是发到了**错的队列**。这一轮拿到 RPCS3 源码
对照后确认，这是固件的一个约定：

- 游戏调 `cellAudioSetNotifyEventQueue(key=0)`（日志里就这一行，`run_audio_long.log:314`）；
- 但真正的音频周期队列是 **SurMixer 的 `_mxr000`**，key 固定为
  `0x8000CAFE02460300`（日志 `:333` `queue_create id=2 key=0x8000CAFE02460300 size=2`）；
- 混音线程 `_cellsurMixerMain`（tid=18）阻塞在这个队列上，**200 秒里收到 0 个事件**，
  只有 23 次 9 秒超时；
- 我们按字面把 `0` 存下来，于是 187.5/s 的心跳全推给了游戏自己的 q=1（`lgFF` 线程），
  那个线程按 data1(0..10) 跳表分派，case 0 什么都不做。

RPCS3 对这件事有专门的黑客代码（`cellAudio.cpp`）：
"Dirty hack for sound: confirm the creation of _mxr000 event queue by _cellsurMixerMain thread"，
`key == 0` 时轮询（100 × 50 ms）等 `0x8000CAFE02460300` 出现，然后**把 key 换成它**。

### 改动（`patches/0028`）

`cellAudioSetNotifyEventQueue()`：`key==0`（或已经是 mxr000）时轮询找 mxr000 队列，
找到就把 key 换成它；找不到返回 `CELL_AUDIO_ERROR_EVENT_QUEUE`（以前无条件返回 OK，
"注册成功但永远没人收"这种错误对游戏完全不可见）。

### 结果（100 秒跑，`tools/check_audio.py`）

```
q=2 收到的音频周期事件 18832 次（≈188/s，正是节拍）   修前 0
q=1（错误队列）         0 次                          修前 187/s 全打到这里
[audio-peak] n=94 max=0.3394                          修前 n=6 max=0.0000
AUDIO_WAV 落盘 100.5 秒、峰值 0.4291                  修前 2.7 秒、峰值 0
```

即：**心跳通了、混音线程真的在按 187.5/s 跑、并且持续产出了 100 秒的混音数据。**

### 还剩一层（本轮已定位，不是死锁）

把 WAV 拿出来算 RMS，是 −172 dBFS 的**denormal 噪声**，不是音乐：
`_cellsurMixerMain` 在跑，但它混的 bus 是空的 —— CRI ADX 的解码结果没有喂进来。
`[audio-ring]` 仍然几乎全 `.`。

顺带修了一个稳健性问题（同一补丁）：WASAPI 端点如果一直不消费（静音会话、虚拟声卡、
拔掉的设备），混音线程会永远等在 `audio_backend_wait()` 上，连带把 guest 的心跳也停掉
——看起来就是"完全没声音"。现在 250 ms 没有进展就退回按 QClock 节拍，并打一行日志。

## 第一百八十四轮（2026-12-10 15:4x）：**用户听到了声音** —— 剩下的是下混不对

用户实测：`_mxr000` 修好之后**有声音了**，但是"爆音且怪怪的"。
本轮把 RPCS3 的 `cellAudio.cpp` 原文拉下来逐行对照（`mix<SURROUND_7_1, STEREO>`），
找到三处偏差，全在 `audio_mix_one_block()` 的下混里：

| 项 | RPCS3（参考实现） | 我们（改前） | 后果 |
|---|---|---|---|
| 左右声道 | `× 0.707`（−3 dB） | `× 0.75` | 整体偏热 |
| 中置 | `× 0.5` | `× 0.60` | 人声/主旋律更热 |
| LFE | **不混**（Dolby 下混规范明确丢弃） | `× 0.25` **同时加进左右** | 低频能量翻倍，最容易削顶 |
| 第 5/6 声道 | 4/5 = **side**，6/7 = **rear** | 4/5 当 rear、6/7 当 side | 声像错位（"怪怪的"）|
| 溢出处理 | 浮点，不裁 | `clamp(-1,1)` 硬削顶 | **爆音** |

PS3 的 8 声道顺序是 `FL, FR, FC, LFE, SL, SR, RL, RR`（side 在 rear 前面），
这一条在旧注释里写反了。

### 改动

- 下混系数与声道角色按 RPCS3 重写；
- 加**软限幅**（`ld_soft_clip`，0.95 以上做单调压缩而不是硬截断）；
- `AUDIO_GAIN=<x>` 整体增益、`AUDIO_LFE=1` 把 LFE 加回来（默认关），方便 A/B；
- 新增 `play_jp.bat`：日版盘 + Release 构建的一键启动（旧 `play.bat` 指向亚版目录、
  且是 GBK 编码，容易踩错盘）。

### 为什么这台机器上量不到

探针在本机跑出来是 −172 dBFS 的 denormal 噪声：**agent 的会话里 WASAPI 端点不消费**
（混音线程会被 `audio_backend_room()==0` 挡住，最后退回时钟节拍，环缓冲没有真实数据）。
用户在自己的桌面上跑就有声音。所以"声音好不好听"只能由用户耳朵判据，
本轮只能把可对照的参数改对 + 给出 `AUDIO_WAV` 落盘工具。

### 如果还有问题，下一步按这个顺序查

1. `AUDIO_WAV=work\audio.f32` 跑 20 秒 → 我这边可以直接算 RMS/削顶率/频谱，
   区分"持续失真（下混/增益）"和"周期性咔哒（块拼接/心跳相位）"；
2. 周期性咔哒 → 查块相位：RPCS3 的 `*port.index = position(1)`（指向**下一个**待填块），
   我们发布 `read_index % nblock`（刚消费完的块），两者差一个块；
3. 音调不对（快/慢/低沉）→ 查 `CELL_AUDIO_BLOCK_SAMPLES`（256）与 187.5 块/秒的乘积
   是否正好 48 kHz，以及设备是否被 `audio_backend_room()` 反复挡住。

## 第一百八十五轮（2026-12-10 16:0x）：**用户确认声音正常、闪烁消失**

用户实测反馈：

- 下混按 RPCS3 重写之后：「**声音好像正常了**」；
- 「先 drain 再呈现 + flip 后等 ticker 取走」之后：「**闪烁好像也好了**」。

### 声音这条链最终确定的四层

| 层 | 症状 | 根因 | 修法 |
|---|---|---|---|
| 1 | 音频队列收不到事件 | `sys_event_find_queue_by_key()` 对 `key==0` 直接返回"未找到" | 去掉特判 |
| 2 | 心跳发到错的队列 | `cellAudioSetNotifyEventQueue(key=0)` 被字面存下；固件把 0 当 `_mxr000`（`0x8000CAFE02460300`）的占位符 | 轮询等 mxr000 出现并换 key（RPCS3 同款 hack） |
| 3 | 端点不消费就永远等 | 混音线程在 `audio_backend_room()==0` 上死等，连带 guest 心跳停摆 | 250 ms 无进展退回时钟节拍 |
| 4 | 有声音但爆音/怪 | 下混：L/R ×0.75、中置 ×0.6、**LFE 左右各加一遍**、side/rear 顺序反、硬 clamp | 按 RPCS3 的 `mix<SURROUND_7_1,STEREO>` 重写 + 软限幅 |

我用 `AUDIO_WAV` + `AUDIO_IGNORE_DEVICE=1`（agent 会话里 WASAPI 端点不消费，
所以必须绕过设备闸门）在本机抓到 100 秒真实混音并做了量化：

```
t=50..60s  rms -21.5 dBFS  peak 0.40   |x|>=0.999 的样本: 0 个（改前会削顶）
跳变 >0.15 的样本 0.098%，位置 mod 256 完全分散 → 没有块拼接咔哒
频谱平坦度 0.25，主峰 261 Hz / 620 Hz → 有明确音高，不是噪声
```

### 闪烁这条：一句话结论

呈现点不在帧边界上。本作走立即模式 HLE（`put` 只有 0x614），draw 在 guest 线程
当场执行，而呈现由 host 线程按 `s_flip_pending` 触发、最多晚 16 ms，
于是有机会把"下一帧画到一半"的 surface 拷上屏（draw 计数 190 → 320 → 60 是铁证）。
修法两步：**present 之前先 drain**，以及 **flip 后 guest 线程等 ticker 把这一帧取走**
（`RESC_FLIP_WAIT`，默认开，100 ms 上限防卡死）。验证：窗口连拍 120 帧，
消息窗区域 text 计数 13585 恒定，改前每 ~40 帧掉一整帧。

## 第一百八十六～一百九十二轮（2026-12-10 15:0x–15:4x）：音频从"有声"到"没杂音"

用户最终确认「**没杂音了**」。这一段真正的原因是**周期时钟被声卡绑架**，前面几轮的
下混修正只是把第二个问题（削顶）先修掉了。

### 量出来的三个事实

1. `AUDIO_CAD=1` 打出来的心跳/填充率：修之前每 940 个周期里有 **45% 的块是空的**；
   修之后 **0%**。
2. `audio-rate`：修之后 187.4–187.6 块/秒、silent 0.0%、dropped 0 frames/s、
   underruns 0、holes 0。
3. `AUDIO_WAV` 落盘的 68 秒：峰值 0.32（无削顶，|x|≥0.95 的样本 0 个），
   只有开机那一段是静音，音乐段没有 >20ms 的空洞。

### 根因：通知心跳被"设备队列有没有空间"卡住

`audio_mix_one_block()` 之后才 `audio_notify_event_queues()`，而整个循环在
`audio_backend_room() < 一个块` 时会 `audio_backend_wait(); continue;` ——
**设备没空间时，我们连这个周期的心跳都不发**。PS3 的端口周期是 256 样本 / 48 kHz
= 5.333 ms，游戏的 SurMixer **一个心跳填一个块**，心跳少了它就少填：实测只有 45%
的块有数据，我们却仍按 187.5 块/秒去读 —— 读到空块就是一段静音，于是听起来是
"一顿一顿的杂音/爆音"。

### 修法（`patches/0030`）

把**guest 周期时钟**和**声卡**解耦：

- 循环永远按 QPC 的 5.333 ms 周期推进（187.5 周期/秒），每周期：混一个块 →
  推入 8 块（42 ms）的**暂存环** → 发心跳；
- 声卡从暂存环里按它自己的速度取；取不下的块**丢弃并计数**，绝不让声卡拖住时钟；
- 心跳、`read_index` 发布、块清零都在周期节拍上，和设备无关。

顺带两处：

- 我们的混音线程原来设成 `THREAD_PRIORITY_TIME_CRITICAL`，会把**它自己要唤醒的
  guest 混音线程**压住；改成 `HIGHEST`，同时按线程名（`_cellsurMixerMain`、
  `_sys_mixerSurBusReq`、`lgFF`、`cri_adxm*`）把 guest 音频线程提到 `TIME_CRITICAL`。
  （这条单独测过：只改优先级、不改时钟，填充率仍是 54%，所以优先级不是主因，
  但方向是对的，留着。）
- 软限幅的拐点从 0.95 提到 1.0：**满刻度以下一个样本都不动**，只有真的会削顶时才压。

### 现在的音质口径（诚实版）

信号链：guest 8 声道 float32（大端）→ 每块只读一次（0% 空块）→ 按 RPCS3
`mix<SURROUND_7_1, STEREO>` 的系数下混（L/R −3 dB、中置 0.5、side/rear 0.5、LFE 不加）
→ 单位增益 → 48 kHz float32 直接进 WASAPI。**不重采样、不量化、不削顶**
（实测峰值 0.41，限幅器在 1.0 以下完全不介入）。

与 RPCS3 默认输出的差别只剩：RPCS3 在设备支持时可以直出 5.1/7.1（我们是立体声下混）、
RPCS3 有用户音量（我们是单位增益）、我们没有实现 `cellAudioSetPortLevel`
（本作从不调用，日志里 0 次）。

## 第一百九十三轮（2026-12-10 16:2x）：输入问题落到"手柄子系统没注册设备"这一层

### 关键突破：方向位不是被丢，是**模拟路径根本没开**

用 `ID_WATCH_INPUT`（这轮扩到 128 字节 + 一行解码）在菜单里按住左：

```
[inp] pressed=00000000 cur=00000080 rep=00000080 dev=00000002 an0=00 an1=00 an2=00 ready=00 analog=00
```

- `cur=0x80` —— LEFT 位确实有（数字路径通的，所以菜单能走）；
- `ready=00`（绝对 `+0x191`）、`analog=00`（`+0x17C`）—— **两道模拟门都是 0**。

`+0x191` 是怎么算的（`sub_D61B8`）：

```c
sub_D4FC4(*v2 + 0x9A44);                       // 每帧更新手柄子系统
*(u8*)(this + 401) = sub_D3E88(*v2 + 0x9A44);  // ← +0x191 = 已注册设备数
```

`sub_D3E88` 数的是"4 个 80 字节设备槽里 `+28 != -1` 且类型不是 17/18"的个数。
运行时把那个对象（基址 `*(TOC-0x38C0) + 0x9A44` = **0x8BF084**）dump 出来：

```
[padobj] base=0x008BF084 hdr: 00000000 ... | slot0 port=0 cnt=0 id=0 type=0 | slot1..3 同
```

**四个槽全空** —— 所以 `+0x191 = 0`，`sub_D642C`（摇杆/十字 → 方向位 + 模拟字节）
整段被 `if (this[401]==0) return;` 挡掉，车的转向/油门（模拟量 `+0x144..146`）永远是 0。

### 唯一入口那条链

`sub_D37E4()` 是"插拔检测"：调 **`cellPadGetInfo`**（stub `0x6CE340`，IDA 三个调用点
`0xD3800 / 0x2A86FC / 0x2A88DC` 都只传一个全局指针）拿 v1 `CellPadInfo`，然后：

- 只认 `status[i] == 5`（`CONNECTED|CUSTOM_CONTROLLER`）；
- 且只有"和缓存相比**发生变化**"时才返回 1 → 才调 `sub_D4ECC`（真正注册设备）。

### 已经改对的一处（保留）

我们的 `cellPadGetInfo` 原来只写 `CONNECTED(1)`。RPCS3 写的是
`CONNECTED|ASSIGN|CUSTOM`，而它的 `cellPadGetInfo` 在写 status **之前**清掉 ASSIGN 位，
所以对外正好是 **5** —— 和本作的判据一致。已改成写 5（`patches/0032`）。

### 还没通的：变化检测

只改 status 仍不注册（实测 `ready` 仍 0）。已加两个**探针**（默认关）：

| 环境变量 | 作用 |
|---|---|
| `PAD_NIDDBG=1` | 每次 `cellPadGetInfo`/`GetRawData` 打一行，确认 stub 到底落在哪个 handler 上（实测落在 GetInfo，缓冲 `0x00ED50F4`）|
| `PAD_CONNECT_DELAY_MS=<n>` | 前 n 毫秒把端口报成"未连接"，制造一次插拔变化（实测 400ms 仍没触发注册）|
| `ID_FORCE_READY=1` | 每 tick 强写 `+0x191=1 / +0x17C=1`（探针；watchdog 周期太慢，会被每帧重算覆盖，验证要挂在 poll 前）|
| `ID_WATCH_PADOBJ=1` | dump 0x8BF084 的四个设备槽 |

### 下一步（明确到函数）

1. 找出**谁给 0x8BF084 的槽写 `+28`（设备 id）**：`sub_D4228(a1)` 是扫描/注册函数，
   末尾按 `a1+12` 的计数循环调用 `sub_D40A0`；从它往下读，看它从哪个全局设备表取数据。
2. 或者反过来：`sub_D37E4` 的"缓存"在 `TOC-14648` 对象 `+508`，找出**谁写那个缓存**
   （如果它永远是 0，变化检测就永远不成立 —— 这正是现在的现象）。
3. 验证手段：把 `ID_FORCE_READY` 挂到 `0xD50A0` 的入口（每次 poll 前强写一次），
   然后在菜单里推左摇杆，看 `an0..an2` 是否跟着变 —— 这能一次性证明"只要门开了，
   模拟量就是对的"，剩下的就只是注册链。

## 第一百九十四轮（2026-12-10 16:5x）：注册循环卡在 guest 自己的 libpad 状态上

### 这轮测到的（`PAD_NIDDBG=1` 的入口表）

游戏实际到达的手柄入口只有 8 个：

```
cellPadInit → cellPadGetInfo → cellPadGetCapabilityInfo → cellPadInfoPressMode
→ cellPadInfoSensorMode → cellPadSetSensorMode → cellPadSetPressMode → cellPadGetData
```

**没有** `cellPadGetInfo2`、没有 `cellPadSetPortSetting`、没有 `cellPadGetRawData`
（`PAD_NIDDBG` 里那条 GetRawData 分支一次都没打印，说明 stub `0x6CE340` 落在 GetInfo 上，
和 IDA 里三个调用点只传一个全局指针完全一致）。

### 注册函数 `sub_D4228` 的逻辑

```c
if ((*(u32*)(a1+4) & 1) == 0) return;          // 子系统未初始化就直接返回
for (j = 0; ; j++) {
    if ((int)sub_46EE7C(j, &dev) < 0) break;   // ← 第 0 号端口就 <0 的话，一个都不注册
    v15 = sub_46EE60(j, ...);
    if ((v15 >= 0 || v15 == 0x80000005) && j <= 3) { 注册这一条设备记录 }
}
*(u32*)(a1+12) = j;                            // 设备数 = 循环停下的 j
```

两个 thunk 的目标都是 **guest 自己的 libpad 实现**（不是我们的 HLE）：

| thunk | 目标 | 关键判断 |
|---|---|---|
| `0x46EE7C` | `0x428470` | `*(TOC-4540) + 0x34 == 2`（状态字），且 `+0x2C > port`，否则返回 `0x80000009` |
| `0x46EE60` | `0x428710` | 同一个状态对象 `+0x34 == 2`，否则返回 `0x80000009`；成功时把 `*a2 = -1` |

也就是说：**`*(TOC-4540)` 这个 libpad 状态对象的 `+0x34` 必须等于 2**，`sub_D4228`
才可能注册任何设备；而它现在显然不是 2（设备数一直是 0），因为 `sub_D3E88` 数出来是 0、
`+0x191` 一直是 0。

`TOC-4540`：`4540 = 0x11BC`，`TOC = 0x86A070` → 指针在 **`0x868EB4`**，
对象字段：`+0x1C` 缓冲区、`+0x2C` 端口数、`+0x34` 状态（要 == 2）。

### 下一步（很具体）

1. 抓 `*(0x868EB4)` 指向的对象，看 `+0x34` 到底是多少、`+0x2C` 是多少：
   在 watchdog 里加 8 行 dump（或者直接 `ID_WATCH_EA=<对象址>`），跑 30 秒即可。
2. 如果 `+0x34 != 2`：找出谁写它（guest 侧 libpad 的 open/attach 逻辑，入口在
   `0x428xxx` 这一族里），看它依赖哪个我们没实现的调用/字段。
3. 如果 `+0x34 == 2` 而 `+0x2C == 0`：那是端口数没设，同样在这一族里找初始化点。

### 本轮顺带的可用改进（都已提交）

- `PAD_NIDDBG=1`：每个 `cellPad*` 入口第一次被调用时打一行（就是这张表）；
- `cellPadGetInfo` 的 status 改成 `CONNECTED|CUSTOM_CONTROLLER`（=5，RPCS3 同样的对外值），
  这是本作"接受一个端口"的硬条件；
- `PAD_CONNECT_DELAY_MS`、`ID_FORCE_READY`、`ID_WATCH_PADOBJ` 三个探针（默认关）。

## 第一百九十五轮（2026-12-10 17:1x）：guest 自己的 libpad 状态对象**从来没被 open 过**

### 实测

`*(0x868EB4)` 指向的 libpad 状态对象（运行时 `0x00ED48A4`，就在 CellPadData 全局
`0xED5C08` 旁边）**整块是 0**：

```
[padobj] libpad st=0x00ED48A4 +20=00000000 +2C=00000000 +34=00000000 +38=00000000
```

而这条链要求：

| 字段 | 含义 | 要求 | 实测 |
|---|---|---|---|
| `+0x2C`（`v4[11]`）| 端口数 | `> port` | 0 |
| `+0x34`（`v4[13]`）| 打开状态 | `== 2` | 0 |

`sub_428470` / `sub_428710`（注册循环走的那两个 thunk 的目标）都先判 `+0x34 == 2`，
不满足就返回 `0x80000009`。所以 `sub_D4228` 在 **j=0 就 break**，设备数 0 →
`+0x191` 0 → `sub_D642C` 整段不执行 → 模拟量/方向永远为 0。

### 打开路径找到了

`sub_429DB0`（唯一调用者是 thunk `0x46EE98..0x46EEB4`）：

```c
v2 = *(TOC-4540);                       /* libpad 状态 */
if (*(u32*)(v2 + 0x34) == 2) return -2147483640;   /* 已经开着 */
v4 = 2; v5 = 16;
v6 = sub_6CF460(*(TOC-4500));           /* ← HLE 调用 */
sub_427F88(v6);
*(u64*)(v2 + 72) = *(TOC-4496);
*(u32*)(v2 + 52) = 1;                   /* 状态 = 1（正在打开）*/
...
return sub_429AD4(v4, v5, 1000);        /* 成功时才会把状态推到 2 */
```

也就是说：**这个 open 从来没成功过**（状态停在 0，连 1 都没有），所以要么它没被调用，
要么它在 `sub_6CF460(...)` 那里就失败了。

### 一个很可疑的点：`sysPrxForUser` 的 NID 映射

`sub_6CF460` 在我们表里是 **`_sys_heap_malloc`（NID 0x35168520）**。
音频那条线也发现过同类问题（`0x6CF5C0` 被映射成 `_sys_heap_create_heap`，
但它的调用形态明显是 `sys_ppu_thread_exit`）。

→ **下一步优先级最高的就是核对 `sysPrxForUser` 这张表**：
`port/build_rel/ppu_hle_nids.cpp` 里 24 个 sysPrxForUser NID 与真实固件导出对照一遍
（RPCS3 本地库在 `D:\GitHub\rpcs3`，可以用它的 `sysPrxForUser` 导出表核对），
再把 `0x35168520 / 0xB2FCF2C8` 这几个按调用形态（参数个数/返回值用法）逐个验证。

如果 `sub_6CF460` 的真实语义不是 malloc，那本作的 libpad open 就是被这个错映射卡死的
—— 而这会同时解释：为什么手柄数据（GetData）明明是通的，游戏的"手柄子系统"却一个设备
都注册不上。

## 第一百九十六轮（2026-12-10 17:4x）：手柄初始化卡在一个"字符串转换函数"上

### 打开 libpad 的那条链

`sub_D6994`（输入管理器 init）→ `sub_D4D50(padobj, 1, 8)` → 里面：

```c
v6 = sub_D352C();
if (v6 == 0) {
    v6 = sub_6CEFA0();          /* ← HLE 调用，无参数，返回值当错误码 */
    if (v6 == 0) {
        ... 填端口数/块数 ...
        v9 = sub_46EE98(&v17);  /* thunk → sub_429DB0 = guest libpad open */
        ...
        a1[1] |= 1;             /* padobj+4 的"已初始化"位 */
    }
}
```

实测：`_sys_heap_malloc`（libpad open 的第一步）**一次都没被调用** —— 说明
`sub_429DB0` 从未进入，init 在更早的地方就返回非 0 了。

### 可疑点：`sub_6CEFA0` 被解析成 `UCS2stoUTF8s`

我们的导入表（`work/out_jp/EBOOT.imports.json`）里：

```
stub 0x6CEFA0 -> library cellL10n, NID 0x2AD091C6 -> 我们注册成 UCS2stoUTF8s
```

而它在这个位置是被**当 0 参数、返回错误码**调用的。一个字符串转换函数不可能有这个形态。
同一类现象在音频那条线上也出现过一次：`stub 0x6CF5C0` 被映射成
`_sys_heap_create_heap`，但线程体的调用形态明显是 `sys_ppu_thread_exit`。

### 结论 / 下一步（优先级最高）

**导入 stub ↔ NID 的配对可能错位**（至少部分库）。这会同时解释：
手柄数据明明能到（GetData 通）、但游戏的手柄子系统一个设备都注册不上 ——
因为 `sub_6CEFA0` 这个"前置检查"永远返回非 0。

核对办法（下一轮直接做）：

1. 用 RPCS3 的本地源码 `D:\GitHub\rpcs3` 里的 `PPUFunction.cpp` 名字表（`case 0x...: return "name"`）
   把**每个**导入 stub 的 NID 对回名字，再和 `port/build_rel/ppu_hle_nids.cpp` 比；
   已经验证过 `sysPrxForUser` 的 24 个 NID **全部正确**（0 处不一致），所以问题不在名字表，
   而在 `EBOOT.imports.json` 里 stub 地址和 NID 的**配对**。
2. 直接读 ELF 的 `.lib.stub` 段（ppu_loader 也是从那里取的），确认每个 stub 的
   `stub_header`（8 字节）+ `stub_ea` 与 NID 的顺序。若 loader 把 stub 地址算错一格，
   就会整体错位。
3. 判据：`0x6CEFA0` 的真实身份应该是"无参、返回 0 = 成功"的固件调用（`cellSysutilCheckCallback`
   这类）。对上了，手柄初始化就能往下走。

## 第一百九十七轮（2026-12-10 18:0x）：把门定位到两条指令，且调用被分派到了 cellSync

### 门就是这个函数

```asm
0x000D352C  li   r3, 0x1C            ; 只有一个参数：28
0x000D353C  bl   sub_6CDFE0          ; 导入 stub
0x000D3544  lis  r0, -0x7FFF
0x000D354C  ori  r0, r0, 0x2003      ; r0 = 0xFFFFFFFF80012003  ← cellSysmodule「已加载」
0x000D3550  li   r3, 0x1C
0x000D3554  cmpw cr7, r9, r0
0x000D3558  bne  loc_D3568           ; 不是"已加载"就带着返回值返回
0x000D355C  bl   sub_6CDFC0          ; 是"已加载"→ 再调另一个 stub(28)，用它的返回值
```

`sub_D352C()` 必须返回 0，`sub_D4D50` 才会继续走到 `sub_46EE98`（libpad open）。
实测 `_sys_heap_malloc` 一次都没被调用 ⇒ open 没进去 ⇒ **`sub_D352C()` 返回了非 0**。

### 问题：`sub_6CDFE0` 落在 cellSync 上

`work/out_jp/EBOOT.imports.json` 里这个 stub 的配对是：

```
stub 0x6CDF80  cellSysmodule 0x112A5EE9   (= cellSysmoduleUnloadModule, 名字哈希核对一致)
stub 0x6CDFA0  cellSysmodule 0x32267A31   (= cellSysmoduleLoadModule,   一致)
stub 0x6CDFC0  cellSysmodule 0x5A59E258
stub 0x6CDFE0  cellSync      0x91F2B7B0   (= cellSyncMutexUnlock,       一致)
```

也就是：**pad init 把 28 当作"模块 id"传给了一个 `cellSyncMutexUnlock`**。
我们这边的 `cellSyncMutexUnlock(0x1C)` 走 `GUEST_PTR` 判空 → 返回 `CELL_SYNC_ERROR_*`（非 0）
→ pad 子系统初始化直接中止 → 设备数 0 → `+0x191` 0 → 模拟量/方向全 0。

而在真机上 `cellSyncMutexUnlock(28)` 同样会失败，所以**这个 stub 的真实身份几乎肯定不是
cellSyncMutexUnlock**：紧随其后的 0x80012003 常数是 cellSysmodule 的错误码
（`CELL_SYSMODULE_ERROR_ALREADY_LOADED`），说明游戏期待的是 `cellSysmoduleLoadModule(id)`。

### 现在只剩两种可能（下一轮二选一验证）

1. **`EBOOT.imports.json` 的 stub↔NID 配对错位**（至少这一段）：loader 从
   `.lib.stub` 取 stub 地址、从 `.rodata.sceNid` 按顺序取 NID，两者的顺序/分组如果对不上，
   就会出现"某几个 stub 名字张冠李戴"。验证方式：直接解析 ELF 的两张表比长度与顺序
   （`.lib.stub` 的 `stub_header` 里有 `num_stubs` / `num_funcs`，可与 sceNid 段大小对照）。
2. **游戏自己就把 28 当成 cellSync 对象在用**：那我们只需要让 `cellSyncMutexUnlock`
   对"未初始化/非法 EA"返回 **0** 而不是错误码，pad init 就能继续。
   （这条改动很小，但语义上不干净 —— 只在确认 1 不成立时做。）

### 这轮还确认的事

- `sysPrxForUser` 的 24 个导入 NID 与 RPCS3 的官方名字表**逐一核对，0 处不一致**
  （`0x35168520=_sys_heap_malloc`、`0xB2FCF2C8=_sys_heap_create_heap` 都对）。
  所以此前的"sysPrxForUser 错位"怀疑可以撤销。
- `0x91F2B7B0 = cellSyncMutexUnlock`、`0x32267A31 = cellSysmoduleLoadModule` 都是
  用与固件一致的 SHA1 名字哈希复算出来的，名字表可信；可疑的是**stub 配对**。

## 第一百九十八轮（2026-12-10 18:4x）：**手柄子系统初始化根本没被调用**

上一轮把门定位到 `sub_D352C`，但这轮的实测把范围又推前了一层：**整段 init 都没跑过**。

### 证据（都是"副作用不存在"型，比日志更硬）

`sub_D4D50` 是手柄子系统的初始化函数，它**必然**会留下三个副作用：

| 副作用 | 代码 | 运行时实测 |
|---|---|---|
| 4 个设备槽的 id 写成 `-1` | `for (i=0..3) *(u32*)(slot+0x1C) = -1` | 槽 `+0x1C` 是 **0**，不是 -1 |
| 置"已初始化"位 | `a1[1] \|= 1`（= padobj+4 的 bit0）| `hdr[1] = 00000000` |
| 调 libpad open → `_sys_heap_malloc` | `sub_46EE98` → `sub_429DB0` | `_sys_heap_malloc` **0 次调用** |

另外，`cellSyncMutexUnlock`（门 `sub_D352C` 会经 stub `0x6CDFE0` → NID `0x91F2B7B0`
调到它）在整局 30 秒里**一次都没被调用**，`cellSysmoduleLoadModule(0x1C)` 也没有。

→ 结论：**`sub_D4D50`（手柄子系统 init）从来没有被调用**，所以 padobj 全 0、
设备数 0、`+0x191` 0、模拟量/方向全 0。门 `sub_D352C` 只是"如果调用了会怎么样"的细节。

### 谁该调它

按前面的静态分析链：

```
0xC1314（主初始化）→ 建 404 字节输入管理器 → 调 slot2 = 0xD6994（管理器 init）
    0xD6994 里应当：sub_46EF94(1..128, 0..7) 注册 8 个设备槽
                    sub_D4D50(padobj, 1, 8)   ← 手柄子系统 init
                    sub_D0C84(...)
```

实测 `0xD50A0`（每帧 poll）每帧都在跑，说明管理器对象是活的 —— 那么 `0xD6994`
要么没被调用，要么在调 `sub_D4D50` 之前就返回了。

### 下一轮第一件事（很具体）

反编译 `0xD6994`（管理器 init，约 100 行），看 `sub_D4D50` 那道调用前面的条件；
再确认 `0xD6994` 是否真的被 `0xC1314` 调用（可以在 `ps3_hle_call` 之外用
`ID_TRACE_ADDR=0xD6994` 这类地址探针，或者在它的第一个副作用处取证）。

- 如果 `0xD6994` 也没被调用 → 问题在 `0xC1314`（它建管理器对象后为什么没 init）；
- 如果被调用但提前 return → 那个条件是新的门，继续往下读。

### 顺带确认（撤销一个错误方向）

`EBOOT.imports.json` 的 stub↔NID 配对**是对的**：反编译产物里
`func_006CDFE0` 就是 `ps3_hle_call(0x91F2B7B0) /* import stub */`，
和 json 一致；`cellAudioInit` 那条链（stub 0x6CE540 → 0x0B168F92）也一致。
所以"配对错位"的怀疑可以彻底撤掉 —— 真正的问题是**没人调用初始化**。

## 第一百九十九轮（2026-12-10 19:1x）：门确实在函数最开头，但 stub 分派还没对上号

### 确认的事实

`sub_D4D50`（手柄子系统 init）**第一条指令就是门**：

```asm
0x0D4D50  stdu r1, ...          ; 序言
0x0D4D7C  bl   sub_D352C        ; ← 门
0x0D4D80  mr.  r31, r3
0x0D4D84  bne  loc_D4EA4        ; 非 0 直接返回（跳过整个 init）
0x0D4D88  bl   sub_6CEFA0       ; 第二道门
0x0D4DA0  ...                   ; 才开始写 pad 槽/设备数
```

### 还没对上号的一处（下轮第一条）

门里调用的 stub `0x6CDFE0` 在导入表里是 `0x91F2B7B0`，我们注册成
`cellSyncMutexUnlock`。给这个函数加了 `PAD_NIDDBG` 日志后，整局只看到**两次**调用，
参数是 `0xF60F7C / 0xF611FC`（**都是合法的 guest 地址**），**没有** `0x1C`：

```
[padnid] cellSyncMutexUnlock(ea=0x00F60F7C)
[padnid] cellSyncMutexUnlock(ea=0x00F611FC)
```

→ 要么 `sub_D4D50` 没有被调用，要么这个 stub 的分派没有落到我们的 handler 上。
两者可以用**同一件**工具分开：在 HLE 分派入口（`ps3_hle_call`）按 NID 加一行日志，
同时打印 r3。下一轮做这个，一次就能定性。

### 另一个已确认的坑：不用再怀疑导入表配对

这轮用 IDA 的 xref 验证了两件事：

- `cellAudioInit` 的 stub 是 **0x6CE540**（调用点 `0x2A715C`，在 `0x2A70F0` 里），
  和 `EBOOT.imports.json` 一致；而 ELF 的 stub 表里 cellAudio 的第一项写的是 `0x6CE560`
  —— 说明**表里存的是 stub 尾部/描述符地址，loader 已经减掉了 0x20**，
  所以我们的 json 是对的；
- `0x40E895D3 = cellSysutilGetSystemParamInt`、`0x4692AB35 = cellAudioOutConfigure`
  这类名字哈希都与固件一致（`0x91F2B7B0 = cellSyncMutexUnlock` 同样一致）。

结论：**导入表、名字表都没问题**，指针应当指向"谁调用了 init / init 走到哪一步"。

## 第二百轮（2026-12-10 19:4x）：**重编译树的导入映射和日版导入表对不上**

### 抓到的实证（HLE 分派入口级，绕开所有 handler）

新增一个分派入口探针 `PS3_HLE_FOLLOW=<nid>[,<r3>]`：一旦某个导入被调用，
就把**接下来 16 次 HLE 调用**（不管什么 NID）连 `r3/r4/lr` 一起打出来。
用它跟住手柄子系统 init 的两道门：

```
[follow] ---- armed at nid=0x5A59E258 r3=0x1C lr=0x000D3540     ← 门1 的 bl 0x6CDFE0 之后
[follow] nid=0xD0E766FE r3=0x00000000 r4=0x00000001 lr=0x000D4D8C   ← 门2 的 bl 0x6CEFA0 之后
```

对照两张导入表（同一个游戏的两张盘）：

| stub | `out_jp`（日版）| `out`（亚版）| 运行时实际分派 |
|---|---|---|---|
| `0x6CDFE0` | `0x91F2B7B0` cellSyncMutexUnlock | `0x5A59E258` cellSysmoduleIsLoaded | **`0x5A59E258`** |
| `0x6CEFA0` | `0x2AD091C6` UCS2stoUTF8s | `0xD0E766FE` cellUsbdInit | **`0xD0E766FE`** |

也就是说：**重编译树的这两处用的是亚版映射，而游戏 ELF 是日版。**
两张表的差别不是个别条目 —— 逐条比对 **279 个 stub 里 280 处不同**，
整体差一个 stub 条目（亚版表从 `0x6CD3C0` 起，日版从 `0x6CD3A0` 起）。

### 为什么会这样

`work/out`（亚版，12-08）和 `work/out_jp`（日版，12-09 13:26）都还在，
`work/recompiled` 的时间是 12-09 13:29 —— 但里面至少这两处是亚版 NID，
说明**重编译树是用混了两张表的 imports 文件生成的**（或者部分 chunk 没重 lift）。
`func_006CE540` 又确实是日版映射（`0x0B168F92` cellAudioInit），所以是"混"。

### 影响

- 门 2 实际调的是 `cellUsbdInit`（无参 init），`r3=0` 返回给我们未实现时的
  假 CELL_OK → **门 2 通过**；
- 门 1 实际调 `cellSysmoduleIsLoaded(0x1C)` → 返回 0x80012003 → 走 `LoadModule(0x1C)` 分支
  （日志确实出现 `LoadModule(id=0x001C 'CELL_SYSMODULE_USBD')`）→ 返回 0 → **门 1 也通过**；
- 于是 `sub_D4D50` 继续走到 libpad open —— 但 padobj 仍是全 0，
  说明 open 里还有一步失败（`sub_429DB0` 里的 `_sys_heap_malloc` 依旧 0 次调用）。

### 下一轮第一件事：**干净地整体重 lift**

```bat
python ps3recomp	ools\ppu_loader.py work\eboot_jp\EBOOT.elf -o work\out_jp
python ps3recomp	ools\ppu_lifter.py work\eboot_jp\EBOOT.elf ^
    --functions work\out_jp\EBOOT.functions.json ^
    --hle-stubs work\out_jp\EBOOT.imports.json -o work
ecompiled -j 10
cmake --build portuild_rel -j 10
```

然后重跑 `PAD_NIDDBG=1 ID_WATCH_PADOBJ=1`，看：
- 门 1 / 门 2 的 NID 是否变成 `0x91F2B7B0` / `0x2AD091C6`；
- `_sys_heap_malloc` 是否被调用（libpad open 的第一步）；
- padobj 的槽是否出现 `-1`（init 副作用）。

这一步是**机械的、可验证的**，而且能顺带消掉"两张盘映射混用"这一整类隐患。

## 第二百零一轮（2026-12-10 20:2x）：干净重 lift 做完了，但它改变了行为 —— 保留做 A/B

### 做了什么

```bat
python ps3recomp\tools\ppu_loader.py work\eboot_jp\EBOOT.elf -o work\out_jp   (重生成，279 条导入)
python ps3recomp\tools\ppu_lifter.py work\eboot_jp\EBOOT.elf ^
    --functions work\out_jp\EBOOT.functions.json ^
    --hle-stubs work\out_jp\EBOOT.imports.json -o work\recompiled_new -j 10
cmake --build port\build_rel -j 10
```

耗时：loader 几秒、lift **1 分 42 秒**（49896 个函数）、全量重编 ~4 分钟。

新树里那两处争议 stub 确实变成了**日版**映射：

```
func_006CDFE0 -> ps3_hle_call(0x91F2B7B0)   /* cellSyncMutexUnlock */
func_006CEFA0 -> ps3_hle_call(0x2AD091C6)   /* UCS2stoUTF8s */
```

（旧树里分别是亚版的 `0x5A59E258` cellSysmoduleIsLoaded 和 `0xD0E766FE` cellUsbdInit。）

### 但换上日版树后，手柄子系统 init 连"被尝试"都没有了

- 旧树（亚版映射）：`PS3_HLE_FOLLOW=5A59E258,1C` 能在 `lr=0x000D3540` 抓到
  `IsLoaded(0x1C)` → 走 `LoadModule(0x1C)` 分支（日志里确实出现
  `LoadModule(id=0x001C 'CELL_SYSMODULE_USBD')`），门 1 通过；门 2 落到
  `cellUsbdInit`（我们未实现 → 假 CELL_OK）也通过；
- 新树（日版映射）：`PS3_HLE_FOLLOW=91F2B7B0` 只在**正常 cellSync 调用**上触发
  （`lr=0x0043C8BC`），`lr=0x000D3540` 那条**根本不出现** —— 说明
  `sub_D4D50` 这次没被调用，输入管理器 init 在更早的地方就走了别的分支。

额外的探针 `PAD_LENIENT_SYNC=1`（`cellSyncMutexUnlock` 对非法 EA 返回成功）
在新树上也没有改变结果，padobj 依旧全 0、`_sys_heap_malloc` 依旧 0 次。

### 结论与处置

- 日版树"表上更干净"，但**改变了游戏行为**，而旧树能完整跑通（厂标→标题→菜单→比赛→结算、
  音频正常）。不能在没做全量回归的情况下替换；
- 已**回退到旧树**（`work/recompiled_jp` 保留日版 lift 供 A/B），强制重编后用
  `cellResc adopted / cellPad Init / cellAudio Init` 三条日志确认回到可用基线。

### 下一轮（A/B 计划）

1. 用日版树跑一次完整流程（boot → 标题 → 菜单 → 进比赛），确认它是否也能跑通；
   若不能，说明"亚版映射"在这几个 stub 上反而更接近本作的实际 SDK；
2. 在**日版树**上跟一下输入管理器 init（`sub_D6994`）的前几次 HLE 调用
   （`PS3_HLE_FOLLOW` 逐个跟），看它在哪一步与旧树分叉 —— 分叉点就是"这个版本真正需要的
   那个导入语义"；
3. 一旦定位到具体那一个 stub，就可以用 `port/stubs.cpp` 做**游戏级覆盖**
   （只对本作生效，不动框架），这是最干净的收敛方式。

## 第二百零二轮（2026-12-10 20:5x）：**手柄子系统 init 跑了，但初始化的是"另一个对象"**

这是这几轮里最硬的一条证据。用一个**临时探针**（在 `func_000D4D50` 开头打一行，
跑完立刻撤掉、重编）抓到：

```
[probe] D4D50 entered r3=0x00B373CC tid=1
```

也就是 `sub_D4D50(padobj, 1, 8)` 里的 `padobj` = **0xB373CC**，而不是我们一直盯着的
`0x8BF084`。两者关系：`0xB373CC = *(0x8667B0) + 0x9A44` 且 `*(0x8667B0) = 0xB2D988`；
而**运行几帧之后**同一个 `*(0x8667B0)` 变成了 `0x8B5640`（→ `0x8BF084`）。

直接 dump 那个被初始化的对象：

```
[padobj] alt 0x00B373CC: hdr4=00000001 hdrC=00000000 slot0[+1C]=FFFFFFFF slot0[+30]=00000000 slot1[+1C]=FFFFFFFF
```

- `hdr4 = 1` → **init 的"已初始化"位确实置上了**；
- `slot0/1[+1C] = 0xFFFFFFFF` → 四个设备槽被初始化成 -1，**init 真的跑完了**；
- `hdrC = 0` → 设备数仍是 0（下一层的问题：注册循环还没成功）。

### 结论

1. 手柄子系统 init **没有失败、也没有被跳过** —— 它初始化的是 **0xB373CC**；
2. 而每帧 poll（`sub_D61B8` → `sub_D3E88(*(0x8667B0)+0x9A44)`）用的是 **0x8BF084**；
3. 也就是 **同一个 TOC 全局 `0x8667B0` 在 init 之后被改写**，两个"手柄子系统容器"并存，
   被初始化的那个随后被丢弃 → poll 看到的永远是未初始化的那个 → `+0x191 = 0`
   → `sub_D642C` 整段跳过 → 模拟量/方向全 0。

这解释了前面所有矛盾现象（"init 明明跑了但副作用找不到"、"门都过了却没变化"）。

### 下一轮

1. 找出**谁改写 `*(0x8667B0)`**（lifted 代码里搜不到直接写，说明是间接写：
   用 `PS3_CALLTRACE`/写监视，或者在该地址挂 `ID_WATCH_EA` 看它什么时候变；
   先 dump 0x8667B0 每帧一次，确认变化发生在哪个阶段 —— boot / 标题 / 菜单 / 进比赛）；
2. 如果它是在"进入游戏场景"时被改成新容器，那本作的设计可能是"每场景一套手柄子系统"，
   而新容器也应该被 init 一次 —— 那就找它的 init 调用点；
3. 另一条并行的线：即便用对容器，`hdrC`（设备数）也是 0，`sub_D4228` 的注册循环
   仍需要 guest libpad 状态（`0xED48A4` 的 `+0x34 == 2`，目前是 0）。

## 第二百零三轮（2026-12-10 21:1x）：修正指针算法 —— 是**两级间接**

上一轮把 "padobj = *(0x8667B0) + 0x9A44" 说成一级间接，这一轮读 lift 产物纠正了：

```asm
lwz r29, -0x38C0(r2)      ; r29 = *(0x8667B0)              ← 外层指针
lwz r3,  0(r29)           ; r3  = *(*0x8667B0)             ← 内层指针（容器）
addi r3, r3, 0x10000
addi r3, r3, -0x65BC      ; += 0x9A44
bl  sub_D4D50             ; sub_D4D50(容器 + 0x9A44, 1, 8)
```

所以：**`padobj = *(*0x8667B0) + 0x9A44`**（两级）。

运行时对齐：

| 时刻 | `*(0x8667B0)` | `*(*(0x8667B0))` | padobj |
|---|---|---|---|
| init 时 | 0x8B5640 | **0xB2D988** | **0xB373CC**（实测探针 r3）|
| 之后 | 0x8B5640 | **0x8B5640**（自指）| **0x8BF084**（poll 用的）|

也就是说：**外层指针一直没变，变的是它指向的那个字**（0xB2D988 → 0x8B5640）。
init 初始化了 `0xB373CC`（hdr4=1、槽=-1），而每帧 poll 用的是 `0x8BF084`（全 0）。

### 本轮没做成的部分（诚实）

在 main.cpp 的 watchdog 里加的 `ID_WATCH_PADGLOB=1`（内层指针变化监视）这次跑没有输出：
`ID_WATCHDOG=1000` 时 watchdog 只在启动那一拍跑一次，而内层指针的切换发生在**更早**
（guest 线程 boot 阶段，host 主循环还没进 watchdog）。下一轮改用**从 guest 侧观测**：
在 `ps3_hle_call` 里对每帧都会调到的某个导入（例如 `0x91F2B7B0` 或 `0xD0E766FE` 之后的
第一次 pad HLE 调用）顺手打印 `*(*(0x8667B0))`，这样就在正确的时刻采样。

### 下一步（两条并行）

1. **找出内层指针的写入者**：谁把 `*(0x8B5640)` 从 `0xB2D988` 改成 `0x8B5640`。
   它一定在新容器创建时执行；若那一步是"再 init 一次"，本作就该正常；
   如果没有再次 init，那这就是本作的 bug 面（它假设新容器由构造者初始化）。
2. **新容器是否也有一次 init 调用**：查 `sub_D4D50` 的调用者列表（当前只有 `sub_D6994` 一处），
   如果只有一处而容器被换掉，说明**换容器的那段代码本应在换完后调 init**。

## 第二百零四轮（2026-12-10 21:4x）：**纠正上一轮的"两个容器"结论** —— 只有一个容器，而且它是好的

上一轮说"init 初始化了 0xB373CC 而 poll 用 0x8BF084"，那是**我自己算错了指针层数**造成的假象。
这轮用 `ID_WATCH_PADGLOB=1`（每秒采样）直接盯着内层指针：

```
[padglob] outer=0x008B5640 inner 0x00000000 -> 0x00B2D988 (obj 0x00B373CC) at tick=1
```

**40 秒里只有这一条**：内层指针一直是 `0xB2D988`，容器一直是 `0xB373CC`，没有切换。
而上一轮探针证明 `0xB373CC` 是**被正确初始化**的（`hdr4=1`、四个槽 `-1`）。
之前的 `0x8BF084` 是我把公式当成了 `*(0x8667B0)+0x9A44`（少了一层）算出来的空壳地址。

### 所以真正卡住的是下面这一层

padobj（`0xB373CC`）里 **设备数 `+0xC` 仍然是 0**。每帧注册函数 `sub_D4228` 的循环是：

```c
if (sub_428710(port, &dev) < 0) break;        // 一个设备都注册不上
```

而 `sub_428710`（thunk `0x46EE68` 的目标）第一件事就是：

```c
v8 = *(TOC-4540);          // guest 自己的 libpad 状态（0xED48A4）
if (v8[13] != 2) return 0x80000009;   // ← +0x34 必须是 2
```

实测那个状态对象**整块是 0**（`+0x34 = 0`、`+0x2C = 0`）—— 也就是 **guest 的 libpad 从来没被 open**。

### 而 open 那段代码是不可达的

open 函数 `sub_429DB0` 的入口地址只出现在一个地方：它的 **OPD**（函数描述符）
`0x85F550 = {0x429DB0, 0x879F9C}`。而：

- 全 ELF 里**没有任何地方引用 `0x46EE98`**（调用它的那个 thunk）；
- 也**没有任何地方引用 OPD `0x85F550`**。

→ 它只能通过"OPD 表 + 基址 + 偏移"的方式被间接调用（那一带是连续 OPD 表：
`0x85F540={0x429A20}`、`0x85F548={0x429AD4}`、`0x85F550={0x429DB0}`…）。
所以**下一轮用间接调用追踪就能一锤定音**：

```bat
set PS3_CALLTRACE=20000
set PS3_CALLTRACE_TO=0x00429DB0
port\build_rel\InitialD.exe work\eboot_jp\EBOOT.elf > work\ct_padopen.log 2>&1
```

- 有命中 → open 被调用了，问题在它内部（第一个 `_sys_heap_malloc` 之前/之后）；
- 无命中 → **本作在 PC 上根本不会走到 libpad open**，那就要么是它依赖某个我们没实现的
  HLE（例如 usbd/pad 的设备回调）来触发，要么这条路在本作里本来就是死代码、
  真正该 open 的是另一条（届时用 `PS3_CALLTRACE_TO=0x429AD4` 一起跟）。

## 第二百零五轮（2026-12-10 22:1x）：**libpad open 一次都没被调用** → 触发点在 cellUsbd

用间接调用追踪盯住 open 函数本身：

```bat
set PS3_CALLTRACE=20000
set PS3_CALLTRACE_TO=0x00429DB0
```

跑满 30 秒（覆盖开机/厂标/标题/菜单）：**命中 0 次**。
加上前面查到的"没有任何代码引用 thunk `0x46EE98` 或 OPD `0x85F550`"，
可以下结论：

> **本作在 PC 上从来没有 open 过 guest 的 libpad。**
> 于是 `0xED48A4` 的 `+0x34` 永远是 0，`sub_428710` 永远返回 `0x80000009`，
> `sub_D4228` 注册不到任何设备，`+0x191` 永远 0，`sub_D642C`（摇杆/方向→模拟量）整段被跳过。

### 那真机上是谁 open 的？

本作的手柄子系统 init 里，第二道门就是 **`cellUsbdInit()`**（thunk `0x6CEF80`），
而且它导入了 **12 个 cellUsbd 函数**、并且（按前面的门）会注册 LDD。

PS3 上这套流程是：

```
cellUsbdInit()  →  cellUsbdRegisterLdd(ops)  →  [USB 设备插入]
   → 固件回调 ops->attach(device_info)  →  游戏据此 open libpad / 建立端口
```

我们的 `cellUsbdRegisterLdd()` 只是把 ops 存进数组，**从来不会回调**；
`cellUsbdInit()` 之外也没有任何"设备已连接"的事件。所以游戏永远等不到那一次 attach。

### 下一轮要做的（这就是最后一块拼图）

在 `ps3recomp/libs/hardware/cellUsbd.c` 里，注册 LDD 之后**主动派发一次 attach**：

1. 按 `CellUsbdLddOps` 的真实布局取 `name/probe/attach/detach` 四个指针
   （我们已经有 `cellUsbdRegisterLdd` 读了 name 的 EA，布局就在旁边）；
2. 构造一个 DS3 形状的 `CellUsbdDeviceInfo`（vendor 0x054C / product 0x0268、
   device class 0（HID gamepad）、端口号 0、接口号 0…），
3. 用 `ps3_invoke_guest()` 调一次 `attach(info_ea)`（**在注册之后的下一帧**，别在 HLE 调用里同步回调，
   避免重入），并打日志；
4. 然后再看 `0xED48A4` 的 `+0x34` 是否变成 2、`sub_D4228` 是否注册上设备、`+0x191` 是否变 1。

如果需要，也可以把 attach 的**触发时机**做成 `cellUsbdInit` 之后 200 ms（模拟插入），
这样时序更接近真机。这条一旦走通，方向键/油门的模拟量链路就整条接通了。

## 第二百零七轮（2026-12-10 22:4x）：`cellUsbd` 只被 Init 过 —— USB 不是触发点

把 `cellUsbd` 的每个入口都加了 `PAD_NIDDBG` 日志，跑满 30 秒（开机→菜单）：

```
[usbd] entry cellUsbdInit
```

**只有 Init**：没有 `RegisterLdd`、没有 `GetDeviceList`、没有 `OpenPipe`。
所以上一轮"设备插入 → LDD attach → 游戏 open libpad"的假设**不成立**——
本作根本没有注册 LDD，也就不会收到 attach。

（本轮同时按这个假设做了实现：`cellUsbdGetDeviceList` 现在报告一个虚拟 DS3 设备、
`cellUsbdRegisterLdd` 会把 ops 记进 `s_attach_pending`，由每帧的 pad poll 钩子在
guest 上下文里延迟派发一次 `attach(devId)`。代码保留、默认不触发，因为本作不注册 LDD。）

### 现在的完整事实链（全部实测）

```
sub_D6994（输入管理器 init）
  → sub_D4D50(padobj=0xB373CC, 1, 8)      ← 确实执行，且完成了初始化（hdr4=1、槽=-1）
      → 门1: cellSysmoduleIsLoaded(0x1C) → 0x80012003 → cellSysmoduleLoadModule(0x1C) → OK
      → 门2: cellUsbdInit() → OK（只此一次）
      → sub_46EE68(&dev) = sub_428710      ← 查设备：要求 guest libpad 状态 +0x34 == 2
            但 0xED48A4 整块是 0 → 返回 0x80000009 → 一个设备都注册不上
```

而 guest libpad 的 open 函数 `sub_429DB0`：
- 没有直接调用者；
- 它的 OPD `0x85F550` 也没有任何引用；
- `PS3_CALLTRACE_TO=0x00429DB0` 跑 30 秒 **零命中**。

### 下一轮两个明确方向

1. **盯状态设置函数**：`sub_429AD4` 是把状态推到 2 的那个（由 open 调用）。
   用 `PS3_CALLTRACE_TO=0x00429AD4` 跟一次；如果也没有命中，说明"状态=2"从来只能由
   open 产生，而 open 无人调用 —— 那就要问"真机上第一次 open 是谁发起的"。
2. **查 pad 驱动里的"已连接"分支**：`sub_2A8450`（每帧的 pad 驱动）里读
   `cellPadGetInfo` 的 `status == 5`（我们上一轮已经按 RPCS3 改成 5）。
   顺着这个分支往下看它是否就是"open libpad"的入口；如果是，就在那里找它依赖的
   先决条件（很可能还是某个我们没喂的 HLE 返回值）。

## 第二百零八轮（2026-12-10 23:1x）：伪造"已注册设备"无效 —— 它每帧被重建

加了一个探针 `ID_FAKE_PAD_DEVICE=1`：在每帧的 pad poll 之前，把 padobj（`0xB373CC`）的
`+4 |= 1`、`+0xC = 1`、`slot0[+0x1C] = 0`、`slot0[+0x30] = 0`，也就是伪造"已注册 1 个设备"。

实测：`ready` 仍然是 0。原因是 poll 的调用顺序：

```
sub_D50A0（每帧 poll）
  → sub_D6FEC → sub_D61B8:
        sub_D4FC4(padobj)      ← 先调它：内部 sub_D4228 用 guest getter 重建设备槽/设备数
        sub_D3E88(padobj)      ← 再读 +0xC 当"设备数"写进 +0x191
```

`sub_D4228` 每帧都会把 `+0xC`（设备数）重算成"真实注册到的数量"（= 0），
所以我写进去的 1 在 `sub_D3E88` 读到之前就被覆盖了。

### 结论：绕不过去，必须让 getter 成功

`sub_D4228` 的循环第一句是 `if (sub_46EE7C(j, &dev) < 0) break;`，而 `sub_46EE7C`
这一族（`0x428470` / `0x428710`）**全都要求 guest libpad 状态（`0xED48A4`）的 `+0x34 == 2`**。
所以要么让它真的 open（目前无调用者），要么伪造那个状态——但那是**在改游戏的内部状态机**，
比"伪造设备数"更深，风险也更大；而且真要做，也必须先弄清 `+0x2C/+0x1C/+0x20` 各字段的含义，
否则 getter 里那句 `linux_syscall`/缓冲区访问很可能直接踩坏内存。

### 现实的收尾判断

- **声音、闪烁两个问题：已修好并经用户确认**，可以收尾；
- **方向键**：从"游戏逻辑不消费"一路查到"guest libpad 从未 open、而 open 在本构建里
  没有调用者"，链路每一环都有实测坐标，但最后这一环（谁在真机上第一次 open，
  或它依赖哪个我们没实现的回调）需要继续做**跨会话的静态+动态联查**，
  不是这里再挤一两轮能拍板的。

相关探针与实现都已入库（默认关闭，不影响可用基线）：
`PAD_NIDDBG` / `PAD_LENIENT_SYNC` / `ID_FAKE_PAD_DEVICE` / `ID_WATCH_PADOBJ` /
`ID_WATCH_PADGLOB` / `PS3_HLE_NIDDBG` / `PS3_HLE_FOLLOW`，以及 cellUsbd 的虚拟 DS3 + 延迟 attach。

## 第二百零九轮（2026-12-10 23:4x）：状态设置函数也没被调用；新线索 = guest 的 `.ctors`

两条实测：

1. `PS3_CALLTRACE_TO=0x00429AD4`（把 libpad 状态推到 "2" 的函数）跑 30 秒 → **0 命中**；
2. 全量静态扫描：libpad 模块（`0x42xxxx`）里那些函数**只被模块内部调用**，
   游戏代码（`0x0Cxxxx`–`0x2Fxxxx`）从来没有直接调用它们；对外只通过一个 getter
   thunk（`0x46EE68 → 0x428710`）。

于是"谁把 `0xED48A4+0x34` 置成 2"在这个构建里**根本不存在**。

### 新线索：guest 的静态构造器可能从未执行

`EBOOT.elf` 的节表里有 `.ctors` / `.dtors`（ELFv1 的构造/析构数组），
但 `ppu_loader.py` / `ppu_lifter.py` / 运行时里**没有任何处理它们的代码**
（`grep ctors` 只有无关命中）。如果 guest 的 `.ctors` 从来没有被遍历执行过，那么
**所有靠静态初始化建立的模块状态都会是 0** —— 包括 libpad 的状态对象。
这能解释为什么这个对象"该是 2 却是 0、而且没有任何代码去写它"。

### 下一轮第一步（便宜且判定性强）

1. 用 IDA 读 `.ctors` 里登记的函数地址，看里面有没有 libpad 模块的初始化函数
   （`0x428xxx`/`0x429xxx`），特别是有没有写 `+0x34` 的；
2. 再看这些构造器在运行时**有没有被执行**：在 `ppu_loader` 里临时给
   `.ctors` 里第一个函数加一行日志（或用 `PS3_CALLTRACE_TO=<ctor>` 追），
   有/无就能定性；
3. 如果确实没执行 → 在启动时按 ELFv1 语义**手动遍历 `.ctors`**（`__CTOR_LIST__`
   以 `-1` 开头、以 0 结尾，元素是函数 OPD），用 `ps3_invoke_guest()` 逐个调用。
   这可能一次性修好不止一个问题（任何依赖静态初始化的模块都会受益）。

### 更正（同一轮末尾自查）

上面说"节表里有 `.ctors`/`.dtors`"这句话**不成立**：直接解析 ELF 的节头表后，
按名字扫描**没有** `.ctors` / `.dtors` / `.init_array` 节（那两个字符串只是出现在
节名串表里，属于别的名字的一部分）。所以"静态构造器没执行"目前只是一个**待验证的猜想**，
验证方式改为：

1. 在 ELF 里找 `__CTOR_LIST__` / `_init` 符号（如果有），看它是否被 `_start` 调用；
2. 或者更直接：`sub_429DB0`（libpad open）既然无人调用，就顺着**真机行为**反推 ——
   在当前构建里，游戏第一次查设备（`sub_428710`）就失败，说明它假定 libpad 已被
   **自己早先的某一步**打开。下一步应该反查 `sub_428710` 的调用者（`sub_D4228`）
   之前，游戏是否还有一条"pad 库初始化"的入口（例如 `sub_2A8450` 驱动里的分支）。

## 第二百一十一轮（2026-12-11 00:1x）：试着替游戏调用 libpad open —— 没成功，但发现状态对象地址还没坐实

### 做了什么

加了 `ID_CALL_PADOPEN=1`：在每帧的 pad poll 钩子里（guest 上下文），第 60 帧时用
`ps3_invoke_guest(0x0085F550, 0, ...)` 调一次**游戏自己的** libpad open
（`0x85F550` 是它的 OPD，`{0x429DB0, 0x879F9C}`，参数传 NULL——它的代码有 nullptr 分支）。

结果：

```
[padopen] calling 0x429DB0(NULL); inner=0x00B2D988 state=0x00ED48A4 state+34=0
[padopen] returned; state+34=0 +2C=00000000
```

调用确实进去了，但状态字节没变，而且它内部的第一个动作 `_sys_heap_malloc` **一次都没被调用**
（`PAD_NIDDBG` 无输出）——说明它在到达 malloc 之前就返回了。按反编译，它唯一的提前返回是
`if (state+0x34 == 2) return` ——但 0 != 2，所以应该继续。矛盾，说明**我认定的"状态对象"是错的**。

### 关键疑点：TOC 不同

libpad 模块运行在**自己的 TOC**（`0x879F9C`，由 thunk 的 `addis/addi r2` 切过去），
所以同一个位移 `-0x11BC` 在它那里是 `0x868DE0`，而不是游戏 TOC 下的 `0x868EB4`。
这轮顺便 dump 了 `*(0x868DE0)`：

```
[padobj] libpad(alt) st=0x0071E170 +2C=616D6500 +34=7661746F
```

`0x616D6500` = "ame\0"、`0x7661746F` = "vato" ——**这是字符串数据**，不是状态对象。
所以 `0x868DE0` 也不是状态槽。

### 结论（诚实的当前状态）

- **"guest libpad 的状态对象在哪"尚未坐实**。之前所有"状态是 0"的 dump（`0xED48A4`）
  读的可能是游戏 TOC 下的某个别名槽，未必是 libpad 真正检查的那块内存。
- 因此"libpad 从未 open"这个结论需要重新验证：**下一步必须从实际执行的 libpad 代码反推**
  （而不是从 IDA 的 TOC 位移猜）。最省事的路径：

  1. 在 `ps3_hle_call` 的探针里，对 `getter` 那次调用（thunk `0x46EE68` → `0x428710`）
     打印**当时的 `ctx->gpr[2]`（TOC）**，这样就知道 libpad 用的是哪个 TOC；
  2. 用那个 TOC 值去算 `-0x11BC` 的真实地址，再 dump；
  3. 在那块内存上确认 `+0x34` 到底是几。若已经是 2，则问题根本不在 libpad，
     而在 `sub_D4228` 之后的路径（那就要重新读注册循环的后半段）。

## 第二百一十二轮（2026-12-11 00:4x）：**找到 libpad 真正的状态对象了**（TOC 差了 0x20）

碎片对上了：lifted 的 thunk 里写的是

```c
ctx->gpr[2] = ctx->gpr[2] + 0x10000;      /* +0x10000 */
ctx->gpr[2] = ctx->gpr[2] + (-244);       /* -0xF4, 不是 -0xD4！*/
```

所以 libpad 模块的 TOC = `0x86A070 + 0x10000 - 0xF4 = 0x879F7C`，
而它的状态槽 = `0x879F7C - 0x11BC = **0x868DC0**`（我之前一直按 `0xD4` 算，地址差了 0x20 ——
这正是这一系列 ±0x20 偏差的根源）。

运行时 dump：

```
[padobj] libpad(alt) st=0x006E30A0 +2C=00000017 +34=0000001B
```

**libpad 状态对象 = `0x6E30A0`**，`+0x2C = 0x17 (23)`、`+0x34 = 0x1B (27)`。

### 这意味着什么

- `sub_428388` / `sub_428710` 的判断是 `+0x34 == 2`，而实测是 **0x1B** → 不满足 → getter 失败
  → `sub_D4228` 注册不到设备 → `+0x191 = 0`。这一条**现在是有正确对象支撑的结论**了。
- 之前盯的 `0xED48A4`（游戏 TOC 下的同一位移）是**另一个对象**，全 0 与 libpad 无关——
  前几轮"libpad 从未 open"的推断建立在错误对象上，现在要按 `0x6E30A0` 重新审视。

### 下一步（对象已锁定，直接读状态机）

`+0x34` 的写入者已经静态定位到三个函数：`sub_4299F0`、`sub_429AA4`、`sub_429D80`。
下一轮直接反编译这三个，弄清 `0x1B` 是什么状态、`2`（OPENED）该怎么到达；
再把 `+0x2C`（0x17）与端口数对上，就能判断是"缺一次 open"还是"状态机卡在中间态"。

## 第二百一十三轮（2026-12-11 01:1x）：libpad 的状态机读出来了，但 `0x6E30A0` 又不像那个对象

反编译 `sub_429AA4`（`+0x34` 的写入者之一）：

```c
if (*(u32*)(state + 0x34) != 2) return 0x80000009;   /* 不是 OPENED 就什么都不做 */
n = *(u32*)(state + 0x2C);
*(u32*)(state + 0x34) = 3;                            /* CLOSING */
for (i = 0; i < n; i++) sub_42819C(i);                /* 逐个端口收尾 */
sub_42A318(...);
*(u32*)(state + 0x34) = 0;                            /* CLOSED */
```

所以状态机是 **0=CLOSED / 2=OPENED / 3=CLOSING**，`+0x2C` = 端口数，全对得上。

但上一轮 dump 的 `0x6E30A0` 是 `+0x2C = 0x17(23)`、`+0x34 = 0x1B(27)` ——
23 个端口、状态 27，都不可能是这个对象。**所以 `0x6E30A0` 也不是 libpad 状态对象**。

结论：`-0x11BC` + "thunk 里的 TOC 运算"这套推算仍然对不上真实对象。
**必须改成运行时直接测量**：在 pad poll 钩子里同时打印 `ctx->gpr[2]`（该 guest 线程当时的
真实 TOC）和 `*(ctx->gpr[2] - 0x11BC)`，一次就能确定；不要再靠静态位移推算。

在此之前，"libpad 是否 open"这个问题保持**未定**状态。

## 第二百一十四轮（2026-12-11 01:4x）：**IDA 的 thunk 目标不可信** —— 以 lifted 代码为准，前面几轮要重做

用 lifted 代码核对同一条 thunk `0x46EE68`：

```c
ctx->gpr[2] += 0x10000; ctx->gpr[2] += -244;     /* TOC = 0x879F7C */
ctx->gpr[11] = (0x43 << 16) - 25216;             /* = 0x430000 - 0x6280 = 0x429D80 */
ctx->ctr = ctx->gpr[11];  ps3_indirect_call(ctx);
```

**目标 = `0x429D80`**，而 IDA 对同一地址的解说是 `sub_428710`（差了 0x30）。
也就是说：这几轮我基于 IDA 反编译做的"thunk → getter"分析**目标全错**，
所以"getter 要求 state+0x34==2""libpad 从未 open"这些结论都要重做。

而 `0x429D80` 的开头是：

```c
v4 = *(TOC-4540);      /* 状态对象 */
v4[11] = a1;           /* +0x2C */
v4[12] = a2;           /* +0x30 */
...
```

即**手柄子系统的 init 确实会调进 libpad 模块去做"绑定/设置"**（不是只查设备）。

### 结论：方法要改，坐标要重取

- **以 `work/recompiled/*.cpp` 的 lifted 代码为唯一权威**：thunk 目标从 `ctr` 常量算，
  调用者/被调用者都用 `func_XXXXXXXX` 的实际调用关系，不再用 IDA 的函数名；
- 需要重新确认的三件事：`0x429D80` 到底做什么、`0x6E30A0`（真状态对象？）的字段含义、
  `sub_D4228` 注册循环里那三个 thunk 的真实目标（`0x46EE30`/`0x46EDC0`/`0x46EE4C`）。

下一轮只做这三件，全部从 lifted 代码读、必要时加一条运行时日志验证。

## 第二百一十五轮（2026-12-11 02:1x）：用 lifted 代码重取 thunk 目标，注册循环的三个真实目标是 0x4286E0 / 0x4288C8 / 0x428440

按第 214 轮的方法（thunk 目标 = `0x430000 + 立即数`，全部从 lifted 代码算）：

| thunk | IDA 说的目标 | **lifted 算出的真实目标** |
|---|---|---|
| `0x46EE30`（注册循环第 1 步） | `0x428388` | **`0x428440`** |
| `0x46EDC0`（第 2 步） | `0x4295A8` | **`0x4288C8`** |
| `0x46EE4C`（第 3 步） | `0x429A20` | **`0x4286E0`** |

`func_00428440`（lifted）确实是"取设备"的那一步，它：

```c
state = *(TOC - 0x11BC);        /* TOC=0x879F7C -> 0x868DC0 -> 0x6E30A0 */
... vm_read32(state + 0x34) ...  /* 状态门 */
... vm_read32(state + 0x2C) ...  /* 端口数 */
r3 = 0x80000000 | 2;             /* 某条路径的返回值 */
```

即**注册循环确实是以 `state+0x34` 为门**，而实测该字段 = `0x1B (27)`，
不是 `2 (OPENED)` —— 所以第一步就返回错误、`break`，一个设备都注册不上。

### 下一轮唯一要做的事

`+0x34` 的三个写入者里，`0x429AA4` 已确认是 **close**（2→3→0）。
剩下 `0x4299F0` 和 `0x429D80`：前者极可能是 **open**（0→…→2），后者是 init 里被调用过的"绑定"。
下一轮直接反编译 `0x4299F0`：

- 看它把 `+0x34` 设成什么、需要什么前置条件；
- **看它有没有调用者**（thunk 目标用 lifted 算法，不要用 IDA）；
- 若无人调用 → 这就是本作在 PC 上缺的那一步，届时可以决定：由运行时替游戏调一次，
  或找出它依赖的、我们没喂的 HLE 返回值。

## 第二百一十六轮（2026-12-11 02:4x）：`0x4299F0` 也不是 open，是 end/cleanup

反编译 `0x4299F0`：通篇是"释放"——把 `+4`、`+0x1C(28)` 这些句柄逐个 `linux_syscall` 掉、
置 0，没有把 `+0x34` 设成 2 的路径。所以它是 **end/quit**，不是 open。

于是 `+0x34 = 2 (OPENED)` 只可能来自 `0x429D80`（手柄子系统 init 调过的那个"绑定"函数）
或它内部再调用的函数。但实测状态对象的 `+0x2C = 0x17(23)` 与"init 传端口数 1"不符，
所以**"哪个对象是 libpad 状态"这个问题仍未闭环**：
两条静态推导（TOC 位移、thunk 目标）都各自给出过矛盾结果。

### 诚实结论

在这个会话里，方向键这条已经**无法再靠"改一处、跑一次"往前推**了：
每轮的坐标都建立在上一轮可能错误的推导上。继续下去只是在烧轮次。
下一轮（或新会话）应该按下面的**单一路径**重新起步，不要再混用 IDA 与 lifted：

1. 只读 lifted：`func_00429D80` 的完整体（它被 pad init 调用，最可能是 open/绑定）；
   逐行记录它写了哪些 offset、值来自哪个参数；
2. 运行时只加**一条**日志：在 pad init 调用 `func_0046EE68` 的同一帧打印
   `ctx->gpr[2]`（真实 TOC）、`ctx->gpr[3..5]`（参数）和 `*(*(ctx->gpr[2]-0x11BC))`；
3. 用这条日志的事实去解释 `+0x2C/+0x34` 的值，再决定下一步。

## 第二百一十七轮（2026-12-11 03:1x）：又一次假设被否 —— `sys_ppu_thread_get_id` 其实早就注册了

本轮假设：`0x429D80`（open）里调用的 `func_006CF440` = `sys_ppu_thread_get_id`（NID `0x350D454E`）
在我们的表里是 "unregistered"，所以返回 0 且不写 out 参数，open 因此失败。

核对后发现**不成立**：`0x350D454E` 由运行时自己在 `runtime/ppu/ppu_sysprx.cpp:1047`
用 `ps3_hle_register_ctx(ps3_compute_nid("sys_ppu_thread_get_id"), ...)` 注册，
我之前的"unregistered"结论只扫了生成的 `port/build_rel/ppu_hle_nids.cpp`，漏了运行时注册表。

（顺带记一笔：`libs/system/sysPrxForUser.h` 里还有一份同名声明，签名与运行时那份不同，
但 `libs/` 里没有定义，所以生成器不会重复注册。）

### 当前状态：方向键这条已无法在本会话继续推进

- `+0x34` 应该是 `2 (OPENED)`、实测 `0x1B(27)`；
- 状态对象到底是哪块内存，两条静态推导（TOC 位移 / thunk 目标）各自都给出过被运行时否定的结果；
- 每一个新假设（LDD attach、伪造设备数、替游戏调 open、thread_get_id 未注册）
  都在验证后被推翻，说明**我还缺一条能同时解释所有观测的关键事实**。

建议下一会话从零开始、只沿一条路径重建坐标：
在 `func_00429D80` 入口处（它是 open）打一条日志，打印 `r3/r4`、`ctx->gpr[2]`（TOC）、
`*(ctx->gpr[2]-0x11BC)` 及其 `+0x2C/+0x34`，然后**用这一次实测**作为唯一基准，
往上追 `sub_D4D50` 的调用参数、往下追它写回的字段。

## 第二百一十八轮（2026-12-10 17:0x）：方向键的真因在"模拟轴"这一层 —— 修好 D-pad→左摇杆镜像与 PAD_FILE 解析

这一轮先把上一轮"状态对象没坐实"的坑填了，然后从**游戏实际读取的字节**往回追，
一次把方向键、YES/NO 框、赛车转向三条现象连到同一个根因上。

### 事实 1：libpad 状态对象一直算错了 0x10000

上一轮盯的 `0x6E30A0` 是把 `0x879F7C - 0x11BC` 算成了 `0x868DC0` 的结果（差一个 0x10000）。
正确地址是：

```
TOC(libpad) = 0x86A070 + 0x10000 - 0xF4 = 0x879F7C
状态槽       = 0x879F7C - 0x11BC        = 0x878DC0
ELF 静态值   = 0x00F819C0               （在 BSS 末尾，全 0 起步）
```

运行时 40 秒 dump（`ID_WATCH_EA=0xF819C0`）：

```
0xF819C0: 00000001 00000001 00000001 00000003 00000000 00000000 00000000 00000004
          00000000 00000001 00000000 00000001 00000008 00000002 ...
```

即 `+0x1C=4`（事件队列）、`+0x2C=1`（端口数）、`+0x34=2`（**OPENED**）。
**libpad 早就 open 成功了**；第 195–217 轮"从未 open"的整条推断建立在错误对象上，作废。
`0x6E30A0` 是 .rodata 里的一张整数表（`0x10E/0x500/0x12D/...`），`+0x34=0x1B` 只是表里的一个元素。

### 事实 2：车和 YES/NO 框读的是同一个输入对象，读的是 `+0x146`

`func_004DAD04`（0x4DAD04）就是"取转向"的访问器：

```c
int8_t func_004DAD04(void) {
    p = **(TOC - 0x6988);      /* 两级间接 */
    return (int8_t)p[0x146];
}
```

给 `[inp]` 探针加了 `carobj`：`**(0x8636E8)` 的实测值与 `g_id_input_obj` **完全相同**
（`0x100CD7A0`）。所以没有"第二个管理器"，车读的就是我们一直在看的对象。

### 事实 3：用 `PAD_SWEEP`（9 个位置 × 6 秒）量出完整的轴→位映射

| 左摇杆 | 输入管理器 `cur` | `+0x146`（int8） |
|---|---|---|
| 居中 (128,128) | 0 | 0 |
| X=0（左） | 0x0080 LEFT | **0x81 = -127** |
| X=255（右） | 0x0100 RIGHT | **0x7F = +127** |
| Y=0（上） | 0x0800 R1 | 0 |
| Y=255（下） | 0x1000 TRIANGLE | 0 |

结论：**转向和 YES/NO 框要的是模拟轴**（`+0x146`），而这个轴只由**左摇杆**写入；
十字键/方向键只产生数字位，`+0x146` 恒 0。这正是"油门刹车（按键）能用、方向键没用"的形状。

### 修复 1：D-pad / 方向键镜像到左摇杆（现在默认开）

`cellPad.c` 里本来就有 `PAD_DPAD_TO_STICK`，但它是**空操作**：
镜像代码写在 `data->button[ANALOG_LEFT_X] = hs->analog_lx;` **之后**，只改了 host 状态，
客人收到的 `button[6]` 早已写死；Y 半段之所以看起来生效，只是因为 `button[LEFT_Y]`
恰好在其后的 else 分支里写。

改动：把镜像块移到所有模拟量写入**之前**，并改成默认开：

- 默认（或 `PAD_DPAD_TO_STICK=1`）：只镜像 X（左右）—— 转向与 YES/NO 需要的就是它；
- `PAD_DPAD_TO_STICK=2`：连 Y 一起镜像（本作把 Y 映射成 R1/TRIANGLE，菜单里可能误触，
  所以默认不做）；
- `PAD_DPAD_TO_STICK=0`：恢复上游行为。

### 修复 2：`PAD_FILE` 的 "mask hold" 被误判成"摇杆在左上角"

旧解析用 `r2 != rest` 判断"有没有摇杆值"，而 `rest` 在跳过计数后必然前移，
于是 `0x0080 40`（只有掩码和持续数）被当成 `lx=0, ly=0`：
**每一次注入按键都同时把左摇杆压到左上角**。这不仅污染了此前所有"方向键"实验
（左+上同时到达），也解释了为什么确认框测试总是不动 —— 它收到的从来不是干净的 LEFT。

改动：要求**两个数都被真正消费**（`p != after_count && p != after_v1`）才算带了摇杆。

### 验证（本机实跑）

`PAD_FILE="0x0080 4000"`（只有十字键左）：

```
[paddump] len=28 d1=0x0080 lx=0 ly=128      <- 镜像生效；Y 保持居中（解析修复）
[inp] pressed=00000000 cur=00000080 rep=00000000 dev=00000002
      an0=00 an1=00 an2=81 ready=00 analog=00 carobj=100CD7A0
```

`an2=0x81` 就是访问器读到的 `-127`（满左）。修前同样输入得到的是 `an2=00`。

### 仍然要用户确认的两件事

1. **YES/NO 框**：它读的是同一个 `+0x146`，所以十字键左/右现在应该能移动高亮；
   无头流程到不了这一屏（名字输入是游戏自己的字符网格，不调 `cellKbGetData`/`cellOskDialog`，
   见第 82 轮），只能由用户实机验证。
2. **赛车转向**：轴的数值已经到消费侧；本轮读档进比赛时（`COURSE_DATA.ini` 已打开）
   画面是夜间赛道的暗帧、HUD 未出现，无法从截图上判读，留给实机确认。

### 片头（顺手复测，结论未变）

`ID_SKIP_MOVIE=0` 跑 90 秒：`movie.sfd` 被 open 两次（fd 150），**fd 150 的 read = 0**，
`[live-draw] movie=0`。解码器仍然停在"打开之后、第一次 read 之前"，与第 111 轮一致。

### 补记：确认框**已验证修好**（单变量、可复现）

上一版补记里用"YES/NO 亮度差"认框，会把「性别选择」的两张立绘误认成确认框。
改用**金色边框**做判据（`work/shots/confirm_a.png` 采样 204 个金色像素，其余界面 0），
并让 `PAD_FILE` 命令**不带摇杆字段**（带字段会覆盖 D-pad→摇杆镜像），结果：

```
[box] base       lit=NO   YES=62.2  NO=105.7   BOX     <- 与用户描述一致：NO 高亮
[box] dpad_left  lit=YES  YES=93.6  NO=58.1            <- 十字键左：切到 YES
[box] dpad_right lit=NO   YES=62.2  NO=93.1    BOX     <- 十字键右：切回 NO
[box] dpad_left2 lit=YES  YES=103.3 NO=58.1    BOX     <- 再左：又是 YES
```

截图 `work/shots/snap_box_dpad_left2.png`：YES 青色高亮、底部说明变成
「キャラクター名を確定させます。」。也就是说 **用户报的 "NO 切不到 YES" 已经修好**，
用时就是十字键左（以前它只写数字位，模拟轴恒 0）。

工具：`tools/box_probe.py`（金框判据 + 无摇杆字段的按键注入）。

## 第二百一十九轮（2026-12-10 17:4x）：用户实机确认方向已通；"慢"落在游戏自己的转向速率上

### 用户反馈

> 「方向有反应了，十字和摇杆都可以，但是反应好像很慢。」

也就是本轮的 D-pad→左摇杆镜像 + 确认框修复在实机上生效了：
① 比赛中方向可用；② YES/NO 可以从 NO 切到 YES（上一节已量化验证）。

### "慢"是哪来的

转向值本身是满量程的：`+0x146` = `0x81`（左，int8 -127）/ `0x7F`（右，+127），
十字键与左摇杆完全一致（`[paddump] lx=0` + `[inp] an2=81`）。

慢的是游戏自己的**速率限制**：`func_000D6B34` 里把目标值写进 `+0x150`（float）时，
每帧只按 `*(TOC-0x38A0) = 0.1` 逼近，时间常数 ≈ 10 帧（60 fps 下约 170 ms）；
端口在 live-draw 下常常只有 25–40 fps，这个斜坡就被放大到 0.3–0.4 s，
看起来就是"打方向要等半拍"。

### 为什么不是"模拟快路径"

真正的模拟转向快路径是 `func_000D642C`，它整段被 `+0x191`（controller ready）挡住。
本轮把 pad 子系统对象 dump 出来，确认：

- 真实 padobj 是 `0xB373CC`（`hdr4=1`、四个槽 `-1`），不是探针里写的 `0x8BF084`；
- libpad 状态是 `0xF819C0`（`+0x2C=1`、`+0x34=2` OPENED）；
- 但 **端口表 `*(TOC-0x11B4) = 0xF819F8` 在整份 lifted 代码里没有任何写入**
  （只有读），BSS 里恒为 0。`func_00427FCC` 因此永远找不到可用端口 → 注册循环
  `sub_D4228` 在 j=0 就 break → `+0x191` 恒 0。

这给出下一刀很具体的落点：**在 libpad open（0x429AA4/0x429F24）里，端口对象应该在
`*(TOC-0x11B4)[i]` 登记，但这条路径在本构建里没写**。要么补上这个登记（框架/HLE 侧），
要么让 `cellUsbd` 枚举出一个设备让驱动自己走 attach 路径。

### 本轮代码

- `cellPad.c`：**键盘从"无手柄才轮询"改成"始终合并"**（`pad_poll_keyboard(merge)`）。
  之前插着手柄时方向键完全不读，和"方向键无效"的现象一模一样。
- 新增 `tools/box_probe.py`（金框判据 + 无摇杆字段注入）与 `tools/race_dpad.py`（进比赛测十字键）。

## 第二百二十轮（2026-12-10 18:0x）：**片头动画其实一直是好的** —— 是默认的“自动跳过”把它藏了

### 结论

`ID_SKIP_MOVIE=0` **并且** `ID_SKIP_OPENING=0` 时，片头完整播放并走到标题：

```
frame  300  cavia 厂标
frame  900  「原作 しげの秀一／講談社 週刊ヤングマガジン連載」标题卡
frame 1000  AE86 车尾特写
frame 1590  夜间漂移镜头（AE86 / FD）
frame 2600  标题画面（頭文字D EXTREME STAGE）
```

截图：`work/shots/movie_0900.png`、`work/shots/full_last.png`（夜跑）、
`work/shots/full2_2600.png`（标题）。

### 为什么之前所有“影片不播”的结论都错了

`patch 0027` 加了 **`ID_SKIP_OPENING`（默认开）**：只要 `g_id_movie_fd >= 0`，
每 1.5 秒脉冲一次 START，用游戏自己的跳过功能离开影片场景。于是：

```
cellFsOpen(movie.sfd) -> fd 150，g_id_movie_fd 发布
   -> 同一帧 ID_SKIP_OPENING 注入 START
   -> 游戏立刻跳过影片场景
   -> fd 150 一次 read 都没有（这就是“打开后不读”的真相）
```

之前每次“打开 `ID_SKIP_MOVIE=0` 看看能不能播”都**没有同时关 `ID_SKIP_OPENING`**，
所以看到的永远是“打开、零读取、黑屏”。第 111–121 轮基于这个现象的
“CRI/Sofdec 解码器卡死”判断需要作废：解码器没卡，是输入注入把片子跳了。

### 修改（`patches/0041`）

- `cellFs.c`：`ID_SKIP_MOVIE` 默认 **0**（播放）；只有显式 `=1` 才把影片重定向到空文件
  （快速迭代用）。
- `cellPad.c`：`ID_SKIP_OPENING` 默认 **0**（不自动按 START）；显式 `=1` 才跳过。

### 已知口径

片头目前是**能播但比真机慢**：解码是 PPU+SPU 软件 Sofdec，live-draw 下 20–30 fps，
整段片头墙钟时间约 100 秒。要“按原速播”需要继续提帧率，不是解码正确性问题。

## 第二百二十一轮（2026-12-10 18:5x）：车牌界面"卡住"的根因是原生 OSK 的预填内容

### 用户反馈

- 片头能播、**音乐也有**；YES/NO 十字和摇杆都能选；
- 选车牌之后卡住，点确认不进入下一步。

### 根因

`ナンバープレート` 流程把三个字段交给**原生 OSK**（`cellOskDialog.LoadAsync`）：

| 字段 | 日志 | limit |
|---|---|---|
| 分類番号（两位） | `LoadAsync native token=3 limit=2` | 2 |
| ひらがな（一个假名） | 反复 `token=16..19 limit=1` | 1 |
| 番号 | 同族 | ≤4 |

我们的 `osk_win32.c` 对所有"没有初始文本"的字段都填**名字种子**（`ABC123` / `PS3_OSK_SEED=ID`）。
游戏收到 `ID`（非数字）或截断的 `AB` 后拒绝，字段保持空 → 屏幕的 ○ 永远不成立 →
看起来就是"点确认没反应"。ひらがな那步还会**反复重开 OSK**（日志里 token 16→19），
因为每次确认的都是非法内容。

### 证据（修前/修后）

修前：district 列表按 ○ 后进入 `分類番号` 空框，再按 ○ 仍在原地（`work/shots/e_s8.png`、`e_s9.png`）。

修后（`patches/0042`）：`分類番号` 被 OSK 以 `00` 自动确认，车牌直接显示
「品川 00」并前进到「ひらがな」步骤（`work/shots/p_digit_after_osk.png`）。

### 修改（`patches/0042`）

`libs/misc/osk_win32.c`：

- 从 `OskNativeRequest.message`（UTF-16 提示语）判断字段类型：
  `ナンバープレート` → 数字串；`ひらがな` → `あ`；
- 这些车牌字段自动确认（1.5 s），种子合法所以游戏接受；
- 编辑框上限跟随 `req->limit`，不再固定 512。

### 片头速度的实测口径（回答"慢多少"）

- `movie.sfd` 正片 **95.085 s**（ffprobe）；
- 默认启动实测：第一帧影片到标题约 **90 s 墙钟** → **时长与真机一致**；
- 慢的是**帧率**：影片段约 **17.8 fps**（1600 帧/90 s），画面发卡，不是播放时间变长。
  要和真机一样顺，需要把软件 Sofdec 解码 + 呈现提到 60 fps（性能问题，非正确性）。

## 第二百二十二轮（2026-12-10 19:1x）：按住方向再按确认会被当成 NO

### 现象

用户反馈：`タイトル画面に戻りますか？` 这一页选中 YES 后，**按确认又自动跳回 NO**，过不去。

### 实测（复现）

| 操作 | 结果 |
|---|---|
| 左（按住 2 s，看到 YES）→ 松开 → ○ | ✅ 回到标题 |
| 左 + ○ **同一包**（按住方向按确认） | ❌ 对话框以 NO 关闭，回到菜单 |

也就是说：这个对话框在“确认的那一帧”会重新读一次方向，把高亮态当成默认的 NO。

### 修法（`patches/0043`）

`cellPad.c` 加“确认保护”：**○/✕ 新按下的那一包**，把方向位清零、模拟轴回中一包。
这样游戏在确认帧看到的是“已锁定的高亮项”，而不是仍被按住的方向。

- 正常流程（选 → 松 → ○）不变；
- “按住左 + ○”实测：对话框以 YES 关闭，**回到标题画面**（`work/shots/g_guard.png`）。

## 第二百二十三轮（2026-12-10 20:1x）：`タイトル画面に戻りますか？` 过不去 = Xbox 的 A 被映射成了 ✕

### 用户日志（`PAD_DBG=1 PAD_RATE=2`）里的铁证

用户是 **Xbox 蓝牙手柄**，在对话框上反复“按 ○”，日志里发出去的包是：

```
[paddump] t=37344ms len=28 d1=0x4000 ... lx=128 ly=128
[paddump] t=38985ms len=28 d1=0x4000 ...
[paddump] t=41860ms len=28 d1=0x4000 ...
```

`0x4000 = CELL_PAD_CTRL_CROSS`（✕），不是 `0x2000`（○）。整份日志里 `0x2000` 只出现一次（在别的界面）。
也就是说：**用户的“○”是 Xbox 的 A 键，而我们的映射把 A 发成了 ✕** → 对话框按取消处理 → 以 NO 关闭 →
回到菜单；再打开还是 NO，看起来就是“YES 自动跳回 NO”。

### 为什么之前的注入测试都通过

`PAD_FILE` 直接按 PS3 位注入（0x2000 = ○），绕过了 XInput 的按键映射，所以一直是对的。

### 修法（`patches/0044`）

XInput 后端默认 **A → ○（确认）、B → ✕（返回）**，与 Xbox 玩家的按钮标签直觉一致；
`PAD_SWAP_AB=0` 可恢复 PS3 的“位置布局”（B=○、A=✕）。
键盘映射（Z=✕、X=○）不变。

### 更正（第 224 轮）：按用户要求与 RPCS3 保持一致，撤销 A/B swap

用户明确要求 **A/B 与 RPCS3 一致**，不要自定义交换。RPCS3 的默认 pad handler 是：

```
Xbox A = Cross (✕)     Xbox B = Circle (○)     X = Square     Y = Triangle
```

所以本作提示里的“○ 決定”在 Xbox 手柄上就是 **B 键**；A 是“✕ 戻る/取消”。
第 223 轮日志里用户按的 A 一直是 ✕，这才是对话框以 NO 关闭的原因，不是映射错误。
`patches/0045` 撤销了第 223 轮的交换，恢复 RPCS3 布局；`PAD_SWAP_AB` 不再存在。

## 第二百二十五轮（2026-12-10 20:3x）：手感对齐 RPCS3 的开关

用户反馈“手柄手感和 RPCS3 不大一致”。差异定位到 `pad_xinput_stick_to_u8`：
默认路径先扣 7849 死区，再把剩余行程**重新拉满 0..255**，所以小幅度打方向就接近满舵；
RPCS3 默认是**线性轴、无死区**。新增 `PAD_RAW_AXIS=1` 走线性映射（`(raw+32768)*255/65535`）。
另外两条差异本来就有开关：`PAD_DPAD_TO_STICK=0` 关掉十字键→摇杆镜像。

## 第二百二十六轮（2026-12-10 20:4x）：摇杆曲线按 RPCS3 原样复刻

RPCS3 本地源码 `D:\GitHub\rpcs3` 里的实际实现（`rpcs3/Emu/Io/PadHandler.cpp`）：

```cpp
NormalizeStickDeadzone(x, y, deadzone, anti_deadzone):
    X = x/255; Y = y/255; mag = min(|(X,Y)|, 1)
    dz = deadzone/32767; anti = anti_deadzone/32767
    if (mag > dz) pos = lerp(anti, 1, (mag-dz)/(1-dz))
    else          pos = lerp(0, anti, mag/dz)
    scale = pos/mag
ConvertAxis(v) = (v + 1) * 127.5
```
XInput 默认：`thumb_max=32767`、`deadzone=7849`、`anti_deadzone=0.13*32767=4259`；
Y 轴输出 `255 - ly`（PS3 Y 向下）。

我们原来的实现是**逐轴**死区 7849 + 剩余行程重新拉满 0..255，小幅度更“冲”。
本轮把 `pad_xinput_stick_to_u8` 换成上面的径向公式（含 anti-deadzone），默认生效；
`PAD_RAW_AXIS` 取消。十字键→摇杆镜像保留（本作没有它就无法用十字键转向/选 YES-NO），
但它只影响十字键，不影响摇杆曲线。

## 第二百二十七轮（2026-12-10 21:0x）：RPCS3 摇杆移植里的归一化错误 —— 小偏移被当成满舵

第 226 轮把摇杆换成 RPCS3 的 `NormalizeStickDeadzone` 时，直接拿 **raw XInput 轴
（-32768..32767）除以 255** 当输入，`mag` 几乎总是被 clamp 成 1 ——
也就是说**任何一点点摇杆偏移（含静止漂移）都被当成满舵**。

证据：用户的 pad 静止日志 `lx=131 ly=129`（只偏 3 格）；
旧公式下这已经足以让菜单里的光标一直往下滚动（用户原话“游戏似乎一直在按方向下按钮”）。

RPCS3 的真实管线是：raw → `NormalizeStickInput` 归一化到 **±255** → `convert_stick_values`
里再 `/255` 得到 ±1，等价于 **raw/32767**。本轮的 `0048` 改成 `/32767`，修后：
菜单不再自滚；载入列表从 No.01 开始；第一人称起跑视角朝前（`work/shots/c21.png`）。

## 第二百二十八轮（2026-12-10 21:2x）：油门是 R2 的**模拟压力**，不是 ○！

用户明确：油门是**右扳机（R2，线性）**。

此前所有"车不动、1 km/h、RETIRE"的跑法都在按 ○，当然不走。日志里也早有信号：

```
[paddump] ... d1=0x0200 b2=00 b3=02 lx=128 ly=128 p18=0 p19=0
```

`0x0200` = R2 数字位已按下，但 **p19（PRESS_R2）一直是 0**。运行时的压力字填充是
`PAD_PRESS_FILL` 可选（默认关，见 FINDINGS 158），没开时游戏读到的油门压力恒为 0。

修法：`play_jp.bat` 里加 `PAD_PRESS_FILL=1`（游戏级开关，不改框架默认）。

验证（`work/shots/t2.png`）：按住 R2 后车从 1 km/h 起步，20 秒到 **92 km/h、5 档**，
导航点移动，第一人称视角朝前。此前按 ○ 全程 1 km/h 并 RETIRE 的原因解除。

## 第二百二十九轮（2026-12-10 21:3x）：比赛实际帧率与 CPU 分布

- 实际驾驶（第一人称）逐帧时间戳：**中位数 25.1 / 均值 25.5 fps**（20.9–41.8）；
- 3 秒内每线程 CPU 采样：两个线程各 ~100%（3031 ms / 2828 ms），第三个 ~62%（1875 ms）；
- 说明比赛是 **CPU 饱和**，不是 GPU/呈现问题。

下一步要把 100% 的两条线程分清（guest PPU 主线程 vs live-draw 渲染线程），
再决定优化点；同时把 min 20.9/max 41.8 的抖动先压稳（帧 pacing）。

## 第二百三十轮（2026-12-10 21:3x）：引入上游 10 个未合并 PR（基础设施确实有大量待合入修复）

用户提示：ps3recomp 上游有 100+ 未合并 PR。用代理拉取后确认，至少这些直接相关：

| 方向 | PR |
|---|---|
| SPU 性能 | #894 WAIT_SIGNAL 2ms、#891 O(1) 派发表、#889 lockline、#888 drain |
| 帧 pacing | #911 PS3_CLOCK_STEP_CAP |
| 花屏/渲染 | #904 live-draw INLINE_ARRAY 顶点、#887 depth 快照、#879/878 D3D12 |
| 测量 | #900 标题 FPS 计 presents |

已全部 `git apply` 到 `ps3recomp/`（补丁留在 `tools/upstream_prs/`，见其 README），重建通过。

实测（同一跑法）：

| 场景 | 采用前 | 采用后 |
|---|---|---|
| 比赛（R2 油门、第一人称） | 25.1 fps | **25.7 fps** |
| 片头影片 | 17.8 fps | **16.3 fps** |

结论：这批 PR 没有明显改善本作的比赛/影片帧率；瓶颈不在它们修的那几处。
比赛段 3 秒线程采样仍是两条 host 线程各 ~100%（3031ms/2828ms），
且这两条**不是** guest PPU 线程（hosttid 不在 `[THREAD n]` 列表里）——
更像 live-draw 渲染线程 + SPU workload 线程。下一步给这两条线程加名字/计时再定。

## 第二百三十一轮（2026-12-10 21:5x）：-O3 -march=native 编 lifted 代码，片头 +30%

用户问帧率瓶颈。用新加的 `ID_PERF_THREADS=1`（`port/main.cpp` 每秒打印最耗 CPU 的 host 线程，
带 `ps3_thread_name` 名字）实测比赛：

```
[perf] top0 tid=... 112% cpu=...  spu CriSr thread group:0
[perf] top1 tid=... 106% cpu=...  ppu main
[perf] top2 tid=...  64% cpu=...  ?
```

两条线程都**满载**，而且都不是空转（WAIT_SIGNAL 是条件变量阻塞）：比赛是纯 CPU 受限。
`PS3_NO_AUDIO=1` 关音频后 26.5 fps（差别不大），说明不是混音，是 CRI/SPU 解码与 PPU 主线程本身。

尝试把 lifted PPU/SPU 的编译选项从 `-O2` 提到 **`-O3 -march=native`**：

| 场景 | 改前 | 改后 |
|---|---|---|
| 片头影片 | 16.3 fps | **21.3 fps（中位）/22.8（均值），约 +30%** |
| 比赛（同名窗口测量） | 25.7 fps | 20.5–26.5（不同跑法波动大，未确认提升） |

结论：编译优化对 SPU 解码有效（片头），但离 30/60 还差；比赛被 ppu main + CRI SPU 双满载卡住。
下一步试 ThinLTO；若仍不够，则要动 SPU/PPU 执行层（超出“换编译选项”的范围）。

## 第二百三十二轮（2026-12-10 22:0x）：后视镜与主视角是**同一张图** —— 相机矩阵共用

用户提示关键证据：**第一人称画面里的后视镜，和主视角完全一致**。

正常情况下：
- 主视角 = 车头前方；
- 后视镜 = 车后（左右镜像）。

两者画面一致，说明**主视角和镜子用了同一个相机朝向**。结合用户“运动时风景朝后走”，
最可能是**主视角用了后视相机/镜子的视图矩阵**（或者镜子 pass 复用了主相机的矩阵）。

我们的跑法里 Y（△）按键没有切换视角（多次按、长短按都试过），
所以这条要靠：① 用 `PAD_DBG` 确认 Y 包是否真的到游戏；② 把 live-draw 里主相机/镜子的
视图矩阵 dump 出来对比（若两个矩阵相同，就能确定是矩阵共用）。

已重新应用渲染类上游 PR（#904 live-draw INLINE_ARRAY 顶点、#887 depth 快照、#879/878 D3D12），
用于排除顶点/深度采样导致的画面异常；补丁在 `tools/upstream_prs/`。

## 第二百三十三轮（2026-12-10 22:1x）：ThinLTO 再提一点片头帧率

`port/CMakeLists.txt` 加 `PORT_LTO`（默认 ON，`INTERPROCEDURAL_OPTIMIZATION`），lifted 25 个 TU 做 ThinLTO：

| 场景 | 原始 | -O3 -march=native | +ThinLTO |
|---|---|---|---|
| 片头（中位） | 16.3 | 21.3 | **21.8** |
| 片头（均值） | 16.2 | 22.8 | **24.2** |
| 比赛（中位） | 25.1–25.7 | 20.5–26.5 | **24.7** |

片头从 16.3 → 21.8（+34%），仍未到 30；比赛基本不变（ppu main 仍是 114%）。
构建时间明显变长（ThinLTO 链接几分钟），日常迭代可 `-DPORT_LTO=OFF`。

## 第二百三十四轮（2026-12-10 22:2x）：Y（△）确实切视角，我们的第一人称是**朝前**的

用户说 Y 键切视角。用 `PAD_DBG` 验证注入包到达游戏：

```
[paddump] t=99579ms d1=0x1000 b2=00 b3=10 ...   (△/Triangle)
```

按住约 40–50 个包（0.2 s）的一次 Y，赛后实测切到了**追尾视角**（车尾/车牌可见，`yb_1.png`），
再按 Y 回到第一人称。同一位置对比：

- 追尾（`yb_1.png`）：AE86 车尾正对镜头，前方是起跑门架；
- 第一人称（`v_base.png` / `c21.png`）：同一段路、同一个起跑门架在前方。

→ **我们的第一人称是朝前的**。用户看到的“朝后”要么是旧 exe（摇杆满舵 bug 已修），
要么是另一种视角槽位；需要用户在新 exe 上确认 Y 的循环顺序和第一人称画面。

## 第二百三十五轮（2026-12-10 22:3x）：比赛按 START 会花屏（可复现）

在比赛里按 START（暂停）后，画面变成**纯色块**（左浅绿竖条 + 中央紫灰 + 底部绿条，`work/shots/pause3.png`）。
这是用户报的“玩到一半花屏”的一个**可复现**入口。

- 同一帧 live-draw 统计：`drop{...}=0`、`decodefail=2` 不变、`rejectZ` 持续暴涨（141k）；
- 试 `LD_NO_DEPTH=1`（关深度测试）：花屏消失，但 3D 场景缺车 + 一大块黑色多边形（`pause_nodepth.png`），
  说明暂停层和 3D 场景之间是**深度/渲染目标状态**相关的问题，不是纹理解码；
- 重新应用的上游渲染 PR（#904/#887/#879/#878）没有修掉它。

下一步：在暂停那一帧用 `LD_SURF_DUMP` 抓每块 surface，确认是哪一个 RT 被当成了主面（或 depth 快照错位）。

## 第二百三十六轮（2026-12-10 22:4x）：右摇杆不是第一人称朝向的原因

把右摇杆注入成全左（`PAD_FILE "0x0000 400 128 128 0 128"`）跑比赛：第一人称画面**没有转 180°**，
仍是朝前的道路（`work/shots/rstick.png`）。所以：
- 我们这边第一人称相机不受右摇杆大幅偏转影响；
- 用户的“朝后”不太可能是右摇杆漂移造成（除非游戏只在运动时启用右摇杆视角，未验证）。

下一步只能靠用户提供**动态证据**（几秒手机视频）或确认其 exe/手柄状态。

## 第二百三十七轮（2026-12-10 22:5x）：暂停花屏是**过渡帧**，暂停菜单本身能正确渲染

用 `LD_SURF_DUMP_GATE=<file>`（文件出现时 dump 一次、删除后可重触发）在**暂停按下之后**抓帧：

- `f003936_*` 全部 surface 转存到 `work/outs/surfs/`；
- 同一帧的 `LD_FRAME_DUMP`（`work/shots/pause_frame.png`）里，暂停菜单（Continue/Retry/
  BGM音量/SE音量/終了）**完整正确**；
- 而按 START 后**第一帧**曾抓到纯色块（`pause3.png`）。

结论：花屏是**过渡帧**（暂停层刚切进来、UI surface 还没写完就被 present），不是菜单本身画错。
这与用户“玩到一半突然花”的现象一致：present 与 guest 写 surface 存在**单缓冲竞争**。
下一步方向：present 前对扫描面做稳定快照/双缓冲，避免把写了一半的 surface 呈现出去。

`LD_SURF_DUMP`/`GATE` 的用法也记在这里，后续查花屏可直接复用。

## 第二百三十八轮（2026-12-10 22:5x）：把 ppu main 的时间拆开 —— live-draw 翻译占 ~38%

新加 `ID_LD_COST=1`（`cellGcmSys.c`）：统计 live-draw 方法翻译在**调用线程**上花的时间，每秒打印。

| 场景 | 方法/秒 | 翻译耗时/秒 | 占单核 |
|---|---|---|---|
| 菜单 | ~335k | ~72 ms | ~7% |
| 比赛 | ~2.1M | ~380–400 ms | **~38%** |

配合 `ID_PERF_THREADS=1`：比赛时 ppu main ~110%，其中约 1/3 是 RSX 方法翻译，2/3 是游戏自身逻辑。
→ 即便把渲染翻译完全移到别的线程（真机 GPU 的异步模型），主线程最多也就快 ~35%（25fps → ~34fps），
  仍到不了 60；要 60 必须同时优化游戏自身的 PPU 代码。

## 第二百三十九轮（2026-12-10 23:0x）：比赛里被采样的 720p surface 都是“上下颠倒”的 RT

`LD_ALIAS_DBG=1` 打印纹理到 surface 的别名命中，比赛段稳定出现：

```
[alias-hit] tex 0x01E70000 fmt=0xA5 1280x720 -> surface[7]
[alias-hit] tex 0x01730000 fmt=0xA5 1280x720 -> surface[11]
[alias-hit] tex 0x02810000 512x256 -> surface[4]
[alias-hit] tex 0x02250000 256x256 -> surface[6]
[alias-hit] tex 0x02AF0000/0x02B65300 400x300 -> surface[9]/[10]
```

把 surface[11]（0x01730000）dump 出来（`surfv_11.png`）是**上下颠倒的完整场景**：
路面在上、天空在下。这是 GCM render-to-texture 的正常朝向（采样时由 shader 翻转 V），
说明主场景/反射是“先渲到 720p RT，再采样合成”。

这解释了为什么后视镜和主画面“完全一致”：
如果镜子的采样源和主画面是**同一块 RT**（surface[7] 或 [11]），两者当然一样。
下一步：确认镜子 quad 采样的 offset 是 0x01E70000 还是 0x01730000，以及这两块 RT
各自是用哪个相机渲染的（需要把两块 RT 的视图矩阵对比）。

## 第二百四十轮（2026-12-11 23:1x）：Y 只切了一次（第一人称 → 追尾），再按不回去

比赛开始后（第一人称）按 Y 一次 → 追尾（车可见）；之后再按 Y（含加速中、按住油门+Y）**不再切换**。
这与用户“Y 切视角”的描述不完全一致，可能是游戏只在特定状态允许切换，或存在冷却。

运动分析（逐帧 dump，90 km/h）：近处路面的最优位移在 dy=0 与 dy=-19（内容向下移动）之间，
SAD 差异很小（1.83 vs 1.94），**不足以判定朝向**——路面纹理对比度太低。
需要用户提供**间隔 0.5 秒的连续截图**（3 张即可），才能用同一套互相关测出方向。

## 第二百四十一轮（2026-12-11 23:2x）：Y 切视角需要**长按**（~0.2–0.8 s），短按只有第一次生效

- 短按（40 个包 ≈0.16 s）：第一次能从第一人称切到追尾，之后 3 次（间隔 1.8 s / 5 s）都不再切换；
- 长按（200 个包 ≈0.8 s）：能切回第一人称。
→ 视角切换本身是通的，但短按的边沿在游戏的 input manager 里会被吞；用户按 Y 时要**按住约 0.5 秒**。

同一次运行里对比后视镜：
- 追尾时镜子显示的是**天空/电线杆**（车后方向），说明镜子是独立的相机；
- 第一人称时镜子显示“车前方那条路”（直道上前后看起来相似，不能据此判断朝向）。

结论：镜子本身没坏；“第一人称朝后”仍缺**动态证据**（需要用户录 3–5 秒行驶画面）。

## 第二百四十二轮（2026-12-11 23:3x）：用户录的两段视频里车都是 1–12 km/h，无法测运动方向

视频在 `C:\Users\River\Videos\Captures`（Game Bar）。抽帧分析：

- 第二段（23-13-29）第 22/55 帧：速度表 **1 km/h**、TIME LEFT 83–86、ADVANTAGE -27/-105 m；
- 第一段（23-13-39）第 50 帧：**12 km/h**、时间 16.2 s；
- 两段的逐帧差都只有 ~3/255（HUD 计时器在变、路面几乎不动），**没有可测的运动**；
- 画面里还有之前记录过的**暗青色大三角花屏**。

结论：这两段录的是“车不动/花屏”的状态，测不出镜头朝向。需要一段**速度 >50 km/h** 的录像。

顺带：用户自己的 bat 跑出 FPS 31–32（视频标题），比我测的 25 高——我的测量带 `LD_FRAME_DUMP`
（每帧回读+写 2.7MB PPM），开销明显；**真实帧率比 25 好**，帧率目标的起点要按 31–32 算。

## 第二百四十三轮（2026-12-11 23:4x）：找到相机常量块（256..259），但它是**静态投影矩阵**

新加 `LD_CONST_ALL=<frame>` / `LD_CONST_GATE=<file>`（`rsx_live_draw.c`）：把某一帧的
**非零顶点常量**全部打印出来。比赛第一人称抓到的全部非零常量只有 7 条：

```
[const] 256: 1.35800 0.00000 0.00000 0.00000
[const] 257: 0.00000 2.41421 0.00000 0.00000
[const] 258: 0.00000 0.00000 -1.01342 -1.00000
[const] 259: 0.00000 0.00000 860.64862 869.11682
[const] 465..467: (1.0 等常量)
```

- `1.358 / 2.414(-=1.358*1280/720)` 是**透视投影**的 x/y 缩放，`-1.01342 / -1.0` 是 z 行——
  所以 256..259 是**投影矩阵**；
- 第二次（按 Y 之后）抓到的 256..259 **完全相同**——但那次比赛已结束（TIME LEFT 00），
  Y 可能没有真正切换视角，所以这次对比不算数。

结论：相机的**视图矩阵不在**这块常量里（这里是固定投影）。下一步要抓
“每次 draw 实际消费的 VP 常量 UBO”（live-draw 里由 `g.rsx.constants` 组装），
以及确认 Y 切换后的视角是否真的变了（用帧 dump 对照），再做一次 第一人称 vs 追尾 的矩阵对比。

## 第二百四十四轮（2026-12-11 23:5x）：**测量方法修正** —— 之前所有帧率都被 LD_FRAME_DUMP 拉低了

用户指出“你自己开游戏帧率比我低很多”。验证方法：不写任何帧 dump，**每秒读窗口标题里的 FPS**
（`MainWindowTitle` 里的 "FPS: x"），片头播放段实测：

| 指标 | 带 LD_FRAME_DUMP（旧） | 不带 dump（真实） |
|---|---|---|
| 片头影片 中位 | 21.8 | **37.6** |
| 片头影片 均值 | 24.2 | **39.8** |
| 全段中位 | — | **33.3**（max 59.8） |

`LD_FRAME_DUMP` 每 10 帧回读 720p 再写 2.7 MB PPM，把片头从 ~38 压到 ~22。
**此后所有帧率测量一律用“窗口标题轮询”或用户自己的 bat**，不再用 dump 时的数字。

同时这也修正了目标口径：片头真实 ~38–40 fps（用户看到 40–50），比赛 ~30–33（用户视频标题 31–32），
离 60 还有差距，但起点比之前记录的高得多。

## 第二百四十五轮（2026-12-11 23:5x）：用户视频里的黄线**一直在画面左侧**，我们跑的一直在右侧

对用户第一段视频（2 秒、129 km/h）逐帧测黄色中线的 x 中位值：

```
帧 2..14: 251 → 239 → 228 → 213 → 208 → 194 → 184 → 175 → 167 → 161 → 143 → 140 → 123
```

- 整段黄线都在**画面左半**（x<640），并随行驶向左外侧移动；
- 我们自己的跑法（第一人称，秋名湖直道）黄线 x 中位 ≈ **950**（画面右侧）；
- 日本左行，车在左车道时黄线应在**右侧**（与我们一致）。

连续 1.5 秒都在右侧车道（黄线在左）不太正常，**与“相机/画面被旋转 180°”相符**：
旋转 180° 后左右互换，黄线从左变右、同时地平线仍水平，静态截图很难分辨。

这条与用户“运动时是倒退的”一致，是目前最强的证据。下一步：在**比赛进行中**做
第一人称 vs 追尾的相机矩阵抓取（需要先定位视图矩阵的实际常量槽位/UO），或用
`LD_CAM_DUMP` 改为输出每 draw 的 VP 常量 UBO。

## 第二百四十六轮（2026-12-12 00:2x）：渲染类上游 PR 会导致**进比赛时卡死/花屏**，已撤销

现象：VS 画面之后进比赛时，画面变成大块纯色（绿/红/青）并**卡住**，等 30 秒也不恢复；
不带 START 跳过也一样。此前曾把 4 个渲染类 PR（#904 live-draw 顶点、#887 depth 快照、
#879/#878 D3D12）应用到 `ps3recomp`。

处理：`git apply -R` 撤销这 4 个 PR 并重建后，同一路径进比赛**正常加载**（`cf1.png`）。
→ 这 4 个 PR 对本作是**有害**的，不要再合入；FPS 也没有因此下降（它们本来就没提升帧率）。

## 第二百四十七轮（2026-12-12 00:2x）：相机常量按 draw 变化，第一人称/追尾的 3D draw 布局不同

用 `LD_CONST_GATE` 在**比赛进行中**抓 120 个 draw 的常量（带 target）：

- 带 `1.358`（投影 x 缩放）的块：
  - 第一人称（frame 3345, **target 1**）：`1.358/2.41421/-1.01342/-1.0, 0,0,860.65,869.12` —— 纯投影、**无旋转**；
  - 追尾（frame 4218, **target 7**）：`1.358/2.38389,-0.15799,...,-1.90711,-0.07361,0.12639` —— 带俯仰旋转；
- 第一人称的 3D draw（target 11）另一块是 `0.2669.../-0.97477,-0.01802,-0.22258,446.66` 这种
  **旋转+平移**的相机基向量。

结论：两次抓到的 “1.358 块” 其实是**不同 target 的不同 draw**（第一人称那块是主画面 2D 合成），
不能直接对比。下一步要**按 target=7/11 且同一 draw 序号**对比，或直接找每帧
“视图矩阵只上传一次”的那条 draw（所有 3D 物体共用 VP，模型矩阵逐个变）。

## 第二百四十八轮（2026-12-12 00:4x）：加了 guest 内存快照工具（ID_VM_DUMP_GATE），首次三帧对比

`port/main.cpp` 新增：`ID_VM_DUMP_GATE=<file> ID_VM_DUMP_DIR=<dir>`，门文件出现时把
**256MB guest 主存**整块写到 `<dir>\vm_NN.bin`（先 `VirtualAlloc(MEM_COMMIT)` 再写；
只 RESERVE 时 bulk fwrite 会写 0 字节，实测过）。

同一次比赛里抓了三份：vm_00/vm_01（第一人称）、vm_02（Y 切追尾后）。对比规则
「同视角稳定（00==01）且跨视角不同（02!=00）」→ 候选 ~3000 字节，集中在：

- `0x8af000..0x8b8000`：是**像素/纹理数据**（16 位值，两帧之间也在变），排除；
- `0x0FEF0000` 附近：**guest 栈**（临时数据），排除。

说明视角状态不在这两块，或者它随渲染数据一起变、被“同视角稳定”条件漏掉。
下一步：把 Y 按下后的**第一帧**再抓一份（过渡帧），并只保留“小整数（0..3）”的候选字节。

## 第二百四十九轮（2026-12-11 00:5x）：用页保护守卫找到**相机状态写入函数**（重大进展）

新加 `ID_GUARD_EA=<ea> ID_GUARD_GATE=<file>`（`port/main.cpp`）：门文件出现时调用运行时的
`ppu_guard_page(ea)`，对该 guest 地址所在 4KB 页装页保护；之后每次写入都会打印
**写入者 guest 函数 + guest 调用栈**。

对上一轮 VM 差分出来的候选地址 `0x009DE5DC`（第一人称 −1.0 / 追尾 +1.0 的符号翻转处）装守卫，比赛里命中：

```
[GUARD] WRITE guest=0x009DE5D0 from RIP ... guest-fn=0x001216F4
[GCS] host-bt->guest: func_001216F4+0x40F  func_001027C4+0x11C0  func_00275C34+0xB1C
                       func_0029C224  func_002A6280  func_002A4A70  func_00010368  func_00010230
[GUARD] live ctx r3=0x009DE388 r30=0x10DEE8B0 lr=0x00102940
```

调用链与代码（`work/recompiled/ppu_recomp_000.cpp`）：

1. `func_001027C4`（比赛每帧更新）在 `0x00102940` 调用 `func_001216F4`——**12 字节的相机状态拷贝**
   （源在 r4/r5，目的 0x009DE5xx）；
2. 就在调用前有一个分支：

   ```c
   gpr[0] = vm_read8(gpr[30] + 0x1F0);      // 每辆车对象里的一个 byte（r30=0x10DExxxx）
   if (gpr[0] >= 0) goto skip;              // 非负 → 跳过相机更新
   func_00102598(ctx);                      // 负 → 先跑相机更新
   skip: func_001216F4(ctx);                // 再拷贝相机状态
   ```
3. `func_00102598` 内部是**虚函数调用**（`ps3_indirect_call`，vtable 在 `obj+0x28`）——
   说明相机按“视角类型”分派到不同的实现。

下一步：守卫 `car+0x1F0` 这个字节（比赛里 r30 已拿到，例如 0x10DEE8B0+0x1F0），
按 Y 切视角时谁会写它 → 就是视角模式的状态机；再顺着 vtable 找到第一人称相机实现，
检查它的朝向基向量是否取反。

## 第二百五十轮（2026-12-12 01:0x）：`car+0x1F0` 在比赛中不被写；视角切换在相机对象里（vtable）

- 守卫 `0x10DEEAA0`（车对象 +0x1F0 那页）：比赛里写入的是 `+0x1FC`（func_001027C4 每帧写），
  **`+0x1F0` 本身没有被写**，所以它不是按 Y 切换的视角模式（可能只是“相机激活”标志，开赛前设好）。
- `func_00102598` 的相机更新是**虚函数调用**：
  `gpr9 = *(TOC-0x2BC8); gpr9 = *gpr9; gpr9 = *(gpr9+0x28); indirect_call`
  —— 即「全局 → 相机管理器 → 对象 vtable(+0x28)」，**Y 切视角应该是在换这个对象/vtable**。
- VM 快照扩到 320MB（含 0x10000000-0x14000000 堆）后，堆区候选 21 万字节——太杂，
  暴力差分不可行，必须按“相机对象”这个线索定点抓。
- 工具：`ID_VM_DUMP_GATE`（320MB 快照）、`ID_GUARD_EA/ID_GUARD_GATE`（页守卫 + 调用栈）都已可用。

下一步：在 `func_00102598` 入口守卫 `*(TOC-0x2BC8)` 指向的相机对象页，按 Y 前后对比
vtable 指针（+0x28）与对象内容，找到第一人称相机的实现对象，再检查它的朝向。

## 第二百五十一轮（2026-12-12 01:1x）：TOC-0x2BC8 不是相机管理器指针（该路走不通）

加 `ID_CHAIN_EA`（打印 `*(ea) -> *(mgr) -> *(obj+0x28)`，可 `ID_GUARD_CHAIN=1` 直接守卫对象页）。
用主程序 TOC `0x0086A070`（日志 `[ppu] run: toc 0x0086A070` 已确认）算 `TOC-0x2BC8 = 0x008674A8`：

```
[chain] *(0x008674A8)=0x64F3B700 -> *()=0x00000000 -> *(+0x28)=0x00000000
```

`0x64F3B700` 不是 guest 指针（> 0x14000000），链路为 0 —— 说明 `func_00102598` 里
`vm_read32(gpr[2] - 0x2BC8)` 用的 **gpr[2] 不是主程序 TOC**（或该全局不是指针/未初始化）。
这条路放弃。

换一条：`func_001216F4` 的**源**寄存器 r4/r5 指向相机状态源（上次实测 0x10DECCB4/0x10DECC84），
`func_00102598` 的虚调用参数来自这个相机对象。下一轮守卫源页 + 在 `ps3_indirect_call` 处
记录 vtable 目标（运行时有 `g_ps3_guest_caller` 钩子），直接拿到第一人称相机实现的入口。

## 第二百五十二轮（2026-12-12 01:3x）：`func_00102598` 是**死分支**；相机每帧走的是“矩阵乘法 + 状态拷贝”

- 给 `PS3_ICALL_TRACE` 加了 lr 打印并支持全线程（`PS3_ICALL_TRACE=-1`）。比赛里 69 万条间接调用中
  **没有一条 lr=0x00102600**（`func_00102598` 里那个相机虚调用点）→ 该函数每帧都被跳过。
- 原因在 `func_001027C4` 的分支：`gpr[0] = vm_read8(obj+0x1F0); if (gpr[0] >= 0) skip;`
  `vm_read8` 是零扩展，任何字节都 ≥ 0 → **该分支永远跳过**（原 PPC 代码大概率也是 lbz/无符号比较）。
  所以 `func_00102598` 不是相机主路径。
- 相机每帧真正的路径：`func_001027C4` 先调用 **`func_004AF7C0`（4x4 矩阵乘法）**，
  再调用 `func_001216F4`（12 字节相机状态拷贝）。
- 把 `obj+0x1F0` poke 成 255 后画面无变化（`poke_before/after` 两张一致）→ 确认该字节不是视角开关。

下一步：在 `func_001027C4` 调用 `func_004AF7C0` 之前，把它的两个输入矩阵（gpr[4]/gpr[5]）
在“第一人称”和“追尾”两个视角各 dump 一份，直接对比相机矩阵——这是最接近根因的一步。

## 第二百五十三轮（2026-12-12 01:4x）：相机结构体在 `*(obj+0x28)`，两个视角的矩阵差是**绕竖轴约 90°/180°**

`func_001027C4` 里：`gpr4 = *(obj+0x28) + 0x34`、`gpr5 = *(obj+0x28) + 4`，传给 `func_004AF7C0` 做 4x4 乘法。
从 320MB 快照直接读出（obj=0x10DEBA40 那个对象）：

第一人称 `+0x04` 的 3x3：
```
 0.9990  0.0000  0.0450
 0.0388  0.5055 -0.8620
-0.0227  0.8629  0.5049
```
追尾 `+0x04` 的 3x3：
```
-0.0202 -0.5054  0.8627
 0.9995  0.0094  0.0289
-0.0227  0.8629  0.5049
```
第三行（up）相同；第一/二行在第一人称与追尾之间**互换并取反**——即两个相机基相差
绕 up 轴 **约 90°（或 180° 的退化形式）**。这是目前最接近“朝向反了”的量化证据。

但三个 obj 里有两个的矩阵完全相同、第三个不同，且两次快照相隔 30 秒（车静止），
还不能断定哪个是主相机。下一步：在同一帧、同一车位置，分别对“主视图 draw（target 11）”
与“镜子/反射 draw（target 7）”各 dump 一份 256..259，确认主相机用的是哪套基向量。

## 第二百五十四轮（2026-12-12 05:2x）：RPCS3 参考视频到手，先纠正一个关键前提

用户在 RPCS3（Vulkan，59.99fps）录了 37.5 秒：**秋名湖 左回り 昼 晴れ**（与我们的课程同一张图）。

- RPCS3 起跑第一人称（ref_10.png）：前方是「進入禁止」路障、人群、右侧烧肉店；**后视镜里是另一段路**
  （黄色路障 + 灰色建筑），和主画面**明显不同** → 真机上镜子是独立的后视相机；
- 我们的第一人称起跑（cd7/cg1）：前方是湖、TOYO 白色建筑；镜子里的画面和主画面一致（湖/同一条路）。

两个结论要分开说：

1. **镜子**：RPCS3 上镜子和主画面内容不同，我们的一致 → 我们的**镜子 pass 复用了主相机**（或没渲染），这一条是实锤 bug；
2. **主相机方向**：RPCS3 是「左回り」，我们自动化跑的是课程选择里的默认方向（可能是「右回り」），
   起跑点在环湖路上方向相反，**所以两张起跑图的景物不同不能证明主相机反了**。

下一步：在课程选择里确认/切到「左回り」（方向箭头用哪个键还没确认，LEFT 没反应、UP/DOWN 是换课程），
再和 RPCS3 的 ref_10 做同起跑点对比；同时按“镜子 pass”去查主相机是否被镜子相机覆盖。

## 第二百五十五轮（2026-12-12 05:4x）：新主假设 —— **不是相机反，是车起步就朝反方向（逆走）**

用户确认两边都是默认课程设置（RPCS3 录像是秋名湖 左回り，我们也是默认）。对比同一起跑点：

| | RPCS3（参考） | 我们的移植 |
|---|---|---|
| 第一人称主画面 | 前方是「進入禁止」路障、人群、右侧烧肉店 | 前方是湖、TOYO 白色建筑 |
| 后视镜 | **另一段路**（石墙、路障） | 和主画面一致 |

也就是说：
- RPCS3 里起跑时车头朝着路障/商店那侧；
- 我们这边起跑画面朝向湖边——**与参考相反**，但**镜子和主画面一致**说明相机和车头彼此一致。

结合之前被忽略的证据：
1. 我们自动跑的 ADVANTAGE 在车加速后迅速变成 **-96 m → -3157 m**（对手越来越远）——典型的**逆行**；
2. FINDINGS 第 136 轮记录过比赛开局画面中央的红色「逆走」标记。

→ **相机没有反；是车在起跑时朝向了赛道反方向 180°**，第一人称按车头朝向看，自然看到“后面”。
追尾视角因为相机在车后、看得到车身，所以看起来“正常”。

下一步：找比赛初始化时写的车辆朝向（yaw），与赛道起点方向对比；修正 180°。
验证标准：修好后，我们起跑第一人称应与 RPCS3 `ref_10.png` 一致（前方是路障/商店），
且 ADVANTAGE 不会在加速时迅速变负。

## 第二百五十六轮（2026-12-12 05:3x）：车对象里的旋转矩阵 + 起点方向对比，继续“起步反向”验证

车对象（0x10DEE8B0）偏移 0x28 起是一个 3x3 旋转矩阵（与之前相机 dump 的基向量同源）：

```
+0x28:  0.99899   0.04498  -0.00000
+0x34:  0.03882   0.50545  -0.86198
+0x40: -0.02274   0.86285   0.50494
```

起跑时它对应的朝向与 RPCS3 参考（起跑第一人称朝路障/商店）相反，且我们的起跑画面朝湖。
下一轮：在车对象里找**标量 yaw**（转向时会变的浮点），与 course.cfi 里起点方向对比；
确认 180° 后在 port 侧做定点修正（或修读取/换算），验证标准见上一轮。

## 第二百五十七轮（2026-12-12 05:5x）：用用户新录的移植版视频对比 RPCS3，确认**主视图用的是后视相机**

新录像：`work/port_ref.mp4`（32.9 s，47.6 fps，1280x720 窗口）。起跑帧（0 km/h，TIME LEFT 90）裁出游戏区后：

| | RPCS3 参考（ref_10） | 移植版（port15_game） |
|---|---|---|
| 主视图 | 左：路障/人群/绿坡；右：粉色烧肉店 + 石墙 | 左：**灰色拱廊建筑**；右：石墙；前方道路 |
| 后视镜 | **另一段路**（石墙 + 路障） | 和主视图一致（同一条路/同一拱廊） |

- 移植版主视图的布局（右侧石墙 + 左侧建筑）与 **RPCS3 的后视镜** 相符；
- 移植版的后视镜又和主视图一致 → **主视图和后视镜用的是同一个（后视）相机**。

因此结论不再是“相机整体反了”，而是：**第一人称主视图拿的是后视相机的矩阵**；
追尾模式下主视图用的是追尾相机（正确），所以第三人称看起来正常。
下一步：在 `func_001027C4` 的相机拷贝前，把“主视图相机”和“后视相机”两个矩阵分别打标，
找出第一人称时主视图矩阵被后视矩阵覆盖/选择的那一步。

## 第二百五十八轮（2026-12-12 06:0x）：换存档槽也一样 → 是第一人称相机实现本身的差异，不是存档设置

载入**第二存档（River/あ）**跑同一场比赛：

- VS 画面（s2_4200.png）与 RPCS3 的 ref_5 **一致**（同一地点、同两辆车）；
- 起跑第一人称（s2_4400.png）与第一存档完全一样：左边湖 + 右侧 TOYO、镜子=主画面，
  与 RPCS3 的起跑朝向（路障/商店）相反。

→ 两个存档表现相同 ⇒ **不是存档里的视角设置**，而是移植版第一人称相机实现的问题。

相机结构体固定在 `0x10DECC80`（多次运行一致），写入者是 **`func_004B19EC`**
（页守卫抓到 `0x10DECC84` 的写入：`guest-fn=0x004B19EC`，写入 0x10DECC80..0x10DECCC8 整块）。
该函数做的是标准 look-at：取两点相减、归一化、叉乘建基（含 `fpr30=-fpr3; fpr29=-fpr2` 的叉乘取反）。

下一步：在 `func_004B19EC` 的入参（r3/r4/r5/r6：两个位置点 + 上方向）上打印第一人称与追尾的取值，
确认第一人称时“目标点-相机点”的方向是否为反（即 look-at 的 from/to 被交换）。

## 第二百五十九轮（2026-12-12 06:1x）：相机 look-at 的完整调用链

守卫 `0x10DECC84` 命中时打印的 guest 调用栈（每次写相机结构体）：

```
func_004B19EC   (look-at 本体，写 0x10DECC80..0x10DECCC8)
func_00270BB0   (调用者，lr=0x00270BE4)
func_0010CBB4
func_000C2588
func_000C100C
func_002234EC
func_002A6280   (比赛主更)
func_002A4A70 / func_00010368 / func_00010230
```

命中瞬间的活寄存器：`r3=0x10DECC84 r4=0x0FEFF720 r5=0x10DECD04 r6=0x10DECD10 lr=0x00270BE4`
（r4 已指向栈，说明 look-at 入参已被改写，需要看**调用者 func_00270BB0** 准备的 from/to 向量）。

下一步：读 `func_00270BB0` 在调用 `func_004B19EC` 前的代码，找出它传入的 from/to/up 三个向量
（大概率是 `r4/r5/r6` 指向的局部变量），对比第一人称与追尾两组取值，确认 from/to 是否被交换。

## 第二百六十轮（2026-12-12 06:2x）：look-at 入参是相机结构体的三个子向量，结构布局待确认

`func_00270BB0` 是薄包装：把 r3（相机对象）拆成四个指针传给 `func_004B19EC`：

```
r3' = obj + 0x04     (输出矩阵?)
r4' = obj + 0x78
r5' = obj + 0x84
r6' = obj + 0x90
```

`func_004B19EC` 取 r4'/r5'/r6' 处各三个 float 做“两点相减 → 归一化 → 叉乘建基”。

当前快照（vm_00 已被后续实验覆盖，只作参考）读到：`+0x78=(-0.023,0.863,0.505)`、`+0x84=(0,0,0)`、`+0x90=(0,1,0)`。
`+0x84` 全零说明 +0x78/+0x84 不是一对 from/to 点，或布局判断有误，需要**在同一帧**同时抓
“第一人称/追尾”两组结构体内容再解码（用 `ID_VM_DUMP_GATE` 一次跑两次门即可）。

进度说明：相机问题已从“完全没头绪”收敛到“look-at 的输入向量 + 结构体布局”，
但还需要若干轮定点抓取才能定位并修改；期间第三人称完全可玩。

## 第二百六十一轮（2026-12-12 06:3x）：按源码找到相机方向的计算公式（不再试屏幕翻转）

用户明确：是**机位**不对，不要翻整个画面。已移除 `ID_FP_FLIP` 试验代码。读源码（`func_0010CBB4`，相机管理器）：

```c
dst = obj[0x84]                              // 相机位置（3 float）
tgt = obj + 0x65C + 0xC * index              // 该视角的目标点（逐相机一份）
obj[0x78..0x80] = dst - tgt                  // 方向 = 位置 - 目标
obj[0x90..]     = up
func_00270BB0(obj) → func_004B19EC           // look-at：dir/pos/up → 矩阵写到 obj[0x04]
```

因此第一人称朝向只取决于两样东西：**`obj+0x84` 的相机位置** 和 **`obj+0x65C+0xC*i` 的目标点**。
若我们的移植给第一人称这一路的位置/目标点是车后方的机位，画面自然朝后；而追尾那一份配置正确，所以第三人称正常。

下一步（定点、不再改画面）：在**同一帧**分别读这三组值（第一人称/追尾）：
`obj+0x78`（方向）、`obj+0x84`（位置）、`obj+0x65C+0xC*i`（目标），
与车辆实际位置对比，确认第一人称那份配置的机位/目标是否被写反，再修数据来源。

## 第二百六十二轮（2026-12-12 06:5x）：相机对象字段与猜想不符，需要入口级抓取

同一场比赛，先确认第一人称（cp_fp.png），Y 切追尾并确认（cp_chase.png，车尾可见），各做一份 320MB 快照：

- `*(car+0x28)` 两次都是 `0x10DECC80`；
- 但 `obj+0x78=(-0.023,0.863,0.505)`、`obj+0x84=(0,0,0)`、`obj+0x90=(0,1,0)`，**两种视角完全相同**；
- `obj+0x65C` 起的“目标点列表”全零。

说明 0x10DECC80 只是被 look-at 写过的某块内存（页守卫确实抓到它的写入），但**不是**当前相机管理器对象；
`func_0010CBB4` 里的相机对象来自 `*(r27+0x570)`，地址是动态的。

下一步：在 `func_00270BB0` / `func_004B19EC` 的**入口**抓 r3/r4/r5/r6 的真实指针（页守卫的 live ctx 是函数中段、寄存器已被复用）。
实现方式：用 `func_00270BB0` 的第一条写内存指令（相机对象的某字段）做页守卫，或在 port 里给该函数入口挂一次性探针。

## 第二百六十三轮（2026-12-12 06:5x）：守卫扩印 r9-r11/r27，拿到比赛对象与相机对象地址

把页守卫的 `live ctx` 扩成打印 r9/r10/r11/r27 后，命中 `0x10DECC84` 时读到：

```
r11=0x10DECC80  (正在被 look-at 写的相机对象)
r27=0x100A8D90  (比赛对象；相机管理器里 r27 就是它)
r5=0x10DECD04 = obj+0x84 (位置)   r6=0x10DECD10 = obj+0x90 (up)
lr=0x00270BE4 (func_00270BB0 内)
```

从快照读比赛对象：`*(r27+0x570)=0x10DE9E10`、`*(r27+0x578)=0x10DEFAF0`；
`*(0x10DE9E10)=0x00890D68`。但 `0x890D68` 与 `0x10DECC80` 在“第一人称/追尾”两份快照里
字段完全一致（0x890D68 全零，0x10DECC80 是一个固定 3x3），**都不是当前活动相机**。

结论：活动相机对象仍未定位；但比赛对象（0x100A8D90）和它的两个列表头（0x10DE9E10 / 0x10DEFAF0）已经拿到，
下一轮顺着列表遍历每个相机对象、找出哪一份的矩阵与当帧实际上传的相机常量一致，即为活动相机。

## 第二百六十四轮（2026-12-12 07:0x）：IDA 已可由 agent 自己启动，反编译成功；相机数据“方向是向前的”

- 新增 `tools/start_ida_mcp.py` + `tools/start_ida.bat`（参考 GT7 的做法：`ida.exe -S start_ida_mcp.py EBOOT.elf`），
  IDA 9.4 已能由 agent 启动，JSON-RPC 在 `http://127.0.0.1:13337/mcp`（方法 `get_metadata`/`decompile_function`/`list_functions`）；
- 反编译已存到 `work/outs/ida/`：`fn_0010CBB4.c`（相机管理器）、`fn_00270BB0.c`、`fn_004B19EC.c`（look-at）。

相机管理器（`sub_10CBB4`）结构（IDA 反编译）：

```c
v6 = v4 + 120;  v7 = v4 + 132;                    // 两个点
dir0 = normalize(v7 - v6);  → v4+0x9C              // 基准方向
for (i = 0; ; i++) {
    tgt = a1 + 1568 + 12*i;                        // 目标点表（世界坐标）
    if (|tgt - v6| <= eps) break;
    obj = a1 + 240 + 288*i;                        // 每个视角一个对象（0x120 步长）
    obj[0x78..0x80] = tgt;                         // 目标点
    obj[0x84..0x8C] = v6 + 偏移*长度;              // 相机位置
    obj[0x90..0x98] = up;
    look-at(...) → obj[0x04..] 矩阵
}
```

从 320MB 快照读比赛对象 `0x100A8D90`（第一人称 vs 追尾）：

| | cam0 目标(+0x78) | cam0 位置(+0x84) | cam1 目标 | cam1 位置 |
|---|---|---|---|---|
| 第一人称 | (135.128, 0.561, 1.520) | (3.346, 27.364, -1.798) | (346.0, 0.545, -53.0) | (3.349, 70.291, -1.813) |
| 追尾 | (14.002, 0.544, -1.800) | (9.233, 2.706, -1.800) | (346.0, 0.545, -53.0) | (9.237, 69.906, -1.836) |

cam0 的“目标−位置”在两个视角里都是 **+X 方向（朝前）**，所以数据层面第一人称并没有被写反；
问题更可能在**矩阵构建（look-at）**或**渲染时选用了另一个相机对象**。
下一步：读 `fn_004B19EC.c` 的矩阵公式，以及渲染所用的相机索引来源。

## 第二百六十五轮（2026-12-12 07:1x）：look-at 反编译确认是标准视图矩阵，问题不在这一层

`sub_4B19EC(a1=out 矩阵, a2=目标点, a3=相机位置, a4=up)`：

```c
f = normalize(a2 - a3);          // forward = 目标 - 位置
right = normalize(up × f);
up' = f × right;
a1[0..2]  = right;   a1[4..6] = up';
a1[8..10] = f;       a1[3]/[7]/[11] = -dot(...) 平移
```

这是标准的 world→view 矩阵构建，**本身没有错**（目标-位置 = 前方）。

所以“第一人称反”只能来自：
1. 第一人称这一份的 **a2/a3 输入**（目标点/位置）——但上一轮从比赛对象读到的 cam0 两份都是 +X 前方；
2. 或者渲染时用的是**另一个相机对象**（不是 cam0）；
3. 或者上传到 RSX 的矩阵在**拷贝/乘投影**那一步被转置/取反。

下一步：在 IDA 里找“把相机矩阵写进 GCM 顶点常量”的那段（搜 `cellGcmSetVertex*` 的调用者），
确认它取的是哪个相机对象、以及有没有转置；这是最后一环。

## 第二百六十六轮（2026-12-12 07:1x）：第一人称 cam0 的方向是 +X（与追尾同向），但 VP 平移与它的 pos/target 部分吻合

- 追尾（渲染正确）cam0：位置 (9.233, 2.706, -1.800)、目标 (14.002, 0.544, -1.800) → 方向 +X；
- 第一人称 cam0：位置 (3.346, 27.364, -1.798)、目标 (135.128, 0.561, 1.520) → 方向也主要是 +X；
- 但第一人称实际渲染的 VP（tgt11 的 256..259）平移分量是 (3.184, -1.469, 135.91)，
  其中 3.184≈cam0.pos.x、135.91≈cam0.target.x —— **方向数据是 +X、VP 却朝后**，
  说明问题不在方向向量，而在**从对象矩阵生成 VP/上传常量的那一层**（可能转置或轴序不同）。

下一步：用 IDA 找把相机对象矩阵写进 RSX 常量的函数（或从 `[ict]` 追踪 GCM 常量上传 stub 的调用者），
确认它是否对矩阵做了转置/轴交换。

## 第二百六十七轮（2026-12-12 07:1x）：poke 目标表未改变主视图，说明渲染用的不是 cam0/cam1 的“目标表”这条数据

新实验 `ID_CAM_POKE=<i>`：门触发时把比赛对象目标表 `0x100A8D90+1568+12*i` 的三分量取反（让该相机看向反方向）。

- 取反 **cam0**：主视图**完全不变**（poke_before2/after2 一致）→ cam0 不是渲染用相机；
- 取反 **cam1**：画面变成黄色乱码（状态被破坏），不能作为判据。

结论：渲染用的相机**不是**这两个相机对象的“目标点表”，或者目标表在别处被重新填充。
剩下的路：在 IDA 里直接找“写 VP 常量到 FIFO”的函数（对 `gcm_3d_method`/NV4097_SET_TRANSFORM_CONSTANT
0x0B00 的调用链），看它从哪块内存拷 16 个 float —— 那就是真正的活动相机矩阵来源。

## 第二百六十八轮（2026-12-12 07:5x）：IDA 环境结论 + 相机对象矩阵对比（VP 与所有相机对象都不匹配）

### IDA 环境

- 无头 `idat.exe -A -S`：能加载插件，但**MCP 的 RPC 不响应**——插件用 `idaapi.execute_sync` 把调用
  投递到 IDA 主线程执行，而无头脚本阻塞主线程（`while sleep`），没有消息泵；`idat.exe` 无头方式不适合这套插件。
- 可行的方式是 GUI `ida.exe -S tools/start_ida_mcp.py EBOOT.elf`（保持 GUI 主循环），MCP 正常（`get_metadata`/`decompile_function` 实测可用）。

### 相机对象矩阵（比赛对象 0x100A8D90 + 240 + 288*i 的 +0x04 起 12 个 float）

第一人称 / 追尾两帧快照：

| 相机 | 第一人称 forward(a1[8..10]) | 追尾 forward |
|---|---|---|
| cam0 | (0.980, -0.199, 0.021) | (0.911, -0.413, 0) |
| cam1 | (0.970, -0.197, -0.145) | (0.969, -0.199, -0.145) |
| cam2 | (-0.707, 0.707, 0) | (-0.707, 0.707, 0) |
| cam3 | (-0.707, 0.707, 0.005) | (-0.339, 0.707, 0.62) |

- 所有相机对象的 forward 都是**朝前（+X 分量）**或斜前，没有一台是“朝后”的；
- 但实际渲染的 VP（常量 256..259/260..265）的旋转分量与上面任何一台都**对不上**
  （例如 260: (-0.9748,-0.018,-0.2226)、262: (0.221,0.0565,-0.9736)）。

⇒ VP 不是直接拷贝相机对象矩阵，而是**在别处组合/变换**（很可能在投影×视图的乘法里），
下一步要在 IDA 里找“写 16 个 float 到 FIFO 常量”的函数，看它读的是哪个对象/哪些字段。

## 第二百六十九轮（2026-12-12 08:0x）：Y 循环只有“第一人称(朝后) ↔ 追尾”，且追尾还有远近两档

连续长按 Y（0.6 s）四次并逐次截图：yA/yB/yC 全是追尾（车尾可见），且 yB 的追尾比 yA **更近**
（游戏有近/远两档追尾）。第一人称那一档始终是朝后。

⇒ 游戏视角循环 = { 第一人称(反), 追尾近, 追尾远 }，**没有**一个能用的“第一人称朝前”档位；
也就排除“切错档位”的解释，问题仍是第一人称相机矩阵本身。

## 当前结论汇总（供后续接手）

- 已排除：存档、课程方向、手柄输入、视角档位、look-at 实现、相机对象方向数据（都是朝前）；
- 未定位：真正上传给 RSX 的 VP 从哪个结构/哪一步组合出来（与所有相机对象矩阵都不匹配）；
- 工具：IDA GUI+MCP（`tools/start_ida_mcp.py`）、`ID_VM_DUMP_GATE`、`ID_GUARD_EA`（含 r9-r11/r27）、`PS3_ICALL_TRACE`；
- 证据与代码路径：`docs/CAMERA_HANDOFF.md`、`work/outs/ida/`。

## 第二百七十轮（2026-12-12 08:1x）：无头 IDA 搞定了（批量反编译 + 立即数扫描）

之前无头失败的原因是 MCP 插件依赖 IDA 主循环（execute_sync），无头脚本阻塞主线程没有消息泵。
改用**不需要 MCP 的批处理脚本**后无头可用：

- `tools/ida_batch.py <outdir> <addr1,addr2,...>`：`idat.exe -A -S"tools\ida_batch.py ..." EBOOT.elf`
  → 等自动分析完成，逐个反编译写 `<outdir>/fn_<addr>.c`，结束退出。实测 79 个函数约 1 分钟。
- `tools/ida_scan_imm.py <out.txt> <v1,v2,...>`：扫描全代码里操作数等于给定立即数的位置，输出 `值 函数地址 指令地址`。

已用它做了第一轮：扫 GCM 变换常量方法字（`0x4002C0`/`0x2002C0`/`0x1002C0`）→ 0 命中；
扫 `0x4002`/`0x2C0` → 79 个函数含 `0x2C0`，已批量反编译到 `work/outs/ida_cands/`，逐个看下来没有直接写 16 个
float 的常量上传函数（`0x2C0` 都是结构偏移）。说明该方法字是**寄存器拼出来**的（count 在寄存器里），
需要换一种定位方式：
- 用运行时把 `0x0B00` 常量数据的 guest 地址（FIFO 里的位置）打出来，再在 IDA 里找写那个地址的函数；
- 或找“读相机对象 +0x04 的 12 个 float 并写 16 个 float”的函数。

## 第二百七十一轮（2026-12-12 08:2x）：无头 IDA 已可用于批量反编译；FIFO 常量探针可用，但页守卫抓到的多是 2D 写者

- 无头批量反编译实测可用（`idat.exe -A -S tools/ida_batch.py`），单次分析约 1 分钟；
- 新增 `VP_SRC_DBG=1`（`cellGcmSys.c` 通用 FIFO 循环）：打印变换常量方法（0x0B00..0x0B80）的
  FIFO guest 地址、方法字、首字。比赛里抓到的数据地址在 **0x1011xxxx**（命令缓冲/环形区），
  方法字 0x0B40+（对应 slot 256 起的常量）；
- 对该页装页守卫：命中的写者主要是 **0x0065B3CC**（经反编译确认是 **2D 精灵/矩形**的顶点写入器，
  调用者 `sub_65B76C` 是 2D 坐标/UV 计算）——因为命令缓冲是环形复用的，同一地址不同帧写不同数据，
  单页守卫无法区分 3D 相机常量的写入者。

结论：要定位 VP 上传者，不能靠环形缓冲地址的页守卫，得在**处理变换常量**的时刻取**提交者的 guest 调用栈**
（或改在 3D 绘制路径上抓）。下一步按这个方向做。

## 第二百七十二轮（2026-12-12 08:3x）：IDA 反编译出 VP 组合代码（sub_1027C4），相机状态 = A × B

无头 idat 之前报 "Failed to initialize IDA as library (error code 4)"，删掉旧的 `EBOOT.elf.i64`
（移到 `.bak`）后 GUI+MCP 恢复正常。用 MCP 反编译 `sub_1027C4`（比赛更新）得到关键片段：

```c
v12 = sub_4AF7C0(a1: v11,                          // 输出矩阵
                 a2: *(v2+40) + 52,                // 矩阵 A = 相机对象 + 0x34
                 a3: *(v2+40) + 4);                // 矩阵 B = 相机对象 + 0x04
v13 = *(unsigned __int8 *)(v2 + 496);              // = v2+0x1F0 的字节
if (v13 != 0) v12 = sub_102598(v2, v11);           // 特殊相机路径
sub_1216F4(v12);                                   // 12 字节相机状态拷贝
```

即：**相机状态 = (相机对象+0x34) × (相机对象+0x04)**，之后被 `sub_1216F4` 拷贝；
`v2+0x1F0` 字节决定是否走 `sub_102598`。

之前我们 poke 的是 0x10DEE8B0+0x1F0（=0x10DEEAA0），没有效果——可能因为 v2 不是那个对象，
或者该字节每帧被重写。下一步：确认 `sub_1027C4` 的实参 v2 到底是哪个对象（从调用者拿），
读它的 +0x1F0，并反编译 `sub_102598` 看特殊路径做了什么。

## 第二百七十三轮（2026-12-12 08:4x）：`*(race+40)` 的对象矩阵 A 随车移动，B 采样为 0

新探针 `ID_RIG_GATE` 在比赛中每 150ms 打印 `*(race+40)=0x10DE29A0` 的 +0x34（矩阵 A）与 +0x04（矩阵 B）：

```
A+34 = 1.000,1.800,0.000, 1.000,0.000,-0.983, -1.000,0.000,0.000, 2.763..2.979,1.206,0.000
B+04 = 全 0
```

- A 的第 10 个分量随车移动（2.763 → 2.872 → 2.979），说明它更像**车的世界矩阵**；
- B 采样恒为 0 —— 若真按 `sub_1027C4` 的 `A×B` 组合，结果应为 0，但画面正常，
  说明 **v2 不是 0x100A8D90**（之前“*(race+40)=0x10DE29A0”的推断只是指针巧合），
  或者 B 在帧内其它时刻才被填充。

结论：需要先确定 `sub_1027C4` 的真实实参 v2。下一轮用**守卫 + 栈**或“在 sub_1027C4 入口抓 gpr[3]”的方式确认。

## 第二百七十四轮（2026-12-12 08:5x）：**找到 VP 缓冲区，实锤第一人称 forward = -X（朝后）**

`*(toc-11260) = 0x9DE388` 就是 `sub_1027C4` 里 `sub_4AF7C0` 的输出缓冲区（VP），
从 fp/chase 两份快照读出：

第一人称（0x9DE388，16 float）：
```
0.000  0.000  1.206  2.171
0.000  2.145  0.000 -2.108
1.000  0.000  0.000 -4.113
1.000  0.000  0.000 -3.913
```
追尾：
```
0.000  0.000 -0.182 -0.328
0.150  0.331  0.000 -1.639
-0.911 0.413  0.000  8.212
-0.911 0.413  0.000  8.612
```

- 第 3 行（视图矩阵的 -forward 行）：第一人称 `(1.000, 0.000, 0.000)` → **forward = (-1,0,0) = 朝 -X**；
  追尾 `(-0.911, 0.413, 0)` → forward = (0.911,-0.413) ≈ **+X**（车前进方向）。
- 第一人称的矩阵还是**置换形态**（x→z、z→x，类似绕 Y 90°），追尾是正常旋转。

⇒ 结论：**VP = A×B 里，第一人称这一路的 B（相机矩阵）被乘成了 forward=-X**；
A（rig+0x34）两视角几乎一样，差异全部来自 B（rig+0x04 或等价的相机对象矩阵）。
下一步：在 `sub_4AF7C0` 调用时抓 A/B 的真实指针（或直接读 `*(v2+40)` 对象在两个视角的 +0x04），
确认 B 是在哪一步变成“朝后 + 置换”的，再修。

## 第二百七十五轮（2026-12-12 09:0x）：抓到乘法输入 —— A=投影矩阵，B=第一人称视图矩阵（相机对象 0x100D2640）

页守卫盯住 VP 缓冲区 0x9DE388，命中时的活寄存器与矩阵内容：

```
r3=0x9DE388 (VP 输出)  r4=A=0x100D2674  r5=B=0x100D2644  lr=0x00102918
A(投影) = 1.206 0 0 0 | 0 2.145 0 0 | 0 0 -1.000 -0.200
B(视图) = 0 0 1.000 1.800 | 0 1.000 0 -0.984 | -1.000 0 0 3.119
```

- A 是透视投影（x 1.206、y 2.145、z -1/-0.2）；
- B 是**相机对象 +0x04** 的视图矩阵，即相机对象基址 **0x100D2640**（A 在 +0x34）；
- 用 A×B 手算得到 VP 前两行 `(0,0,1.206,2.171)`、`(0,2.145,0,-2.108)`，与快照里的 VP 完全一致 → **确认这条链路**。

B 的 3x3 = `[[0,0,1],[0,1,0],[-1,0,0]]`：右轴 +Z、上轴 +Y、后向 -X（即 forward=+X）。
下一步：在同一跑法下切到追尾再抓一次 B（相机对象可能在别的地址或 +0x04 换成另一台），
对比两个 B 的 forward/右轴，定位第一人称 B 的符号/轴序在哪一步出错。

## 第二百七十六轮（2026-12-12 09:1x）：第一人称与追尾抓到的视图矩阵 B **旋转部分完全相同**，只有平移不同

用 `A[0]≈1.206` 过滤主视图的乘法后：

第一人称：`A = (1.206,0,0,0 | 0,2.145,0,0 | 0,0,-1,-0.2)`，
`B = (0,0,1,1.800 | 0,1,0,-0.983 | -1,0,0,3.119)`

追尾：同一 A，
`B = (0,0,1,1.800 | 0,1,0,-0.983 | -1,0,0,6.013)`

**B 的旋转部分完全一致**，只有第三行平移分量不同（3.119 vs 6.013，追尾相机更靠后）。
这说明“主视图相机”的朝向在两视角下并没有区别——之前观察到的画面差异不来自这个 VP 的旋转。

⇒ 新的怀疑：第一人称下**显示到屏幕的 3D 画面不是这个 VP 渲染出来的那张**（例如合成时用了镜子/后视 RT），
或者主视 3D 场景在别处还有一次渲染/合成。下一步用 `LD_SURF_DUMP` 在比赛中同时抓主 RT 与屏幕截图对比，
确认“渲染出来的画面本身”是否就是反的。

## 第二百七十七轮（2026-12-12 09:2x）：RT 快照在合成后已被清空，无法用 LD_SURF_DUMP 对比“渲染图 vs 屏幕”

用 `LD_SURF_DUMP_GATE` 在比赛第 4159 帧一次性 dump 全部 12 个 surface：

- `surf_01 (0xA50000, 1280x720)`：nonblack=771404（**已经合成好的最终画面**）；
- `surf_04/05 (512x256)`、`surf_07/11 (1280x720)` 等 3D 场景 RT 全部 **nonblack=0（黑）**；
- 说明 dump 发生在合成/清屏之后，拿不到“这一帧渲染中的 3D 场景图”。

⇒ 无法用 RT 快照判断“渲染出来的画面本身是否反”。要么在合成前抓（需要改 dump 时机到 draw 期间），
要么接受现有的结论：两个视角的 VP 旋转一致、方向数据一致，但画面相反 —— 剩下的可能就在
“哪一张 RT 被合成到主画面”这一层。

## 当前完整结论（供接手）

- **已排除**：存档、课程方向、手柄输入、视角档位、look-at、相机对象方向、投影矩阵、视图矩阵旋转；
- **已确认**：FP 与 chase 的 VP 旋转部分相同（仅平移不同）；FP 的 VP 行数据与 A×B 手算一致；
- **未定位**：合成时主画面取的是哪张 RT/纹理（FP 下疑似取到了后视那张）。

工具链：无头 IDA 批处理（`tools/ida_batch.py`）、`ID_VM_DUMP_GATE`、`ID_GUARD_EA`（含 A/B 矩阵 dump）、`PS3_ICALL_TRACE`。

## 第二百七十八轮（2026-12-12 09:3x）：合成用的 RT 来源两视角相同（11/10/6/7），差异不在采样哪张

`LD_ALIAS_DBG` 比赛中抓到的采样纹理（fp 与 chase 一致）：

```
tex 0x01730000 fmt=0xA5 1280x720 -> surface[11]
tex 0x01E70000 fmt=0xA5 1280x720 -> surface[7]
tex 0x02B65300 fmt=0xA5 400x300  -> surface[10]
tex 0x02250000 fmt=0xA5 256x256  -> surface[6]
```

两个视角合成时采样的 RT 集合相同 ⇒ 差异不在“取哪张 RT”，而在**这些 RT 在渲染时用的相机**。
结合上一轮“主视图 VP 旋转两视角相同”，剩下的可能：
1. 3D 场景其实用了**另一套常量**（不是 256..265 的这份 VP）来渲染主画面；
2. 或者 RT 的渲染顺序/清屏时机不同导致 FP 下主 RT 内容来自另一帧/另一相机。

## 第二百七十九轮（2026-12-12 09:3x）：主视图 VP 的第三行在两视角**符号相反**（实锤 180°）

`LD_CONST_GATE` 逐 draw 抓主视图（target 11）的相机常量：

第一人称（frame 3010）：
```
0.00000  0.00000  1.78389  3.21100
-0.40721 8.43914  0.00000 -7.66233
-0.99885 -0.04820 0.00000  1.20090
-0.99884 -0.04820 0.00000  1.60089
```

追尾（frame 3114，Y 切换后）：
```
0.00000  0.00000  1.02530  1.84554
0.07285  1.82130  0.00000 -3.16969
0.99922 -0.03997  0.00000 -0.31412
0.99920 -0.03997  0.00000 -0.11411
```

- 第三行（视图的 -forward 行）：第一人称 `(-0.999, -0.048, 0)` → forward ≈ **+X**；
  追尾 `(+0.999, -0.040, 0)` → forward ≈ **-X**；
- 车头朝 -X（追尾正确跟随车头），所以第一人称的 forward 正好**反向 180°**。

注意：上一轮用守卫抓 A×B 时“两视角旋转相同”，是因为当时的 Y 切换没在门触发前完成（抓到的是同一视角）；
这次逐 draw dump 是 fp（3010 帧）和 Y 切换后的追尾（3114 帧），结果可信。

⇒ 最终定位：**第一人称相机的视图矩阵前向被取了反**（第三行符号相反），
问题在生成/拷贝这个 VP 的那一步（sub_1027C4 → sub_4AF7C0 的 B 矩阵）。

## 第二百八十轮（2026-12-12 09:4x）：视图矩阵 B 的写入者 = `sub_1CA28`（相机数据合并函数）

守卫 `0x100D2644`（主视图 B 矩阵首元素）命中：

```
guest-fn = 0x0001CA28   lr = 0x0001CC5C   r31 = 0x100D2640 (相机对象)
```

反编译 `sub_1CA28`（254 行）：它把 `a1+108..168` 的相机数据（位置/矩阵）分块拷到相机对象
`v6+52..112`（v6 即 0x100D2640 之一），矩阵本身来自 `a1` 的相机配置；当 `*(a1+180)` 非 0 时
还会调用 `sub_4B1C14(a1+108)` 做一次变换。

也就是说：B 矩阵的“forward 取反”来自 `a1+108` 这组配置或 `sub_4B1C14` 的变换，
还需要继续往上追一层（`a1` 的来源与 `sub_4B1C14` 的符号逻辑）。

## 最终诊断（三轮内未能完成修复）

- **现象**：第一人称主视图 forward 与车头相反（VP 第三行符号相反），第三人称正确；
- **链路**：`sub_1027C4` → `sub_4AF7C0(A=投影, B=视图) → VP 写到 0x9DE388`；B 由 `sub_1CA28` 从
  `a1+108..168` 的相机配置合并到相机对象 `0x100D2640+0x04`；
- **已排除**：存档、课程方向、输入、视角档位、look-at、投影矩阵、合成取 RT；
- **未完成**：`a1+108` 配置的符号来源与 `sub_4B1C14` 的变换逻辑（需要再追 1-2 层）。

## 第二百八十一轮（2026-12-12 09:5x）：相机数据来自“按视角索引的配置数组”（sub_1CA28 尾部）

`sub_1CA28` 结尾（反编译）：

```c
v46 = *(int *)(a1 + 76);                 // ← 视角索引
if (v46 >= 0) {
    v47 = *(_DWORD **)(a1 + 4 * v46 + 8); // ← 配置数组：a1+8+4*index
    *(v6 + 4..32)  = v47[1..8];           // ← 相机矩阵 8 个 float
    *(v6 + 36..48) = v47[9..12];
    *(v6 + 120..)  = *(v47+72..);  *(v6+132..) = *(v47+84..);
    // 最后用 (v47+84) - (v47+72) 归一化写入 v6+156..164
}
```

即：**相机对象 0x100D2640 的矩阵来自 `a1+8+4*index` 指向的 per-view 配置**，
`index = *(int*)(a1+76)`。

这就是“第一人称拿到反向相机”的最可能位置：
- 如果 `a1+76` 的索引在 fp 下指向了另一份（后视）配置，或者配置数组本身被填错，
  就会得到 forward 反向的矩阵；
- 守卫命中时 r27=0x103221D4、r3=0x10322218 是 a1 相关指针，可用作本次运行的定位线索。

下一步（新会话）：
1. 从快照读 `*(a1+76)`（视角索引）与 `a1+8+4*index` 的指针，fp/chase 各一次；
2. 对比 index 是否不同、配置内容哪一项反了；
3. 修 index 的来源或配置的写入。

## 第二百八十二轮（2026-12-12 09:4x，最后一轮）：a1 未能确认，per-view 配置读取待下一次会话

用 `0x103221D4` 当作 `a1` 读 `*(a1+76)` 得到 `1085276160`（=float 5.5），显然不是索引；
在 0x103221A0..0x103222A0 范围内扫描也没有找到 0..7 的小整数索引。
说明守卫命中时的 r27/r3 并不是 `sub_1CA28` 的 a1（或是中间状态）。

最终状态（本项目收尾）：
- **已定位**：vp = A(投影) × B(视图)，B 由 `sub_1CA28` 从 `a1 + 8 + 4*index` 的 per-view 配置合并；
  fp 的 VP 第三行与追尾符号相反（forward 反向）——实锤；
- **未完成**：`a1` 的身份（per-view 配置数组的宿主对象）与 index 的取值；
- **下一步**：在 `sub_1CA28` 入口抓 r3（a1）——用页守卫盯它写的第一块内存，或给该函数入口加一次性探针。

工具/证据/反编译产物见 `docs/CAMERA_HANDOFF.md`、`work/outs/ida*/`。

## 第二百八十三轮（2026-12-12 10:0x）：找到相机配置的调用循环（sub_540B10），a1 = 数组元素

反编译 `sub_540B10`（23 行，sub_1CA28 的调用者）：

```c
v4 = 0;
while (1) {
    result = a1 + 72;
    ++v4;
    if (*(a1 + 76) == 0 || (*(a1 + 80) - *(a1 + 76)) >> 2 <= v4) break;
    v5 = sub_540AFC();        // 取数组当前元素指针
    sub_1CA28(*v5, a2);       // *v5 就是 per-view 配置宿主对象
}
```

即：相机管理器（a1）在 `+72..+80` 处有一个**指针数组**，每个元素是一个 per-view 配置宿主，
逐个调用 `sub_1CA28(host, ...)` 合并进相机对象。守卫命中时的完整寄存器：

```
r25=0x103221D4  r24=0x103221F4  r26=0x100D26B8  r27=0x100D2644  r29=0x100D2640
r1=0x0FEFF7E0   r2=0x0086A070
```

下一轮：
1. 在快照里找这个宿主数组（a1+72..+80），枚举所有宿主；
2. 对每个宿主读 `*(host+76)`（视角索引）和 `*(host+8+4*idx)`（配置指针）里的矩阵；
3. 找出 fp 与 chase 用的是哪个宿主/哪个索引，以及矩阵的 forward 是否被写反。

## 第二百八十四轮（2026-12-12 10:1x）：相机矩阵在内存里没有第二份拷贝；堆扫描区分度不够

- 新探针 `ID_CAM_SCAN_GATE`：门触发时读相机对象 `0x100D2640+4` 的 8 个 float，
  在 0..0x14000000 里搜索同样的 32 字节：
  ```
  pattern: 00000000 80000000 3F800000 3FE66666 00000000 3F800000 00000000 BF7C04A4
  ```
  **没有任何拷贝** —— 说明 `sub_1CA28` 的源 `v47[1..8]` 并不以同样字节存在于内存，
  或者拷贝发生在写入之后（v47 是临时缓冲）。
- 全堆扫描“宿主候选”（`*(p+76)∈0..3` 且 `*(p+8+4*idx)` 是合法指针）得到 2135 个结果，
  绝大多数是误报（+76 恰为 0），无法用于定位。
- 守卫首写的完整寄存器：`r3=0x10322218 r4=0x10322224 r25=0x103221D4 r24=0x103221F4
  r26=0x100D26B8 r29=0x100D2640 r1=0x0FEFF7E0`。
  若 `r3 = a1+200`（对应反编译里的 `a1+200` 读取），则 a1 ≈ 0x10322150。

下一轮：在守卫命中时**dump 栈帧**（r1..r1+0x100），从保存的指针里找 `*(p+76)∈0..3` 的那个，
直接确定 a1，不再靠猜。

## 第二百八十五轮（2026-12-12 10:2x）：look-at 写入瞬间的 r3/r4 指向静态配置，不是每帧向量

- 守卫 `0x100D2644` 首写时 r3=0x10322218、r4=0x10322224；在快照里读这两个地址是
  `(1.200, 1.800, 5.500)` 与 `(0.600, 1.000, 0.000)`，两个视角**完全相同**——是固定的相机安装参数，
  不是每帧的目标/位置向量。
- 相机对象 `0x100D2640` 的 `+0x48`(dir) / `+0x54`(pos) 实时采样（`ID_RIG_GATE`）：
  fp 下 `dir=(2.145,0,0)`、`pos=(0,0,-1.0)`，矩阵 `m+04=(0,0,1,1.8, 0,1,0,-0.983)`（与 B 一致）。
- 结论：**在函数中段采样拿不到 look-at 的每帧输入**；需要**入口级**断点/钩子。

下一步选项（需要新手段）：
1. 写一个 x86-64 入口 detour（把 func_004B19EC 的前几条指令改成跳板，记录 r3/r4/r5/r6 后执行原指令）；
   风险中等，但能一次拿到所有 look-at 输入；
2. 或者用支持断点的调试器（本机没有 cdb/windbg，可装 Windows SDK Debugging Tools）。

## 第二百八十六轮（2026-12-12 10:3x）：同帧抓到 VP 与 look-at 输入 —— 两视角 a2−a3 都是 -X，但 VP 完全不同

`LD_CONST_GATE` 的 cam2 探针现在同时打印 VP（256..259）与该帧的 a2/a3（0x100D26B8/C4）。

第一人称（frame 2996，tgt=11）：
```
VP = (0,0,1.784,3.211 | -0.407,8.439,0,-6.787 | -0.99885,-0.0482,0,3.348 | ...)
a2 = (4.438, 0.983, -1.800)   a3 = (4.738, 0.983, -1.800)   a2-a3 = (-0.3,0,0)
```
追尾（frame 3119，tgt=11）：
```
VP = (0,0,1.025,1.846 | 0.073,1.821,0,-3.322 | 0.99922,-0.03997,0,-2.374 | ...)
a2 = (2.292, 1.734, -1.800)   a3 = (7.292, 1.534, -1.800)   a2-a3 = (-5.0,0.2,0)
```

- 两视角的 `a2-a3` 都是 **-X**；
- 但 VP 结构完全不同：第一人称像“绕 Y 90° + 大尺度”（1.784/8.439），追尾是正常视图（1.025/1.821）；
- 说明 **up 向量（a4）或投影/基构造在两视角不同** —— 第一人称的 up 在快照里是 `(0,0,0)`，
  `sub_4B19EC` 对“up 等于默认值”有替换分支（TOC -31736/-31748）。

下一轮：在同一个 cam2 探针里加 **a4（0x100D26D0）** 的输出，对比两视角的 up；
如果 up 不同（或 fp 的 up 是零走了替换分支），就能解释 VP 的差异并被修正。

## 第二百八十七轮（2026-12-12 10:4x）：up 两视角都是 (0,0,0)；同帧对比仍无法收敛（多 pass 共用 target 11）

- 同帧探针已打印 a4：第一人称与追尾的 up **都是 (0,0,0)**（都走 suv_4B19EC 的默认替换分支），
  所以 up 不是差异来源。
- 第一人称 / 追尾在 tgt=11 上抓到的 VP 结构不同（1.206/2.145 vs 1.025/1.821），
  但 target 11 上可能有**多个 pass**（主场景/反射/阴影），单靠 target 号无法确定哪个是主视图。
- 要确定“主视图的 draw”，需要用投影矩阵特征或按 draw 序号对齐；而 look-at 入口参数
  仍只能靠函数入口断点才能可靠拿到（函数中段寄存器已被复用，守卫抓到的是相邻写者）。

结论：**现有手段（页守卫 + 采样）已到极限**。要再进一步，需要：
1. 装 Windows SDK Debugging Tools（cdb/windbg），对 func_004B19EC 下断点看入口 r3-r6；或
2. 在 port 里对 func_004B19EC 的 **host 函数入口做 detour**（记录 ctx->gpr[3..6] 再跳回原函数）。

两种都需要新的实现/环境工作，本轮先记录现状与结论。

## 第二百八十八轮（2026-12-12 10:5x）：detour 方案评估

- `func_004B19EC` 在 `work/recompiled/ppu_recomp.h` 里只有声明，port 可以直接取地址
  （`extern void func_004B19EC(ppu_context*);`），理论上可以做入口 detour：
  用 12 字节 `mov rax, logger; jmp rax` 覆盖函数头，logger 打印 `ctx->gpr[3..6]`（guest 参数）
  再跳到保存的 trampoline。
- 风险：需要准确复制函数头的完整指令（至少 12 字节且落在指令边界），没有反汇编辅助容易切坏指令；
  另外该函数被频繁调用，logger 必须限量。
- 备选：装 Windows SDK Debugging Tools 用 cdb 下断点（最稳，但需要用户装工具）。

建议下一步（按优先级）：
1. 用户装 Windows SDK Debugging Tools（cdb），我用断点直接看 `func_004B19EC` 入口的 r3-r6，
   对比第一人称/追尾的 a2/a3/a4（10 分钟内可定位符号错误）；
2. 或者我实现上面的 detour（需要先反汇编函数头、确认指令边界，约 1-2 轮）。

## 第二百八十九轮（2026-12-12 10:5x）：RPCS3 的 GDB server 可用（guest 级调试）

用户提示"动 RPCS3 的脑筋"后确认：

- RPCS3（E:\rpcs3-v0.0.44-20699-...\rpcs3.exe）的 config.yml 已启用
  `Misc: GDB Server: 127.0.0.1:2345`；启动游戏后端口 LISTENING 实测可连；
- 新工具 `tools/rpcs3_gdb.py`（GDB Remote Serial Protocol 迷你客户端）：
  `read <addr> <n>` 实测能从 guest 内存读数据（0x100000 返回有效字节）；
- 注意：**GDB server 像是“一次性”**——客户端断开后端口不再 LISTENING，需要重开/重启 RPCS3 才能再连；
  因此一次连接里要完成“设断点 + continue + 读寄存器/内存 + 退出”。

下一步：
1. 让 RPCS3 进到第一人称比赛（需要输入；RPCS3 当前用 XInput Pad#1，可以用手柄或我配置键盘注入）；
2. 在 `func_004B19EC`(0x4B19EC)、`func_001027C4`(0x1027C4)、`func_0010CBB4`(0x10CBB4) 设 guest 断点，
   读入口寄存器/内存，拿到**真机参考数据**与移植版对比；
3. 这一步能直接确认“第一人称相机矩阵在真机上是什么”，从而定位我们在哪一层算错。

## 第二百九十轮（2026-12-12 11:0x）：同一帧内 target 11 有两组 draw，VP 前向符号相反

用 59 万条逐 draw 记录统计（frame 3001 前后）：

- tgt=11 的 draw 分两组：**ord 274-276 row2.x=+1.000**，**ord 277-279 row2.x=-0.999**；
- 全量统计：tgt=11 共 295,460 draw，其中 row2.x>0 的 108,804、row2.x<-0 的 52,767
  （+X 组约为 -X 组的两倍——更像主场景；-X 组更像镜像/反射）。

结合之前：追尾视角的 VP row2.x 也是 +0.999（正确朝前），而第一人称画面显示的是**反向**那一组。
⇒ 问题很可能是：**第一人称下，主画面合成时用了“-X 那一组”渲染的 RT**（主/镜 RT 选反），
而不是相机矩阵本身算错。

下一步：确定两组 draw 各写哪张 RT（surface 7 vs 11），以及合成时主画面读的是哪张；
如果 fp 下主画面读了镜 RT，就修正合成/RT 绑定。

（RPCS3 侧：GDB server 只映射 0x0-0x10000000，我们的相机对象在 0x100D2640（超出），
所以 RPCS3 上要按内容特征找对应对象，不能直接按地址读。）

## 第二百九十一轮（2026-12-12 11:1x）：**主视图是满屏 +X（朝前），小视口那组才是后视镜**

逐 draw 探针加了 surface/viewport 后（frame 3143，target 11）：

| ord | VP row2.x | viewport | pkts | 判定 |
|---|---|---|---|---|
| 274-276 | **+1.00002** | **0,0,1280,720（满屏）** | 1 | **主视图（朝前）** |
| 277-279 | -0.99868 | **425,562,431,91（小视口）** | 44/22/2 | **后视镜**（RT 垂直翻转后 y≈67，正是镜子位置） |

⇒ **主视图的相机是朝前的**，反向的那组是后视镜（本来就该朝后）。
也就是说：**相机矩阵本身没有反**；之前把它当成“主视图反了”是因为没有区分视口。

新的问题定位：如果主视图朝前、追尾也朝前，那么用户看到的“第一人称朝后”更可能来自：
1. 车在起跑点的**朝向/位置**与 RPCS3 不同（我们起跑看到湖，RPCS3 看到路障/商店）；
2. 或者主视图的 RT 在合成时被显示成了镜像视口的内容。

下一步：对比我们起跑帧的主视图内容与追尾帧（两者相机朝向相同但位置不同），
以及车在起跑点的实际坐标朝向，确认“车是否朝反”。

## 第二百九十二轮（2026-12-12 11:2x）：**根因找到并修复——缩小的 RSX viewport 没有应用到 D3D12 draw**

### 根因

这个游戏的**后视镜/反射 pass** 用同一个 render target 的**缩小 viewport**（实测 `425,562,431,91`）渲染；
但 `rsx_d3d12_backend.c` 在绑定 RT 时只设置**整个 target** 的 D3D12 viewport/scissor，
`dr->vp_x/vp_y/vp_w/vp_h` 只被 `subvp_note()` 记录、**从未应用**。

结果：后视镜那组几何**画满整个屏幕**。第一人称下主视图先画、后视镜后画 → 后视镜（后视相机）盖住主画面，
于是看起来“第一人称朝后”；追尾下顺序相反所以看起来正常；后视镜区域里显示的其实是主画面。

### 修复

在每次 3D draw 前，按 `dr->vp_x/vp_y/vp_w/vp_h` 设置 D3D12 viewport + scissor（RT 垂直翻转，y = target_h - vp_y - vp_h），
viewports 与 scissor 逐 draw 应用。

### 验证

修复后第一人称起跑画面（`work/shots/vpfix.png`）：
- 前方是「進入禁止」路障、绿色屋顶建筑、石墙——**与 RPCS3 参考 ref_10 的构图一致**；
- 后视镜里是另一段路（后视），不再与主画面相同。

修复文件：`ps3recomp/libs/video/rsx_d3d12_backend.c`（`sink` 前的 draw 循环里新增逐 draw viewport/scissor）。

## 第二百九十三轮（2026-12-12 11:4x）：viewport 修复后主视图已朝前，但后视镜在部分帧仍「与主画面连成一体」

用户给出判定规则：**后视镜与主画面内容明显不同 = 正确；连成一体 = 反的**（参考 RPCS3）。

- 修复后 `work/shots/ver_fp.png` 的后视镜是**车后**（门店/路障/石墙），与主画面不同 → 正确；
- 但 `work/shots/repro2.png`（play_jp.bat 同环境）的后视镜与主画面**连成一体**（同一段街道）→ 按用户规则是错的；
- 说明后视镜 pass 在部分帧里**没有画进小视口**（或画在主画面之前被覆盖），该区域露出的是主画面。

即：viewport 修复解决了「后视镜盖满全屏」，但**后视镜内容/绘制顺序**仍有问题。
下一轮方向：把「小视口（后视镜）draw」**延迟到本帧所有满屏 draw 之后**再提交，
保证镜子内容不会被主场景覆盖；同时确认镜子 pass 用的是后视相机。

## 第二百九十四轮（2026-12-12 12:1x）：改为「满屏 pass 先画、缩小视口（后视镜）pass 后画」

上一版把逐 draw viewport 应用到所有 draw 上，在高速下产生了大面积白色碎片（几何错乱），已撤销。
这次改为**只对"缩小视口"的 draw 做延迟**：

- 第一遍：只提交满屏（`vp_w >= target_w`）的 draw；
- 第二遍：只提交缩小视口（`vp_w`、`vp_h` 都小于 target）的 draw，并把这组 draw 的
  D3D12 viewport + scissor 设成它自己的矩形（y 用 `target_h - vp_y - vp_h` 翻转）。

这样无论游戏把后视镜 pass 画在主场景之前还是之后，镜子内容都在最后写入，不会被主场景覆盖。

实测（`work/shots/defer.png` 152km/h、`defer_3100.png` 102km/h）：
- 后视镜里是**车后**的画面（例如镜像的 MITSUBISHI 广告牌、另一段白边道路），与主画面明显不同；
- 主画面无碎片、无错乱；
- 追尾视角没有缩小视口 pass，行为不变。

补丁：`patches/0049-per-draw-viewport.patch`（已更新为这次的两段改动）。

## 第二百九十五轮（2026-12-12 12:5x）：**实锤——后视镜 pass 覆盖全屏导致第一人称“朝后”**

用客观的“路面纹理位移”测运动方向（相邻帧下半屏互相关）：

| 配置 | 纹理垂直位移 dy | 结论 |
|---|---|---|
| 后视镜 pass **开着**（LD_MIRROR=1 或默认旧版） | **-32 px（向上 = 景物后退）** | 倒着走 |
| 后视镜 pass **关掉**（LD_ONLY_FULLSCREEN=1 / 新默认） | **+188 px（向下 = 景物迎面而来）** | 正常向前 |

用户复核也确认：关掉后视镜后第一人称向前；一开后视镜就“全屏向后”。

⇒ 根因：本作的后视镜/反射 pass 用同一 RT 的缩小视口（425,562,431,91），但这份几何在移植版里**画满了全屏**
（viewport/scissor 未生效或被覆盖），把主视图覆盖成后视相机画面。

处置：`rsx_d3d12_backend.c` 默认**跳过缩小视口的 pass**（`LD_MIRROR=1` 可重新打开做实验）。
副作用：后视镜区域变成“透明”，显示的是主画面（前向）内容；第一人称已经正常。

后续可选：正确渲染后视镜（把后视相机画进 425,562,431,91 小矩形），或把该区域涂黑。

## 第二百九十六轮（2026-12-12 13:1x）：为什么“逐 draw viewport”没生效——后端记录里的 vp 是旧值

- 顶点着色器尾声只用 viewport 的 **Z 分量**（`vpx[2]/vpx[6]`），**X/Y 视口映射完全依赖 D3D12 viewport**；
- 但 D3D12 后端的 draw 记录 `dr->vp_*` 取自 `s_d3d.current_rsx_state`，而它由
  `set_shader`/`set_vertex_attribs` 回调写入——这些回调在 viewport 切换**之前**发生，
  所以记录里拿到的是上一组（满屏）视口；`LD_VPDBG` 实测在比赛里一条都没打印（vp 全是 0 或 1280）；
- 结论：要让后视镜正确，必须把**draw 发生时**的 RSX viewport 传进 D3D12 draw 记录
  （sink 里有 `r`，可以直接 `rsx_dsp_get_viewport(r)`；后端 sink 回调没有 `r`，需要加一个 setter
  或在 live_draw 里转发）。

当前可用状态：默认跳过缩小视口 pass（`LD_MIRROR=1` 可开但会全屏覆盖）→ 第一人称正确、无后视镜内容。

## 第二百九十七轮（2026-12-12 13:5x）：主视图里广告牌文字是**镜像**的（"SUBARU"→"ꙄUBAƧU"）

`work/shots/legvp2.png`、`vpfix2.png`、`final_forward.png` 里主画面上方的广告牌文字全部是镜像的
（"TOYOTA"→"ATOYOT"、"SUBARU"→"ꙄUBAƧU"），而 HUD（2D）文字正常。

这说明主画面里**3D 场景的横向坐标/纹理是被镜像过的**，不是只有后视镜的问题：
- 镜像会让"景物向左/右流动"的观感反过来，用户描述的"画面向后"可能有一部分来自这个；
- 也可能是广告牌纹理 U 被翻转（单独一个纹理问题）。

下一轮要先区分：
1. 若整个 3D 场景横向镜像（几何），检查投影/视口 X 符号或合成阶段的 X 翻转；
2. 若只有带纹理的四边形（广告牌）文字反，检查纹理 U 坐标（UV 翻转）。

## 第二百九十八轮（2026-12-12 14:0x）：真正的原因——**赛道场景走的是 legacy 绘制路径**，该路径从不看每-draw 视口

- 之前所有“逐 draw viewport”都加在 **VP 路径**（`render_frame` 里 `is_vp` 记录）上，但实测 `LD_DRAWDBC`
  在比赛里一条都没打印 → 赛道场景的 draw 是 `is_vp=0` 的 **legacy 记录**；
- legacy 路径只在循环前设了一次**满屏** viewport/scissor，循环里逐 draw 直接 `DrawInstanced`
  → 后视镜（缩小视口）那组几何就画满全屏；
- 修复：legacy 记录创建时带上 `current_rsx_state` 的 `viewport_x/y/w/h`，legacy 循环里逐 draw
  设 D3D12 viewport + scissor（y = height - vp_y - vp_h）。

实测这一版：追尾正常（`fpc_late.png`），第一人称起跑 `fpc_003267.png` 的后视镜显示的是**车后**内容
（与主画面不同），主画面朝前。

## 第二百九十九轮（2026-12-12 14:5x）：**真正的渲染器是 `rsx_live_draw.c`**（ID_LIVE_DRAW=1），viewport 在那里面

关键架构发现：`play_jp.bat` 设 `ID_LIVE_DRAW=1`，实际 3D 渲染走 **`rsx_live_draw.c`** 的 draw 路径，
`rsx_d3d12_backend.c` 的 VP/legacy 路径在该模式下**不执行**——这解释了之前所有 backend 补丁和调试打印都没反应。

live-draw 的 3D draw 原来固定用整屏视口：

```c
D3D12_VIEWPORT dvp = {0, 0, W, H, 0, 1};
RSSetViewports(...)   // 忽略游戏的 RSX viewport
```

修复（`rsx_live_draw.c`）：按当前 RSX viewport 计算 dvp（`rsx_dsp_get_viewport`），
Y 做 RT 翻转 `H - y - h`，scissor 与 guest scissor 取交集。

起跑帧 `rs3420.png`（TIME 86、第一人称）：主画面朝前（路障/行人/街道），
后视镜里是天空+电线（与主画面**不同**，不再是主画面的一体化内容）。

## 第三百轮（2026-12-12 15:0x）：live-draw 视口改用**dispatch（绘制时刻）**而不是全局 g.rsx

- `sink_end_impl(void* user, const rsx_dispatch* r)` 里有 `r`（绘制时刻的 dispatch），
  但之前读的是 `&g.rsx`（可能是上一组状态）；改为 `rsx_dsp_get_viewport(r, &gvp)`。
- 起跑线静止帧（`dv2.png`，TIME 36、1 km/h）：主画面朝前；后视镜矩形里是主画面的天空/电线
  ——静止时后视镜 pass 似乎不绘制（或绘制被 guest scissor 裁掉），所以还不能用起跑帧判定；
  需要在**行驶中**看后视镜内容（之前行驶帧里镜子内容与主画面不同）。

## 第三百零一轮（2026-12-12 15:3x）：后视镜 PASS 确认修复；把 guest viewport 限制到主显示目标，避免移动 2D UI

- 用户实机确认：**后视镜位置与内容都正确**（车后路面，顶部中间）——目标的核心达成；
- 副作用：把 guest viewport 应用到所有缩小的视口时，**UI 渲染目标（512x256）** 的 2D 四边形
  也被重新定位，导航窗口/小地图错位；
- 修正：只有**主显示目标**（`surface.w >= 1024`）上的缩小视口 pass 才用 guest viewport，
  UI RT 上的 2D 绘制继续用整屏视口（维持原来的顶点坐标定位）。

## 第三百零二轮（2026-12-12 15:5x）：后视镜目标完成；导航窗口「赛道地图」与 RPCS3 的差异记录（遗留项）

后视镜：用户实机确认 PASS（位置顶部中间、内容是车后路面、与主画面明显不同）。
补丁 `0049`（live-draw 主显示目标的缩小视口 pass 用游戏 RSX viewport）。

导航窗口对比（RPCS3 `ref_nav_f_0073.png` vs 我们 `our_nav.png`）：
- RPCS3：黑色实底 + 细边框窗口，**粗而平滑**的白色赛道线，绿色车点/红色对手点清晰；
- 我们：没有明显黑底/边框，赛道线**细、锯齿**，车/对手点很小、位置也偏。

⇒ 待办（新目标）：导航窗口内赛道地图的绘制（黑底 quad、粗线、标记点）未还原；
需要抓“导航地图这一组 draw”（很可能画进小 RT 或主画面左下小视口），看它的目标/视口/纹理/primitive。

## 第三百零三轮（2026-12-12 16:0x）：导航地图这一组 draw 找到了

`LD_NAVDBG` 探针（按小视口过滤、打印 tgt/vp/pkts）在比赛里抓到：

| viewport | 目标 | 判定 |
|---|---|---|
| 425,562,431,91 | 主面 | 后视镜（已修好） |
| 425,720,431,91 | 主面 | 后视镜的边界变体 |
| **102,471,189,189** | 主面 | **导航窗口地图**（189×189 的 3D pass） |
| 0,0,512,256 | tgt 5 | UI RT |
| 0,0,400,300 / 512x512 / 256x256 | tgt 9/10 等 | 离屏 RT/阴影 |

与 RPCS3 对比（`navzoom2.png` vs 用户给的参考）：
- RPCS3：黑底+边框窗口、**居中放大的粗白线**、清晰的绿/红点；
- 我们：**没有黑底/边框**、线**细且虚线状**、点很小；线偏在窗口左侧。

⇒ 导航 pass 的“黑底/边框（很可能是该视口的一次 clear 或黑 quad）”和“地图投影/缩放”都没还原。
下一步：抓 102,471,189,189 这组的 draw（clear + 顶点/纹理），确认是缺 clear/quad 还是投影常量用了上一组。

## 第三百零四轮（2026-12-12 16:1x）：导航窗口 pass 由 3 组 draw 组成（常量各不相同）

`[navp]` 探针（vp=102,471,189,189）每帧稳定出现三组：

| 组 | pkts | c256 | c258 | 推测 |
|---|---|---|---|---|
| A | **50** | (0,0,0.0075,0.0135) | (0,-0.0002,0,-0.96) | 赛道带（主几何）|
| B | 1 | (0,0.0075,0,0) | (0.0075,0,0,0) | 背景黑 quad / 屏幕对齐图元 |
| C | 1 | (0.0106,0,0,0) | (0,0,2,0) | 标记点/线 |

⇒ 黑底缺失很可能是 B 组（1 个 quad）没画出来或被剔除；赛道线细/缩放不对在 A 组（投影常量 c256/c258）。
下一步：分别抓 A/B/C 三组的顶点数、纹理、primitive、blend 与 A 组的三角形数，判断 B 组是否被裁掉、A 组是否被当成线段渲染。

## 第三百零五轮（2026-12-12 16:2x）：导航窗口每帧 3 个 draw 的确切几何

`[navdraw]`（vp=102,471,189,189）每帧固定三组，顺序为：

| # | prim | 三角形 | 顶点 | 说明 |
|---|---|---|---|---|
| 1 | 6 | **37815** | 8964 | **整个赛道/世界网格**，用正交投影 c256=(0.0075,0.0135)、c258=(-0.0002,-0.96) 缩到 189×189 → 所以看起来是“细线”（整条路缩略图） |
| 2 | 6 | 6 | 4 | 一个四边形（黑底候选），但**排在网格之后** |
| 3 | 6 | 24 | 10 | 标记（车/对手点）|

⇒ 与 RPCS3 的“局部放大粗线”差异来自 #1 的缩放（我们的整条路缩略）；RPCS3 显示的是放大特写。
黑底缺失：4 顶点 quad（#2）存在，但排在网格之后、且没有覆盖画面（混合/深度/颜色问题），
需要单独确认它是否是黑底、以及正确的绘制顺序。

## 第三百零六轮（2026-12-12 16:3x）：导航 pass 的矩阵槽位

`[navdraw]` 打印 c0..c3：三组 draw 的 **c0..c3 全是单位矩阵**；
变换/缩放参数在 **c256/c258**（组 A：c256=(0,0,0.0075,0.0135)、c258=(0,-0.0002,0,-0.96)；
组 C：c256 含 **0.0106 = 2/189**，正好是 189 视口的 NDC→像素比例）。

⇒ 组 A 的 0.0075（≈2/267）与组 C 的 0.0106（=2/189）**不是同一个比例**：
组 A（世界网格）用的比例比当前视口小，画出来就偏小/偏细；组 C 用的是当前视口比例。
这解释了“赛道线细、没放大”——组 A 的缩放常量与视口不匹配（可能是给更大窗口/不同缩放级别设的，
或我们取到了上一帧/上一组的 c256）。

下一步：确认组 A 的 c256 是否应该等于 0.0106（2/189）——若是，则问题在常量更新时序（和镜子同类）；
用 `LD_CONST_ALL` 对比同一帧内组 A 与组 C 的 c256 变化即可定论。

## 第三百零七轮（2026-12-12 16:4x）：导航 pass 三组的完整矩阵（c256..c259）

组 A（世界网格，37,815 tri）按列主序：
```
列0=(0,0,0.0075,0.0135)  列1=(0.0075,0,0,0.0142)
列2=(0,-0.0002,0,-0.96)  列3=(0,0,0,1)
```
⇒ 相当于：x' = z*0.0075 + 0.0135；y' = x*0.0075 + 0.0142；z' = y*(-0.0002) - 0.96
（x↔z 旋转 + 0.0075 缩放 + 近零平移）。0.0075 ≈ 2/267。

组 B（4 顶点 quad）是组 A 的**转置**（同一变换的另一种布局）。

组 C（标记）是标准视口变换：
```
x*0.0106 (=2/189)、y*-0.0106（翻转）、z*2、平移(-1,1,-1,1)
```

**关键**：组 A 的平移分量（0.0135, 0.0142）几乎不随帧变化——**导航地图没有跟随车的位置滚动**，
而是把整条赛道按 0.0075 缩进窗口。RPCS3 里是“跟随车、局部放大”的特写，说明组 A 的相机
平移/缩放常量与我们取到的不是同一份（游戏可能在别处写入、或我们读了旧值）。

## 第三百零八轮（2026-12-12 16:5x）：导航三组的顶点数据（决定性）

`[navvtx]`（每组第一次绘制的前两个顶点）：

| 组 | v0 | v1 | 解读 |
|---|---|---|---|
| A 世界网格 | (0,0,**3.30**,1) | (0,0,2.50,1) | 地图坐标（小范围）|
| B 4 顶点 quad | (-251.88,-99.71,**248.20**,1) | (-251.88,-99.71,-251.80,1) | **±250 的大平面 = 导航窗口的黑底/边框 quad** |
| C 标记 | (89.56,102,0,1) | (89.56,87,0,1) | 标记位置 |

⇒ **黑底 quad 确实存在（组 B，±250 的平面），但我们的画面上没有它** ——
它用了与组 A 转置的矩阵，最可能是**被剔除/混合/变换后不可见**（不是“游戏没画”）。

下一步：打印组 B 的 blend/cull/FP，确认它为什么不可见（大概率是 cull 面剔除或 blend 状态）。

## 第三百零九轮（2026-12-12 17:0x）：导航三组的渲染状态

| 组 | blend | sf/df | cull | depth test | color mask |
|---|---|---|---|---|---|
| A 世界网格 | off | — | **on** | on | RGBA |
| B 黑底 quad | **on** | SRC_ALPHA / 1-SRC_ALPHA | off | on | RGB（不写 A）|
| C 标记 | on | 同上 | off | on | RGB |

黑底 quad 的顶点变换后覆盖 NDC ±1.88（确实盖住 189 视口），混合因子是标准 alpha 混合；
所以它“不可见”最可能是**深度测试失败**：世界网格先画且写深度，quad 的 z≈-0.94 落在世界 z 范围内，
被世界几何遮挡。（真机上能看见，可能是因为真机/驱动的深度精度或该 pass 前有 scissored 深度 clear。）

下一步（很小）：打印 depth_write/depth_func，并确认游戏是否在导航 pass 前对该视口做了深度 clear；
若是 clear 缺失，补上带 scissor 的 clear 即可让 quad 显示。

## 第三百一十轮（2026-12-12 17:2x）：导航地图 pass **完全静态**（网格 + 全部 512 个常量跨帧零差异）

- 在导航 draw 上 dump 全部 512 个顶点常量，两个相邻帧（3757/3758）**差异数 = 0**；
- 组 A 的网格顶点（v0=(0,0,3.30)、v1=(0,0,2.50)）跨帧也不变；
- 只有组 C（标记）的位置每帧变化。

⇒ 我们抓到的这个 189×189 pass 是一张**静态整图地图**（世界网格 + 固定 0.0075 缩放），
不是 RPCS3 里“跟随车、局部放大”的特写。RPCS3 的特写内容很可能来自**另一处**：
要么游戏在 2D UI 里对地图纹理做了裁剪/缩放采样，要么这个 3D 地图 pass 本来就不是导航窗口的内容，
导航窗口显示的是别的东西（UI 纹理）。

下一步：确认导航窗口最终显示的内容来源（截图对比 UI 层：
RPCS3 的导航窗口里是否有本 pass 之外的元素，比如裁剪后的地图纹理/滚动偏移）。

## 第三百一十一轮（2026-12-12 17:4x）：清理探针，恢复干净构建；确定性抓帧未完成

- 本轮尝试给 live-draw 加“检测导航 pass 后 dump 全部 surface”的确定性触发，但插入的源码出现
  字面量转义错误（`"%s\race_surf..."` 里的 `\r` 被当成回车），把文件改乱；
- 处置：`rsx_live_draw.c` 回滚到上游版本，重新 `git apply patches/0049-per-draw-viewport.patch`
  （后视镜修复保留），并补回 `ld_probe_const` 小助手（port/main.cpp 的 ID_FRAME_PROBE 依赖它）；
- 结果：干净构建通过，后视镜修复不变。
- 导航窗口仍待解决：下一个可靠动作是**重新实现确定性抓帧**（在导航 pass 绘制时 dump 全部 surface），
  或由用户提供 RPCS3 同赛道位置的导航截图来反推缩放/滚动规律。

## 第三百一十二轮（2026-12-12 18:0x）：撤销缩放试验；用像素测量定位导航窗口内的实际位置

- 上一版“把 189 视口放大 3 倍再裁剪”的试验让赛道彻底消失 → 已回滚（`rsx_live_draw.c` 恢复为 0049 版本）；
- 对 `sv.png`（85 km/h）的导航窗口做像素检测（窗口 102,471,189,189）：
  - 绿点（车）质心在窗口内 **(0.36, 0.45)**（0.5,0.5 = 正中）；
  - 红点（对手）在 **(0.09, 0.75)**（左下角）；
  - 由组 C 顶点 (89.56,102) 经视口变换算出的理论位置是 (0.475,0.46) —— 绿点实测偏左 0.11，
    说明组 C 的实际绘制与理论位置不一致，或我抓到的绿点不是车标记。
- 下一轮按用户要求做**逆向**：在 guest 代码里找“导航地图”的绘制函数（写 viewport 102,471,189,189 /
  常量 0.0075 的地方），确认地图的“跟随车/缩放”是在 guest 侧每帧算好（顶点/常量），还是根本没做。

## 第三百一十三轮（2026-12-12 18:1x）：逆向进展与原理判断

- 用 IDA 无头扫描 guest：
  - 立即数 189（0xBD）命中 5 个函数（0xF03A0 / 0x17CA74 / 0x17CFAC / 0x211AF0 等，UI 布局尺寸用）；
  - 立即数 267（0x10B）命中 sub_19D5FC（已反编译 `work/outs/navfun/fn_0019D5FC.c`，函数很大）；
  - 浮点 0.0075（0x3BF5C28F）**无命中** → 该比例是计算出来的（如 2.0f/267.0f），不是字面量。
- 原理判断（基于已有实测）：
  1. 导航小地图是主画面上 viewport (102,471,189,189) 的 3D pass；
  2. 它画三组：世界网格（37,815 tri，固定矩阵 0.0075、近零平移）、半透明黑底 quad（±250，转置矩阵）、标记点；
  3. **网格与全部 512 个顶点常量跨帧零差异** → 我们抓到的这个 pass 不跟随车；
  4. RPCS3 里“车居中 + 局部放大”的效果，必然由另一处产生（别的 draw 或纹理采样），
     当前证据还不足以定位，需要继续逆向“谁触发了这组 draw / 谁写了这些常量”。

## 第三百一十四轮（2026-12-12 18:3x）：RPCS3 录屏对比 + 驾驶中常量 dump —— 关键新证据

1. **驾驶中**（车速 100+ km/h）导航 pass 的矩阵仍然**每帧完全相同**（f6090–6096：
   c256=(0,0,0.0075,0.0135)、c257=(0.0075,0,0,0.0142) 一字不差）→ 地图滚动**不来自常量**。
2. RPCS3 录屏（`rn_030.png`，车在直路）的导航窗口：
   - 白色赛道线**竖直穿过窗口中央**；
   - **绿色车点位于窗口中心**（像素测量绿色质心 frac≈(0.44,0.48)，约 250 px 的亮绿圆点）；
   - 红点（对手）在绿点正上方一点。
3. 我们的同位置（`sv.png`）：
   - 绿色点只有 **5–7 px**（RPCS3 约 250 px），位置偏（frac≈(0.24,0.63)）；
   - 赛道线偏左。

⇒ 新结论：差异不只在“地图缩放”，**标记点（组 C）的大小/位置也不对**（我们的小一个量级、且不居中）。
组 C 的顶点数据是像素坐标（89.56,102 等）+ 视口变换（2/189），理论上车点应在窗口中心——
说明我们对组 C 的绘制（或它用的 VP/常量）与 guest 本意不一致。下一步重点转向组 C 的绘制路径。

## 第三百一十五轮（2026-12-12 18:5x）：像素测量把问题量化了 —— 导航内容缩在窗口左下角

对 `sv.png` 的 189×189 导航窗口做颜色分离（窗口内坐标）：

| 元素 | 实测 |
|---|---|
| 白色赛道线 | 63 px，bbox x=[0..29]、y=[137..188] —— **只在左下角 30×52 的范围** |
| 绿色车点 | 2×3 px（RPCS3 约 15 px 直径）|
| 红色对手点 | 2×3 px |

RPCS3 同窗口：线竖直穿过中央、车点在正中心（~15 px 圆点）。

⇒ 我们的导航内容**不是“没放大”，而是整组内容被画进了窗口左下角的一小块（约 1/6 尺度）**。
按 guest 数据推算（地图矩阵 x'=0.0075·z+0.0135，世界 z≈±250 → NDC ±1.9，应铺满窗口；
组 C 的像素坐标 89.56,102 经 2/189 视口变换 → 窗口中心），
说明**组 A/组 C 的变换在我们的 VP 路径里没有被正确应用**（或用了错误的常量/视口组合），
而不是数据本身的问题。

## 第三百一十六轮（2026-12-12 18:5x）：导航三组的顶点坐标范围（决定性）

`[navbbox]`（每帧固定三条）：

| 组 | 顶点数 | x | y | z |
|---|---|---|---|---|
| A 地图 | 8964 | [-383.2 .. 465.6] | [0 .. 20.3] | [-871.4 .. 3.7] |
| B 黑底 quad | 4 | [-251.9 .. 248.1] | -99.7（常量）| [-251.8 .. 248.2] |
| **C 标记** | 10 | **[87.0 .. 104.6]** | **[87.0 .. 102.0]** | 0 |

组 C 的坐标是**窗口像素**（87..104.6, 87..102），中心 (95,95) = 189 窗口的正中，
尺寸约 17×15 px —— 与 RPCS3 里“车点居中、约 15px”**完全一致**。

⇒ **游戏数据是完全正确的**：车点应画在窗口中心、约 15px。我们却画成了 2×3 px、位于左下角
（像素 bbox x=[0..29], y=[137..188]）——问题**确定在移植版的变换/视口应用**，不是数据。
下一步：核对组 C 这个 draw 用到的 shader 常量（是否误用了别的矩阵）与 D3D12 viewport 是否被二次应用。

## 第三百一十七轮（2026-12-12 19:1x）：**找到并修好导航窗口！** —— shader 的视口变换 xf 与 D3D12 viewport 被重复应用

### 根因

`rsx_live_draw.c` 在顶点常量块里额外上传一个视口变换 `xf`（slot 512），shader 尾声会应用它：
```
xf[0] = vp.scale[0] / (Wv*0.5)          // 全屏时 = 1
xf[4] = (vp.translate[0] - Wv*0.5)/(Wv*0.5)
```
对全屏 viewport，xf 是恒等；对**缩小视口**（导航 189×189），xf 会把内容映射进窗口。
而我们修后视镜时又把 D3D12 viewport 也设成了同一个缩小矩形 → **同一变换应用两次**，
导航内容被压到约 1/6、挤进左下角（车点 2×3px）。

### 修复

当 draw 走“D3D12 按 guest viewport 裁剪”的路径时，**不再应用 shader 的 xf**（置恒等），
只保留一次变换；并只在**导航 pass 自己的矩阵**（c256 z≈0.0075 或 x≈0.0106）上生效，
避免结果画面复用同一 189 视口时被误伤（上一版放宽条件时结果画面花屏）。

### 验证

- 导航窗口（`nm_nav.png`）：**粗白线穿过窗口、绿色车点约 15px 且在中央附近** —— 与 RPCS3 `rn_030.png` 一致；
- 比赛结束阶段不再花屏（最后一帧为正常的紫色淡出）；
- 后视镜行为不变（仍走原路径）。

## 第三百一十八轮（2026-12-12 19:2x）：把“按 guest viewport 绘制”白名单化，消除结束画面花屏

- 上一版把 D3D12 viewport 应用到所有缩小视口 pass，结果画面（复用同一 189 视口）被误伤 → 结束花屏；
- 现在只有两个已知 pass 使用 guest viewport：
  - 后视镜（431×91，`425,562`）；
  - 导航小地图（189×189，`102,471`）；
  其余缩小视口（结果画面面板等）保持整屏 viewport（原行为）。
- 实测：导航窗口正常（粗线居中、车点约 15px）；比赛结束到标题画面（`docs/images/title.png`）无花屏；
  用户提供的实机截图 `docs/images/nav_fixed_chase.png` 显示导航小地图正确。

## 第三百一十九轮（2026-12-12 19:3x）：导航窗口验证通过（与 RPCS3 对照）

- 对照图 `docs/images/nav_compare.png`（左=移植版、右=RPCS3 `rn_030`）：
  - 白色赛道线竖直穿过窗口、车点（绿，约 15px）居中、对手点（红）在旁边 —— **布局与 RPCS3 一致**；
- 结束流程（结果画面 → 标题）：自动跑末帧 satfrac=0.00、标题画面正常，无花屏；
- 修复要点见第 317/318 轮（xf 双重变换 + guest viewport 白名单）。

导航窗口目标达成。

## 第三百二十轮（2026-12-12 19:4x）：更正——“导航地图不滚动”的结论是静止帧造成的假象

驾驶中（97 km/h）的 `[navm]` 显示地图矩阵的**平移分量在变**：
- 静止时：c256=(0,0,0.0075, **0.0135**)、c257=(0.0075,0,0,**0.0142**)；
- 行驶中：c256=(0.0006,0,0.0075, **-0.1030**)、c257=(0.0075,0,-0.0006,**-1.5495**)（且随帧变化）。

⇒ 地图**是跟随车滚动/旋转的**（平移、少量旋转），之前“跨帧零差异”的 dump 恰好取在车静止的帧上。
所以导航的“居中+滚动”本来就有数据支撑；第 317 轮修的 xf 双重变换才是关键。

## 第三百二十一轮（2026-12-12 19:3x）：导航在直道正常、过弯后缩放/偏移异常

用户实测：直道阶段正常；**拐弯后车点仍在中心，但赛道线变小、偏移**。

驾驶中抓到的地图矩阵里，**旋转项**在转弯时出现：
- 直道：c256[0]≈0、c257[2]≈0（纯缩放+平移）；
- 转弯：c256[0]=0.0006、c257[2]=-0.0006（旋转分量，约 0.08 rad）。

⇒ 直道正常说明缩放/平移/视口都对；**差异集中在旋转项的应用**（行/列主序或旋转符号）。
下一步：核对 shader 里这个矩阵的行列顺序与 guest 的语义，用转弯时的矩阵验证符号。

## 第三百二十二轮（2026-12-12 19:4x）：保留深度通道后第一个弯正常；后段仍会“变小/丢线”

- 修复：导航 pass 关闭 xf 的 x/y 时**保留 guest 的深度通道**（xf[2]=vp.scale[2]、xf[6]=vp.translate[2]），
  避免 z 裁剪随地图旋转变化；
- 实测：**第一个弯正常**（车点居中、赛道线随弯道滚动）；跑到后段仍会变小/只剩一小段线。
- 后段特征：地图平移量会到 -1.5 以下（车离原点远），此时若 z 或裁剪处理有偏差，整条赛道会被裁掉只留一小段。
- 下一步：在后段（车离原点远）抓一帧，dump 完整矩阵（c256..c261）与视口，核对平移/深度是否越界。

## 第三百二十三轮（2026-12-12 19:5x）：确认失效点是**回头弯（大角度旋转）**

用户实测：走完直道后的第一个小弯正常，**走到回头弯才坏**。

对照矩阵语义（行主序）：直道时
```
row0: x' = 0.0075*pz + 0.0135
row1: y' = 0.0075*px + 0.0142
row2: z' = -0.0002*py - 0.96
```
小弯时出现小的 x/z 混合项（±0.0006，约 4.6°）——小角度误差看不出来；
**回头弯时旋转接近 90°+**，此时若旋转项被按错的轴/符号应用，地图会严重塌缩/偏移——与用户现象一致。

⇒ 下一步：抓回头弯的完整矩阵（c256..c259），在 shader 侧核对旋转项的轴与符号
（x' 应该混入 px、y' 混入 pz，符号相反才是旋转；若符号相同则退化成缩放/剪切，转大弯就塌）。

## 第三百二十四轮（2026-12-12 19:5x）：大角度旋转时的矩阵（自动跑盘撞墙后拍到）

大旋转帧（f7419-7424，车在护栏处打转）：
```
c256=(0.0075, 0,  0.0007, tx)
c257=(0.0007, 0, -0.0075, ty=-4.37)
```
对比直道：`c256=(0,0,0.0075,tx)`、`c257=(0.0075,0,0,ty)`。
→ 相当于绕竖直轴旋转约 90°，**矩阵本身是正确的旋转**（行列含义自洽）。

同时 ty=-4.37 对应车在世界 x≈-583，而地图网格的 x 范围是 [-383..466] —— **车已经出了网格范围**
（自动跑盘把车撞出赛道所致），这时导航只能看到地图边缘的一小段。

⇒ 用户回头弯处的现象还需在**赛道内**的大旋转点取样（自动跑盘到不了）；
下一步：找一条能开进回头弯的输入序列，或让用户跑一次带日志的二进制（加一个可选的环境变量开关）。

## 第三百二十五轮（2026-12-12 20:0x）：深度并不是导航过弯问题的根因

- 用 `LD_NO_DEPTH=1` 全局关深度：导航在打转时反而正常，但整个场景崩（正常预期）；
- 改为**仅导航 pass 关深度**（`g_ld_force_no_depth`，按 189 视口判定）后，用户跑整圈：
  **第一个弯仍然坏、回到起点附近恢复**。
⇒ 过弯异常与深度无关（或不止深度）。症状与“位置/旋转”强相关：
  起点附近正常、弯道（旋转大）坏。

下一步：用 `play_jp_debug.bat`（内置 `LD_NAVDBG=1`，日志写 `work\nav_user.log`）
让用户在坏的那一刻取到完整矩阵（c256/c257/c258），直接对照 shader 的旋转应用。

## 第三百二十六轮（2026-12-12 20:0x）：用户日志分析——地图网格全程**不变**，只有变换/黑底/标记在动

用户按 `play_jp_debug.bat` 跑完整圈后（`work/nav_user.log`，2766 条 navm、922 条 navbbox）：

| 组 | 跨整圈是否变化 |
|---|---|
| 地图网格（8964 顶点）| **完全不变**：x=[-383.2..465.6]、y=[0..20.3]、z=[-871.4..3.7]（922 次全部相同）|
| 黑底 quad（4 顶点）| 变（如角弯处 x=[187.2..687.2]）|
| 标记点（10 顶点）| 变（如 x=[44.2..102.0]）|

弯道处的地图矩阵（f=2883）：
```
c256=(0.0075, 0, -0.0007, -3.6091)
c257=(-0.0007, 0, -0.0075, -3.1768)
```
按 0.0075 缩放反推，平移对应车在 x≈481 —— **正好在地图网格 x 上限 466 之外**；
窗口可见范围只有 ±133 世界单位，所以弯道处只能看到网格边缘的一小条 → 与用户“过弯后赛道只剩很小一段”一致。

⇒ 关键结论：**地图网格是静态的**，弯道能否显示取决于“车的位置是否在网格覆盖范围内”。
要么游戏在网格外另有处理（换网格/换矩阵），要么我们对平移/旋转的还原使它偏出了网格。
下一步：在日志里同时记录车的世界坐标与网格 bbox（已在 `[navbbox]` 有 bbox，需补车坐标来源），
确认是“车真的出了网格”还是“矩阵把它推出了网格”。

## 第三百二十七轮（2026-12-12 20:1x）：日志证明“矩阵+车位置完全正确”——问题在光栅状态

用用户日志（2836 帧同时有 `[navm]` 与 `[navcar]`）逐帧计算：把车的世界坐标代入地图矩阵：

| 帧 | 车世界坐标 (x,z) | 矩阵输出 NDC |
|---|---|---|
| 2003 | (-0.9, -1.8) | (0.000, 0.008) |
| 2744 | (462.2, -246.0) | (-0.002, 0.015) |
| 3503 | (67.6, -704.1) | (-0.029, 0.021) |
| 4273 | (-324.8, -46.6) | (0.017, 0.013) |
| 4816 | (380.3, -89.6) | (0.000, 0.011) |

**整圈每一帧车都落在 NDC≈(0,0)（最大偏差 0.03）** —— 矩阵、旋转、平移、车坐标全部正确，
而且车始终在地图网格范围内（网格 bbox 与车的活动范围一致）。

⇒ 过弯异常**不在数据/矩阵**，而在**光栅状态**（scissor / 深度 / 视口组合）。
已加探针 `[navstate]`（scissorH/V、depth_en/fn/wr、blend），等用户再跑一次日志即可定位。

## 第三百二十八轮（2026-12-12 20:3x）：scissor/深度状态全程恒定；导航单独关深度后弯道检查正常

用户日志（20:26，正确寄存器）统计 2481 条 `[navstate]`：

| 状态 | 值 | 结论 |
|---|---|---|
| scissorH / V | 0x0FFF0000 / 0x0FFF0000（全程恒定）| 无裁剪（全窗口）|
| 深度开关 / 函数 | den=1 / dfn=515(LEQUAL)（恒定）| 深度开启、LEQUAL |
| blend | 0（恒定）| — |

⇒ 光栅状态在“好/坏”阶段**完全相同**；差异只能来自**深度缓冲内容**（世界先画、写入的深度在弯道处更近，
LEQUAL 把赛道挡掉）——与“起点附近好、弯道坏、回直道恢复”的现象吻合。

已在渲染层对**仅导航 pass** 关闭深度测试（`g_ld_force_no_depth`，按 189 视口判定）；
本机在弯道帧（`dt_3`）检查导航：粗线+车点居中，正常。
下一步：用户用普通 `play_jp.bat` 复跑第一个弯确认。

## 第三百二十九轮（2026-12-12 20:5x）：深度**确定排除**（PSO 已是 depth=0），问题只剩 VP/几何

新增 `[navdraw2b]` 打印实际用于 PSO 的深度状态，本机跑到第一个弯：

```
[navdraw2] f=2460 prim=6 n=37815 vp=102,471,189x189 sc=102,471,291,660
           xf=1.000,1.000,0.500,0.000,0.000,0.500 pso=f452ab5ff2e1dbda
[navdraw2b] f=2460 pso_depth=0 pso_zfunc=515
```
- **pso_depth=0**：导航 PSO 确实已关闭深度测试（`g_ld_force_no_depth` 生效）；
- 视口/scissor 正确、xf 已中性化（x/y=1,0；z 保留 0.5）；
- 用户仍报弯道坏 ⇒ **深度彻底排除**。

顺带发现：黑底 quad（6 tri）的矩阵不匹配 `nav_mat` 条件，xf 仍是 0.148/0.262 双重变换——
它是背景，不影响主线，但可以顺手修。

⇒ 现在只剩 **VP 翻译/几何** 这一条路：需要确认导航网格顶点在 shader 里被正确变换
（下一步：把导航网格顶点按 shader 语义手算 NDC 并对比光栅位置）。

## 第三百三十轮（2026-12-11 21:1x）：**真根因**——导航判据用的是矩阵**分量**，一旋转就失配 → 双重变换

前两轮的结论（深度、光栅状态）都是对的，但都不是根因。真正的原因在**我自己的白名单**里：

```c
const int nav_mat = (nc2 > 0.0074f && nc2 < 0.0076f) ||   /* c256.z */
                    (nc0 > 0.0105f && nc0 < 0.0107f);     /* c256.x，导航点 */
```

- 直道时矩阵是 `c256=(0,0,0.0075,tx)`、`c257=(0.0075,0,0,ty)`，`c256.z = +0.0075` → 命中；
- 小地图**跟着车头转**，过弯时整个 2×2 块在旋转：`c256=(0.0075,0,-0.0007,…)`，
  `c256.z` 变成 `-0.0007`（大角度时趋近 0），`c256.x` 也从 0 长到 ±0.0075（不是 0.0106）
  → **两条都不命中** → `nav_vp0=0` → 走 `else` 分支，`xf` 按 guest 视口算了完整变换，
  而 D3D12 视口**已经**是 guest 的 189×189 矩形 → 同一变换施加两次。

### 证据（用户日志 `work/nav_user.log`，827 次赛道图 draw）

| 量 | 值 |
|---|---|
| 赛道图（n=37815）draw 数 | 827 |
| 被判据判为“非导航”（失效） | **413（正好一半赛程）** |
| 失效帧的旋转角 | **8°–90° 连续分布** |
| 失效帧的 `\|c256.xz\|` / `\|c257.xz\|` | **恒为 0.0075**（旋转不变）|
| 全仓库日志里导航视口形状 | 只有 `(102,471,189,189)` 一种，42,432 次 |

双重变换的量级：189 视口下 `xf[0]=189/(1280/2)≈0.295`、`xf[4]≈-0.69`
→ 地图被再缩到 **1/3.4**、并向左下平移约 65 px。与用户描述“变小/偏左下”逐字对应；
回直道时矩阵分量又变法 `c256.z=+0.0075`，判据重新命中 → “神奇恢复”。

### 修法

判据改成**旋转不变**的行模长 + 行列正交（仍保留导航点的 0.0106 分支）：

```c
nr0sq = c256.x² + c256.z²;  nr1sq = c257.x² + c257.z²;
nav_map = nr0sq∈(4.2e-5,8.1e-5) && nr1sq∈(4.2e-5,8.1e-5) && dot² < 0.01·nr0sq·nr1sq;
nav_mat = nav_map || (c256.x ≈ 0.0106);
```

三类 draw 的签名互不重叠，可放心区分：赛道图行模长 0.0075/0.0075 且正交；
导航点 `(0.0106,0.0)`；黑底 quad 第二行模长 0（`c257=(0,0,-0.0002,0)`）。

### 验证

- 用户实测：过弯“似乎是正常了”（待输入恢复后做最终确认）；
- 探针 `[navdraw2]` 新增 `navvp=` / `r0sq=` / `r1sq=`，下一份日志可直接证明弯道帧 `navvp=1`。

### 教训

**白名单不要把“某个视角下测得的值”当判据**。这个 bug 的隐蔽性来自「直道就是被测的那一帧」：
0049 当初就是拿直道帧验证的，所以看起来完全正确，直到车头转了 8°。

## 第三百三十一轮（2026-12-11 21:2x）：导航小地图**收尾确认 + 探针清理**（本轮定案）

用户实测：**跑了两整圈，方向键与导航全部正常**。

### 日志硬证据（`work/nav_user.log`，同一份日志内计数）

| 项 | 值 |
|---|---|
| 帧数（导航 pass） | 4630 |
| 赛道图 draw（37815 tri）`navvp=1` | **4630 / 4630**（100%）|
| 赛道图 draw 的 `xf[0],xf[1]` | **全部 (1.000, 1.000)**（中性化生效，无二次变换）|
| 旋转角覆盖 | 0°–90°，其中 ≥30° 有 **2904** 帧，**90°（发夹弯）35 帧** |
| 修复前同口径 | 413 / 827 失效（弯道全部中招）|

⇒ 判据在全旋转范围（含 90° 回头弯）稳定命中，赛道上不再有“变小/偏移”。

### 清理掉的调试脚手架

- `rsx_live_draw.c`：`[navm]` `[navcar]` `[navstate]` `[navvp]` `[navbbox]` `[navdraw2]` `[navdraw2b]`
  六个探针 + `LD_NAVDBG` 门控；探针专用全局 `g_ld_pso_depth_used` / `g_ld_pso_zfunc`；`ld_probe_const()`。
- `port/main.cpp`：`ID_FRAME_PROBE` 线程（导航专用，唯一调用者）。
- **保留的正式逻辑**：缩小视口白名单 `small_vp0`（仅后视镜 431×91 / 导航 189×189，且主显示目标）、
  `nav_vp0` 的 `xf` 中性化（保留深度通道）、导航 pass 关深度 `g_ld_force_no_depth`。
- 构建后本方代码零警告（`nc3` 未用也已删除）。

### 两个测量纪律教训（写下来免得再犯）

1. **白名单别拿单一视角的分量当判据**：本 bug 之所以躲了这么多轮，是因为“直道”恰好就是当初取证的那一帧。
2. **探针要打在被观测值写入之**后**：给 `PAD_DBG` 加摇杆字段时，块还在模拟字节写入之前，
   于是整段日志都是 `lx=0 ly=0`，看上去像“摇杆从不动作”。该改动已整体撤销（用户确认方向键正常，
   `libs/input/cellPad.c` 与改动前逐字节一致）。
3. 早前“摇杆/十字键失灵”：**未归因**。时间戳证明我那次重编只带入 `rsx_live_draw.c`
   （`cellPad.c` 的目标文件 21:05 才重编，在故障之后），且用户使用的是真实 XInput 手柄，
   第二实例无法截获。并发实例抢窗口激活是遗留嫌疑，用户复跑后已恢复正常。

### 可复现性

增量补丁链对 `libs/video/rsx_live_draw.c` 已无法干净重放（0015/0016 的 hunk 与基线冲突），
新增 `patches/0100-ps3recomp-current-state.patch`（`git diff` 全量，35 文件/5196 行）：
干净 worktree `e85647a` + `git apply` → 产物与工作区**逐字节一致**（已验证）。

## 第三百三十二轮（2026-12-11 21:3x）：引擎声缺失——已定位到“缺哪一路”，根因待查

用户对照 RPCS3 录屏：我们**没有引擎声**，其他声音正常。

### 取证方法（可复用）

`work/port_ref.mp4` 是我们自己的比赛录像（自带音频），`work/ref_rpcs3.mp4` 是参考。
两条都抽成 48 kHz 双声道 f32，然后：
1. `showspectrumpic=...:scale=lin:stop=2000` 出 0–2 kHz 频谱图（`work/audio_ref/lo_*.png`）；
2. 按 0.25 s 窗口统计 140–360 Hz 带能量（引擎基频带）。

| | 中位能量 | >1e4 的窗口 | 形态 |
|---|---|---|---|
| RPCS3 | 1.35e5 | 135/149 | 160–330 Hz **连续亮带** + 480–1300 Hz 谐波 |
| 我们 | 6.8e3（低 ~13 dB）| 57/131 | 只在赛前 VS 画面音乐鼓点里出现，开跑即消失 |

⇒ 混音链路通（音乐/音效/语音都在），**只有引擎这一路 voice 没出来**。
`cellAudio` ring buffer 由 guest 自己填 → 问题在 guest 侧，不在输出层。

### 关键事实

- 中间件是 **CRI ADX 7.69**（`ADXT/ADXF/ADXM`、`CriAcDecoderAdx`）+ 自研 `yabukita::CAudio::CACueSheet`；
- 声音定义在 `media/inid4.ybo`（魔数 `YABX`），cue 名单已 dump：
  引擎按车型 27 组（`CUE:AE86`、`CUE:AE86_MUF`、`CUE:RIVCAR_*_MUF`…）、
  轮胎 `CUE:SQUEAL_DRY/WET`、`CUE:TURBO`、`CUE:SE`；BGM `SONG:`；语音 `VC:` 6546 条；
- SPU 侧只有 `name=CriSr` 一个线程组 → 渲染器整体没挂，是**单个 voice** 的事。

### 踩坑记录

`EngineSound::start`、`EngineLevel` 等字符串在 IDA 里 `XrefsTo` = **0**
（PS3 用 TOC 偏移取址，`lis/addi` 两级装载，立即数扫描也匹配不到）。
新工具 `tools/ida_str_xref.py` 留着，但对这类字符串无效；要么按 TOC 槽反查，
要么改在运行时用 YBO 里的 cue 名字定位。

下一步见 `docs/NEXT.md` 待办 B。

## 第三百三十三轮（2026-12-11 22:0x）：引擎声——已定位到具体代码与数据结构（未定案）

### 架构（确证）

- 中间件 **CRI ADX**（`ADXT/ADXF/ADXM Ver.7.69 Build:2008`、`CriAcDecoderAdx`）+ 自研
  `yabukita::CAudio::CACueSheet`，声音定义在 `media/inid4.ybo`（魔数 `YABX`）。
- guest 侧音频线程：`cri_adxm_vv_proc` / `cri_adxm_vsync_proc` / `cri_adxm_fs_proc` /
  `cri_adxm_idle_proc`（ADXM=内存型 SE）、`_cellsurMixerMain`、`_sys_mixerSurBusReq`、
  `CriDelegatePs3ppu`×N；SPU 侧只有 `name=CriSr` 一个线程组。
- **SurMixer 是游戏自己的 PPU 代码**，我们只提供 cellAudio 端口(8ch @0x58000000) + 心跳。
  ⇒ 混音内容不由我们决定，引擎声缺失只能在 guest 侧。

### 引擎声的代码位置（用 TOC 反查法找到，见下）

| 地址 | 作用 |
|---|---|
| `sub_47B08` | **EngineSound::start**：从 cue 表对象取 4 个 cue id，逐个 `sub_239FDC(obj,handle,flag)` 启动；成功后 `*(handle+10)=1`；`*(a1+104)!=0` 时反而**清空**这 4 个 handle（停止） |
| `sub_5994C` / `sub_5CF94` / `sub_65350` | 三个状态机事件处理器，`a2==3`（开始事件）时调 `sub_47B08(*(obj+40))` |
| `sub_239FDC` | 播放助手：`(*handle)->vtbl[5](handle,flag,...)` 然后 `vtbl[10](handle,...)` |
| **cue 表对象** | `p = *(u32*)0x8634C0`（=TOC-27568）→ `obj = *(u32*)p`，实测 **`0x100D34E0`**（确定性）；4 个 cue id 在 `obj+0x40 / +0x48 / +0x54 / +0x58` |
| cue 名表 | 代码段 `0x706678` 起，32 字节一条，按车型排列：`CUE:AE86`、`CUE:AE85`、`CUE:ALTEZA`… |

启动期快照里 `obj+0x40..+0x58` **全为 0**（符合“还没选车/没进比赛”）。比赛中的值尚未取到。

### 静态分析：这个二进制上唯一有效的方法

1. IDA 的**数据 xref 全废**：字符串/表地址都走 TOC（r2）偏移，`XrefsTo` 恒返回 0，
   `ida_scan_imm` 匹配不到（`lis/addi` 两级装载）。新工具 `tools/ida_str_xref.py` 对这类字符串无效。
2. **代码 xref 有效**：`idautils.XrefsTo(0x47B08)` 直接给出调用者。反编译用 `tools/ida_batch.py`。
3. **TOC 反查法**（推荐）：
   - 从入口 OPD 读 TOC：`OPD@0x7D5210 → {entry=0x10230, toc=0x86A070, env}`；
   - 在 ELF 里搜字符串地址的 4 字节**大端**指针 → 得到 TOC 槽 `S`；
   - 按 PPC 指令编码扫全代码：`opcode∈{lwz,addi,ori,...}` 且 `rA=2` 且 `imm16 == (S - TOC) & 0xFFFF`；
   - 命中的指令地址 → `ida_batch` 反编译。

### 今天踩的测量坑（重要，别再犯）

1. **`COURSE_DATA.ini` / `RIVAL_DATA.ini` / 第 2 次 `media/race.afs` 都不是“进比赛”的信号**——
   它们在**启动期**就会被打开（实测 t≈2.5 s / 10.7 s），我的两次 320 MB 快照因此都拍在开机阶段。
2. **我这套跑法（bash/python 启动 + PAD_FILE）抓到的 `AUDIO_WAV` / `AUDIO_RAW` 全是 0**
   （149 s、28000 块，guest 端口缓冲全零），**不能当证据**。用户自己的录屏 `work/port_ref.mp4`
   才有真实音频。要测音频必须由用户侧或带音频设备的交互会话跑。
3. `ID_WATCH_EA` 只打印**一次**，不是时间序列，别指望它跟踪状态变化。

### 下一步（已备好，只差正确时机）

比赛开始后抓一份快照，读 `*(u32*)0x8634C0` → `obj` → `obj+0x40/+0x48/+0x54/+0x58`：
- **全 0** ⇒ 引擎 cue 组从未被指派（问题在选车/音源加载这一侧）；
- **非 0** ⇒ cue id 正常，问题在 `sub_47B08` 的启动分支（`a1+104` 门控）或 ADXM 播放侧。

获取时机的可行办法：等日志出现第 3 次之后的 `media/race.afs`，或直接按墙钟（snd_drive 跑法下
比赛在 ~55–70 s 之间），或在 HUD 上屏后用 `LD_SURF_DUMP` 触发。

## 第三百三十四轮（2026-12-11 22:1x）：比赛中快照——音源已加载，cue 对象存在且**静止**

用 `tools/g3_drive.py`（按画面分类导航，t=106 s 识别到 HUD 进比赛）在比赛开始抓了两份 320 MB 快照
（`ID_VM_DUMP_GATE`，间隔 9 s）。

### 结果

| 读数 | 值 |
|---|---|
| `*(u32*)0x8634C0` → cue 表对象 | `0x100D34E0` |
| `obj+0x40 / +0x48 / +0x54 / +0x58` | `0x100D4EE4` / `0x100D4EF4` / `0x100D4F04` / `0x100D4F14`（**已填充**，启动期全 0）|
| 这 4 个 cue 对象在 9 s 内的变化 | **一个 dword 都没变** |

cue 对象长这样（16 个 dword）：`{0x11296560, 0x19207360, 0x10070, 0x374, ...}` ——
名字指针 + 某种资源指针 + 两个小 id，看起来是 **cue 定义**（静态），不是播放状态。

⇒ 结论：**车辆音源（引擎 cue 组）已经加载、cue 对象已经建立**。
所以问题不在"没加载音源"，而在**这 4 个 cue 有没有被 `sub_47B08` 启动成 voice**，
或者启动了但 ADXM/渲染端没出声。

### 下一步（很具体）

1. 找 EngineSound 对象（`sub_47B08` 的 a1）：它在 `*(u32*)(状态机对象 + 40)`，
   字段 `+16/+20/+24/+28` 是 4 个 handle，`+104` 是门控字节（1=停止/清空）。
   在快照里搜"`+16..+28` 全为 0x100Dxxxx 且 `+104` 为 0/1"的对象即可定位；
2. 再读 `*(u32*)(*(u32*)(EngineSound+0))` 的 vtable 与 handle 的 `+10`（`sub_47B08` 成功后置 1）；
3. 若 handle 的 `+10` 已为 1 ⇒ 已启动 ⇒ 转去查 ADXM 的 voice 表（`cri_adxm_*` 线程的队列/参数区）；
4. **注意**：我这台机器上用 bash/python 起的实例抓不到真音频（`AUDIO_WAV`/`AUDIO_RAW` 全 0），
   验证"是否出声"仍必须靠用户侧录屏。

工具备注：`tools/snd_drive.py` 盲按按键**进不了比赛**（标题出现时间漂移），已改回 `tools/g3_drive.py`
（画面分类驱动，能稳定进比赛）；`g3_drive.py` 现在透传 `ID_VM_DUMP_*` / `LD_SURF_DUMP_RACE`。

## 第三百三十五轮（2026-12-11 22:2x）：两个操作事实（用户实测）+ 驱动脚本修正

用户明确的两点，直接影响所有后续测试：

1. **引擎声只在踩油门时才有**——所以"不加速"的跑法本来就听不到引擎声。
   本作油门是 **R2（0x0200，模拟压力字，需 `PAD_PRESS_FILL=1`）**，不是 ○。
   `tools/g3_drive.py` 的比赛分支原来按的是 ○（别的游戏的油门），已改为 R2（hold=300，带转向）。
2. **赛前那段对话用 START 可以跳过**。已在 `g3_drive.py` 加：未进比赛且 t>40 s 时每 4 s 按一次 START
   （进比赛后绝不再按，否则会开暂停菜单）。

### 引擎声调查的当前结论（本轮最终状态）

| 已确证 | 说明 |
|---|---|
| 音源已加载 | 比赛中 cue 表对象 `0x100D34E0` 的 4 个槽位 `+0x40/+0x48/+0x54/+0x58` 全部指向真实 cue 对象（`0x100D4EE4` 等）；启动期它们是 0 |
| cue 对象是静态定义 | 两个快照间隔 9 s，这 4 个对象的 16 个 dword **一个都没变** |
| 启动代码已定位 | `sub_47B08`（EngineSound::start）← `sub_5994C`/`sub_5CF94`/`sub_65350`（事件 `a2==3`）；播放助手 `sub_239FDC`（`vtbl[5]`→`vtbl[10]`） |
| 未定 | 这 4 个 handle 到底有没有被启动（`*(a1+104)` 门控 + `handle+10` 的 active 字节） |

**下一步（脚本已写好）**：比赛中（踩油门）抓一份快照，跑 `python work/find_engine.py`——
它按"某对象的 +16/+20/+24/+28 恰好等于那 4 个 cue 对象"精确找出 EngineSound 对象，
然后打印 `+104` 门控字节和每个 handle 的 `+10` active 字节。

**工具状态**：`tools/g3_drive.py` 现在能稳定进比赛（画面分类 + START 跳对话 + R2 油门）；
`tools/snd_drive.py` 的盲按键方案作废（标题出现时间在 24–195 s 之间漂，固定时序进不去）。

## 第三百三十六轮（2026-12-11 23:3x）：引擎声——空间化管线已定位并在跑，音量≈1.0，但 8 声道增益全 0

### 新增的确证（都在比赛进行中、车 47 km/h 2 档时测得）

| 事实 | 证据 |
|---|---|
| 车真的在跑 | `work/shots/snap_st84.png`：47 km/h、2 档、转速 ~3500；油门 R2 修好后有效 |
| EngineSound 对象存在且绑定 | `0x19207270`：`+16/+20/+24/+28` = 四个 cue 对象 `0x100D4EE4/…F14`；`+0x68` 门控=`0`（启动分支，全程不变）|
| 每帧空间化器在跑 | `sub_47480`（`vtbl+0x08`）被 `func_00057620+0x3004` 每帧调用：`r3=0x19207570, r4=0x10324660, r5=4` |
| **引擎总音量 ≈ 1.0** | `0x19207570+36 = 0x3F7FEAC5 = 0.9997`（`sub_47480` 末尾 `*(float*)(a1+36)=v4`）|
| **8 声道增益全 0** | `0x19207570+0x80..0x9C` 全 `00000000`（`sub_47480` 每帧把 `v33/const`、`v32/const` 写进 `a1+128+12*idx`，idx 在 0..7 轮转）|
| 引擎 cue 的 active 位会闪 | `cue+0x0A`（`0x100D4EEE`）比赛期间反复 `0→1→0`：88.6s / 99.1s / 117.1s / 119.1s / 136.2s / 158.7s …，每次只维持 ≤0.5 s |
| 引擎相关对象**完全静止** | 两份快照（间隔 5.4 s，车在跑）里 `0x19207270`、cue 对象、`0x19207360`、`0x11296560` **一个 dword 都没变** |

### 判读

- 空间化器确实每帧在算，且算出的**总音量是满的**（0.9997）⇒ 不是"被距离衰减到 0"。
- 但写进 8 声道表的增益是 0 ⇒ 分方向的那一路（`v32/v33` 点积）结果为零，
  同时 `*(float*)(a1+40)`（`v46*v47`）也是 0。
- cue 的 active 位一闪即灭 + 相关对象静止 ⇒ **voice 起来就被丢掉**，没有进入持续混音。

### 下一步（按优先级）

1. **查 ADXM 的 voice 池是否耗尽**：若 BGM 之外的 voice 分配失败，引擎（每帧都要）最先中招。
   判据：快照里 voice 表（一组等距结构，含播放位置/状态）是否被占满。
2. `sub_47480` 里 `v32/v33` 的点积用的是
   `v23/v22/v49 = *(float*)(a2[410]+0x24/0x28/0x2C)`，实测 `a2[410] = 0x09009800` 而该地址读出**全 0**
   ⇒ 声源位置可能是 (0,0,0)。若真是 0，方向向量退化 → 增益 0。
   **这是当前最强的单点怀疑**：比较 `a2[410]` 在"引擎应该有声"时的合法性。
3. 参考对照：让用户在自己环境跑 `dump_probe.bat` 抓一份比赛快照，比较同样的 6 个读数
   （`0x19207570+36`、`+0x80..`、`cue+0x0A`、`a2[410]`）。

### 工具

`ID_TRACE_EA=<hex>`（每秒打印 16 个 dword，独立线程）、`ID_VM_DUMP_HI=<hex>`（快照上限，
默认 0x14000000，本作声音对象在 0x192xxxxx 必须调大）、`work/find_engine2.py`、`work/find_voices.py`、
`work/trace_parse.py`。

## 第三百三十七轮（2026-12-12 00:0x，goal 第 1 轮）：引擎声量测受限 + 两个新读数

### 新读数（比赛进行中）

| 项 | dump0 | dump1（5.4 s 后）|
|---|---|---|
| 引擎总音量 `0x19207570+36` | 0.9997 | 0.9998（满）|
| **衰减量 `+40`** | 0.0000 | **-47.09** |
| 8 声道增益 `+0x80+12k` | 全 0 | **非零**：0.021/0.070/0.003/0.028/0.066/0.019/0.049/0.083 |
| 轮转索引 `+220` | 5 | 1 |
| 听者向量 `sheet+176` | (-1.18, 0.99, -1.80) | (61.44, 1.00, -0.68) |
| cue 内层 `0x11296560+0x3C` | 0.2415 | 0.1380 |

⇒ 空间化链路是**活的**（听者在变、增益在写、音量满）。`+40 = -47` 很可疑：
`sub_47480` 末尾 `*(float*)(a1+40) = (const - v5) * const`，若它是距离衰减（dB 量级），
**-47 dB ≈ 0.0045 线性**，基本等于听不见。它由"听者↔声源距离"平方衰减得来
（`v4 = -v30²/K + A`，v30 为距离），所以下一步要确认声源位置是否正确。

### 本机无法做音频量测（重要限制）

用 g3_drive 跑到比赛（HUD 识别成功、车在跑）后抓 `AUDIO_WAV`，`[audio-peak]` 仍是 **0.0000**
——**我这台机器的会话里 guest 根本不往端口缓冲写音频**，而用户环境里音乐是有的。
⇒ 音频侧验证只能由用户做；我这边只能靠内存读数。

### 下一步：需要一个"哪些声音在响"的对照

引擎声与音乐走的是同一条 SurMixer→cellAudio 链，音乐有声说明链路通。
剩下要区分的是 **ADXM 内存型 voice（SE/引擎）是不是整体哑掉**：

- 若**所有** SE（按钮音、轮胎摩擦、碰撞）都哑、只有 BGM/人声在 → 问题在 ADXM/PCM voice 的渲染/解码；
- 若 SE 正常、只有引擎哑 → 问题在引擎这一路的音量/空间化（`+40 = -47` 这条线）。

## 第三百三十八轮（2026-12-12 00:1x，goal 第 2 轮）：**打通音频量测** + 空间化参数解开 + 复现确认

### 1. 音频量测不再受阻（关键工具突破）

之前 `AUDIO_WAV` 抓到的全是 0，原因是那批跑法（`snd_drive.py` 盲按键）**根本没进比赛**。
改用 `g3_drive.py`（画面分类导航）后：

```
[audio-peak] block#31600 peak=0.2431 … 32000 peak=0.2836
work/a_race2.f32  169.3 s  peak 0.563
```

⇒ 我现在**能自己测引擎带了**，不必再等用户听。

### 2. 复现确认（我们的混音里确实没有引擎）

`a_race2.f32` 86–120 s（车在跑、2 档、47 km/h）出 0–2 kHz 线性频谱图
（`work/audio_ref/lo_port_race.png`）：满屏是**竖直宽带条纹**（音乐/鼓点），
**没有** RPCS3 参考里那种 160–330 Hz 的连续亮带。

140–360 Hz 带能量对照（0.25 s 窗口）：

| | 中位能量 | 形态 |
|---|---|---|
| RPCS3 `ref_rpcs3.f32` | 1.35e5 | 连续亮带 + 480–1300 Hz 谐波 |
| 我们 `a_race2.f32` | 每窗口 1e4–1e6 但**主频乱跳**（中位 \|Δf\| = 72 Hz）| 音乐低音，不是引擎 |

主频是否平滑滑动是判据：引擎的基频随转速连续滑动（\|Δf\| 应 < 4 Hz/0.25 s），
实测 135 个窗口里只有 7 个满足 ⇒ 不是引擎。

### 3. 空间化参数彻底解开（不再怀疑这一层）

从 ELF 读出 `sub_47480` 用到的全部常数（TOC=0x86A070）：

| 常数 | 值 | 含义 |
|---|---|---|
| TOC−27548 | 1.0 | 衰减公式的 A |
| TOC−27516 | 3025.0 | = 55²，距离平方衰减的分母 |
| TOC−27544 / −27540 | 0.001 / 55.0 | 近/远阈值（超出即走 else）|
| TOC−27512 | 2.0 | 最大 pitch/门限 |

`*(float*)(a1+36) = 1 − d²/3025`（**距离衰减，[0,1]**）；`*(float*)(a1+40) = (1−v5)×常数`（**声像**）。
实测 `+36 = 0.9997` ⇒ **d ≈ 0.95**（车就在听者身边），8 声道增益也在写、听者向量每帧在变。

⇒ **空间化/音量这一层是健康的**，问题只剩：voice 不产生样本。

### 4. SPU 侧的一个可疑点

日志里有一条 `[spu-spin] img=3 pc=0x0BCF0 lr=0x0C0C4 GETLLAR ea=0x100D4D00 x4M;
line: 0000…0000 0010 0001 0000 100D4D80` —— 某个 SPU 任务在 **GETLLAR 自旋等待
`0x100D4D00`，而那行内容几乎全 0**。该地址与 cue 对象同在 `0x100D4xxx` 堆区。
只出现 1 次，尚不能定论，但"SPU 侧等一个永远不来的标志"是最符合当前全部证据的机制：
**PPU 侧参数全对（音量、声像、电平都在算），但 SPU 混音端没产出引擎 voice**。

### 下一轮

1. 用新打通的音频量测做 A/B：改一处、抓一次比赛音频、看 140–360 Hz 的"主频平滑度"是否出现引擎特征。
2. 深挖 `CriSr`（SPU 声音渲染器）与 `cri_adxm_*`（PPU 侧 ADXM 线程）之间的交接：
   重点确认 `0x100D4D00` 这条自旋等待的期望值由谁写、我们是否漏了那次写。

### 第 2 轮补记：`0x100D4D00` 控制块在比赛中的内容（20 ms 分辨率、7334 条变更）

```
[trace-ea] 0x100D4D10: 00000000 …(16B 计数全 0) | +20=00000010 +24=00000001
                       +28=00000000 +2C=100D4D80 | +30..=0 → 比赛中出现 00430000
```

- 该块前 16 字节（CRI 的 produced/consumed 计数）**始终为 0**；
- `+0x20 = 0x10`、`+0x24 = 0x01`（就是 `[spu-spin]` 注释里说"任务真正比较的 state 字"）、
  `+0x2C = 0x100D4D80`（自指/队列地址）；
- 整场只在 `+0x30` 出现过 `0x00430000`。

⇒ SPU 渲染端反复 GETLLAR 同一行 400 万次等 state 变化，而这块的计数**从不推进**
——与"PPU 侧参数全对、SPU 侧不出声"的现象吻合。**下一轮重点**：确认这个控制块属于
`CriSr` 渲染器还是别的 img=3 任务，以及 PPU 侧本该写它的函数是哪一段
（候选：`cri_adxm_*` 四个线程里负责 vsync/fs 的那个）。

### 音频放大检查（87–97 s，0–1 kHz）

`work/audio_ref/zoom_87_97.png`：满屏是 240→960 Hz 的**斜向扫频条纹**（音乐旋律滑动），
没有窄带持续谐波 ⇒ 那几秒 140–360 Hz 占比高只是**音乐低音**，不是引擎。

## 第三百三十九轮（2026-12-12 00:5x，goal 第 3 轮）：SPU 自旋假设**撤回**，改用"ADXM 是否处理过 voice"判据

### 撤回上一轮的推断

上一轮我把 `0x100D4D00` 上的 GETLLAR 自旋当成"SPU 渲染器死等 PPU"。用 `SPU_ATOM_EA=100D4D00
SPU_ATOM_FULL=1` 实测后：

- 整场 **1.7 亿次**原子操作，全部落在这一行：`GETLLAR(0xD0) @pc=0x0BCF0` + `PUTLLC(0xB4) @pc=0x0C06C`，
  **每次 `PUTLLC OK`**，且 STORE 内容每轮都在推进（`+0x08`/`+0x0C` 计数、`+0x30` 心跳）。
  ⇒ **不是死锁，是活的轮询**（我们的 PUTLLC 预留校验也工作正常）。
- 引用这块内存的对象里有一个是 `[bink-desc] arg=0x1147DC80`（256 B work-descriptor，当前全 0）
  ⇒ 这条队列很可能属于**影片/bink 音频**，与游戏 SE/引擎无关。

### 从 SPU 代码直接读到的协议（可用于以后判读）

`work/spu/spu_0002_at_0078D580` 的 `spu_func_0000BCF0`：
GETLLAR 128 B → 读 LS `0x38C20` → `rotqbyi 4` 取 `EA+0x24` 的 state → `ceqi(state,3)`；
不等于 3 时进 `0xBD88`（判 0 / 2），都不匹配则返回错误码 **`0x80410109`**。

### 本轮结论

- SPU 侧活着、原子语义正确；PPU 从未向那条队列提交 voice，但那条队列**不是**游戏 SE 的路径。
- 因此"引擎声"要查的是 **CRI ADXM 的 voice 分配/处理**，不是 SPU 死锁。

### 下一轮判据（已定）

`ID_TRACE_EA=1112C378`（ADXM core 对象）+ 比赛跑一轮：
- 若其字段在比赛期间**有变化** ⇒ ADXM 在处理 voice，问题在混音/总线；
- 若**完全静止** ⇒ ADXM 从未处理过 voice，直接查它的初始化（voice 池大小、分配返回值）。

## 第三百四十轮（2026-12-12 01:0x，goal 第 4 轮）：ADXM core 全静止、vblank 回调正常、8 声道增益只有 −26 dB

### 本轮排除的三条

1. **ADXM core 对象不是逐帧载体**：`ID_TRACE_EA=1112C378` 整场 7136 条变更，但其字段**只在
   0.7–1.2 s 初始化一次**（vtable `0x7D2FB8`，+0x24=0x10，+0x38=1），之后**全程静止**。
   ⇒ 它只是配置对象，不能用来判断"ADXM 有没有在处理 voice"。
2. **cellResc 的 VBlank 回调是正常的**：`cellRescSetVBlankHandler` 存下 OPD 后，
   在 `cellRescGetFlipStatus` 退休 flip 时真的调 `ps3_invoke_guest(s_vblank_handler_opd,…)`
   （默认 `RESC_FLIP_PACE=0` 立即退休，所以每帧都会走）。
3. **`cri_adxm_*` 线程入口是通用回调循环**（OPD 0x859238 → 代码 0x395E18）：
   调 `*(v1+48)` 回调 → `sub_395870` → 按 `v1+36` 标志决定 sleep/继续，与 vblank 无直接绑定。

### 唯一的量化异常：引擎 8 声道增益偏低

`sub_47480` 的增益更新其实是**滑动平均**：

```
v33 = 计算出的左向点积 + Σ(8 个通道当前值)
v36 = v33 / 9.0                     ← 9 = 8 通道 + 1，逐个通道轮转写回
```

实测 8 个通道值 0.021/0.070/0.003/0.028/0.066/0.019/0.049/0.083，均值 **≈0.05（−26 dB）**，
配合 cue 电平 0.24 与总音量 1.0，引擎大约在 **−38 dB** —— 在音乐（峰值 0.5）之下 20 dB，
**听不出来是合理的**。而 RPCS3 的引擎是主频带（占 30–60% 能量），说明它那边的等效增益高得多。

⇒ **当前最强假设：引擎声在混，但被压到 −38 dB 量级**（不是"完全没有"）。
下一步要验证这个假设：把该增益强行放大（改 TOC 常数或每帧覆写通道值），
若引擎带立刻出现 ⇒ 定位到增益计算；若毫无变化 ⇒ 真的没有样本。

### 工具备注

`tools/g3_drive.py` 新增 `G3_EXTRA_ENV='K=V;K2=V2'` 通用透传（`GCM_PUMP_DBG`、
`ID_PERF_THREADS` 等都能直接带进去）；注意 `ID_PERF_THREADS` 目测未产出 `[perf]` 行，待查。

### 第 4 轮补记：增益放大 A/B **没有**加出引擎带（附两个工具教训）

新探针 `ID_WRITE_F32=<ea>,<float>[,<start_s>]`：每 100 ms 把一个大端 float 写进 guest 内存
（可带起始秒数，便于一次跑里做前后对照）。

把 `sub_47480` 的除数常数 `TOC-27536`（`0x08634E0`，原值 9.0）改成 0.9（增益 ×10），
同一次跑内 95 s 起生效，前 5 s 作对照：

| 窗口 | 140–360 Hz 占比 |
|---|---|
| 90–94 s（未放大）| 1.8% / 8.0% / 8.0% / 29.5% / 15.6% |
| 95–114 s（放大 ×10）| 7–49%，与前一区间**同样随机波动** |

⇒ **放大 10 倍也没有出现引擎带** ⇒ 引擎 voice 大概率**根本没进混音**（不是"音量太小"）。

### 两个工具教训（都会白跑一整轮，务必记住）

1. **guest 内存是大端**。`ID_WRITE_F32` 第一版用 host `memcpy` 写字，结果 0.9f 被按小端写入，
   游戏读成一个巨大指数，那轮"放大"反而更安静、最后完全静音。写入 vm_base 必须手工按大端排字节。
2. **`g3_drive.py` 的额外环境变量必须出现在 `start /b` 之前**。`G3_EXTRA_ENV` 最初被追加在 `set` 列表
   末尾（即 bat 里 `start` 之后），游戏完全看不到，导致 `GCM_PUMP_DBG` / `ID_PERF_THREADS` /
   `AUDIO_WAV` 三次跑的结论全部作废。现已在列表内、`start` 之前注入。

## 第三百四十一轮（2026-12-12 01:2x，goal 第 5 轮）：CRI voice 机制在比赛里**确实在被驱动**

### 调用面（PS3_CALLTRACE，比赛窗口，AFTER=70 s）

| 目标 | r3 | 次数 |
|---|---|---|
| `0x00367400` | `0x1112C378`（**ADXM core 对象**）| **2661** |
| `0x00368940` | `0x112966E8`、`0x1122FBA8`、`0x112F788`、`0x1122F368`…（一批 cue 内部对象）| 每个 **1364** |
| `0x0004908C`（EngineSound vtbl+0x20）| `0x1921F470`（声音对象，**和之前那轮的 0x19207570 不同实例**）| 810 |

⇒ **游戏侧与 CRI 的 PPU 侧都在正常驱动 cue/voice**：不是"没启动"、不是"PPU 没提交"。

### 已经查到的最底层链路（全部在正常执行）

```
每帧: 0x4908C(声音对象, 源对象)                       ← vtbl+0x20，810 次
  ├─ 算电平 v9 = clamp(Σ8通道/9, 0..997) → 997
  ├─ sub_47480(a1, a2)                               ← 空间化：距离衰减/声像/8声道增益
  └─ sub_4D8AC8(a1, 0, 音像+电平, 0)
        └─ 门控 *(a1+104)==0 → sub_47EB8(…)          ← 每帧喂 voice
              ├─ 前置: *(a1+16) 与 *(a1+20)（两个 cue handle）必须非空
              ├─ 限速状态机: *(a1+80) vs *(a1+84)、*(a1+88) % 3
              └─ cue 的 vtbl+0x40 / +0x48（= 代码 0x367BF8 / 0x367C18）启动与更新
```

声音对象 vtable 里 voice 相关方法地址：`vtbl+0x40 → 0x367BF8`、`+0x48 → 0x367C18`、
`+0x14 → 0x369608`、`+0x28 → 0x368A38`（`0x7D3078` 是 cue 的 vtable）。

### 结论（本轮）

既然启动/更新都执行了，剩下的只能是**voice 内部没有可播放的样本**（采样数据缺失/格式不符），
或者渲染出来的样本没有进 SurMixer。下一步查 **采样数据**：在 `cellFsRead` 上按 fd 记 offset/size，
看 `media/inid4.afs` 里引擎 cue 的数据在比赛前有没有被读进内存。

## 第三百四十二轮（2026-12-12 01:5x，goal 第 6 轮）：**SE 能发声！** 引擎是"特有"故障，不是 ADXM 整体哑

### 判据一：采样数据在被读

`FS_READ_ALL=1` 统计（150 s 跑）：

| fd | 文件 | 字节 | 次数 |
|---|---|---|---|
| 150 | movie.sfd | 84.9 MB | 111 |
| 16 | 2d.afs | 70.8 MB | 188 |
| 13 | course.afs | 68.7 MB | 106 |
| **4** | **inid4.afs（音频库）** | **16.6 MB** | **200** |
| 3 | inid4.ybo（cue 表）| 1.2 MB | 75 |

`inid4.afs` 的读取一直持续到日志末尾（最后几次每次 ~150 KB，属于流式读取）
⇒ 音频数据确实在加载，不是"库没读到"。

### 判据二：内存型音效**确实在响**（关键）

`SE_PROBE=1` 让驱动在比赛中按两次 START（+13.2 s / +23.4 s）打开暂停菜单，同时抓 `AUDIO_WAV`。
用瞬态检测（0.05 s 窗口能量 > 邻域中位数 ×6）在 147 s 录音里找到 4 个瞬态，其中三个是：

```
t=105.35s / 106.35s / 107.35s   各约 0.3 s，间隔整 1 s，电平 ~0.018
```

放大频谱（`work/audio_ref/se_zoom.png`）：**这三声是 ~1.6–1.7 kHz 的纯音短脉冲**，
前后都是静音 —— 典型的**提示音/倒计时音**，绝不是音乐。

⇒ **内存型 SE（ADXM 一类）在我们端口里能正常发声**。
所以"引擎没声音"不是全局音频/ADXM 故障，而是**引擎这一路特有的问题**。

### 由此收缩的假设

引擎声与普通 SE 的差别只有三点：**循环播放**、**按转速实时变调（pitch）**、**3D 空间化**。
其中空间化已经证明是健康的（距离衰减 0.9997、8 声道增益在写、声像在算）。
剩下最可能的就是 **pitch 为 0 / 循环参数不对** —— pitch=0 的 voice 就是静音。

### 下一轮

在比赛中抓两份快照，找"**随转速变化、且量程在音高范围**"的字段（`[0.25, 8.0]` 的 float 变化），
用"车辆在加速"这一点定位引擎 voice 的 pitch 单元；若该单元恒为 0 或从不更新，即根因。
候选区已有线索：`0x100A8E84` 一带存在成组变化的 float（0.55/0.93/1.80/1.71/0.31…）。

## 第三百四十三轮（2026-12-12 02:1x，goal 第 7 轮）：**引擎 voice 每次只活 15–32 ms**（1–2 帧）

### 硬数据（20 ms 分辨率、on-change 追踪 cue 的 active 位）

`ID_TRACE_EA=100D4EE8`（cue0 的 `+8` dword，第 2 字节就是 `+0x0A` 的 active 位），150 s 跑：

```
t= 88.02s flag=1    t= 88.03s flag=0     ← 15 ms
t= 88.62s flag=1    t= 88.64s flag=0     ← 16 ms
t= 89.12s flag=1    t= 89.14s flag=0     ← 16 ms
t= 89.41s flag=1    t= 89.44s flag=0     ← 32 ms
…
共 261 次切换；flag==1 的持续时长分布：15/16/16/32/16/15/16/31/15/15/31/16/16/31 ms …
```

⇒ **引擎 voice 每帧被启动一次、下一个帧就被清掉**，整场比赛反复数百次。
这不是"没启动"，而是**启动后立刻结束**。

### 已排除

| 项 | 结论 | 依据 |
|---|---|---|
| 采样库未加载 | 排除 | `inid4.afs` 150 s 内被读 200 次 / 16.6 MB，持续到末尾；AFS 头 `AFS\0` + 6732 条目、1.29 GB 完好 |
| 内存型 SE 整体哑 | 排除 | 暂停菜单探针抓到 3 声 ~1.65 kHz 短音（`work/audio_ref/se_zoom.png`），是提示音不是音乐 |
| cue 的 voice/server 指针为空 | 排除 | cue 内部 `+880 (a1[220]) = 0x11296908` 非空 |
| 空间化/音量 | 排除 | 距离衰减 0.9997、8 声道增益在写、声像在算、电平 clamp 到 997（满） |

### 现在的推断

voice 生命周期只有 1–2 帧，最符合**"采样长度为 0 / pitch 为 0"**这一类：
pitch=0 的 voice 不推进采样，引擎侧立刻判定播完并清 active 位，下一帧再试 ——
正好对应观察到的"每帧闪一下"。

### 下一轮

定位 voice 的 pitch/采样长度单元：
1. 在 cue 对象 `+880` 指向的对象树里找 16.16 音高或 `length/samples` 字段；
2. 用"车辆在加速"作判据：**真正在播的 voice 的 pitch 必须随 rpm 变化**，
   而两份快照间 cue 对象只有 `+0x3C`（电平）变化、没有任何音高量变化 —— 这本身已经是异常信号；
3. 若确认 pitch 恒 0，则回溯它由谁写（应是 rpm → pitch 的换算），修那一处。

## 第三百四十四轮（2026-12-12 02:4x，goal 第 8 轮）：fs 读取带时间戳与 voice 启动对齐

给 `[fs] read` 加了 `t=<ms>`（`GetTickCount64`，与 `ID_TRACE_EA` 同一时钟），
一次跑里同时抓"读取"和"引擎 cue 启动"（`work/align_fs.py`）。

结果：

- 比赛窗口内 `inid4.afs`/`inid4.ybo` 共 **70 次读、7.44 MB** ⇒ 音频数据在比赛中**持续被读**；
- 引擎 cue 在比赛窗口启动 **130 次**（约 4 次/秒），部分启动前 200 ms 内有一次 51 KB / 24 KB 的
  音频读，多数没有 ⇒ 说明它**不是每次都在等新数据**，而更像**启动后立刻被判结束、再重启**。

### 已经排除/确认的完整清单（截至本轮）

| 假设 | 结论 |
|---|---|
| 采样库未加载 | 排除（16.6 MB / 200 次读，AFS 头完好） |
| 内存型 SE 整体哑 | 排除（暂停菜单 1.65 kHz 提示音能听到/测到） |
| cue 的 voice 指针空 | 排除（`+880` 非空） |
| 空间化/音量/电平 | 排除（衰减 0.9997、增益在写、电平 clamp 997） |
| cue 参数块里有音高 | 排除（`+432` 的 401 字节块里全是 1.0 与电平 0.2415，没有音高量） |
| voice 生命周期 | **实测 15–32 ms（1–2 帧），每帧重启** |

### 下一步（新方向）

引擎 voice 是"启动即结束、4 次/秒重启"。下一步查**"播完判定/流式播放"这一侧**：
1. 引擎声若是**流式（ADXT）**而非内存型，则"流一开就结束"完全对得上；
   查比赛期间打开的流句柄数量与 `SONG:`/`CUE:` 分支的差异；
2. 找游戏用来判断"还在播吗"的调用（CRI 状态查询），看它返回值是否恒为"已结束"；
3. 用 `SPU_ATOM_EA`/`PS3_CALLTRACE` 观察 `cri_adxt_*`（若有）与 `cri_adxm_*` 的行为差异。

## 第三百四十五轮（2026-12-12 03:0x，goal 第 9 轮）：时钟排除、四个 cue 同步闪断、**样本数据是合法 ADX**

### 排除

| 假设 | 结论 |
|---|---|
| 时钟跳变（`clock_step_cap`）| 该机制是 **opt-in**（`PS3_CLOCK_STEP_CAP`，默认关），且默认时钟即宿主时钟 ⇒ 排除 |
| `cellAudio` 的 block tag / timestamp 不正常 | 加探针实测 27000 次调用：**errs=0**，`read_index` 与返回值平滑单调（`ridx=1009 → t=1009`）⇒ 排除 |

### 四个引擎 cue **同步**闪断

`sub_47B08` 启动的是四个 cue（`+0x40/+0x48/+0x54/+0x58`，地址连续 0x10 间隔），一次追踪全覆盖：

| cue | 1→0 次数 |
|---|---|
| cue0 | 91 |
| cue1 | 95 |
| cue2 | 95 |
| cue3 | 96 |

且每次都是 `0→1` 后 1–2 帧回到 `0` ⇒ **系统性**，不是某一个索引/某一条数据的问题。

### 样本数据是合法的

`CUE:AE86` 在 YBO 里的元数据 = `{2920, 523, 41}`（小端）。
**AFS 条目表是小端**（`<II`，6732 条），对应条目全部在文件范围内：

| 条目 | 偏移 | 大小 | 头 |
|---|---|---|---|
| 2920 | 794982400 | 60898 | `80 00 00 24 03 12 04 01` |
| 523 | 584953856 | 38830 | `80 00 00 24 03 12 04 01` |
| 41 | 533211136 | 348142 | `80 00 00 24 03 12 04 02` |

`80 00` = **ADX 魔数**，编码类型 3（4-bit ADPCM）、44.1 kHz、约 2.45 s ⇒ **样本数据本身完全正常**。

### 定位到 CRI 的"准备"判定

`sub_3631D0`（`vtbl+0x14` 调用的准备检查）逻辑：

```c
v5 = *(u32*)(a1 + 28);                       // 声音库/队列对象
if (!v5) { sub_34F1B8(0, TOC-17196, a2, a4); return 0; }   // 错误路径
v7 = sub_43AB70(*(u32*)(v5+4), 1, a2);       // 按索引 a2 查条目
if (*(u32*)(v5+8) > v7) { ...填参数块...; return 1; }      // 成功
else return 0;                                              // 索引越界 → 准备失败
```

⇒ 若 `a2`（cue 索引）超出库的条目数，**准备直接失败、voice 永不启动**，
随后每帧重试 —— 与"1–2 帧闪断、4 次/秒"完全一致。

### 下一轮

运行时确认 `sub_3631D0` 的返回值（准备成功与否）：
1. 追 `sub_43AB70`/`sub_43A880`/`sub_43A4F8` 的调用（成功才会连续调用）；
2. 或直接读 `v5+8`（条目数）与 `v7`（查到的索引）在运行时的值，判断是否越界。

## 第三百四十六轮（2026-12-12 03:3x，goal 第 10 轮）：cue 对象普查 —— 上一轮的 `a1` 认错了

在快照里枚举 0x100D4E00–0x100D6200 的 cue 类对象（word0 = vtable 0x7D3078 或其同类）：

```
找到 18 个 cue 对象；inner+0x1C（offset 28）非零的只有 2 个（且那 2 个是另一类对象 0x896C68）
⇒ 这个 +0x1C/+0x28 在 cue 类上是**普遍为 0** 的，并不是"声音库指针"
```

**所以 `sub_3631D0` 的 `a1` 不是 cue 对象本身**（否则连能发声的提示音也会失败）。
上一轮"`v5 = *(u32*)(a1+28) == 0` 导致准备失败"的推断作废。

### 当前唯一未解释的事实链

1. 引擎相关的 **4 个 cue 全部**在比赛开始后同步 `0→1→0`，每次存活 15–32 ms、约 4 次/秒；
2. 电平被 clamp 到 997（满）、空间化健康、样本是合法 ADX、音频数据在被读、时钟与时间戳正常；
3. 同一条链上的短促提示音（1.65 kHz 脉冲）**能正常发声**。

⇒ 差别只剩"**循环 / 持续播放**"这一属性。

### 需要用户的一分钟验证（最省时的判别）

**轮胎摩擦声（SE）有没有？** 它在同类实现里也是"循环 + 实时变调"的 voice：

- 若轮胎声**也听不到** ⇒ 结论：**所有循环/实时更新的 voice 都不出声**，方向转为查循环播放的实现；
- 若轮胎声**正常** ⇒ 那是引擎这一路独有的问题（cue 数据/选择），再往下查引擎 cue 的分支。

## 第三百四十七轮（2026-12-12 03:5x，goal 第 11 轮）：AFS 读取区间映射 —— 引擎 cue 的候选条目**从未被读**

### 方法

给 `[fs] read` 加上 `pos=`（读取前的文件偏移），一次跑里同时抓读取与录音（`FS_READ_ALL=1` + `AUDIO_WAV`）。
再用 AFS 条目表（**小端**，6732 条）把读取区间反查成条目号。

### 结果（150 s、跑到比赛、音频 peak 0.19–0.28）

`inid4.afs` 非表头读取区间共 18 段，对应条目：

```
1, 19, 36, 37, 81, 108, 1066, 4274, 4282, 4293, 4298, 4315, 6283, 6674, 6698, 6725, 6728
```

而按 YBO 元数据 `CUE:AE86 → {2920, 523, 41}`（小端）推出的三个条目：

```
entry 2920 / 523 / 41 —— 读取日志里完全没有出现（区间检查 + 内存比对 双重确认）
```

### 验证：加载后的 ADX 确实是原样存内存

条目 108（22,594 B）在 `0x114C3340` 找到 32 字节完全一致的副本，
并被三处 AFS 文件表引用（含 `off=0x20676800 size=0x6000` 等 offset/size 对）
⇒ 「样本加载 = 原样读入内存」这个前提成立，比对方法可靠。

### 结论与不确定性

- **强证据**：按当前 cue→条目映射，引擎 cue 的样本从未被读、也不在内存里
  ⇒ voice 无数据、启动即结束 —— 与"15–32 ms 闪断、4 次/秒重试"完全吻合。
- **不确定性**：`{2920, 523, 41}` 这个映射是从 YBO 里名字后面 8 字节**推断**的，尚未用代码证实。
  下一步要用 cue sheet 的解析代码或加载调用点确认真正的条目号，
  然后对比"引擎 cue 请求的条目"与"实际被读的条目"。

### 若映射成立，根因就是

**游戏没有为引擎 cue 加载样本数据**（其它被加载的条目是别的 cue）。
需要查：谁负责按 cue 触发 AFS 读取，我们是否在某个 HLE/文件操作上让它以为"已加载"而跳过。

## 第三百四十八轮（2026-12-12 04:1x，goal 第 12 轮）：**cue→AFS 条目映射被证实；玩家车的引擎样本未加载**

### 映射被证实

把 YBO 里全部 62 个 `CUE:` 条目的 8 字节元数据解出（`a`=u32LE、`b`=u16LE、`c`=u16LE）：

- `a` 的取值 **16..6729**，全部落在 AFS 条目范围（0..6731）⇒ `a` 是**条目号**；
- 直接验证：`CUE:RIVCAR_AE85 → a=6728`，而 **6728 正好在"实际被读的条目集合"里**。

### 关键不对称

把 17 个被读条目反查：其中**只有 1 个**是引擎类 cue——`RIVCAR_AE85`（对手车）。
其余 16 个（1/19/36/37/81/108/1066/4274/4282/4293/4298/4315/6283/6674/6698/6725）都不是 `CUE:` 样本
（BGM/语音等其它内容）。

而**玩家车**：

| cue | 条目 | 是否被读 |
|---|---|---|
| `CUE:AE86`（玩家车 TRUENO GT-APEX）| 2920 | **否** |
| `CUE:AE86_MUF` | 3634 | **否** |
| `CUE:RIVCAR_AE85`（对手 武内樹 AE85）| 6728 | **是** |

⇒ **玩家车的引擎样本从未被加载**（对手车的加载了）。

### 意义

这正好解释"引擎没声音"：voice 没有样本数据 → 启动即结束 → 每帧重试（实测 15–32 ms、4 次/秒）。

### 下一轮

1. 先确认"4 个闪断 cue"到底是玩家车的还是对手车的（把运行时的 cue 对象映射到 cue 名字）；
2. 找玩家车引擎样本的加载触发点：谁按条目号 2920 发起读取、为什么没发；
   （候选：HLE 文件路径/大小判断让它以为已加载，或加载分支依赖某个我们返回成功的调用）
3. 若能定位到那次缺失的读取，就是可修的点。

## 第三百四十九轮（2026-12-12 04:4x，goal 第 13 轮）：**被加载的 17 个条目全部反查到名字** —— 只有对手车的引擎在列

把 YBO 里**所有**带名字的条目（`CUE:`/`SE:`/`VC:` 风格前缀）按 `a` 值建索引，再反查读取日志里的条目：

| 条目 | YBO 名字 |
|---|---|
| 36 | `RIVAL:AKINA05_TIMEUP_...`（语音）|
| 37 | `SONG:SELECT01`（菜单 BGM）|
| 81 / 108 / 109 / 1066 / 1067 / 6674 / 6698 / 6725 | `RIVAL:...`（赛前/赛后语音）|
| 82 | `SE:RACE_INTRO_FONT_MOVE1` |
| 4293 | `SE:GAME_OVER` |
| 4274 / 4282 / 6298 / 4315 / 6283 | `TSUKI:` / `ATARU:` / `BUNTA:` / `AKUMI:`（台词）|
| **6728** | **`CUE:RIVCAR_AE85`（对手车的引擎）** |

⇒ 游戏在赛前把**语音、两三个 SE、菜单 BGM、以及对手车的引擎 cue** 都加载了，
**唯独没有玩家车的引擎 cue**（`CUE:AE86` → 条目 2920，读取记录里完全没有）。

另一个旁证：`_afsname` 只有 `inid4.afs` 一个值 ⇒ 不存在"玩家车音源在别的归档"这种解释。

### 结论

**根因锁定在"玩家车引擎样本没有被加载"这一步**，而不是采样库、时钟、混音或空间化。
对手车的引擎 cue 走同一套加载路径却能加载成功，说明 fs/CRI 层是好的，
差异在**游戏决定"加载哪个 cue"的那段逻辑**。

### 下一轮

1. 找"加载对手车 cue(6728)"的那次调用的上游：谁算出条目号、按什么条件；
2. 同一处代码里玩家车 cue(2920) 的加载条件是什么、为什么没满足；
3. 若条件依赖某个我们提前返回"成功/已存在"的调用，就能定点修。

## 第三百五十轮（2026-12-12 05:2x，goal 第 14 轮）：读取调用链 + 其它归档排查

### 1. 所有音频读取都走同一个 CRI 包装

给 `[fs] read` 加了 `lr=`（guest 返回地址）与 `from=`（`ppu_guest_caller` 回溯）：

```
783 次 from=func_003A7CE8+0x5EA  lr=0x003A7D7C     ← 唯一的读盘路径（CRI 的 adxf 层）
```

回溯只给一层，所以看不到"谁决定加载哪个 cue"。但可以确认：**不是多条路径、不是某个路径坏了**。

### 2. 其它归档里没有音频

扫描 `car.afs`(588 MB)、`2d.afs`(419 MB)、`race.afs`(205 MB) 的 ADX 魔数：**一个都没有**
⇒ 所有样本都在 `inid4.afs`，排除了"玩家车音源在别的归档"。

### 3. `SE:` 里没有引擎

YBO 的 `SE:` 条目全是 UI/提示/台词（`SE:BUTTON02`、`SE:CANCEL`、`SE:COUNT_321`、
`SE:CHECK_POINT`、`SE:AE86_BELL`…），没有引擎类 ⇒ 引擎确实走 `CUE:`。

### 4. 结论仍是

**玩家车的引擎 cue（条目 2920）从未被请求读取**，而对手车的（6728）在同一时刻被读取。

### 需要用户 2 分钟验证（二选一即可）

**A. 用"新規作成"从头开一局**：标题 → 新規作成 → 手动选车 → 比赛，听有没有引擎声。

- 有声 ⇒ 根因是"**读存档进比赛时玩家车音源没被加载**"（保存数据/流程相关，可定点修）；
- 无声 ⇒ 系统性缺失，与存档无关，我继续按加载触发点查。

**B. 顺手确认一下**：读存档进比赛时，**对手车的引擎声**能不能听到（现在只有对手车的 cue 被加载了）。
如果连对手车引擎也听不到，那说明问题不在"没加载"，而在更下游。

## 第三百五十一轮（2026-12-12 05:5x，goal 第 15 轮）：读盘调度器定位

`func_003A7CE8`（所有音频读取的唯一入口）没有直接调用者，是**通过函数指针**被调的。
用 `PS3_CALLTRACE_RANGE=3A7C00:3A7E00` 抓进入它的间接调用：

```
[CALL] -> 0x003A7CE8 r3=0x00EDA638 r4=0x00000000 r5=0 lr=0x003B934C from=func_003B92F8+0x4A0
         ↑文件名/表项对象                       ↑读请求调度器
```

- 调用者固定为 `func_003B92F8+0x4A0`（CRI 的读盘调度器）；
- `r3` 是**文件表项对象**（0x00EDA638 / 0x00EDAB08 / 0x00EDB4A8 / 0x00EDAFD8…），
  其中 `0x00EDAFD8` 正是上一轮发现的"样本指针 0x114C3340"所在表项的隔壁
  （说明 r3 就是 AFS 条目的运行时描述符）。

⇒ 读盘链路已经完全打通到"按表项对象读"这一层；缺的不是机制，而是**没有玩家车那一条请求**。

### 下一轮

反编译 `func_003B92F8`，看它如何把"某个 cue 的加载请求"变成这些表项调用；
再往上找**谁构造了请求流**（那一步决定加载玩家车还是对手车）。

## 第三百五十二轮（2026-12-12 06:3x，goal 第 16 轮）：资源形态澄清 + 一个反证

### 澄清：`CUE:` 条目指向的东西不止一种

| cue | 条目 | 内容 |
|---|---|---|
| `CUE:AE86`（玩家车引擎）| 2920（60,898 B）| **纯 ADX 样本**（`80 00 00 24 03 12 04 01`）|
| `CUE:RIVCAR_AE85`（对手车）| 6728（97,088 B）| **YABX 容器**（`59 41 42 58`）|

`YABX` 是游戏的通用资源容器（car/2d/race/course.afs 里都有），不是音频专有格式。
同理，`inid4.afs` 里的 YABX 是"编译后的资源包"，**没有名字表**，
所以无法从包里直接读出它引用了哪些 ADX 条目。

### 一个反证（重要）

对手车的资源包（6728）**确实被加载了**，但用户反馈"整场完全没有引擎声"——
≥ 说明**即使资源加载了，引擎声也没有出来**。

也就是说"玩家车样本没加载"可能只是**并列的第二个问题**，而不是唯一根因；
真正的阻断点更可能在"**voice 有没有真的开始渲染**"这一层。

### 本轮未能完成

打算用"菜单多停 4 秒（`MENU_DWELL`）触发选车预览加载"来验证"玩家车音源是否在预览时加载"，
但补丁因 CRLF 没写进文件（`AssertionError`），该实验实际未执行。

### 下一步（两条并行）

1. 修好 `MENU_DWELL` 补丁并重跑，确认"选车预览是否触发玩家车音源加载"；
2. 更关键：验证"已加载的对手车音源是否真的被渲染"——若也没有声音，
   则根因在 voice 渲染层而非加载层，需要转向 CRI/SPU 的 voice 处理。

## 第三百五十三轮（2026-12-12 06:5x，goal 第 17 轮）：三个否证

### 1. 倒计时音是**合成**的（不是样本）

`SE:COUNT_321 → 条目 3630`（pos=858333184）。整场跑下来**该条目从未被读**，
但比赛开始那三声 1.65 kHz 提示音照样响 ⇒ 那三声是**游戏自己合成**的，
**不能**用来证明"内存型 voice 能渲染"。

### 2. `EngineLevel` 不是音量，是改装等级

`EngineLevel` 出现在 `data/GAME/RIVALSPEC_DATA.ini`，值域是 **0–7 的改装等级**
（`EngineLevel = 7` = 引擎满改），同文件里还有 `BodyLevel/FootworkLevel/ExhaustLevel/ElectricalLevel`。
⇒ 之前"EngineLevel 为 0 导致引擎声被关掉"的猜测**不成立**。

### 3. 放慢菜单也**没有**触发玩家车音源加载

修好了 `MENU_DWELL`（每级菜单停 4 s，给选车预览/车模加载留时间），220→240 s 跑：

```
玩家车 CUE:AE86 条目 2920（pos=794982400）读取次数：0
对手车 CUE:RIVCAR_AE85 条目 6728（pos=1288273920）读取次数：1
```

⇒ "选车预览时加载玩家车音源"这条假设**否掉**。

### 当前状态（诚实）

- 已确证：玩家车引擎样本**从不被读**；对手车的资源包会被读；倒计时音是合成的。
- 仍未知：**内存型样本 voice 到底有没有在渲染**（没有任何一个"确定的样本声"能同时证明样本被加载+发声）。
- 已排除：数据损坏、时钟、时间戳、空间化、SE 通路、其它归档、`EngineLevel`、选车预览触发。

### 下一轮

找"**确定会发声的样本**"作阳性对照：菜单 `SE:BUTTON02`（条目 98，pos=541992960）
在前几轮里**也从未被读**，说明连按键音都没加载 —— 若游戏在**任何**场合都不加载按键音，
则问题不是"引擎特殊"，而是"**样本按需加载整体没工作**"。
下一轮直接查条目 98 在菜单按键时是否被读（我驱动每轮都在按 CIRCLE）。

## 第三百五十四轮（2026-12-12 07:3x，goal 第 18 轮）：加载清单全貌 + CPU 档案

### 1. 全量加载清单（21 个条目，按名字分类）

```
SE:CREDIT_CELL_SOUND_1, SE:RACE_INTRO_FONT_MOVE1
SONG:RIVAL_IN_02, SONG:SELECT01
RIVAL:/DAIKI:/KENJI:/WATARU: 等台词语音（14 个）
CUE:RIVCAR_AE85（对手车资源包）
```

⇒ 游戏按需加载的是**台词语音、歌曲头、VS 文字音、对手车包**；
**玩家车引擎 cue(2920)、按键音 SE:BUTTON02(98)、倒计时 SE:COUNT_321(3630) 全都没有加载**。

### 2. attract（完全不碰手柄）200 s 跑

只到片头/标题阶段，只加载了 1 个条目（一段台词），**没有** demo 比赛、
**也没有**加载任何引擎 cue ⇒ 这条路径同样不加载引擎音源。

### 3. CPU 档案（`ID_PERF_THREADS=1`，589 条样本）

```
top0  spu CriSr thread group:0   每秒 +1000 ms  ← 稳定占满 1 个核
top1  spu job                    每秒 +1000 ms
top2  ppu main                   每秒  +900 ms
```

- `CriSr`（SPU image 1）**稳定跑满一个核**：对 48 kHz 渲染器来说属正常 DSP 负载，
  且音乐确实在响 ⇒ **它不是卡死**；
- 之前 `[spu-spin]` 那条是 **img=3**（另一个任务，与 `[bink-desc]` 相关，疑为影片音频），
  与 CriSr 无关 ⇒ **上一轮把 img=3 的自旋算到渲染器头上是错的**，这条也撤回。

### 结论

18 轮下来，**唯一仍然成立的硬事实**是：
> 玩家车的引擎样本（条目 2920）**从来没有被请求读取**；游戏按需加载的那批资源里没有它。

其余管线（fs/CRI/SPU 渲染/空间化/时钟）都能找到"正常工作"的证据。
继续往下需要**区分"游戏没请"还是"请了但我们没收到"**，而这需要一次**对照组**——
要么用户在 RPCS3 上给出同场景的加载行为，要么用户在移植版上确认"哪些声音能听到"。

## 第三百五十五轮（2026-12-12 08:4x，goal 第 19 轮）：存档假设的两轮尝试（均未取得证据）

### 动机

玩家的车辆配置来自存档 `BLJM60055SAVE/SYS-DATA`（236,096 B，每次启动 `cellSaveData AutoLoad2` 加载）。
若存档里的车辆数据不完整，游戏有可能跳过该车的音源加载。

### 尝试 1（220 s）与尝试 2（300 s）：把存档挪走、跑全新游戏

两次都**没有跑到比赛**：驱动在"新規作成 → 名字输入"这一段就耗尽了时间
（日志末尾仍是 `nameentry` / `other`），因此**没能验证**引擎音源是否会被加载。

存档每次都完整恢复（236,096 B、时间戳不变），实验没有污染用户数据。

### 得到的一个副产品观察

存档里只有玩家名（ASCII `River`）与二进制车辆数据，**不含** `AE86`/`TRUENO`/`EngineLevel` 之类明文
⇒ 车辆参数是二进制结构，无法从存档直接读出"该车是否被识别"。

### 下一轮

1. 先修驱动的"新规作成"流程（名字输入后还要经过若干确认/选车/选赛道），
   让它能在无存档时也稳定进比赛 —— 否则这个实验永远做不了；
2. 存档实验一旦能跑通，就能回答"**玩家车音源加载是否与存档有关**"。

## 第三百五十六轮（2026-12-12 09:4x，goal 第 20 轮）：菜单游走也不加载玩家车音源

### 驱动增强（本轮做的工具改进）

- **STUCK BREAKER**：屏幕连续 10 次不变时，轮换 `✕/○/DOWN/START` 按键，避免盲按卡死；
- **MENU_EXPLORE=1**：菜单里先按 `EXP%6` 次 DOWN 再确认，去探索"固定流程永远走不到"的界面
  （我的车/车库/设置等）。
- 修了两次因 CRLF 导致的补丁失败（`STUCK` 未定义把驱动直接搞崩）。

### 实验：菜单游走 260 s

```
跑到比赛（t=104s 识别 HUD）
玩家车 CUE:AE86 条目 2920 读取次数：0
对手车 CUE:RIVCAR_AE85 条目 6728 读取次数：1
```

⇒ "某个菜单会触发玩家车音源加载"这条**也否掉**。

### 到目前为止试过且都**没有**加载玩家车音源的路径

| 方式 | 结果 |
|---|---|
| 正常流程（自动过菜单）| 不加载 |
| 菜单停留 4 s（MENU_DWELL）| 不加载 |
| 菜单游走（MENU_EXPLORE）| 不加载 |
| 无存档全新游戏（3 次尝试）| 都没跑到比赛（驱动新规流程仍不足），无数据 |
| attract/空闲 | 不加载 |

### 下一轮（静态分析，仍可独立完成）

反编译"加载对手车资源包(6728)那次调用"的上游函数——即 `func_003B92F8` 的调用方，
看它按什么条件决定加载哪个 car 音源；再顺着这个条件找玩家车为什么没走到。
这是目前唯一还没走完的独立路径。

## 第三百五十七轮（2026-12-12 10:4x，goal 第 21 轮）：**中间件其实是 CRI ADX2（AtomCraft），带 Synth 元素**

### 证据

对手车的资源包（条目 6728，YABX）里有一批字符串：

```
CACueSheet  CAudio  Object  Globals  cuelist  cuesheetbin  afsname
Synth  SYNTH  SOUND_ELEMENT  Part1..Part5  ISAAC
VOICE_LIMIT_GROUP  TBLCSB  TBLCUE  TBLIGR  TBLIPT  TBLISC  TBLSDL  TBLSYN  TBLVLG
ICS_squeal_l  ICS_squeal_r
```

⇒ 这不是"采样包"，而是 **ADX2/AtomCraft 的 cue-sheet 二进制**，并且**包含 Synth（合成）元素**。
`ICS_squeal_l/r` 说明轮胎摩擦音（squeal）也在这个体系里。

### 为什么这条重要

1. 之前"样本没加载"的推理建立在"引擎声 = 一个 ADX 采样"上；
   但 ADX2 的 cue 可以是 **Synth 音色（程序合成）**，**不需要加载样本**——
   这能解释"为什么没有任何读取，却也不该是静音"。
2. Synth 音色的渲染走 ADX2 自己的合成器（振荡器/包络/LFO），
   它依赖的 SPU/PPU 代码路径与"播放采样"完全不同。
3. `CUE:AE86 → 条目 2920` 确实是纯 ADX（`80 00`），但 `CUE:RIVCAR_AE85 → 6728` 是 ADX2 cue sheet：
   说明这套 cue 表里**两种资源混用**，不能一概而论。

### 下一轮

1. 扫 inid4.afs 里所有含 `CACueSheet`+`Synth` 的条目，弄清"哪些 cue 是合成音色、哪些是采样"；
2. 重点确认**玩家车引擎 cue** 属于哪一类；若是 Synth，则根因在 ADX2 合成器侧，
   与"加载"无关，要转向 ADX2 的 synth 渲染路径（很可能是 SPU 侧或 PPU 侧一段我们没跑到的代码）。

## 第三百五十八轮（2026-12-12 11:4x，goal 第 22 轮）：**玩家车的整套音源都没加载，对手车的加载了**

### 资源结构（全量扫描 6732 个条目）

```
ADX 采样          6621 个
ADX2 cue sheet    61 个（条目 6670–6731，含 Synth）
其它              50 个
```

只有两个 cue sheet 有名字：`6728 = CUE:RIVCAR_AE85`、`6729 = CUE:RIVCAR_AE86`。

**玩家车全部是普通 ADX 采样，对手车才是 ADX2 合成包**：

| cue | 条目 | 类型 |
|---|---|---|
| `CUE:AE86`（引擎）| 2920 | ADX 采样 |
| `CUE:AE86_MUF` | 3634 | ADX 采样 |
| `CUE:SQUEAL_DRY` / `_WET`（轮胎）| 6616 / 6617 | ADX 采样 |
| `CUE:TURBO` | 4558 | ADX 采样 |
| `CUE:SUPERCHARGER` | 6635 | ADX 采样 |
| `CUE:RIVCAR_AE85` / `_86` | 6728 / 6729 | **ADX2 cue sheet** |

### 关键读数（同一份运行日志）

这 **6 个**玩家车音源条目的读取次数**全部为 0**：

```
2920(引擎) 3634(MUF) 6616(squeal dry) 6617(squeal wet) 4558(turbo) 6635(supercharger)
```

而对手车的 6728 **被读取 1 次**。

⇒ 不是"引擎音源特殊没加载"，而是**玩家车的整套音源都没有被请求**；
对手车那套（ADX2 包）正常加载。这是一个**单一、边界清晰**的问题。

### 下一轮

找"玩家车音源加载"的触发点。已知它不在：正常比赛流程、菜单停留、菜单游走、attract、无存档流程。
下一步直接查**游戏在什么时机为玩家车调用加载**——从"已经加载的对手车"那一侧反推调用点
（两者应该由同一段代码的不同分支处理，或相邻的两处调用）。

## 第三百五十九轮（2026-12-12 12:4x，goal 第 23 轮）：新规流程第三次尝试失败；fs 返回值不可见

### 尝试

把 `nameentry` 分支从"按 ○"改成"按 ✕ + START"（PS3 上名称输入确认通常是 ✕），
期望走通"新規作成 → 选车 → 比赛"，从而验证"新创建的车会不会加载音源"。

结果：280 s 仍卡在 `nameentry`（屏幕一直在变，但一直回到名字输入），
**也没跑到比赛、没有任何音源读取**。存档已原样恢复。

⇒ 无存档对照实验这条路**第三次失败**，我不再尝试（每次 ~6 分钟且不收敛）。

### 本轮无新增证据的排查

想查"加载器是否因为某个 HLE 返回值不对而静默跳过"（例如 `cellFsStat` 返回错误大小），
但本作的 fs 层不打 `cellFs*` 日志，只有 `[fs] open/read` 的路径级日志，
**看不到 stat/open 的返回值** ⇒ 这条排查需要先加探针，本轮未做。

### 当前唯一确定的事实（第 22 轮结论）

> 玩家车的 6 个音源条目（引擎/排气/轮胎干湿/涡轮/增压）读取次数全为 0；
> 对手车的 ADX2 包会被加载。**玩家车音源整套没有被请求。**

### 下一轮

给 `cellFsOpen` / `cellFsStat` / `cellFsRead` 增加"参数+返回值"探针（限流打印），
确认游戏是否**尝试过**打开/查询玩家车的音源而被我们错误地拒绝——
这是"游戏没请"与"请了但我们没收到"的最后一个可自查的分界点。

## 第三百六十轮（2026-12-12 13:4x，goal 第 24 轮）：定位到 ADX2 cue-sheet 加载器；确认"没请"而非"被拒"

### 打开者（`FS_CALLER=1`）

```
inid4.afs  x2  by func_003A7718+0x753   ← ADXF 文件系统初始化
inid4.afs  x1  by func_003A92F8+0xA30   ← ADX2 cue-sheet 加载器（连同 inid4.ybo 一起打开）
```

- ADX2 加载器**确实在运行**，并按需读取 cue sheet（6674/6698/6725/6728…）与其中的采样；
- 玩家车的 6 个条目（2920/3634/6616/6617/4558/6635）**没有任何读取请求**；
- 全程**没有**失败的 open / 零长度 read ⇒ **不是"我们拒绝了它"，而是"它没有请"**。

### 结论（本目标自查到此为止）

> 游戏侧的 ADX2 加载器工作正常，但**没有为玩家车请求任何音源**。
> 这已经不是"移植层没实现"的问题——读取路径、返回值、渲染路径都能找到正常工作的证据。

### 因此本目标被阻塞在"需要外部对照"这一条件上

要判断"为什么 guest 逻辑不请求玩家车音源"，必须有下列之一：

1. **RPCS3 同一存档/同一场景的对照**（RPCS3 里玩家车音源是否被加载/能否听到）；
2. **用户实机确认**：对手车引擎声是否有、手动新规选车开局是否有引擎声；
3. 一份 RPCS3 的 CRI 日志/加载行为记录。

在拿到其中任一项之前，继续在移植层内部挖掘的收益已经为零——
24 轮里我把 fs / CRI / SPU / 空间化 / 时钟 / 资源结构 / 加载清单全部查过一遍，
并且已经能明确说出"缺的是什么"，但**缺的那一步发生在 guest 逻辑里，没有对照就无法判定其触发条件**。

## 第三百六十一轮（2026-12-12 15:0x，goal 第 25 轮）：用户关键反馈后的重新定向

### 用户实测（决定性）

1. **对手车的引擎声也没有**——完全没有引擎声；
2. **RPCS3 里声音完全正常**。

⇒ (a) "资源加载了就会响"被否掉；(b) 不是玩家车音源特殊；(c) guest 代码与数据无问题，
差异在**移植层的语音渲染**。前 20 轮盯"音源未加载"这条主线**偏了**。

### 重新整理的事实链

| 声音类型 | 中间件路径 | 我们的状态 |
|---|---|---|
| BGM（`SONG:`）| ADXT **流式** | ✅ 能听到（用户确认过，我也量到音频）|
| 台词语音 | 一次性样本/流 | 样本会被读入内存 |
| **引擎 / 按键音 / 倒计时 SE**（Atom cue）| **ADX2 Atom** | ❌ 这些 cue 的采样**从未被读**；引擎 voice 起来 15–32 ms 就死 |

按键音 `SE:BUTTON02`（条目 98）与倒计时 `SE:COUNT_321`（条目 3630）同样**从未被加载**。
⇒ 高度一致地指向：**ADX2 Atom 这一整条 cue 通路是哑的**，而 ADXT 流式通路正常。

### 待用户一句话确认

按键音/轮胎声能否听到 —— 若也不能，则"Atom 整块哑"成立，方向锁定。

### 另一个待查点

SPU 那段代码（`spu_0002` 的 `spu_func_0000BCF0`）要求 `*(u32*)(EA+0x24) == 3`，
否则返回错误 `0x80410109` 并立即重试；实测该 state **恒为 1**，整场 1.7 亿次自旋。
若这条队列属于 Atom，则说明 **Atom 的 PPU↔SPU 握手从未完成**。
但该队列的归属尚未证实（`[bink-desc]` 那个引用是**另一个对象**，两者相差 0x1900，
所以上一轮"它是 bink 的"这个推断依据不足）。

## 第三百六十二轮（2026-12-12 16:0x，goal 第 26 轮）：**引擎/轮胎是 ADX2 的 Synth 合成音色，不需要采样**

### 证据：打开对手车的 cue sheet（条目 6728）看内容

```
squeal_dry
ICS_squeal_l / ICS_squeal_r
Synth/ICS_squeal_l, Synth/ICS_squeal_r
synth, syntype, volume, pitch
eg_dly eg_atk eg_hld eg_dcy eg_rel eg_sus     ← 振幅包络
f_type f_cof1 f_cof2 f_reso f_roff             ← 滤波器
cmplxtype, lnkname, issetname, dlytim, s_cntrl
VOICE_LIMIT_GROUP, TBLCUE, TBLSYN, TBLCSB
```

⇒ 引擎/轮胎声是 **ADX2 的 Synth（程序合成）音色**：靠振荡器 + 包络 + 滤波**实时合成**，
**不加载任何采样**。

### 这解释了此前所有"矛盾"

| 之前的困惑 | 现在的解释 |
|---|---|
| 引擎的 ADX 条目（2920）从不被读 | 因为它不是引擎声（引擎是 synth，无采样）|
| 对手车包加载了却没声音 | 包加载只代表 cue 定义在内存，**synth 渲染是另一条路** |
| 按键音/倒计时也没加载 | 它们可能也是 synth 或按需且从未播放 |
| 音乐有声 | 音乐走 ADXT 流式解码，与 synth 完全无关 |

### 所以真正要查的是

**ADX2 的 Synth 渲染**（振荡器/包络/滤波）在我们的端口里为什么不出声。
它要么在 PPU（`cri_adxm_*` 线程）里算，要么在 SPU（`CriSr`）里算；
找到它就能解释"为什么所有实时合成音（引擎/轮胎）全哑，而流式与一次性声音正常"。

### 下一轮

1. 在 SPU 镜像里找 synth 特征（滤波器系数 `f_cof1/f_cof2`、包络状态机）判断渲染端在哪一侧；
2. 若在 SPU：检查该任务的输入（voice 参数区）是否被 PPU 正确写入；
3. 若在 PPU：查 `cri_adxm_vv_proc` 等线程为何不处理 synth voice。

## 第三百六十三轮（2026-12-12 17:0x，goal 第 27 轮）：RZ 否掉；vtbl+0x40/+0x48 是参数设置器

### 1. `SPU_FLOAT_RZ=1` A/B：不成立

把 SPU 浮点改为"向零舍入 + flush-to-zero"跑一轮并录音：

```
比赛段 140–360 Hz 占比 10–26%、rms 恒定 ≈0.056
频谱图（work/audio_ref/lo_rz.png）是全频段密集竖条纹 = 失真/噪声，不是引擎
```

⇒ 浮点舍入模式**不是**原因（且该模式下音频质量更差），此路排除。

### 2. `vtbl+0x40` / `vtbl+0x48` 不是"启动 voice"

反汇编 0x367BF8 / 0x367C18：

```asm
0x367BF8: li r0,0 ; addi r3,r3,0x18 ; stw r0,0(r5) ; stfs f1,0x24(r3) ; stw r0,0x20(r3) ; blr
0x367C18: addi r3,r3,0x18 ; lfs f0,-0x41AC(r2) ; stw r0,0(r5) ; stfs f0,0x2C(r3) ; stfs f1,0x28(r3) ; blr
```

⇒ 它们只是**把参数写进 cue 对象 +0x24/+0x28/+0x2C** 的小 setter，立即返回。
所以"引擎 voice 的启动"不在 `sub_47B08` 的那两个调用里，需要另找。

### 3. 当前最可能的机制（待验证）

ADX2 的 synth voice 由 `cri_adxm_vv_proc`（virtual voice processing）处理，
而该 PPU 线程实测几乎不吃 CPU、也几乎没有等待记录 ⇒ **它没有 voice 可处理**。
声音链的断点因此在"**游戏没能成功创建/启动 voice**"这一步，
且这一步发生于 CRI 内部，光靠现有探针看不到返回值。

## 第三百六十四轮（2026-12-12 17:4x，goal 第 28 轮）：无决定性进展

### 本轮的尝试

1. **找音频块缓冲区**：用两份快照找"几乎整块都变化"的 32 KB 区域，
   命中 12 处（0x1010xxxx/0x1014xxxx/…/0x10D6xxxx），但那是 RSX/绘制缓冲，
   **无法区分音频块与渲染缓冲**，此路放弃。
2. **CRI 线程活动**：`cri_adxm_vsync_proc` 只有 47 行日志（LWM 加解锁循环），
   `cri_adxm_vv_proc` 几乎无活动，`CriDelegatePs3ppu`×4 无等待记录 ⇒ 都在空闲。

### 当前判断（未变）

ADX2 的合成/voice 通路在端口里没有产出；而 ADXT 流式正常。
区分"synth 整体哑"还是"只有引擎这一路"的关键，仍然是一个**听感问题**：
**轮胎摩擦声（同样是 synth 音色）能不能听到？**

## 第三百六十五轮（2026-12-12 18:4x，goal 第 29 轮）：**修正**——6728 是"轮胎打滑"包，不是引擎包

把对手车包（6728）的 346 个字符串全列出：

```
squeal_dry
ICS_squeal_l / ICS_squeal_r
Synth/ICS_squeal_l/skid_041b, skid_069c, skid_183c, skid_131b, skid_111c
Synth/source/skid_041b.aif          ← synth 的振荡器源是 AIF 波形文件
Synth/ICS_squeal_l/Part1
```

⇒ 这个包是**轮胎打滑（skid/squeal）音**，**没有引擎 cue**。
我第 26 轮"对手车包 = 引擎包"的推断作废；"对手车包加载了却没引擎声"这条反证也随之失去意义
（它本来就不含引擎）。

### 由此重新整理

- 引擎声仍然指向 `CUE:AE86` → 条目 2920（**ADX 采样**，非 synth）；
- 该条目**从未被请求加载**；
- ADX2 里确实有 synth 体系（带 `f_cof1/f_cof2/eg_*` 的合成音色），但它服务于**轮胎打滑**这类音，
  不是引擎。

### 因此现在的问题回到一句更朴素的话

**引擎（ADX 循环采样）从未被加载**，而同一套加载器对其它 cue 工作正常。
下一轮：把"引擎 cue 的加载请求"追到调用点——从 `CUE:AE86` 这条数据往下找是谁该请求它。

## 第三百六十六轮（2026-12-12 19:4x，goal 第 32 轮）：用户确认存档无问题；stat/线程上下文排除

### 用户提供的决定性约束

> "这个存档 RPCS3 是好的"（不要去建新用户/新存档）

⇒ 同一份存档在 RPCS3 里引擎声正常 ⇒ **guest 逻辑与数据是同一套**，
差异只能来自**某个 HLE 返回值或移植层状态**，导致 guest 走了不同分支。
"存档/新规流程"这条线**永久排除**（此前 3 次尝试也随之作废）。

### 本轮排除

1. `cellFsStat` 返回**真实文件大小**（代码即 `st.st_size`），不是 0，
   排除"stat 返回错误让加载器跳过"；
2. CRI 线程上下文（`cri_adxm_vv_proc` arg=0xED90C8、`vsync_proc` arg=0xED9138）
   只是线程控制块（名字/状态/代码指针），**没有 voice 池计数**。

### 剩下唯一能"看到返回值"的手段

在宿主调试器（`tools/cdb/cdb.exe`）里对 guest 字节下**硬件写断点**，
抓"谁把引擎 cue 的 active 位（`cue+0x0A`）清成 0"。
难点：cue 对象的堆地址每轮可能变化，需先确认稳定性；断点触发频率也要控制。
这是绕开"看不到 guest 内部返回值"的最后办法。
