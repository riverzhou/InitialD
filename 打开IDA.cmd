@echo off
rem Open the decrypted EBOOT in IDA Professional (64-bit auto-detected loader).
rem Then: Edit > Plugins > MCP (Ctrl+Alt+M)  ->  http://127.0.0.1:13337/mcp
setlocal
set "IDA=C:\Program Files\IDA Professional 9.4\ida.exe"
set "ELF=%~dp0work\eboot\EBOOT.elf"
if not exist "%ELF%" (
    echo [x] %ELF% not found - decrypt EBOOT.BIN first ^(see tools\README.md^)
    exit /b 1
)
start "" "%IDA%" "%ELF%"
