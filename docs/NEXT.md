# NEXT — 接手先读这里（第 210 轮后，2026-12-10 晚）

## 一句话状态

三个遗留问题里 **两个已完成并经用户确认**，只剩**方向键**：

| 问题 | 状态 | 证据 |
|---|---|---|
| ② 没有声音 | ✅ 完成 | 187.5 块/秒、0 空块、dropped 0、underruns 0、峰值 0.41 无削顶；用户「没杂音了」 |
| ③ 文字窗口闪烁 | ✅ 完成 | 120 帧窗口连拍零丢失；用户「闪烁也好了」 |
| ① 方向键在比赛/确认框无效 | ⏳ 卡在最后一环 | 见下 |

## 现在的构建怎么跑

```bat
call env.cmd
cmake --build port\build_rel -j 10
play_jp.bat            # 日版盘 + Release，一键启动（日志 work\last_run.log）
```

## 方向键：已经确定的事实链（全部实测，别再重做）

```
guest 输入到达 ✔（0xED5C08 与输入管理器 0x100CD7A0 里都能看到位）
  └─ 每帧 poll 0xD50A0 → 0xD6FEC → 0xD61B8 → 0xD4FC4(容器) → 0xD4228(注册) → 0xD3E88(数设备)
       └─ 容器 = *(*0x8667B0) + 0x9A44 = 0xB373CC（唯一实例，已正确初始化：+4=1、四槽=-1）
            └─ 但 设备数 +0xC 恒 0 → +0x191（controller ready）恒 0
                 └─ sub_D642C 整段被 `if (this[401]==0) return;` 挡住
                      └─ 摇杆/十字→方向位、模拟字节 +0x144..146 全部不产生
```

**根因只有一句话：`sub_D4228` 一个设备都注册不上，因为它的第一句
`sub_46EE7C(port,&dev)` 那一族 getter 要求 guest libpad 状态（`0xED48A4`）
的 `+0x34 == 2`，而那个状态整块是 0 —— guest libpad 从来没被 open。**

## 已排除的（有证据，别重复）

- guest libpad 的 open（`sub_429DB0`）：无直接调用者、OPD `0x85F550` 无引用、
  `PS3_CALLTRACE_TO=0x429DB0` 30 秒零命中；
- 状态设置函数 `sub_429AD4`：`PS3_CALLTRACE_TO=0x429AD4` 也是零命中；
- libpad 模块（`0x42xxxx`）只被内部与一个 getter thunk 使用，游戏代码从不直接调用；
- `cellUsbd`：全剧只调了 `cellUsbdInit`，**没有 RegisterLdd、没有枚举** → USB 不是触发点；
- 伪造"已注册设备"（`ID_FAKE_PAD_DEVICE=1`）：无效，设备数每帧被 `sub_D4228` 重算；
- `.ctors` 静态构造器猜想：ELF 节头表里**没有** `.ctors`/`.init_array` 节，已降级；
- 之前所有"包格式/送达/压力/各按键/摇杆/第二个管理器实例"等外部假设（见 FINDINGS 140-190 轮）。

## 下一轮建议（按性价比排序）

1. **反查 pad 驱动 `sub_2A8450`**：它是每帧驱动，`cellPadGetInfo`（`0x2A86FC`）
   与 `cellPadGetData`（`0x2A8xxx`）都在里面调用。看它的"手柄已连接"分支里
   还依赖 GetInfo 的哪些字段（现在 `system_info=0`、`status=5`、
   `vendor=0x054C/product=0x0268`），以及那里是否就是"打开 pad 库/注册设备"的入口。
2. **对照 RPCS3**：`D:\GitHub\rpcs3` 本地有完整源码（`cellPad.cpp` / `pad_thread.cpp`）。
   把 RPCS3 在"Standard Pad 已连接"时 `cellPadGetInfo` 的**全部字段值**列出来，
   与我们的实现逐字段比对（尤其 `system_info`、`port_status`、
   `device_capability`、`device_type`、`pclass_profile`），找一个我们填错/没填的字段。
3. **若确认本作要求一个"已注册设备"**：考虑在 HLE 侧让 `cellPadGetInfo`
   报告一个 RPCS3 同款的完整设备描述（含 `system_info` 位、`device_type`），
   再看 `sub_D4228` 的 getter 是否放过。

## 常用探针（都默认关闭）

| 环境变量 | 作用 |
|---|---|
| `PAD_NIDDBG=1` | 每个 `cellPad*` / `cellUsbd*` 入口第一次被调用时打一行 |
| `ID_WATCH_INPUT=1` | 每 tick dump 输入管理器 +0x120 起 128 字节，并解码 pressed/cur/rep/dev/ready/analog |
| `ID_WATCH_PADOBJ=1` | dump pad 容器（`*(*(0x8667B0))+0x9A44`）与 guest libpad 状态 `0xED48A4` |
| `ID_WATCH_PADGLOB=1` | 监视容器指针变化 |
| `ID_FAKE_PAD_DEVICE=1` | 伪造 1 个已注册设备（未奏效，留作实验） |
| `PS3_HLE_NIDDBG=<nid>,..` | 在 HLE 分派入口打印指定导入的 r3/r4/r5/lr |
| `PS3_HLE_FOLLOW=<nid>[,<r3>]` | 某导入被调用后，跟打接下来 16 次 HLE 调用 |
| `PS3_CALLTRACE` / `_TO` / `_RANGE` | 间接调用追踪（找"某个函数到底有没有被调用"） |

## 反向工程工具（很好用，别再从零搭）

```bash
PYTHONPATH="C:\Program Files\IDA Professional 9.4\idalib\python" .venv/Scripts/python.exe \
  tools/ida_query.py --no-analyze work/eboot/EBOOT.elf "dec 0xD352C 40" "dis 0x429DB0 20"
```

库已缓存在 `work/eboot/EBOOT.elf.i64`（秒开）。另有 `tools/ida_decomp.py`（批量反编译）、
`tools/trace_calls.py`（guest 调用追踪）。
**注意**：IDA 的"函数名/地址"在本作里偶有 ±0x20~0x30 的偏移，
遇到可疑调用点**一律以 `work/recompiled/*.cpp` 里的 lifted 代码为准**。

## 接手提醒（第 211-212 轮新增，重要）

**"guest libpad 状态对象"的地址尚未坐实**：

- 游戏 TOC（`0x86A070`）下位移 `-0x11BC` → `0x868EB4` → `*(...) = 0xED48A4`（我一直 dump 的这块，全 0）；
- libpad 模块用**自己的 TOC**（thunk 里 `r2 += 0x10000 - 0xD4` → `0x879F9C`），
  同一位移 → `0x868DE0` → `*(...) = 0x71E170`，而那块内容看起来是**字符串**（"ame\0"/"vato"），
  不可能是状态对象。

⇒ 说明 `-0x11BC` 这个位移在 libpad 里对应的基址并不是 `r2`（TOC），
或者 `sub_428388`/`sub_428710` 用的不是同一块。**下一步先在运行时打印
`ctx->gpr[2]`（实际 TOC）与相关寄存器**，把"状态对象到底在哪"确认下来，
再谈"它有没有被 open"。

在那之前，**不要再基于 `0xED48A4` 下结论**（包括"从未 open"这条）。
