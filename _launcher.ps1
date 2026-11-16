param([switch]$NoBrowser)

# ============================================================
# 数据分析平台 · 启动器 (v2.0)
# 设计原则：
#   1. 端口固定 8765，绝不自动切换 —— localStorage 按 origin 隔离，
#      换端口等于换一个空数据库，数据会"看起来丢了"。
#   2. 失败必须可见 —— 任何异常都用弹窗说明原因，不允许白页。
#   3. 路径全部运行时解析（$PSScriptRoot），整目录可任意搬移。
# ============================================================

$ErrorActionPreference = 'Continue'
$Port = 8765
$Root = $PSScriptRoot
$ServerPath = Join-Path $Root '_proxy_server.ps1'
$PageUrl = "http://localhost:$Port/"
$HealthUrl = "http://127.0.0.1:$Port/api/health"
$LogPath = Join-Path $Root '_proxy_server.log'
$LauncherLog = Join-Path $Root '_launcher.log'

$script:Stage = 'init'

function Write-LauncherLog($level, $msg) {
  try {
    $line = "[{0}] {1,-5} [{2}] {3}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $level, $script:Stage, $msg
    [System.IO.File]::AppendAllText($LauncherLog, $line + "`r`n", [Text.Encoding]::UTF8)
  } catch { }
}

function Show-Message($text, $title, $icon) {
  Write-Host $text
  Write-LauncherLog 'ERROR' ($text -replace "`r?`n", ' | ')
  try {
    Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
    $i = [System.Windows.Forms.MessageBoxIcon]::Error
    if ($icon -eq 'warn') { $i = [System.Windows.Forms.MessageBoxIcon]::Warning }
    elseif ($icon -eq 'info') { $i = [System.Windows.Forms.MessageBoxIcon]::Information }
    [void][System.Windows.Forms.MessageBox]::Show($text, $title, [System.Windows.Forms.MessageBoxButtons]::OK, $i)
  } catch { }
}

function Get-Health {
  param([int]$TimeoutMs = 2500)
  try {
    $req = [System.Net.HttpWebRequest][System.Net.WebRequest]::Create($HealthUrl)
    $req.Timeout = $TimeoutMs
    $req.Proxy = $null          # localhost 不走系统代理
    $req.KeepAlive = $false
    $resp = $req.GetResponse()
    $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
    $body = $sr.ReadToEnd()
    $sr.Close(); $resp.Close()
    if ($body -match '"server"\s*:\s*"proxy"') { return $body }
    return $null
  } catch { return $null }
}

# ROOT-01：与 _proxy_server.ps1 里的 Get-RootId 必须算出同一个值。
# 用来判断"8765 上的服务到底是不是由当前目录启动的"。
function Get-RootId {
  param([string]$Path)
  try {
    $norm = [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/').ToLowerInvariant()
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($norm))
    $sha.Dispose()
    return ([BitConverter]::ToString($hash) -replace '-', '').Substring(0, 16).ToLowerInvariant()
  } catch { return '' }
}

function Test-PortOpen {
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
    if (-not $iar.AsyncWaitHandle.WaitOne(600)) { return $false }
    $client.EndConnect($iar)
    return $true
  } catch { return $false } finally { $client.Close() }
}

function Get-LogTail($path, $lines) {
  try {
    if (-not (Test-Path $path)) { return '(无日志文件)' }
    $all = Get-Content $path -Encoding UTF8 -ErrorAction Stop
    if (-not $all) { return '(日志为空)' }
    $n = [Math]::Min($lines, @($all).Count)
    return (@($all)[- $n .. -1]) -join "`r`n"
  } catch { return '(读取日志失败)' }
}

function Get-ServerProcesses {
  try {
    return @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction Stop |
      Where-Object { $_.CommandLine -like '*_proxy_server.ps1*' })
  } catch { return @() }
}

function Stop-ServerProcesses {
  $procs = Get-ServerProcesses
  if ($procs.Count -eq 0) { return 0 }
  foreach ($p in $procs) {
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop } catch { }
  }
  # 等端口释放（http.sys 注销请求队列需要一点时间）
  for ($i = 0; $i -lt 40; $i++) {
    if (-not (Test-PortOpen)) { break }
    Start-Sleep -Milliseconds 250
  }
  return $procs.Count
}

function Open-Page {
  if ($NoBrowser) { return }
  try { Start-Process $PageUrl } catch {
    Show-Message "浏览器启动失败。`n`n请手动在浏览器打开：$PageUrl" '数据分析平台' 'warn'
  }
}

# ---------------- 0. 环境自检 ----------------
$script:Stage = 'precheck'
Write-LauncherLog 'INFO' "启动器开始，Root=$Root"

# 0.1 文件完整性
foreach ($f in @('analytics-platform.html', '_proxy_server.ps1')) {
  $p = Join-Path $Root $f
  if (-not (Test-Path $p)) {
    Show-Message ("缺少必需文件：$f`n`n当前目录：`n$Root`n`n请确认压缩包已完整解压，且启动器与这些文件在同一目录。") '数据分析平台 · 启动失败' 'error'
    exit 1
  }
}

