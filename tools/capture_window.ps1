# Capture a window by process name (adapted from GT7/tools/capture_window.ps1).
#   powershell -ExecutionPolicy Bypass -File tools\capture_window.ps1 -Proc InitialD -At 8,20 -Out work\shots
param(
    [string]$Proc = "InitialD",
    [int[]]$At = @(8, 20),
    [string]$Out = "work\shots",
    [string]$Prefix = "shot"
)

$ErrorActionPreference = "SilentlyContinue"
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms

Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class Win {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
}
"@

New-Item -ItemType Directory -Force -Path $Out | Out-Null
$start = Get-Date

foreach ($t in $At) {
    $delay = $t - ((Get-Date) - $start).TotalSeconds
    if ($delay -gt 0) { Start-Sleep -Seconds ([int][Math]::Ceiling($delay)) }

    $p = Get-Process $Proc -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $p) { Write-Host "no $Proc at ${t}s"; continue }
    $h = $p.MainWindowHandle
    if ($h -eq 0) { Write-Host "no window at ${t}s"; continue }

    [Win]::ShowWindow($h, 9) | Out-Null
    [Win]::SetForegroundWindow($h) | Out-Null
    Start-Sleep -Milliseconds 400

    $r = New-Object Win+RECT
    [Win]::GetWindowRect($h, [ref]$r) | Out-Null
    $w = $r.Right - $r.Left; $hh = $r.Bottom - $r.Top
    if ($w -le 0 -or $hh -le 0) { Write-Host "bad rect at ${t}s"; continue }

    $bmp = New-Object System.Drawing.Bitmap $w, $hh
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($r.Left, $r.Top, 0, 0, $bmp.Size)
    $file = Join-Path $Out ("{0}_{1:D3}s.png" -f $Prefix, $t)
    $bmp.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
    Write-Host "saved $file ($w x $hh)"
}
