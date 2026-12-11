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
set "MCP=C:\Program Files\WindowsApps\Microsoft.WinDbg_1.2610.1001.0_x64__8wekyb3d8bbwe\DbgX.Mcp.dll"
start "" "%LOCALAPPDATA%\Microsoft\WindowsApps\WinDbgX.exe" -c ".load \"%MCP%\"; g" "%ROOT%\port\build_rel\InitialD.exe" "%ROOT%\work\eboot_jp\EBOOT.elf"
