# patches/ — 对上游 ps3recomp 的补丁

`ps3recomp/` 是独立 git 仓库（`/ps3recomp/` 已被忽略），我们对它的每一处改动都以
`.patch` 形式存在这里，保证换机器 / 重克隆后能原样复现。

## 应用

```bat
cd ps3recomp
git apply ..\patches\0001-scanout-clamp.patch
```

（补丁基于 `e85647a`，与 `AGENTS.md` §0.1 的基线一致。）

## 清单

| 补丁 | 内容 | 依据 |
|---|---|---|
| `0049-per-draw-viewport.patch` | live-draw：缩小视口 pass（后视镜 431×91、导航小地图 189×189，仅主显示目标）按 guest RSX viewport 设 D3D12 viewport/scissor，并对其关闭 shader 的视口变换 `xf`（否则同一变换应用两次）；其余缩小视口保持整屏。导航 pass 的识别必须用**旋转不变**的矩阵行模长+正交（`|c256.xz|≈|c257.xz|≈0.0075`），不能只看某分量：小地图随车头旋转，用分量判定过弯即失配、退化成双重变换（赛道图缩成 1/3 并左下偏移） |
| `0001-scanout-clamp.patch` | `scanout_auto_present` 把 guest 扫描源裁剪到 backbuffer 尺寸 | kensaiken/max-racer-7 `INFORME_FASE4A.md` §7.10：1920×1080 的 GCM framebuffer 拷进 1280×720 backbuffer → `DXGI_ERROR_INVALID_CALL` → **设备移除**，后续 PSO 全报“设备已丢”的假象 |
| `0002-cellresc-gcmsurface2rescsrc.patch` | 空实现 -> 打印 surface 字段（为 0007 的布局取证） | 本作每帧 `SetSrc` 拿到未初始化栈：`offset=0x2 pitch=11797136 0x0` |
| `0003-present-rt.patch` | `ID_PRESENT_RT`：按 display buffer 的 offset 取对应 host RT 上屏 | FINDINGS 第十三轮 |
| `0004-rt-stats.patch` | `RT_STATS`：每面绘制/清除代际统计 | 定位「draw 有、像素无」 |
| `0005-render-offscreen-flips.patch` | 离屏面也计入 flip 提交 | FINDINGS 第十五轮 |
| `0006-ctx-put-sync.patch` | `GCM_CTX_PUTGET=1`：从 title 自己的 `CellGcmContextData.current` 发布 `put`，回收握手期间不覆盖 | FINDINGS 第四十二轮（正确但**不是**本作瓶颈，A/B 计数逐位相同） |
| `0007-cellresc-surface-src.patch` | `cellRescSetConvertAndFlip(con, idx)` 上下文优先 ABI + 按**实测布局**填 `CellRescSrc` + 把 RESC src 收编为 display buffer 0 | FINDINGS 第四十三轮；结果 `flip, 1 display buffer(s)`、`RescSrc fmt=8 pitch=5120 1280x720 off=0xA50000` |
| `0008-vertex-frequency-plain.patch` | **G1 根因**：`rsx_vertex_freq_plain()` 应当是 `frequency <= 1`（与 modulo 无关）；原写法 `frequency == 1 && !modulo` 让本作（`0x1FC0 = 0xFFFF` 全属性 MODULO + 每属性 `frequency = 1`）落进 `vertex_id % 1` → 恒 0 → 四个顶点全塌成第 0 个 | FINDINGS 第四十七轮；RPCS3 `RSXThread.cpp:85-95` 先判 `frequency <= 1`。结果：主面 `nonblack=920930/921600`，厂标/字体声明/免责声明依次上屏 |
| `0009-vertex-trace.patch` | `LD_VTX_TRACE=<面 offset hex>`：逐顶点打印取到的坐标、fetch plan（slot/stride/elem/type/size/loc/off/freq/divider）、ref→element 链，以及源区域 hexdump | 就是靠它抓到 0008：VRAM 里是**正确的**全屏四边形，但四个 ref 的 element 全是 0 |
| `0010-pad-debug.patch` | `PAD_DBG=1`：把 **guest 实际收到的**按键掩码打到 stderr（`(D2<<8)|D1`，与 `PAD_SCRIPT` 同编码），按键变化时 + 每秒一次 | 用来把「菜单不动」在「title 忽略手柄」和「我们没置位」之间归因；实测 CROSS=0x4000 / START=0x0008 都能到达 guest |
| `0100-ps3recomp-current-state.patch` | **权威全量补丁**：`git diff` 出当前 `ps3recomp/` 相对基线 `e85647a` 的**完整**状态（38 文件 / 5324 行，含 3 个未跟踪新文件）。已验证：干净 worktree `e85647a` + `git apply` → 产物与工作区逐字节一致 |
| | ⚠ 用 0100 时**不要**再逐个应用 0001–0049，二选一。存在的理由：增量链对 `libs/video/rsx_live_draw.c` 已经 apply 不上（0015/0016 的 hunk 与基线冲突），换机器重放会失败；0100 是唯一能一次性复原的路径 |

