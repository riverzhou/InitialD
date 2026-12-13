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
rem The accelerator is the ANALOG right trigger (R2 pressure word, pad byte 19).
rem The runtime only fills the pressure words when PAD_PRESS_FILL is set, so
rem without this the car never leaves the start line (measured: p19=0 while the
rem digital R2 bit was held).  See docs/FINDINGS.md round 228.
set "PAD_PRESS_FILL=1"
rem SPU float mode (SPU_FLOAT_RZ) is deliberately NOT enabled here.
rem It is the correct hardware semantics (round-toward-zero + flush-to-zero)
rem and it changes the ADX2 decoder's output bytes, but it does NOT produce
rem SE, and it measured ~34 fps against ~43 fps without it -- a 20% loss for
rem no audible gain.  Re-enable only while actively testing that hypothesis.

rem --- audio diagnostics ------------------------------------------------------
rem On by default so one run leaves evidence: work\audio_user.f32 is the final
rem stereo mix (raw f32le 48 kHz x2). AUDIO_RATE prints blocks/s + silent% +
rem ring holes every 5 s; AUDIO_PEAK prints the mixed peak and the port ring map.
rem Set AUDIO_DIAG=0 to turn all of it off.
rem OFF by default: writing 10 KB per 5.33 ms block through stdio is enough to
rem make the mix thread miss its deadline on a busy disk, which sounds like
rem crackle. AUDIO_DIAG=1 turns the dumps on when evidence is what you want.
if "%AUDIO_DIAG%"=="1" (
    set "AUDIO_WAV=%~dp0work\audio_user.f32"
    set "AUDIO_RAW=%~dp0work\audio_user_raw.f32"
    set "AUDIO_RATE=1"
)
rem AUDIO_GAIN scales the whole mix (1.0 = unchanged) before the soft limiter.
rem set "AUDIO_GAIN=0.8"
rem AUDIO_LFE=1 folds the LFE channel back into the stereo downmix (off by
rem default, matching the Dolby downmix RPCS3 uses).
rem set "AUDIO_LFE=1"

echo [play-jp] %EXE%
echo [play-jp] VFS=%PS3_VFS_ROOT%
"%EXE%" "%ELF%" > "%LOG%" 2>&1
echo [play-jp] exit %errorlevel%, log: %LOG%
pause
endlocal
