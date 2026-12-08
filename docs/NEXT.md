# NEXT：G1 已完成，下一步是 G2（菜单可交互）

> 2026-12-08：**画面出来了。** cavia 厂标 → 日文字体授权声明 → 「このゲームはフィクションです」
> 依次真实上屏，主面 `0xA50000` `nonblack=920930/921600`。
> 根因是三个叠在一起的 bug，见 `docs/FINDINGS.md` 第四十三 / 四十七轮。

## 现在跑一次就能看到画面

```bat
call env.cmd
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
set ID_LIVE_DRAW=1
set GCM_CTX_PUTGET=1
port\build_rel\InitialD.exe work\eboot\EBOOT.elf
```

取证（不依赖截屏，D3D12 窗口用 PrintWindow 会死锁）：

```bat
set LD_FRAME_DUMP=D:\GitHub\InitialD\work\outs\frames
set LD_FRAME_DUMP_EVERY=300        :: 把"真正上屏"的那一面读回成 PPM
set LD_SURF_DUMP=D:\GitHub\InitialD\work\outs\surf
set LD_SURF_DUMP_FRAME=400         :: 把引擎里每一面的 nonblack 打出来
```

## G2 已达成（FINDINGS 第五十八轮）

标题画面（`頭文字D EXTREME STAGE` / `PRESS START BUTTON`）→ New Game/Load →
YES/NO 确认 → 角色名输入，`PAD_FILE` 注入 START/CROSS/DOWN 能推进流程。

## 下一步优先级

## 当前优先级

### 0. 快照版已做好，等一次肉眼确认（FINDINGS 第六十七轮）

`LD_PRESENT_SNAP=1`（`patches/0015`）：一块常驻 1280×720 快照纹理，
每次 present 先 `backbuffer ← 快照`（上一帧）再 `快照 ← 当前面`。默认关闭。

实测 60 秒：flip 706 次（=60 fps，与基线一致）、间隔主峰 15/16 ms、
frame 3456、0 次 d3d-fail —— **不掉帧、不报错**。

**唯一没被数据回答的问题：菜单白闪消不消失。**
- 消失 → 印证"present 落在清白与画 UI 之间"，设为默认；
- 仍闪 → 白帧来自别处，回去查 FIFO 里 clear/UI 命令与 flip 标记的先后。

测试：`set LD_PRESENT_SNAP=1` 然后 `play.bat`。

## 突破（FINDINGS 第七十八轮）：菜单交互打通了

根因：`cellPadGetInfo` 里 `data->len = 0`（"本包无新数据"）在**注入按键之前**就定了，
于是注入的按键装在一个 `len==0` 的包里，被游戏整包丢弃。
修法：写进 guest 前，若本帧掩码与上次不同且 `len==0`，强制 `len = CELL_PAD_LEN_CHANGE_DEFAULT`。

结果：标题 → 「新規作成／ロード New Game / Load」，`新規作成` 高亮，见
`work/shots/g2_menu_verified.png`。

## 突破 2（FINDINGS 第八十轮）：○ 是決定、✕ 是戻る

菜单提示写着 `○ 決定 / ✕ 戻る`。我从第 68 轮起一直按 CROSS，等于一直在按"返回"。
改用 **CIRCLE(0x2000)** 之后，流程第一次推进：标题 →（START）→ 新規作成／ロード
→（**CIRCLE**）→ **「キャラクター名 Name Entry」**（`work/shots/g3_name_entry.png`）。

## 下一步：角色名输入 → 选车 → 赛道

角色名界面要至少一个字符才能"次へ"。操作序列：
1. 在第一个字符格按 ○ → 打开键盘；
2. 方向键选字母（`0x0010` UP / `0x0040` DOWN / `0x0080` LEFT / `0x0020` RIGHT）+ ○ 确认；
3. 再按 ○"次へ"。

驱动器需要按这个序列操作，而不是无脑按 ○。

## 已确立的事实（不要再推翻）

- **○ 決定 / ✕ 戻る**（本作是日式键位）；
- 标题 → 菜单需要**短按 START**（按住只暂停 attract）；
- 按键要生效，包里的 `len` 必须非零（第七十八轮已修）；
- 分类判据：红条在 `y≈60..100`，R 通道明显高于 G/B 即为菜单；
  角色名界面 `nonblack≈920514`，主菜单 `≈918208`。
