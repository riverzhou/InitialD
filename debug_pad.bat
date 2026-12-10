@echo off
rem ---------------------------------------------------------------------------
rem Debug run: same as play_jp.bat, but logs every pad packet the guest gets
rem ([paddump] = mask + stick, [pad] = mask changes) into work\last_run.log.
rem Reproduce the problem once, then send work\last_run.log.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
set "PAD_DBG=1"
set "PAD_RATE=2"
set "ID_WATCH_INPUT=1"
call play_jp.bat
endlocal
