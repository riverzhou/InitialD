# Initial D EXTREME STAGE — PS3 → PC 原生重编译

> 用静态重编译（static recompilation）把 PS3 游戏 **頭文字D エクストリームステージ**
> 变成 Windows 原生程序：**不是模拟器**，而是把游戏自己的机器码翻成 C/C++ 后直接执行。
>
> **中文** | [English](#english) | [日本語](#日本語)

---

## 中文

### 这是什么

[ps3recomp](https://github.com/sp00nznet/ps3recomp) 把 PS3 的 PPU 主程序与 SPU 协处理器程序
静态翻译成 C/C++，再由本项目加载并运行——**指令不经过解释，直接以本机代码执行**。
PS3 固件 API 由框架的 HLE（高层仿真）层提供。

**这个仓库是 `INITIAL D EXTREME STAGE`（日版 `BLJM60055` / 亚版 `BLAS50053`）的移植工程。**

### 当前状态

| 项 | 状态 |
|---|---|
| 画面（厂标 / 免责声明 / 标题 / 菜单） | ✅ 正确渲染 |
| 片头动画 | ✅ 正常播放 |
| 菜单可交互（新建 / 读取、角色、模式、赛道、对手） | ✅ |
| 进入比赛、第一人称驾驶 | ✅ |
| **BGM** | ✅ |
| **音效（SE）与引擎声** | ✅ **2026-12-13 修复** |
| 存档读写 | ✅ |
| 已知瑕疵 | 片头解码比真机慢；单缓冲导致轻微闪烁 |

### 运行要求

- **Windows 10 / 11（64 位）**，支持 **Direct3D 12** 的显卡
- **你自己的 PS3 光盘镜像**（`.iso`）——本仓库**不包含任何游戏数据**
- 首次使用需要**自行构建**（见下）

### 快速开始

```bat
:: 1. 解包光盘镜像（RPCS3 只能解密、7-Zip 打不开此镜像，用自带工具）
python tools\iso_extract.py "D:\path\to\your.iso" work\game

:: 2. 解密 EBOOT
rpcs3.exe --decrypt work\game\PS3_GAME\USRDIR\EBOOT.BIN
::    得到 EBOOT.elf，放到 work\eboot_jp\

:: 3. 准备构建环境（需要 VS 2026 BuildTools + clang-cl）
call env.cmd

:: 4. 重编译（loader → lift PPU → lift SPU → 编译）
python ps3recomp\tools\ppu_loader.py  work\eboot_jp\EBOOT.elf -o work\out
python ps3recomp\tools\ppu_lifter.py  work\eboot_jp\EBOOT.elf ^
    --functions work\out\EBOOT.functions.json ^
    --hle-stubs work\out\EBOOT.imports.json -o work\recompiled -j 8
python ps3recomp\tools\build_spu_workloads.py --images work\spu\images ^
    --lifted work\spu --out work\spu\spu_workloads.c --constructor
cmake --build port\build_rel -j 8
```

**耗时基线**：loader ~10 s、PPU lift ~2 min、编译 ~3 min。

### 运行

```bat
play_jp.bat
```

或手动：

```bat
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
port\build_rel\InitialD.exe work\eboot_jp\EBOOT.elf
```

**键位（键盘）**：

| 方向键 | 选择 | `X` = ○ 决定 | `Z` = × 返回 |
|---|---|---|---|
| `Q`/`W` | L1/R1 | `1`/`2` | L2 / **R2（发动引擎）** |
| `Enter` | START | `Tab` | SELECT |

### 文档

| 文档 | 内容 |
|---|---|
| **[docs/PORTING_KNOWLEDGE.md](docs/PORTING_KNOWLEDGE.md)** | **移植 PS3 游戏的知识手册**（给下一个项目用） |
| **[docs/PITFALLS.md](docs/PITFALLS.md)** | **踩坑日记**：33 条自我更正，避免重走 |
| [docs/ENGINE_SOUND.md](docs/ENGINE_SOUND.md) | 音效排查的完整记录（13000+ 行） |
| [docs/FINDINGS.md](docs/FINDINGS.md) | 逆向与引擎结论沉淀 |
| [docs/SE_AUDIO_VERDICT.md](docs/SE_AUDIO_VERDICT.md) | 音效问题的结论与归因 |

### 法律

- 本仓库**只含移植工程的代码与文档**，**不包含任何游戏数据**（ISO、EBOOT、模型、音频等）
- 你需要**自己拥有**该游戏的光盘镜像才能使用
- 代码以 **GPLv3** 发布；游戏本身的著作权属于 **SEGA / 講談社 / しげの秀一**

### 致谢

- [ps3recomp](https://github.com/sp00nznet/ps3recomp) —— 静态重编译框架
- [RPCS3](https://github.com/RPCS3/rpcs3) —— HLE 语义的重要参照
- [recomplauncher](https://recomplauncher.com) —— 一键安装/启动协议

---

## English

### What this is

A **static recompilation** port of the PS3 title **Initial D: Extreme Stage** to native Windows.
The game's own PPU and SPU binaries are translated to C/C++ at build time and executed
directly — **this is not an emulator**; no instruction is interpreted at runtime.
PS3 firmware APIs are provided by the framework's HLE layer.

Built on [ps3recomp](https://github.com/sp00nznet/ps3recomp).

### Status

| Area | Status |
|---|---|
| Rendering (logos, disclaimers, title, menus) | ✅ correct |
| Opening movie | ✅ plays |
| Menu navigation (new/load, character, mode, course, rival) | ✅ |
| Entering a race, first-person driving | ✅ |
| **Background music** | ✅ |
| **Sound effects (SE) and engine audio** | ✅ **fixed 2026-12-13** |
| Save data read/write | ✅ |
| Known issues | opening movie decodes slower than hardware; slight flicker (single-buffered) |

### Requirements

- **Windows 10 / 11 (x64)** with a **Direct3D 12** capable GPU
- **Your own PS3 disc image** (`.iso`) — **no game data is included in this repository**
- You must **build it yourself** the first time (see below)

### Quick start

```bat
:: 1. Extract the disc image (RPCS3 can only decrypt; 7-Zip cannot open it)
python tools\iso_extract.py "D:\path\to\your.iso" work\game

:: 2. Decrypt EBOOT
rpcs3.exe --decrypt work\game\PS3_GAME\USRDIR\EBOOT.BIN
::    -> EBOOT.elf, place it in work\eboot_jp\

:: 3. Prepare the toolchain (VS 2026 BuildTools + clang-cl required)
call env.cmd

:: 4. Recompile: loader -> lift PPU -> lift SPU -> build
python ps3recomp\tools\ppu_loader.py  work\eboot_jp\EBOOT.elf -o work\out
python ps3recomp\tools\ppu_lifter.py  work\eboot_jp\EBOOT.elf ^
    --functions work\out\EBOOT.functions.json ^
    --hle-stubs work\out\EBOOT.imports.json -o work\recompiled -j 8
python ps3recomp\tools\build_spu_workloads.py --images work\spu\images ^
    --lifted work\spu --out work\spu\spu_workloads.c --constructor
cmake --build port\build_rel -j 8
```

**Timings**: loader ~10 s, PPU lift ~2 min, build ~3 min.

### Run

```bat
play_jp.bat
```

or manually:

```bat
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
port\build_rel\InitialD.exe work\eboot_jp\EBOOT.elf
```

**Keyboard mapping**: arrows = d-pad, `X` = ○, `Z` = ×, `Q`/`W` = L1/R1,
`1`/`2` = L2/**R2 (rev the engine)**, `Enter` = START, `Tab` = SELECT.

### Documentation

- **[docs/PORTING_KNOWLEDGE.md](docs/PORTING_KNOWLEDGE.md)** — a knowledge handbook for porting other PS3 titles
- **[docs/PITFALLS.md](docs/PITFALLS.md)** — a pitfall diary: 33 self-corrections, so you don't repeat them
- [docs/ENGINE_SOUND.md](docs/ENGINE_SOUND.md) — the full audio investigation (13,000+ lines)

### Legal

- This repository contains **only the port's own code and documentation** — **no game data**
  (no ISO, no EBOOT, no models, no audio).
- You must **own the game** to use it.
- Code licensed under **GPLv3**; the game itself is © **SEGA / Kodansha / Shuichi Shigeno**.

### Credits

- [ps3recomp](https://github.com/sp00nznet/ps3recomp) — the static recompilation framework
- [RPCS3](https://github.com/RPCS3/rpcs3) — invaluable reference for HLE semantics
- [recomplauncher](https://recomplauncher.com) — one-click install/launch protocol

---

## 日本語

### これは何か

PS3 用ソフト **頭文字D エクストリームステージ** を **静的リコンパイル** によって
Windows ネイティブで動かすプロジェクトです。
ゲーム本体の PPU / SPU バイナリをビルド時に C/C++ へ変換し、**そのまま実行**します。
**エミュレータではありません** — 実行時に命令の解釈は行いません。
PS3 ファームウェア API はフレームワークの HLE 層が提供します。

[ps3recomp](https://github.com/sp00nznet/ps3recomp) を基盤としています。

### 現状

| 項目 | 状態 |
|---|---|
| 描画（ロゴ・注意書き・タイトル・メニュー） | ✅ 正常 |
| オープニングムービー | ✅ 再生可 |
| メニュー操作（新規作成／ロード・キャラ・モード・コース・ライバル） | ✅ |
| レース開始・一人称視点の走行 | ✅ |
| **BGM** | ✅ |
| **効果音（SE）・エンジン音** | ✅ **2026-12-13 修正** |
| セーブデータ読み書き | ✅ |
| 既知の不具合 | オープニングのデコードが実機より遅い／単一バッファによる軽微なちらつき |

### 動作要件

- **Windows 10 / 11 (x64)**、**Direct3D 12** 対応 GPU
- **ご自身が所有する PS3 ディスクイメージ**（`.iso`）—
  **本リポジトリにゲームデータは一切含まれていません**
- 初回は**ご自身でのビルド**が必要です（下記）

### クイックスタート

```bat
:: 1. ディスクイメージを展開（RPCS3 は復号のみ、7-Zip では開けません）
python tools\iso_extract.py "D:\path\to\your.iso" work\game

:: 2. EBOOT を復号
rpcs3.exe --decrypt work\game\PS3_GAME\USRDIR\EBOOT.BIN
::    -> EBOOT.elf を work\eboot_jp\ に配置

:: 3. ビルド環境の準備（VS 2026 BuildTools + clang-cl が必要）
call env.cmd

:: 4. リコンパイル: loader -> PPU lift -> SPU lift -> ビルド
python ps3recomp\tools\ppu_loader.py  work\eboot_jp\EBOOT.elf -o work\out
python ps3recomp\tools\ppu_lifter.py  work\eboot_jp\EBOOT.elf ^
    --functions work\out\EBOOT.functions.json ^
    --hle-stubs work\out\EBOOT.imports.json -o work\recompiled -j 8
python ps3recomp\tools\build_spu_workloads.py --images work\spu\images ^
    --lifted work\spu --out work\spu\spu_workloads.c --constructor
cmake --build port\build_rel -j 8
```

**所要時間の目安**: loader 約 10 秒、PPU lift 約 2 分、ビルド約 3 分。

### 実行

```bat
play_jp.bat
```

または手動で:

```bat
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
port\build_rel\InitialD.exe work\eboot_jp\EBOOT.elf
```

**キー割り当て（キーボード）**: 矢印キー = 十字キー、`X` = ○、`Z` = ×、
`Q`/`W` = L1/R1、`1`/`2` = L2/**R2（エンジンを吹かす）**、`Enter` = START、`Tab` = SELECT。

### ドキュメント

- **[docs/PORTING_KNOWLEDGE.md](docs/PORTING_KNOWLEDGE.md)** — 他の PS3 タイトル移植のための知識ハンドブック
- **[docs/PITFALLS.md](docs/PITFALLS.md)** — 失敗日記：自己訂正 33 件（同じ轍を踏まないために）
- [docs/ENGINE_SOUND.md](docs/ENGINE_SOUND.md) — 音声調査の全記録（13,000 行以上）

### ライセンス

- 本リポジトリには**移植プロジェクト自体のコードと文書のみ**が含まれ、
  **ゲームデータは一切含まれていません**（ISO・EBOOT・モデル・音声など）。
- ご利用には**ゲーム本体の正規コピー**が必要です。
- コードは **GPLv3**。ゲーム本体の著作権は **SEGA / 講談社 / しげの秀一** に帰属します。

### 謝辞

- [ps3recomp](https://github.com/sp00nznet/ps3recomp) — 静的リコンパイルフレームワーク
- [RPCS3](https://github.com/RPCS3/rpcs3) — HLE セマンティクスの重要な参照元
- [recomplauncher](https://recomplauncher.com) — ワンクリック導入/起動プロトコル
