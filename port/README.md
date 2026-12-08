# port/ — Initial D 移植工程

由 `ps3recomp/templates/project` 派生，**唯一需要手写游戏逻辑的地方**。

| 文件 | 作用 |
|---|---|
| `main.cpp` | 运行时外壳：加载 `EBOOT.elf`、注册 lift 函数表与 HLE NID 表、起 60Hz 帧循环、D3D12 呈现 |
| `stubs.cpp` | 游戏级 HLE 覆盖 / 缺失函数桩。**优先在这里修行为** |
| `port_extension.{h,cpp}` | 可选构建扩展钩子（`PORT_EXTENSIONS`） |
| `guest_arena.h` | 4 GB 对齐 guest 地址空间（非 Windows 用） |
| `CMakeLists.txt` | 构建配置；从 `PS3RECOMP_DIR` 取框架、从 `RECOMP_DIR`/`SPU_DIR` 取 lift 产物 |
| `recompiled` / `spu` | 指向 `../work/recompiled`、`../work/spu` 的**目录联接**（不在 git 里） |

## 构建

```bat
call ..\env.cmd
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Debug ^
      -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl ^
      -DPS3RECOMP_DIR=D:/GitHub/InitialD/ps3recomp
cmake --build build -j 8
```

## 运行

```bat
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
build\InitialD.exe ..\work\eboot\EBOOT.elf
```

规则与工作流见上级 [`AGENTS.md`](../AGENTS.md)。
