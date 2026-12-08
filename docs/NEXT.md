# NEXT：最后一个补丁的实施方案（patches/0006）

> 现状：Initial D 的 put/get 住在 guest 的 `CellGcmContextData`（`0x00F65638`），
> 而运行时 walker 只读写控制寄存器 `GCM_CONTROL_GUEST_ADDR`（恒 0）。
> 于是游戏每次 flush 都在 `sub_410CB8` 里 `sys_timer_usleep(30)` 等满 → 0.5 Hz → 影片不读、画面不动。

## 证据（三处，可直接复现）

```
[HLE] _cellGcmInitBody(ctx_out=0x00F65638, cmdSize=0xFF000, ioSize=0x100000, ioAddr=0x10100000)
[REC<] cur-now=10100000 put=00000000 get=00000000 drained=10100000      # GCM_RECDBG=1
sub_410CB8: if (a2 != get) do syscall(0x1E=30) while (...)              # IDA 反编译
```

## 改动（3 处，全部在 `ps3recomp/libs/video/cellGcmSys.c`）

1. **保存 ctx**
   ```c
   static u32 s_ctx_ea = 0;              /* cellGcmInit 的 ctx_out */
   /* 在 _cellGcmInitBody 里、写完 ctx_out 之后： */
   s_ctx_ea = (u32)(uintptr_t)ctx_out;
   ```
2. **优先读 guest 的 put**（`cellGcm_rsx_process_fifo()` 入口）
   ```c
   if (s_ctx_ea) {
       u32 guest_put = vm_read32(s_ctx_ea + 4);   /* CellGcmContextData.put */
       if (guest_put && guest_put != vm_read32(GCM_CONTROL_GUEST_ADDR)) {
           vm_write32(GCM_CONTROL_GUEST_ADDR, guest_put);   /* 化成兼容视图 */
       }
   }
   ```
3. **消费后回写 guest 的 get**（所有 `vm_write32(GCM_CONTROL_GUEST_ADDR + 4, X)` 之后）
   ```c
   if (s_ctx_ea) vm_write32(s_ctx_ea + 8, X);     /* CellGcmContextData.get */
   ```
   建议做成一个 `static void gcm_set_get(u32 v)` 小函数，替换那 5 处写入（642/2363/2795/2877/3285）。

## 验证清单（每步都要有输出）

1. `GCM_RECDBG=1` → `put`/`get` 不再恒 0，且 `spins` 不再增长；
2. `[fs] read` 总数显著超过 53，`movie.sfd` 后出现读；
3. `semaphore_post(sem=4)` > 40（帧推进变快）；
4. 截图/`LD_FRAME_DUMP` 出现非全黑帧。

## 风险

- 其他用 `cellGcmSetDefaultCommandBuffer` 切缓冲的 title 可能受影响 → 补丁用 env 门控
  （`GCM_CTX_PUTGET=1`），默认关闭，验证后再考虑默认开。
- 若 guest 的 put 落后于环形缓冲语义（回绕），需要同时处理 wrap（参考 3285 现有逻辑）。

## 好消息（第四十轮补充）

运行时**已经**有这份基础设施，补丁比原先估计的更小：

```c
static u32 s_gcm_ctx_out_ea = 0;   // cellGcmSys.c:449  "the title's own gCellGcmCurrentContext"
```

并且 `cellGcmSetupContext()` 在 722 行已经 `gwrite32(ctx_out_addr, cdata)` 把 ctx 写进 guest。

所以 `patches/0006` 只剩两件事：

1. 在 `cellGcmSetupContext` 里把 `s_gcm_ctx_out_ea` 赋值（如果还没赋）；
2. 在 `gcm_rsx_process_fifo_unlocked()` 的首尾各调一次同步：
   `ctx.put → 控制寄存器 put`、`控制寄存器 get → ctx.get`。

即 **两处、约 15 行**，不需要重构那 5 个写入点。

## 第四十一轮补充：回收路径已经在读 guest ctx

`cellGcmSys.c:3202` 起，环形缓冲回绕逻辑**已经在读** guest 的 context：

```c
if (s_gcm_ctx_out_ea && !(s_seg_size && vm_read32(s_gcm_ctx_out_ea) == s_gcm_context_ea)) {
    u32 ctx   = vm_read32(s_gcm_ctx_out_ea);
    u32 begin = ctx ? vm_read32(ctx + 0x0) : 0;
    u32 end   = ctx ? vm_read32(ctx + 0x4) : 0;
    u32 cur   = ctx ? vm_read32(ctx + 0x8) : 0;     // ← cur 就是 put
```

所以补丁第 2 步可以**直接复用这段的取址方式**（`ctx+0/4/8` = begin/end/cur），
不必猜结构布局。这也说明框架作者已经把"title 自己的 ctx"这条路铺了一半，
缺的只是**把 cur 当成 put 同步给 walker、把消费后的 get 写回去**。
