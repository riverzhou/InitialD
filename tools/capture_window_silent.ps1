# Capture a window WITHOUT touching focus (PrintWindow path).
#   powershell -ExecutionPolicy Bypass -File tools\capture_window_silent.ps1 -Proc InitialD -Out work\shots -Prefix cap
# The normal capture_window.ps1 calls SetForegroundWindow + ShowWindow, which
# steals focus from whatever the user is doing; this variant only reads pixels.
param(
    [string]$Proc = "InitialD",
    [string]$Out = "work\shots",
    [string]$Prefix = "cap"
)
$ErrorActionPreference = "SilentlyContinue"
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W {
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
}
"@
$p = Get-Process $Proc | Select-Object -First 1
if (-not $p) { Write-Host "no $Proc"; exit 1 }
$h = $p.MainWindowHandle
if ($h -eq 0) { Write-Host "no window"; exit 1 }
$r = New-Object W+RECT
[W]::GetWindowRect($h, [ref]$r) | Out-Null
$w = $r.R - $r.L; $hh = $r.B - $r.T
if ($w -le 0 -or $hh -le 0) { Write-Host "bad rect"; exit 1 }
$bmp = New-Object System.Drawing.Bitmap $w, $hh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
$ok = [W]::PrintWindow($h, $hdc, 2)   # 2 = PW_RENDERFULLCONTENT
$g.ReleaseHdc($hdc)
$g.Dispose()
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$path = Join-Path $Out "${Prefix}_000s.png"
$bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
Write-Host "saved $path ($w x $hh) printwindow=$ok"