# 0.2 解除"来自网络"标记（微信/QQ 传输的压缩包解压后会被 MOTW 拦截）
$blocked = 0
foreach ($f in @('analytics-platform.html', '_proxy_server.ps1', '_launcher.ps1', '启动数据分析平台.bat')) {
  $p = Join-Path $Root $f
  try {
    $zone = Get-Content -Path $p -Stream 'Zone.Identifier' -ErrorAction SilentlyContinue
    if ($zone) { Unblock-File -Path $p -ErrorAction SilentlyContinue; $blocked++ }
  } catch { }
}
if ($blocked -gt 0) { Write-LauncherLog 'INFO' "已解除 $blocked 个文件的网络来源标记" }

# 0.3 执行策略（GPO 锁定时 -ExecutionPolicy Bypass 会被忽略）
$script:Stage = 'policy'
try {
  $policyList = Get-ExecutionPolicy -List -ErrorAction Stop
  $mp = $policyList | Where-Object { $_.Scope -eq 'MachinePolicy' }
  if ($mp -and $mp.ExecutionPolicy -in @('Restricted', 'AllSigned')) {
    Write-LauncherLog 'WARN' "组策略限制执行策略为 $($mp.ExecutionPolicy)"
  }
} catch { }

# ---------------- 1. 已有服务在跑？ ----------------
$script:Stage = 'probe'
$health = Get-Health
if ($health) {
  $runningVer = ''
  if ($health -match '"version"\s*:\s*"([^"]+)"') { $runningVer = $matches[1] }
  $localVer = ''
  try {
    # 只认 `$script:version = 'x.y.z'` 这一种写法，且版本号必须以数字开头。
    # 旧模式 "version = '([0-9.]+)'" 会被注释里的 version = '...' 命中
    # （"..." 全是点，正好落在 [0-9.]+ 里），解析出 "..." → 误判版本不一致 →
    # 把正常运行的服务当旧进程杀掉。教训：抓版本号必须限定前缀和数字。
    $m = Select-String -Path $ServerPath -Pattern "^\s*\`$script:version\s*=\s*'([0-9]+(\.[0-9]+)*)'" -ErrorAction Stop | Select-Object -First 1
    if ($m) { $localVer = $m.Matches[0].Groups[1].Value }
  } catch { }

  # ROOT-01：端口上应答的，可能根本不是"当前这个目录"起的服务。
  # 旧版只比版本号，于是文件夹被搬走/删掉后残留的进程会被判定为"已在运行"：
  # 它握着的 $root 已经不存在，静态文件全 404，页面就停在「找不到此 localhost 页」。
  $runningRoot = ''
  if ($health -match '"rootId"\s*:\s*"([^"]*)"') { $runningRoot = $matches[1] }
  $localRoot = Get-RootId $Root
  $rootStale = $false
  if ($localRoot) {
    if (-not $runningRoot) { $rootStale = $true }        # 老服务没有该字段
    elseif ($runningRoot -ne $localRoot) { $rootStale = $true }
  }
  $verStale = $false
  if ($localVer -and $runningVer -and $runningVer -ne $localVer) { $verStale = $true }

  if ($rootStale -or $verStale) {
    if ($rootStale) {
      Write-LauncherLog 'WARN' "8765 上的服务不是由当前目录启动（rootId $runningRoot ≠ $localRoot）"
      $why = ("端口 8765 被另一个目录启动的服务占用着。`n`n" +
        "运行中：v$runningVer（rootId $runningRoot）`n" +
        "当前目录：v$localVer（rootId $localRoot）`n`n" +
        "最常见的原因：平台文件夹被移动或删除，旧进程仍驻留内存，`n" +
        "它握着的还是早已不存在的路径 —— 于是每个页面都 404，`n" +
        "而启动器看到端口有响应就以为'服务已在运行'。`n`n" +
        "需要结束该进程，并从当前目录重新启动吗？`n`n" +
        "选择「否」将直接打开页面（大概率是 404）。")
      $title = '数据分析平台 · 目录不一致'
    } else {
      Write-LauncherLog 'WARN' "版本不一致：运行中 v$runningVer，磁盘 v$localVer"
      $why = ("检测到旧版本服务仍在运行（运行中 v$runningVer，磁盘代码 v$localVer）。`n`n" +
        "PowerShell 脚本启动时读入内存，改文件不会自动生效。`n" +
        "需要结束旧进程并重启吗？`n`n" +
        "选择「否」将直接打开页面（继续使用旧逻辑）。")
      $title = '数据分析平台 · 版本不一致'
    }
    Add-Type -AssemblyName System.Windows.Forms -ErrorAction SilentlyContinue
    $ans = [System.Windows.Forms.MessageBox]::Show(
      $why, $title,
      [System.Windows.Forms.MessageBoxButtons]::YesNo,
      [System.Windows.Forms.MessageBoxIcon]::Warning)
    if ($ans -ne [System.Windows.Forms.DialogResult]::Yes) {
      Open-Page
      exit 0
    }
    $script:Stage = 'kill-old'
    $killed = Stop-ServerProcesses
    Write-LauncherLog 'INFO' "已结束 $killed 个旧进程"
    if (Test-PortOpen) {
      Show-Message "旧服务已结束，但端口 $Port 仍被占用，无法重新启动。`n`n请重启电脑后重试。" '数据分析平台 · 启动失败' 'error'
      exit 1
    }
  } else {
    Write-LauncherLog 'INFO' "服务已在运行 v$runningVer（同目录），直接打开页面"
    Open-Page
    exit 0
  }
}

