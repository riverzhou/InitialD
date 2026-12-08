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
| `0001-scanout-clamp.patch` | `scanout_auto_present` 把 guest 扫描源裁剪到 backbuffer 尺寸 | kensaiken/max-racer-7 `INFORME_FASE4A.md` §7.10：1920×1080 的 GCM framebuffer 拷进 1280×720 backbuffer → `DXGI_ERROR_INVALID_CALL` → **设备移除**，后续 PSO 全报“设备已丢”的假象 |
| `0002-cellresc-gcmsurface2rescsrc.patch` | 空实现 -> 打印 surface 字段（为 0007 的布局取证） | 本作每帧 `SetSrc` 拿到未初始化栈：`offset=0x2 pitch=11797136 0x0` |
| `0003-present-rt.patch` | `ID_PRESENT_RT`：按 display buffer 的 offset 取对应 host RT 上屏 | FINDINGS 第十三轮 |
| `0004-rt-stats.patch` | `RT_STATS`：每面绘制/清除代际统计 | 定位「draw 有、像素无」 |
| `0005-render-offscreen-flips.patch` | 离屏面也计入 flip 提交 | FINDINGS 第十五轮 |
| `0006-ctx-put-sync.patch` | `GCM_CTX_PUTGET=1`：从 title 自己的 `CellGcmContextData.current` 发布 `put`，回收握手期间不覆盖 | FINDINGS 第四十二轮（正确但**不是**本作瓶颈，A/B 计数逐位相同） |
| `0007-cellresc-surface-src.patch` | `cellRescSetConvertAndFlip(con, idx)` 上下文优先 ABI + 按**实测布局**填 `CellRescSrc` + 把 RESC src 收编为 display buffer 0 | FINDINGS 第四十三轮；结果 `flip, 1 display buffer(s)`、`RescSrc fmt=8 pitch=5120 1280x720 off=0xA50000` |

## 规则

1. 只放**通用**修复（任何 title 都可能踩），游戏特有的东西放 `port/`。
2. 每个补丁必须写清：现象、根因、依据（上游 issue / 其他移植的实测）、验证方式。
3. 补丁要能干净 apply 到基线 commit；升级上游时先重放，冲突就重做。
