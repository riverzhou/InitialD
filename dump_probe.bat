@echo off
rem Engine-sound probe: snapshot guest memory while the car is racing.
rem Cloned from play_jp.bat so the audio path is exactly the one that works.
setlocal
cd /d "%~dp0"
set "GAME_DIR=%~dp0work\game_jp"
set "ELF=%~dp0work\eboot_jp\EBOOT.elf"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "LOG=%~dp0work\dump_probe.log"
set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"
set "PAD_PRESS_FILL=1"
set "AUDIO_WAV=%~dp0work\audio_probe.f32"
set "AUDIO_RATE=1"
set "ID_VM_DUMP_GATE=%~dp0work\vmdumpgate"
set "ID_VM_DUMP_DIR=%~dp0work\vmdump"

if not exist "%~dp0work\vmdump" mkdir "%~dp0work\vmdump"
del /q "%~dp0work\vmdump\*.bin" 2>nul
if exist "%~dp0work\vmdumpgate" del /q "%~dp0work\vmdumpgate"

echo.
echo ============================================================
echo  ENGINE-SOUND PROBE
echo   1. play until you are RACING with the throttle held
echo   2. come back to THIS window and press any key
echo      (a 320 MB guest-memory snapshot is written at that moment)
echo ============================================================
echo.
start /b "" "%EXE%" "%ELF%" > "%LOG%" 2>&1
pause >nul
echo [probe] snapshot 1 ...
echo. > "%~dp0work\vmdumpgate"
timeout /t 12 /nobreak >nul
del /q "%~dp0work\vmdumpgate" 2>nul
echo [probe] snapshot 2 (12 s later) ...
echo. > "%~dp0work\vmdumpgate"
timeout /t 15 /nobreak >nul
del /q "%~dp0work\vmdumpgate" 2>nul
echo [probe] done: work\vmdump\vm_00.bin + vm_01.bin
echo [probe] close the game window, then tell the AI "snapshot done"
pause
endlocal