# ---------------- 2. 端口占用检测（固定端口，不自动切换）----------------
$script:Stage = 'port'
if (Test-PortOpen) {
  $detail = ''
  try {
    $conns = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop)
    foreach ($c in $conns) {
      $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)" -ErrorAction SilentlyContinue
      if ($proc) { $detail += "  PID $($c.OwningProcess)  $($proc.Name)\r\n" }
    }
  } catch { }
  if (-not $detail) {
    try {
      $ns = (netstat -ano | Select-String ":$Port\s" | Select-Object -First 4) -join "`r`n"
      if ($ns) { $detail = $ns }
    } catch { }
  }
  Show-Message ("端口 $Port 已被其他程序占用，平台无法启动。`n`n占用情况：`n$detail`n备注：端口固定为 $Port 是刻意设计 —— 换端口会让浏览器换一个存储空间，原有数据会「看起来消失」。`n`n处理办法：关闭占用该端口的程序后重试。") '数据分析平台 · 端口被占用' 'error'
  exit 1
}

# ---------------- 3. 单实例保护 ----------------
$script:Stage = 'mutex'
$createdNew = $false
try {
  $mutex = New-Object System.Threading.Mutex($true, 'Local\AnalyticsPlatformLauncher_8765', [ref]$createdNew)
} catch { $createdNew = $true }
if (-not $createdNew) {
  # 另一个启动器正在启动服务，等它把服务拉起来
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 700
    if (Get-Health) { Open-Page; exit 0 }
  }
  Show-Message "另一个启动流程正在进行中，但 20 秒内服务未就绪。`n`n请稍等片刻后重新双击启动。`n`n日志：$LauncherLog" '数据分析平台 · 启动失败' 'warn'
  exit 1
}

# ---------------- 4. 启动服务 ----------------
$script:Stage = 'spawn'
$logSizeBefore = 0
if (Test-Path $LogPath) { $logSizeBefore = (Get-Item $LogPath).Length }

try {
  $argList = "-NoProfile -ExecutionPolicy Bypass -File `"$ServerPath`" -Port $Port"
  Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -WindowStyle Hidden -WorkingDirectory $Root
  Write-LauncherLog 'INFO' '已派生子进程启动服务'
} catch {
  Show-Message ("无法启动 PowerShell 服务进程。`n`n原因：$($_.Exception.Message)`n`n如果是公司电脑，可能是安全策略禁止运行脚本，请联系 IT 放行：`n`"powershell.exe -ExecutionPolicy Bypass`"") '数据分析平台 · 启动失败' 'error'
  exit 1
}

# ---------------- 5. 等待就绪（最多 20 秒）----------------
$script:Stage = 'wait'
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 500
  if (Get-Health 1200) { $ok = $true; break }
}

if (-not $ok) {
  $script:Stage = 'fail'
  $tail = Get-LogTail $LogPath 15
  $logGrew = $false
  if (Test-Path $LogPath) { $logGrew = ((Get-Item $LogPath).Length -ne $logSizeBefore) }
  $hint = ''
  if (-not $logGrew) {
    $hint = "服务进程似乎根本没有启动（日志未产生任何新内容）。`n常见原因：`n  1. 公司/学校电脑的组策略禁止运行 PowerShell 脚本`n  2. 杀毒软件拦截了「隐藏窗口 + 监听端口」的行为`n  3. 文件仍带「来自网络」标记（请对压缩包右键属性 → 勾选「解除锁定」后重新解压）"
  } else {
    $hint = "服务已启动但健康检查未通过，通常是端口注册失败或启动即崩溃。"
  }
  Show-Message ("服务在 20 秒内未就绪。`n`n$hint`n`n—— 服务日志尾部 ——`n$tail`n`n完整日志：$LogPath`n启动日志：$LauncherLog") '数据分析平台 · 启动失败' 'error'
  exit 1
}

# ---------------- 6. 打开页面 ----------------
$script:Stage = 'open'
$ver = ''
$h = Get-Health
if ($h -and $h -match '"version"\s*:\s*"([^"]+)"') { $ver = $matches[1] }
if ($NoBrowser) {
  Write-LauncherLog 'INFO' "服务就绪 v$ver（-NoBrowser，未打开页面）"
} else {
  Write-LauncherLog 'INFO' "服务就绪 v$ver，打开 $PageUrl"
}
Open-Page
exit 0
