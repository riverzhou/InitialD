@echo off
rem ---------------------------------------------------------------------------
rem Compare the pad feel against RPCS3:
rem   PAD_RAW_AXIS=1       linear stick axis, no deadzone/re-stretch
rem   PAD_DPAD_TO_STICK=0  D-pad buttons only (no mirror onto the left stick)
rem Everything else is the normal JP Release launch.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
set "PAD_RAW_AXIS=1"
set "PAD_DPAD_TO_STICK=0"
call play_jp.bat
endlocal
