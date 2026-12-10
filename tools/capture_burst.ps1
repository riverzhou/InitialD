<#
capture_burst.ps1 -- grab many frames of a window as fast as the OS allows,
without ever taking focus.

Why: PrintWindow(PW_RENDERFULLCONTENT) asks the DWM for the window's composed
surface, so it never raises the window and never touches the game's own
pipeline. It does return a garish green mess for roughly half of the frames on
this D3D12 flip-model window, so the caller must filter (tools/flicker3.py).

Per-frame PowerShell startup costs ~200 ms, far too slow to see a one-frame
event; this script compiles the P/Invoke once and loops in-process.

  powershell -NoProfile -ExecutionPolicy Bypass -File tools\capture_burst.ps1 `
      -Proc InitialD -Count 80 -IntervalMs 15 -Out work\outs\burst3 -Prefix w
#>
param(
    [string]$Proc = 'InitialD',
    [int]$Count = 60,
    [int]$IntervalMs = 15,
    [string]$Out = 'work\outs\burst3',
    [string]$Prefix = 'w'
)
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WB {
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
}
"@
$p = Get-Process $Proc | Select-Object -First 1
if (-not $p) { Write-Output 'no process'; exit 1 }
$h = $p.MainWindowHandle
if ($h -eq 0) { Write-Output 'no window'; exit 1 }

# Prefer the CLIENT rect: the 1280x720 image starts at the client origin, and
# the title bar/border would otherwise shift every measurement down by ~30 px.
$cr = New-Object WB+RECT
[WB]::GetClientRect($h, [ref]$cr) | Out-Null
$pt = New-Object WB+POINT
[WB]::ClientToScreen($h, [ref]$pt) | Out-Null
$w = $cr.R - $cr.L
$ht = $cr.B - $cr.T
if ($w -le 0 -or $ht -le 0) {
    $r = New-Object WB+RECT
    [WB]::GetWindowRect($h, [ref]$r) | Out-Null
    $w = $r.R - $r.L; $ht = $r.B - $r.T
    $pt.X = $r.L; $pt.Y = $r.T
}
if ($w -le 0 -or $ht -le 0) { Write-Output 'bad rect'; exit 1 }
Write-Output ("client {0}x{1} at {2},{3}" -f $w, $ht, $pt.X, $pt.Y)

$dir = Join-Path (Get-Location) $Out
New-Item -ItemType Directory -Force -Path $dir | Out-Null

$bmp = New-Object System.Drawing.Bitmap $w, $ht
$g = [System.Drawing.Graphics]::FromImage($bmp)
$saved = 0
for ($i = 0; $i -lt $Count; $i++) {
    $hdc = $g.GetHdc()
    $ok = [WB]::PrintWindow($h, $hdc, 2)   # PW_RENDERFULLCONTENT
    $g.ReleaseHdc($hdc)
    if ($ok) {
        $null = $g.DrawImage($bmp, 0, 0, $bmp.Width, $bmp.Height)
        $path = Join-Path $dir ("{0}_{1:D5}.png" -f $Prefix, $i)
        $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
        $saved++
    }
    if ($IntervalMs -gt 0) { Start-Sleep -Milliseconds $IntervalMs }
}
$g.Dispose()
$bmp.Dispose()
Write-Output ("saved {0}/{1}" -f $saved, $Count)
