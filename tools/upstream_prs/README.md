# 已采用的上游 PR（ps3recomp @ e85647a 之上）

这些补丁来自 `sp00nznet/ps3recomp` 的未合并 PR，按顺序 `git apply` 到 `ps3recomp/`：

```bash
cd ps3recomp
for p in ../tools/upstream_prs/pr*.patch; do git apply "$p" || echo "FAIL $p"; done
cmake --build ../port/build_rel -j 10
```

| PR | 内容 | 目的 |
|---|---|---|
| 894 | spu_workload: WAIT_SIGNAL 每 2ms 重查（而不是 1s） | SPU 任务唤醒延迟 |
| 891 | spu: per-image O(1) 派发表 | SPU 分派 |
| 889 | spu: lockline 短自旋后再取时钟 | SPU 锁开销 |
| 888 | spu: spu_drain_call 快速返回 | SPU 分派 |
| 911 | timer: PS3_CLOCK_STEP_CAP，限制每帧 guest 时钟推进 | 帧 pacing/抖动 |
| 904 | rsx_vertex_compact / live draw：INLINE_ARRAY 顶点忽略频率除数 | 花屏/顶点错误 |
| 879 | D3D12: 解码 >4KiB 的完整 fragment program | 渲染正确性 |
| 878 | D3D12: honor guest sampler LOD bounds | 渲染正确性 |
| 887 | D3D12: 绘制前刷新采样的 current-depth 快照 | 花屏 |
| 900 | fix(rsx): 标题 FPS 统计 presents | 测量 |

#896（顶点压缩 SSE4.1）与 #904 在同文件冲突，暂未采用。
