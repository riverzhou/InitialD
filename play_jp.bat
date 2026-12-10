@echo off
rem ---------------------------------------------------------------------------
rem Initial D EXTREME STAGE (JP, BLJM60055) -- launch the JP disc build.
rem ASCII only on purpose: the older play.bat is GBK-encoded and points at the
rem Asian release (work\game, work\eboot). This one uses the JP extract.
rem   work\game_jp      ISO root of the JP disc
rem   work\eboot_jp     EBOOT.elf of the JP disc
rem   port\build_rel    Release build (build.bat)
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

set "GAME_DIR=%~dp0work\game_jp"
set "ELF=%~dp0work\eboot_jp\EBOOT.elf"
set "EXE=%~dp0port\build_rel\InitialD.exe"
set "LOG=%~dp0work\last_run.log"

if not exist "%GAME_DIR%\PS3_GAME" (
    echo [play-jp] missing %GAME_DIR%\PS3_GAME -- extract the JP ISO first
    pause & exit /b 2
)
if not exist "%ELF%" (
    echo [play-jp] missing %ELF%
    pause & exit /b 2
)
if not exist "%EXE%" (
    echo [play-jp] not built yet -- run build.bat
    pause & exit /b 2
)

set "PS3_VFS_ROOT=%GAME_DIR%"
set "GCM_CTX_PUTGET=1"
set "ID_LIVE_DRAW=1"

rem --- audio diagnostics (uncomment what you need) ----------------------------
rem AUDIO_WAV writes the final stereo mix as raw f32le 48 kHz, two channels:
rem   ffmpeg -f f32le -ar 48000 -ac 2 -i work\audio.f32 work\audio.wav
rem set "AUDIO_WAV=%~dp0work\audio.f32"
rem AUDIO_GAIN scales the whole mix (1.0 = unchanged) before the soft limiter.
rem set "AUDIO_GAIN=0.6"
rem AUDIO_LFE=1 folds the LFE channel back into the stereo downmix (off by
rem default, matching the Dolby downmix RPCS3 uses).
rem set "AUDIO_LFE=1"
rem AUDIO_RATE=1 prints blocks/s, silent %, and ring holes once per 5 s.
rem set "AUDIO_RATE=1"
rem AUDIO_PEAK=1 prints the mixed block peak and the port ring map.
rem set "AUDIO_PEAK=1"

echo [play-jp] %EXE%
echo [play-jp] VFS=%PS3_VFS_ROOT%
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [play-jp] exit %errorlevel%, log: %LOG%
pause
endlocal
