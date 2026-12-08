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

## 规则

1. 只放**通用**修复（任何 title 都可能踩），游戏特有的东西放 `port/`。
2. 每个补丁必须写清：现象、根因、依据（上游 issue / 其他移植的实测）、验证方式。
3. 补丁要能干净 apply 到基线 commit；升级上游时先重放，冲突就重做。
