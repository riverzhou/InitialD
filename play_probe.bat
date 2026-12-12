@echo off
rem ---------------------------------------------------------------------------
rem play_probe.bat -- play the JP build WITH the audio probes on, so the run
rem leaves a log that answers "does the PPU feed the CRI renderer during a
rem race?".
rem
rem What is measured (docs/ENGINE_SOUND.md section 44):
rem   [evt] port_send(port=2 ...)   work items handed to CriSr. 0 or 2 = starved,
rem                                hundreds per second = fed normally.
rem   [spu-recv] img=1 ...          what CriSr's receive-event got back.
rem   [audio-peak]                  the final stereo mix peak, once a second.
rem   [spu-stop] ... code=0x102     must stay at 0; a non-zero count means the
rem                                renderer killed itself again.
rem
rem Just play normally: menu, cursor, then a race. The log is work\race_user.log
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0.."

set "GAME_DIR=%~dp0..\work\game_jp"
set "ELF=%~dp0..\work\eboot_jp\EBOOT.elf"
set "EXE=%~dp0..\port\build_rel\InitialD.exe"
set "LOG=%~dp0..\work\race_user.log"

set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"
set "PAD_PRESS_FILL=1"

rem --- the probes ------------------------------------------------------------
set "SPU_RECV_LOG=1"
set "SPU_STOP_DUMP=1"
set "SPU_STOP_CODE=0x102"
set "SPU_LS_DUMP=D:\GitHub\InitialD\work\lsuser\ls"
set "AUDIO_PEAK=1"

if not exist "%~dp0..\work\lsuser" mkdir "%~dp0..\work\lsuser"

echo [probe] %EXE%
echo [probe] log: %LOG%
echo [probe] 请照常玩: 菜单 -> 光标 -> 进一场比赛, 跑 20 秒以上再退出
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [probe] exit %errorlevel%
pause
endlocal
