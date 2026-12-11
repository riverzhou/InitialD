@echo off
setlocal
set "ROOT=%~dp0.."
set PS3_VFS_ROOT=%ROOT%\work\game_jp
set GCM_CTX_PUTGET=1
set ID_LIVE_DRAW=1
set ID_SKIP_MOVIE=1
set ID_SKIP_OPENING=1
set PAD_PRESS_FILL=1
set PAD_FILE=%ROOT%\work\pad.txt
start "" "%LOCALAPPDATA%\Microsoft\WindowsApps\WinDbgX.exe" -c "bp /w \"poi(@rcx+0x18)==0x100D2644\" InitialD+0x3BE3F60; g" "%ROOT%\port\build_rel\InitialD.exe" "%ROOT%\work\eboot_jp\EBOOT.elf"
