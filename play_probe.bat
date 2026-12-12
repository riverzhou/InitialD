@echo off
rem ---------------------------------------------------------------------------
rem play_probe.bat -- play the JP build with the audio probes on, so the run
rem leaves a log that answers "does the PPU feed the CRI renderer, and does the
rem renderer ever kill itself?".
rem
rem ASCII only on purpose: cmd.exe runs this with the OEM codepage, and a UTF-8
rem file with non-ASCII echo text prints garbage (or breaks the block).
rem
rem What the log records (docs/ENGINE_SOUND.md sections 44-45):
rem   [evt] port_send(port=2 ...)   work items handed to CriSr
rem   [spu-recv] img=1 ...          what CriSr's receive-event got back
rem   [spu-stop] ... code=0x102     MUST stay at 0 (a non-zero count means the
rem                                 renderer killed itself again)
rem   [audio-peak]                  final stereo mix peak, once a second
rem
rem Just play normally: menu -> cursor -> a race, 20+ seconds, then quit.
rem The log is work\race_user.log
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "GAME_DIR=%~dp0work\game_jp"
set "ELF=%~dp0work\eboot_jp\EBOOT.elf"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "LOG=%~dp0work\race_user.log"

if not exist "%GAME_DIR%\PS3_GAME" (
    echo [probe] missing %GAME_DIR%\PS3_GAME -- extract the JP ISO first
    pause & exit /b 2
)
if not exist "%ELF%" (
    echo [probe] missing %ELF%
    pause & exit /b 2
)
if not exist "%EXE%" (
    echo [probe] not built yet -- run build.bat
    pause & exit /b 2
)

set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"
set "PAD_PRESS_FILL=1"

rem --- probes ---------------------------------------------------------------
set "SPU_RECV_LOG=1"
set "SPU_STOP_DUMP=1"
set "SPU_STOP_CODE=0x102"
set "AUDIO_PEAK=1"
set "SPU_LS_DUMP=%~dp0work\lsuser\ls"
set "SPU_LS_DUMP_GATE="
if not exist "%~dp0work\lsuser" mkdir "%~dp0work\lsuser"

echo [probe] %EXE%
echo [probe] log: %LOG%
echo [probe] play normally: menu, move the cursor, then a race for 20+ s
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [probe] exit %errorlevel%
pause
endlocal
