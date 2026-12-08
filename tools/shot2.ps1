# Grab the window rect of a process from the desktop (works with D3D windows
# where PrintWindow deadlocks).  -Proc InitialD -Out work\shots -Tag name
param([string]$Proc="InitialD", [string]$Out="work\shots", [string]$Tag="shot")
$ErrorActionPreference="SilentlyContinue"
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W2 {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left,Top,Right,Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr SetActiveWindow(IntPtr h);
}
"@
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$p = Get-Process $Proc -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p) { Write-Host "no $Proc"; exit 1 }
$h = $p.MainWindowHandle
if ($h -eq 0) { Write-Host "no window"; exit 1 }
[W2]::ShowWindow($h,9) | Out-Null
# HWND_TOPMOST(-1) then back to NOTOPMOST(-2): only a topmost flip reliably wins
# focus against a browser, and a failed SetForegroundWindow silently captured
# whatever window was on top instead of the game.
[W2]::SetWindowPos($h,[IntPtr](-1),0,0,0,0,0x0001 -bor 0x0002) | Out-Null
[W2]::BringWindowToTop($h) | Out-Null
[W2]::SetForegroundWindow($h) | Out-Null
[W2]::SetActiveWindow($h) | Out-Null
Start-Sleep -Milliseconds 900
[W2]::SetWindowPos($h,[IntPtr](-2),0,0,0,0,0x0001 -bor 0x0002) | Out-Null
Start-Sleep -Milliseconds 300
$r = New-Object W2+RECT
[W2]::GetWindowRect($h,[ref]$r) | Out-Null
$w = $r.Right-$r.Left; $hh = $r.Bottom-$r.Top
if ($w -le 0 -or $hh -le 0) { Write-Host "bad rect"; exit 1 }
$bmp = New-Object System.Drawing.Bitmap $w,$hh
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($r.Left,$r.Top,0,0,$bmp.Size)
$path = Join-Path $Out ("{0}.png" -f $Tag)
$bmp.Save($path,[System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
Write-Host "saved $path ($w x $hh)"
