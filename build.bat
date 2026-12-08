@echo off
rem ---------------------------------------------------------------------------
rem 编译（Release）。第一次用请确认 env.cmd 里的 vcvars64 路径对。
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
call env.cmd >nul || (echo [build] env.cmd 失败 & pause & exit /b 1)
echo [build] Release ...
cmake --build port\build_rel -j 8
if errorlevel 1 (echo [build] 失败 & pause & exit /b 1)
echo [build] 完成：port\build_rel\InitialD.exe
pause
endlocal
