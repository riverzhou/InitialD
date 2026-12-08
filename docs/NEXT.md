# NEXT：present 已通，现在只剩「光栅化出像素」

> 状态（第四十四轮实测）：`cellRescSetConvertAndFlip` 已经真正提交 flip
> （`flip, 1 display buffer(s)`），主面 `0xA50000` 被提交了 **6192 代 draw**，
> 但落盘 `nonblack=0`、guest 内存直读也全黑。
> 所以 put/get、FIFO、present **都不是**卡点了。卡点是：**draw 执行了但没出像素。**

## 已落地（不要再重做）

| 补丁 | 内容 |
|---|---|
| `patches/0006-ctx-put-sync.patch` | `GCM_CTX_PUTGET=1`：从 title 自己的 `CellGcmContextData.current` 发布 `put`；回收握手期间不覆盖 `put`。**正确，但不是本作瓶颈**（A/B 计数逐位相同） |
| `patches/0007-cellresc-surface-src.patch` | `cellRescSetConvertAndFlip(con, idx)` 上下文优先 ABI；`cellRescGcmSurface2RescSrc` 按实测布局填 src；无 display buffer 时把 RESC src 收编为 buffer 0 |

## 第一步（照抄，不需要猜）

```bat
call env.cmd
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
set ID_LIVE_DRAW=1
set LD_SURF_DUMP=D:\GitHub\InitialD\work\outs\surf
set LD_SURF_DUMP_FRAME=300
set LD_DRAW_DUMP=D:\GitHub\InitialD\work\outs\draws
set LD_DRAW_DUMP_EVERY=1
port\build_rel\InitialD.exe work\eboot\EBOOT.elf > work\run_J.log 2>&1
```

看 `work/outs/surf/*.ppm` 里 `slot=1 (0xA50000)` 的 `nonblack`，和
`work/outs/draws/*` 里落到 `0xA50000` 的那些 draw。

## 已经用 CSV 排除掉的（不要再查这些）

`RSX_DRAW_CSV=<file>` 跑 40 秒，主面 `0xA50000` 拿到 **6152 代 draw**，全部 `execute`：

- 视口 `0,0 1280x720`、scale `640 / -360 / 0.5`、translate `640 / 360 / 0.5` —— **正确**；
- `cull=0`、`dtest=0`、`blend=0`、`cmask=0x01010101` —— **全部不设限**；
- `LD_NO_DEPTH=1` 与 `LD_FORCE_GREEN=1` 两跑的结果与基线**逐位相同**（`nonblack=0`、`draw_gen=6218`）；
- `LD_FORCE_GREEN` 都出不了像素 → **片元阶段根本没执行**；
- `attr1_hash` 整场只有 2 个不同值、`attr0_hash` 6152 代里只有 20 个不同值。

## 所以现在只剩一个方向：顶点取数

**假设**：位置属性被解码成近似常数 → 三角形退化 → 光栅化前就被丢弃。

0. **先开现成的顶点诊断**（不用改代码）：
   ```bat
   set RSX_VERTEX_DIAG_DIR=D:\GitHub\InitialD\work\outstx
   ```
   `rsx_live_draw.c:9240 ld_vertex_diag_emit()` 会把当帧 PSO 的 `input_mask`（用到的属性号）、
   当前面、present 面一起落盘，`movie-begin` / `movie-end` 边界也会自动打一次。
   同时 live-draw 每帧的 cumulative 统计已经给出**全零的 drop 计数**，可以直接引用：
   ```
   groups[seen=13525 exec=13525 empty=0 drop{fetch=0 degen=0 prim=0 alloc=0 pso=0 ring=0 surface=0}]
   textures[cached=11/1024 full=0 decodefail=0]   vtex[cached=0 enabled=0 binds=0 uploads=0 refresh=0]
   clears[guest=12797 badsurf=0]                  binds[white=0 real=8215 surf=12744]
   ```
   即**没有任何一级在丢东西**，所以不是被 drop 掉的，是「执行了但没画出来」。

1. 找 `prime`/`fetch_plan` 的实现（`rsx_live_draw.c` 里 `decode_fetch_plan` /
   `dc.fetch_plan.attr[]`），把某一代主面 draw 的 **属性偏移、stride、format、buffer 地址**
   打出来，和 `attr0_hash` 只有 20 个值这一事实对照。
2. 用 `VP_DUMP=1` 看同一代的投影常量；把 4 个源顶点的 **裁剪空间坐标** 打出来。
   期望 4 个点分布在屏幕四角；若 4 个点重合或 `w<=0`，就确认了退化。
3. 顶点 buffer 地址落在哪个 location（0=local / 1=main）？`cellGcmResolveLocated` 翻对了吗？
   （Tourline 的 `live_guest_ptr()` 就是干这个的，可对照。）
4. 若 buffer 地址落在一块**本帧被 GPU 写过**的面里，那就是「顶点源在 GPU 上」，
   需要先回读 —— 上游 `nv3089_engine_read()` 已有这套机制，照抄它的调用点即可。

## 第二步（独立的小 bug，顺手修）

```
[live-draw] flip 0 has no registered/rendered scanout; falling back to current surface 0
```
`cellGcmSetDisplayBuffer()` 记的 `location` 与 surface 的 `location` 不一致（主面是 location 0），
于是 present 落到回落面。把 location 对齐后，present 直接取 `0xA50000` 那一面，
`nonblack` 就能在**上屏那一面**上直接读，省掉一层怀疑。

## 验证判据（DoD）

1. `LD_SURF_DUMP` 里 `slot=1 (0xA50000) nonblack > 0`；
2. `LD_FRAME_DUMP` 出的 PPM **不是**单色；
3. 截图里能看到 logo/标题/菜单任一；
4. 更新 README 状态表 + FINDINGS 再提交。

## 别再做这些（已证否）

`LD_FORCE_GREEN` / `LD_FORCE_VA` / `LD_FORCE_COL0` / `LD_FORCE_A1_OPAQUE` /
`LD_NO_DEPTH` / `CLEAR_RGB` / `RENDER_OFFSCREEN_FLIPS` / `ID_DISPLAY` /
`ID_PRESENT_RT` / `GCM_DEFAULT_CTX_REPOINT` / `YDKJ_SPURS_READY` /
`GCM_GET_EQ_PUT` / `GCM_FIFO_SEGMENT`。全部无效，细节在 FINDINGS。

## 测量纪律（血的教训）

**任何来自日志的计数，先确认没有 `PS3_LOG_FIRST` 上限。**
`semaphore_post=40`、`timer_usleep=60`、`[fs] read=53`、`SetConvertAndFlip=4` 全是上限值，
用它们推出来的「0.5 Hz」结论错了整六轮。可信的只有：
`PS3_HLE_TOP=<秒>`、`GCM_RATE=1`、`LD_SURF_DUMP`、`LD_FRAME_DUMP`、`ID_DUMP_VRAM`。
