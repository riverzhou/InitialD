@echo off
rem ---------------------------------------------------------------------------
rem  Initial D EXTREME STAGE -- launcher
rem
rem  Picks the first game tree that exists, in this order:
rem
rem      %1                    explicit directory (if you pass one)
rem      work\game_jp          Japanese release (BLJM60055)
rem      work\game             Asian release    (BLAS50053)
rem
rem  Layout each tree must have:
rem
rem      <tree>\PS3_GAME\...            extracted ISO root
rem      <tree>\..\eboot_jp\EBOOT.elf   decrypted EBOOT (see below)
rem
rem  Produce them with:
rem
rem      python tools\iso_extract.py "D:\path\to\your.iso" work\game_jp
rem      rpcs3.exe --decrypt work\game_jp\PS3_GAME\USRDIR\EBOOT.BIN
rem      (the decrypted file is an ELF -- move it to work\eboot_jp\EBOOT.elf)
rem
rem  Then run this script. Logs go to work\last_run.log.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "EXE=%~dp0port\build_rel\InitialD.exe"
set "LOG=%~dp0work\last_run.log"

if not exist "%EXE%" (
    echo [play] missing port\build_rel\InitialD.exe
    echo        build it first: call env.cmd ^&^& build.bat
    pause & exit /b 2
)

rem --- choose the game tree ---------------------------------------------------
set "GAME_DIR="
set "ELF="

if not "%~1"=="" (
    if exist "%~1\PS3_GAME" set "GAME_DIR=%~1"
)
if not defined GAME_DIR if exist "%~dp0work\game_jp\PS3_GAME" set "GAME_DIR=%~dp0work\game_jp"
if not defined GAME_DIR if exist "%~dp0work\game\PS3_GAME"    set "GAME_DIR=%~dp0work\game"

if not defined GAME_DIR (
    echo [play] no extracted disc found.
    echo        expected work\game_jp\PS3_GAME  ^(JP^)  or  work\game\PS3_GAME  ^(Asian^)
    echo        extract your own image first:
    echo            python tools\iso_extract.py "D:\path\to\your.iso" work\game_jp
    pause & exit /b 2
)

rem --- the decrypted EBOOT sits next to the tree that matched -----------------
if exist "%~dp0work\eboot_jp\EBOOT.elf" set "ELF=%~dp0work\eboot_jp\EBOOT.elf"
if not defined ELF if exist "%~dp0work\eboot\EBOOT.elf" set "ELF=%~dp0work\eboot\EBOOT.elf"

if not defined ELF (
    echo [play] no decrypted EBOOT found.
    echo        expected work\eboot_jp\EBOOT.elf  or  work\eboot\EBOOT.elf
    echo        decrypt your own copy:
    echo            rpcs3.exe --decrypt "%GAME_DIR%\PS3_GAME\USRDIR\EBOOT.BIN"
    pause & exit /b 2
)

rem --- run --------------------------------------------------------------------
rem The game-specific HLE workarounds (SE mailbox/stop-event suppression,
rem GCM_CTX_PUTGET) are defaults baked into InitialD.exe now, so nothing
rem title-specific has to be set here. Only the VFS root and the live-draw
rem switch remain, because they depend on where *your* data lives.
set "PS3_VFS_ROOT=%GAME_DIR%"
set "ID_LIVE_DRAW=1"

echo [play] game  = %GAME_DIR%
echo [play] eboot = %ELF%
echo [play] log   = %LOG%
echo.

"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [play] exited -- see %LOG%
pause
