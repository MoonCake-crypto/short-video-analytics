# 生成多尺寸传统 BMP-格式 ICO（electron-builder / NSIS 都认）
# 用法: powershell -File make_icon.ps1 <src_png> <out_ico>
param(
  [string]$Src = "$PSScriptRoot\..\icon-512.png",
  [string]$Out = "$PSScriptRoot\build\icon.ico"
)
Add-Type -AssemblyName System.Drawing

$srcImg = [System.Drawing.Image]::FromFile($Src)
$sizes = @(16, 24, 32, 48, 64, 128, 256)
$dirEntry = New-Object System.Collections.Generic.List[byte]
$imageData = New-Object System.Collections.Generic.List[byte]
$offset = 6 + 16 * $sizes.Count

foreach ($s in $sizes) {
  $bmp = New-Object System.Drawing.Bitmap($s, $s, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
  $g.DrawImage($srcImg, 0, 0, $s, $s)
  $g.Dispose()

  $ms = New-Object System.IO.MemoryStream
  $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
  $pngBytes = $ms.ToArray()
  $ms.Dispose()
  $bmp.Dispose()

  # 目录项：宽/高(0=256)/色数0/保留0/平面1/位深32/大小/偏移
  $w = if ($s -ge 256) { 0 } else { $s }
  $dirEntry.Add([byte]$w); $dirEntry.Add([byte]$w)          # width, height
  $dirEntry.Add(0); $dirEntry.Add(0)                        # colors, reserved
  $dirEntry.AddRange([BitConverter]::GetBytes([uint16]1))   # planes
  $dirEntry.AddRange([BitConverter]::GetBytes([uint16]32))  # bitcount
  $dirEntry.AddRange([BitConverter]::GetBytes([uint32]$pngBytes.Length))
  $dirEntry.AddRange([BitConverter]::GetBytes([uint32]$offset))
  $imageData.AddRange($pngBytes)
  $offset += $pngBytes.Length
}

# 合成 ICO
$ico = New-Object System.Collections.Generic.List[byte]
$ico.AddRange([BitConverter]::GetBytes([uint16]0))  # reserved
$ico.AddRange([BitConverter]::GetBytes([uint16]1))  # type: icon
$ico.AddRange([BitConverter]::GetBytes([uint16]$sizes.Count))
$ico.AddRange($dirEntry)
$ico.AddRange($imageData)

[System.IO.File]::WriteAllBytes($Out, $ico.ToArray())
$srcImg.Dispose()
$len = (Get-Item $Out).Length
Write-Output "OK: $Out ($len bytes, $($sizes.Count) sizes)"