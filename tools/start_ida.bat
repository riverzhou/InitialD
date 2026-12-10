@echo off
setlocal
set "ROOT=%~dp0.."
set "IDA=C:\Program Files\IDA Professional 9.4\ida.exe"
start "" "%IDA%" -S"%ROOT%\tools\start_ida_mcp.py" "%ROOT%\work\eboot_jp\EBOOT.elf"
