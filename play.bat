@echo off
rem 文件是 GBK 编码：先切到 936，否则中文会乱码
chcp 936 >nul
rem ---------------------------------------------------------------------------
rem Initial D EXTREME STAGE (BLAS50053) -- 双击即玩
rem
rem 这是"今天就能用"的启动器。不依赖任何外部 launcher。
rem 前提：work\game 已经解包好（tools\iso_extract.py），port\build_rel 已经编译过。
rem 出了问题先看 work\last_run.log。
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "GAME_DIR=%~dp0work\game"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "ELF=%~dp0work\eboot\EBOOT.elf"
set "LOG=%~dp0work\last_run.log"

if not exist "%GAME_DIR%\PS3_GAME" (
    echo [play] 找不到解包后的游戏：%GAME_DIR%\PS3_GAME
    echo [play] 先跑一次： python tools\iso_extract.py "E:\PS3\头文字D 极限舞台[日文].iso" work\game
    pause & exit /b 2
)
if not exist "%ELF%" (
    echo [play] 找不到 %ELF%  ^(rpcs3 --decrypt 产出^)
    pause & exit /b 2
)
if not exist "%EXE%" (
    echo [play] 还没编译。先跑： build.bat
    pause & exit /b 2
)

rem --- 运行配置 ---------------------------------------------------------------
rem GCM_CTX_PUTGET=1 : 从 title 自己的 CellGcmContextData 发布 put（ps3recomp 补丁 0006）
rem ID_LIVE_DRAW=1   : 用 live draw 引擎渲染（G1 依赖它）
set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"

rem 想试别的开关，取消注释：
rem set "ID_WATCHDOG=15"        :: 每 15 秒 dump 所有 guest 线程
rem set "PAD_DBG=1"             :: 打印 guest 实际收到的按键掩码
rem set "LD_FRAME_DUMP=%~dp0work\outs\frames"   :: 把上屏面回读成 PPM
rem set "D3D12_VSYNC=0"        :: 关垂直同步（默认是开）
rem set "LD_PRESENT_SNAP=1"    :: 上屏延迟一帧（菜单白闪的候选修法，60fps 不损失）

echo [play] %EXE%
echo [play] VFS=%PS3_VFS_ROOT%
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [play] 退出码 %errorlevel%，日志：%LOG%
pause
endlocal