## 规则
| `0011-spurs-lfqueue-push.patch` | 实现 `_cellSpursLFQueuePushBody`（PPU→SPU lock-free 队列推送，RPCS3 `CellSyncLFQueue` 协议，step==1）+ 注册 NID `0x8A85674D` + `GCM_LFQDBG`/`GCM_LFQ_MODULUS` 两个开关 | FINDINGS 第四十九轮：本作 push 一帧视频描述符（1270x720）进 depth=1 的队列，原来只回 `CELL_OK` 什么都不写。落地后影片多读 1 MB，但 SPU 侧仍不 pop（`h1` 恒 0） |
| `0027-movie-skip-and-probes.patch` | 三个文件的**完整**改动：`ID_SKIP_OPENING`（用游戏自己的 START 跳过片头）、`g_id_movie_fd` 发布、`[spu-spin]` 打印 48 字节、`ID_WATCH_EA` 内存探针 | 第 113 轮：片头只预读 3.75 MB 后 PPU 不再推进，SPU 解码任务在 `0x100D4D00` 空转；跳过功能让日版能进标题菜单 |
1. 只放**通用**修复（任何 title 都可能踩），游戏特有的东西放 `port/`。
2. 每个补丁必须写清：现象、根因、依据（上游 issue / 其他移植的实测）、验证方式。
3. 补丁要能干净 apply 到基线 commit；升级上游时先重放，冲突就重做。

