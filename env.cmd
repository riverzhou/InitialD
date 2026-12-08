@echo off
rem ps3recomp build environment: MSVC 2026 BuildTools + clang-cl + ninja
call "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul 2>&1
if errorlevel 1 echo [env] vcvars64.bat FAILED
set "PATH=%~dp0tools\bin;%PATH%"
