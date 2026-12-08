@echo off
chcp 936 >nul
rem ---------------------------------------------------------------------------
rem 一键诊断：跑一次，把关键探针都打开，日志写到 work\diag.log
rem 跑法：双击，然后像平时一样玩（走到角色名界面、随便按几下键），玩完关窗口。
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
set "EXE=%~dp0portuild_rel\InitialD.exe"
set "ELF=%~dp0work\eboot\EBOOT.elf"
set "LOG=%~dp0work\diag.log"
set "PS3_VFS_ROOT=%~dp0work\game"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"
rem --- 诊断探针 ---
set "AUDIO_PEAK=1"       & rem 音频环形缓冲逐块有无数据的位图
set "PAD_DBG=1"          & rem guest 实际收到的按键掩码
set "PS3_HLE_TOP=20"     & rem 每 20 秒打印 HLE 调用排行
set "ID_FLASHCOUNT=1"    & rem 上屏面「清了没画」与最后写入类型
set "LD_FRAME_DUMP=%~dp0work\outsrames"
set "LD_FRAME_DUMP_EVERY=180"
echo [diag] 日志: %LOG%
echo [diag] 玩到角色名界面，随便按几下键，然后关窗口。
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [diag] 结束，退出码 %errorlevel%
pause
endlocal
