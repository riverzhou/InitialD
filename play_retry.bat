@echo off
chcp 936 >nul
rem 启动重试：这个移植的启动有约一半概率卡在「影片打开但零字节读取」的死锁上，
rem 重试一次通常就能过。本脚本检测到没有进展就杀掉重来，最多 6 次。
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "ELF=%~dp0work\eboot\EBOOT.elf"
set "LOG=%~dp0work\last_run.log"
set "PS3_VFS_ROOT=%~dp0work\game"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"

set /a tries=1
:launch
echo [retry] 第 %tries% 次启动...
taskkill /IM InitialD.exe /F >nul 2>&1
ping -n 2 127.0.0.1 >nul
del /q "%LOG%" 2>nul
start /b "" "%EXE%" "%ELF%" > "%LOG%" 2>&1
ping -n 26 127.0.0.1 >nul

rem 进展判定：日志里最后一次 total= 是否大于 3000000（死锁时恒为 2695242）
powershell -NoProfile -Command "$l = Get-Content -ErrorAction SilentlyContinue '%LOG%' | Select-String -Pattern 'total=([0-9]+)' | Select-Object -Last 1; if ($l) { $l.Matches[0].Groups[1].Value } else { '0' }" > "%~dp0work\_prog.txt" 2>nul
set "T=0"
set /p T=<"%~dp0work\_prog.txt"
echo [retry] 进展 total=%T%
if %T% GTR 3000000 goto ok

taskkill /IM InitialD.exe /F >nul 2>&1
set /a tries+=1
if %tries% LEQ 6 goto launch
echo [retry] 6 次都没过，先退出了。可以再双击一次，或者看 work\last_run.log。
pause
exit /b 1

:ok
echo [retry] 启动成功（第 %tries% 次），游戏窗口应该已经在动画了。
exit /b 0
