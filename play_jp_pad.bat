@echo off
rem ---------------------------------------------------------------------------
rem Diagnostic launcher for the "d-pad does not respond" report.
rem Same as play_jp.bat, plus:
rem   PAD_KB_ALWAYS=1  poll the keyboard even when the console (not the game
rem                    window) owns the foreground -- after launching from a
rem                    .bat, cmd.exe keeps the focus, and the keyboard path
rem                    treats "no window of ours has focus" as "all keys up".
rem   PAD_DBG=1        log the pad word handed to the guest whenever it changes:
rem                    "[pad] t=...ms buttons=0x....  D1=0x.. D2=0x.."
rem                    D1 bit 4/5/6/7 = up/right/down/left (see cellPad.h).
rem Log: work\pad_user.log
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "GAME_DIR=%~dp0work\game_jp"
set "ELF=%~dp0work\eboot_jp\EBOOT.elf"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "LOG=%~dp0work\pad_user.log"

if not exist "%GAME_DIR%\PS3_GAME" (
    echo [play-pad] missing %GAME_DIR%\PS3_GAME
    pause & exit /b 2
)
if not exist "%ELF%" (
    echo [play-pad] missing %ELF%
    pause & exit /b 2
)

set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"
set "PAD_PRESS_FILL=1"
set "PAD_KB_ALWAYS=1"
set "PAD_DBG=1"

echo [play-pad] %EXE%
echo [play-pad] log: %LOG%
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [play-pad] exit %errorlevel%, log: %LOG%
pause
endlocal
