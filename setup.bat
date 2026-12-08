@echo off
rem ---------------------------------------------------------------------------
rem recomplauncher 的 prepare 步骤 / 也可以单独跑。
rem 协议（见 schema）：打印 "progress <0-1> <text>"，失败时最后一行打印原因并返回非 0。
rem 参数 %1 可选：安装目录（默认就是本仓库根）。
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
set "ROOT=%~1"
if "%ROOT%"=="" set "ROOT=%~dp0"

echo progress 0.05 checking the toolkit
call env.cmd >nul || (echo [setup] env.cmd failed - vcvars64 path wrong & exit /b 1)

if not exist "work\game\PS3_GAME" (
    echo progress 0.20 unpacking the disc image
    rem recomplauncher 已经把 ISO 解到 game\ ；单独跑时才需要 tools\iso_extract.py
    echo [setup] work\game\PS3_GAME is missing: unpack the ISO with tools\iso_extract.py
    exit /b 1
)

if not exist "work\eboot\EBOOT.elf" (
    echo [setup] work\eboot\EBOOT.elf is missing: rpcs3.exe --decrypt
    exit /b 1
)

if not exist "work\recompiled" (
    echo progress 0.35 lifting PPU code
    python ps3recomp\tools\ppu_loader.py work\eboot\EBOOT.elf -o work\out || exit /b 1
    python ps3recomp\tools\ppu_lifter.py work\eboot\EBOOT.elf --functions work\out\EBOOT.functions.json --hle-stubs work\out\EBOOT.imports.json -o work\recompiled -j 8 || exit /b 1
)

echo progress 0.70 building the Release port
cmake --build port\build_rel -j 8 || (echo [setup] cmake build failed & exit /b 1)

echo progress 1.0 done
exit /b 0