> 注意：`0027` 对 `libs/input/cellPad.c`、`runtime/ppu/ppu_fs.cpp`、`runtime/spu/spu_channels.c`
> 给出的是**完整** diff（含早前补丁在这三个文件里的 hunk），应用顺序上放在最后，
> 或用 `git apply -3`；不要与 `0010`/`0022` 对同文件的 hunk 重复应用。
| `0028-audio-mxr000-notify-queue.patch` | `cellAudioSetNotifyEventQueue()`: key 0 -> SurMixer 的 `_mxr000` 队列（`0x8000CAFE02460300`），轮询等待队列出现；找不到时返回 `CELL_AUDIO_ERROR_EVENT_QUEUE` 而不是假装成功；WASAPI 端点 250 ms 无进展时退回时钟节拍 | 第 183 轮：修前 q=2 收 0 个心跳、环缓冲全 0；修后 187.5 块/秒、`AUDIO_WAV` 100 秒、峰值 0.43。RPCS3 `cellAudio.cpp` 有同款 hack |
| `0029-flip-in-stream-and-frame-stats.patch` | `cellGcmFlipInStream()` + `RESC_FLIP_IN_FIFO`（默认开，本作无命令环可用，每帧回退）、`RESC_FLIP_PRESENT`（默认关，在 guest 线程 Present 会卡死）、`[frame-dump]` 每帧 draw/clear/drop 计数 | 第 181 轮：闪烁 = 呈现点不在帧边界上；draw 计数 190→320→60 是铁证。注意本补丁给出这三个文件的**完整** diff（含早前补丁的 hunk），应用顺序放最后 |
| `0030-audio-clock-decoupled-from-device.patch` | `cellAudio` 混音线程：guest 周期时钟改成永远按 QPC 的 5.333 ms 推进，混好的块进 8 块暂存环，声卡按自己的速度取、取不下就丢；心跳与 `read_index` 不再受设备队列影响；软限幅拐点提到 1.0（满刻度以下不动） | 第 192 轮：修前心跳被设备卡住 → 游戏只填 45% 的块 → 听起来是"一顿一顿的杂音"；修后 187.5 块/秒、0% 空块、dropped 0、underruns 0。用户确认「没杂音了」 |
| `0031-guest-audio-thread-priority.patch` | 按 guest 线程名（`_cellsurMixerMain`/`_sys_mixerSurBusReq`/`lgFF`/`cri_adxm*`）把音频引擎线程提到 `THREAD_PRIORITY_TIME_CRITICAL`；我们的混音线程从 TIME_CRITICAL 降到 HIGHEST，避免压住它自己要唤醒的对方 | 第 189 轮：guest 给这些线程的优先级是 400–1500，忙帧时抢不过渲染线程 |
| `0039-dpad-to-stick-and-padfile-parse.patch` | `cellPad.c`：D-pad/方向键→左摇杆 X 的镜像移到模拟量写入之前并默认开启（`PAD_DPAD_TO_STICK=0` 关、`=2` 连 Y）；`PAD_FILE` 只在两个摇杆数都被消费时才覆盖摇杆（旧写法把 `0x0080 40` 当成 `lx=0,ly=0`） | 第 218 轮：车的转向与 YES/NO 框读 `**(TOC-0x6988)+0x146`（int8 左 -127/右 +127），该轴只由左摇杆写入；修前 `an2=00`，修后 `PAD_FILE="0x0080 40"` → `[paddump] lx=0 ly=128`、`[inp] cur=0x80 an2=81` |
| `0040-keyboard-always-merged.patch` | `cellPad.c`：键盘从“无手柄时才轮询”改为**始终合并**（`pad_poll_keyboard(merge)`）：手柄连着时方向键仍然生效；合并模式不改 focus 丢失时的手柄状态 | 第 219 轮：用户反馈“方向键无效、油门有效”；旧逻辑 `if (!s_host_state[0].connected) pad_poll_keyboard()` 在有手柄时完全跳过键盘，而本作方向读的是摇杆轴 |
| `0041-play-movie-by-default.patch` | `cellFs.c` + `cellPad.c`：**默认播放片头**。`ID_SKIP_MOVIE` 默认改为 0（只有显式 `=1` 才把影片重定向到空文件）；`ID_SKIP_OPENING` 默认改为 0（不再在 movie.sfd 打开期间自动按 START） | 第 220 轮：片头其实能播 —— 逐帧抓到 cavia、原作标题卡、AE86/FD 镜头并走到标题；此前“0 读取”是 `ID_SKIP_OPENING` 的自动 START 在打开瞬间就跳过了影片 |
| `0042-osk-numberplate-seeds.patch` | `osk_win32.c`：原生 OSK 按提示语选种子（`ナンバープレート`→数字、`ひらがな`→あ，车牌字段自动确认 1.5 s；编辑上限跟随 `req->limit`） | 第 221 轮：车牌流程的三次 OSK 都被填了名字种子，游戏拒收后字段为空、○ 无法前进（ひらがな步还会反复重开 OSK） |
| `0043-confirm-drops-held-direction.patch` | `cellPad.c`：确认键（○/✕）**新按下**的那一包把方向位清零（模拟轴回中），让“按住方向再按确认”也能选中高亮项 | 第 222 轮：`タイトル画面に戻りますか？` 选中 YES 后按住左再按 ○ 会被当成 NO；先松开再按 ○ 才回标题。加保护后“按住左 + ○”实测回到标题 |
| `0044-xinput-ab-swap.patch` | `cellPad.c`：XInput 手柄默认 **A=○(確認)/B=✕(返回)**（`PAD_SWAP_AB=0` 恢复 PS3 位置布局） | 第 223 轮：用户日志里每次“按 ○”实际发出的是 `d1=0x4000`（CROSS=✕），游戏当然以 NO 关闭；Xbox 玩家按标签理解 A=确认 |
| `0045-revert-ab-swap-rpcs3-layout.patch` | 撤销 `0044`：恢复 **RPCS3 同款布局** A=✕、B=○（用户要求与 RPCS3 保持一致，不做自定义交换） | 第 224 轮：RPCS3 默认 pad handler 就是 A=Cross、B=Circle；因此本作提示里的“○”在手柄上应 **按 B**，A 是取消 |
| `0046-pad-raw-axis.patch` | `cellPad.c`：新增 `PAD_RAW_AXIS=1`，摇杆按 RPCS3 的线性映射（无死区、不把剩余行程重新拉满） | 第 225 轮：用户反馈手感与 RPCS3 不一致；默认路径有 7849 死区且重拉伸，小幅度更“冲” |
| `0047-rpcs3-stick-curve.patch` | `cellPad.c`：摇杆完全按 RPCS3 `NormalizeStickDeadzone`+`ConvertAxis` 实现（径向死区 7849、anti-deadzone 13%、Y=255-ly），默认生效；不再需要 `PAD_RAW_AXIS` | 第 226 轮：RPCS3 默认 XInput 参数（thumb_max=32767, deadzone=7849, anti_deadzone=4259）；旧路径是逐轴死区+剩余行程重拉伸，手感不同 |
| `0048-stick-raw-axis-scale.patch` | `cellPad.c`：RPCS3 摇杆曲线的输入归一化改为 `raw/32767`（原来误用 `raw/255`，任何小偏移都被当成满舵） | 第 227 轮：用户看到菜单自己一直往下滚；日志 `lx=131 ly=129` 静止值经旧公式会变成满舵。修后菜单不再自滚 |
