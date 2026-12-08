# Local Proxy Server - Hot Topics Scraping + AI API Proxy + Auto Scheduler
# Port: 8765 (default)  Root: script directory
# Start: powershell -ExecutionPolicy Bypass -File "_proxy_server.ps1"
#        powershell -ExecutionPolicy Bypass -File "_proxy_server.ps1" -Port 8766 -AllowFileOrigin
# Stop: Ctrl+C
#
# Security hardening (v1.2):
#   - CORS 白名单不再默认包含 Origin:null（file:// 需显式 -AllowFileOrigin）
#   - /api/scrape?url= 与 custom-fetch 任务做 SSRF 校验（禁内网/环回/链路本地/非 http(s)）
#   - 所有 POST 请求体上限 1MB；Host 头校验；静态文件路径规范化校验
#   - 调度器改为主循环轮询（修复 Register-ObjectEvent 独立 runspace 看不到自定义函数的问题）
#   - Get-Html 使用 HttpWebRequest：超时/释放/响应大小上限
#
# v1.3 (2026-10-14): 修复"AI助手/热点抓取完全不可用"
#   - CORS 放开为【任意 localhost/127.0.0.1 端口】的 Origin（正则匹配）。
#     旧实现只放行 localhost:8765，页面若从 Live Server(:5500)/预览端口等其它本地
#     端口打开会被 CORS 拦截，健康检查失败导致两个模块整体不可用。
#     'null'(file://) 仍需 -AllowFileOrigin 显式放开。
#   - 失效数据源替换：财联社接口 404 停用 -> 新浪 7x24 快讯 JSON(source 键 cls 保持不变，
#     前端存量定时任务无需迁移)；36氪 /feed 已被反爬页替代 -> IT之家 RSS(source 键 kr36 不变)
#   - Get-Html 不再强制 Proxy=$null，使用系统代理设置（兼容需要代理的网络环境）
# v1.7 (2026-10-23): 按代码审查报告修 41 项
#   - SEC-01 本机接口令牌：除 /api/health 外所有 /api/* 校验 X-API-Token，令牌只发给同源页面
#   - SEC-02/03 静态路径尾分隔符比较、拦 `_` 开头内部文件与 .dat；请求体上限改成边读边计数（chunked 不可绕）
#   - BE-01 定时抓取移入后台 runspace，抓取期间 /api/health 仍可毫秒级响应
#   - BE-02 /api/schedule-config 结构校验（收到 {} 不再静默清空任务）
#   - BE-03 密钥库用 File.Replace 真正原子替换　BE-04 lastRun 脏数据不再每 30 秒刷日志
#   - BE-05 默认抓取源补 cls　BE-06 静态路由做 URL 解码（中文文件名不再 404）
#
# v1.6 (2026-10-23): API Key 不再明文存浏览器
#   - 新增 _ai_key.dat：DPAPI(CurrentUser) 加密的密钥库，绑当前 Windows 用户 + 本机
#   - 新增 GET/POST /api/ai-key：只回"是否已配置"，永不回传密钥内容
#   - /api/ai 未携带 apiKey 时自动取密钥库里的 Key（前端不再持有明文密钥）
#   - 请求里带 apiKey 时优先用请求里的，支撑"仅本次会话使用、不落盘"模式
param(
  [int]$Port = 8765,
  [switch]$AllowFileOrigin
)

$root = $PSScriptRoot
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://localhost:$Port/")
# 同时监听 127.0.0.1（某些环境下 localhost 解析为 IPv6 ::1 会连不上）
try { $listener.Prefixes.Add("http://127.0.0.1:$Port/") } catch { Write-Host "[WARN] 127.0.0.1 前缀注册失败，仅监听 localhost" -ForegroundColor Yellow }
$listener.Start()
Write-Host "Proxy server started: http://localhost:$Port" -ForegroundColor Green
Write-Host "Press Ctrl+C to stop" -ForegroundColor DarkGray

# News sources（2026-10 更新：财联社旧接口 404 停用 -> 新浪 7x24 快讯；
# 36氪 /feed 已返回反爬页 -> IT之家 RSS。source 键名保持不变以兼容存量定时任务）
$script:sources = @{
  cls       = "https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=30&zhibo_id=152&tag_id=0&dire=f&dpc=1&type=0"
  eastmoney = "https://finance.eastmoney.com/a/cgnjj.html"
  sina      = "https://finance.sina.com.cn/"
  kr36      = "https://www.ithome.com/rss/"
}

# Scheduler paths
$script:scheduleConfigPath = Join-Path $root '_schedule_config.json'
$script:scheduleResultsPath = Join-Path $root '_schedule_results.json'
# 热点条目缓存：定时任务抓到的正文条目落这里，页面启动时从这里合入
$script:hotCachePath = Join-Path $root '_hot_cache.json'
$script:hotCachePerSource = 80
# 关键词搜索内存缓存：key = 'sort|keyword'，值 @{ at; items }，TTL 见 Handle-HotSearch
$script:searchCache = @{}
# AI 密钥库（v1.6）：DPAPI 加密后的二进制文件，绑当前 Windows 用户 + 本机
$script:aiKeyPath = Join-Path $root '_ai_key.dat'
$script:aiKeyEntropy = 'analytics-platform-ai-key-v1'
# GitHub 同步凭据（v1.9.1）：同样 DPAPI 加密，前端不再明文持久化 token
$script:ghTokenPath = Join-Path $root '_gh_token.dat'
$script:ghTokenEntropy = 'analytics-platform-gh-token-v1'
# 竞品监测快照（v1.9 · B站 UP 主粉丝/获赞/投稿历史，供趋势图；只落本目录）
$script:competitorSnapshotsPath = Join-Path $root '_competitor_snapshots.json'

# ============ 实例身份（v1.7.1 · ROOT-01） ============
# 只按端口探活是不够的：进程的 $root 在启动瞬间就固定了，用户把整个文件夹
# 搬走/删掉之后，进程仍在 8765 上应答，但所有静态文件都 404 —— 页面表现为
# Edge 的「找不到此 localhost 页 / HTTP ERROR 404」，而启动器的 health 探测
# 却认为「服务已在运行」，于是只开一个 404 页面，永远修不好。
# 这里对外暴露一个由绝对路径派生的短哈希（不泄露真实路径），启动器拿它和
# 自己的 $PSScriptRoot 比对，就能识别"端口上跑的不是这个目录的服务"。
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

$script:rootId = Get-RootId $root
# 单一版本来源：改版本只改下面这一行。
# 启动器会从本文件里抓 `$script:version` 的赋值行来读磁盘版本，因此这一行
# 必须保持「$script:version = 'x.y.z'」的写法。**也别在别处（含注释）写
# 「version 等号 单引号版本号」这种片段** —— 曾因为注释里写了三个点，被宽松
# 正则抓成版本号 "..."，启动器判定版本不一致，把正在正常运行的服务杀掉了。
$script:version = '1.9.6'

# ============ 日志（v1.5 · D2） ============
# 故障零痕迹是旧版最致命的问题之一：进程被客户端断开搞崩后完全无据可查。
$script:logPath = Join-Path $root '_proxy_server.log'
$script:logMaxBytes = 1MB

function Write-Log {
  param([string]$Level = 'INFO', [string]$Message)
  $line = '{0} [{1}] {2}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss.fff'), $Level, $Message
  try {
    if ((Test-Path $script:logPath) -and (Get-Item $script:logPath).Length -gt $script:logMaxBytes) {
      $bak = "$($script:logPath).1"
      if (Test-Path $bak) { Remove-Item $bak -Force -ErrorAction SilentlyContinue }
      Move-Item $script:logPath $bak -Force -ErrorAction SilentlyContinue
    }
    Add-Content -Path $script:logPath -Value $line -Encoding UTF8 -ErrorAction Stop
  } catch { }
  switch ($Level) {
    'ERROR' { Write-Host $line -ForegroundColor Red }
    'WARN'  { Write-Host $line -ForegroundColor Yellow }
    default { Write-Host $line -ForegroundColor DarkGray }
  }
}

# 原子写：先写 .tmp 再替换，避免写入被中断后配置文件整体损坏（D3）
# 显式不写 BOM：[Text.Encoding]::UTF8 在 .NET Framework 下会带 BOM，
# 生成的文件用非 PowerShell 工具（python / jq）读会直接解析失败。
$script:utf8NoBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
function Save-JsonAtomic {
  param([string]$Path, $Data)
  $tmp = "$Path.tmp"
  try {
    $json = $Data | ConvertTo-Json -Depth 12
    [System.IO.File]::WriteAllText($tmp, $json, $script:utf8NoBom)
    if (Test-Path $Path) {
      try { [System.IO.File]::Replace($tmp, $Path, $null) }
      catch { Move-Item $tmp $Path -Force }
    } else {
      Move-Item $tmp $Path -Force
    }
    return $true
  } catch {
    Write-Log 'ERROR' "写入失败 $Path : $($_.Exception.Message)"
    try { if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue } } catch { }
    return $false
  }
}

# ============ 本地备份（v1.8.1 · 业务数据落磁盘，不做云） ============
# 前端业务数据在浏览器 localStorage，换电脑/清缓存即丢。这里把 buildState 的
# 全量 JSON 落到本机磁盘 _local_backup/ 目录，保留最近 N 份，供一键恢复。
$script:localBackupDir = Join-Path $root '_local_backup'
$script:localBackupKeep = 20

function Save-LocalBackup($json) {
  try {
    if (-not (Test-Path $script:localBackupDir)) {
      [System.IO.Directory]::CreateDirectory($script:localBackupDir) | Out-Null
    }
    $ts = Get-Date -Format 'yyyyMMdd-HHmmss'
    $path = Join-Path $script:localBackupDir ("backup-$ts.json")
    [System.IO.File]::WriteAllText($path, $json, $script:utf8NoBom)
    # 只保留最近 N 份
    $files = @(Get-ChildItem -Path $script:localBackupDir -Filter 'backup-*.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
    if ($files.Count -gt $script:localBackupKeep) {
      $files | Select-Object -Skip $script:localBackupKeep | ForEach-Object { Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue }
    }
    return $true
  } catch {
    Write-Log 'ERROR' "本地备份写入失败: $($_.Exception.Message)"
    return $false
  }
}

function Get-LatestLocalBackup {
  if (-not (Test-Path $script:localBackupDir)) { return $null }
  $f = @(Get-ChildItem -Path $script:localBackupDir -Filter 'backup-*.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1)
  if ($f.Count -eq 0) { return $null }
  return @{ time = $f[0].LastWriteTime; content = [System.IO.File]::ReadAllText($f[0].FullName, $script:utf8NoBom) }
}

# Scheduler state
$script:scheduleRunning = $false
$script:schedulerLastCheck = Get-Date
$script:startTime = Get-Date
$script:SCHED_INTERVAL_SEC = 30
$script:lastScrapeError = $null

# SEC-01：每次启动生成一个新的接口令牌（不落盘、不进日志）
$script:apiToken = [guid]::NewGuid().ToString('N')

# 本机来源才可调用本地 API：放行任意 localhost / 127.0.0.1 端口的 http(s) Origin
# （页面从 Live Server/预览端口等本地端口打开时也能正常调用）。
# file:// 页面的 Origin 是字符串 "null"，与任意 sandbox iframe 相同，默认拒绝；
# 确需 file:// 打开页面并调用 API 时，用 -AllowFileOrigin 显式放开。
$script:localOriginPattern = '^https?://(localhost|127\.0\.0\.1)(:\d+)?$'
$script:allowNullOrigin = [bool]$AllowFileOrigin
if ($AllowFileOrigin) {
  Write-Host "[WARN] AllowFileOrigin 已开启：任何 file:// 页面与 sandbox iframe 均可调用本 API" -ForegroundColor Yellow
}

# ============ Security Helpers ============

function Test-HostAllowed($ctx) {
  $h = $ctx.Request.UserHostName
  if (-not $h) { return $false }
  return ($h -eq "localhost:$Port" -or $h -eq "127.0.0.1:$Port" -or $h -eq 'localhost' -or $h -eq '127.0.0.1')
}

# SSRF 防护：仅允许公网 http/https 目标
function Test-UrlAllowed($url) {
  $u = $null
  if (-not [System.Uri]::TryCreate([string]$url, [System.UriKind]::Absolute, [ref]$u)) { return $false }
  if ($u.Scheme -ne 'http' -and $u.Scheme -ne 'https') { return $false }
  if ($u.IsLoopback -or $u.IsLinkLocal -or $u.IsSiteLocal) { return $false }
  # 解析 DNS 后二次校验，防 DNS rebinding / 域名解析到内网
  try {
    $ips = [System.Net.Dns]::GetHostAddresses($u.Host)
    foreach ($ip in $ips) {
      if ([System.Net.IPAddress]::IsLoopback($ip)) { return $false }
      if ($ip.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) {
        $b = $ip.GetAddressBytes()
        if ($b[0] -eq 10) { return $false }
        if ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) { return $false }
        if ($b[0] -eq 192 -and $b[1] -eq 168) { return $false }
        if ($b[0] -eq 169 -and $b[1] -eq 254) { return $false }
        if ($b[0] -eq 127) { return $false }
        if ($b[0] -eq 0) { return $false }
      }
    }
  } catch { return $false }
  return $true
}

function Set-Cors($ctx, $resp) {
  $origin = $ctx.Request.Headers['Origin']
  $allowed = $false
  if ($origin) {
    if ($origin -match $script:localOriginPattern) { $allowed = $true }
    elseif ($script:allowNullOrigin -and $origin -eq 'null') { $allowed = $true }
    # v1.9.2：允许 B站 官方域名的控制台脚本推送数据到本机（仅导入端点用得上）
    elseif ($origin -match '^https://([a-z0-9-]+\.)?bilibili\.com$') { $allowed = $true }
    # v2.6.3：抖音 / 小红书 的浏览器脚本同样要把帖子数据推回本机。
    # 道理和 B站 一样（Cookie 是 HttpOnly，只能让浏览器自己发请求），
    # 但 v2.6.2 只放行了 bilibili.com —— 小红书/抖音 页面 fetch 到
    # 127.0.0.1:8765 会被 CORS 拦掉，控制台表现为「无法连接本地平台」，
    # 于是永远只能走手动 JSON 兜底。
    elseif ($origin -match '^https://([a-z0-9-]+\.)?(xiaohongshu\.com|rednote\.com|douyin\.com|iesdouyin\.com)$') { $allowed = $true }
  }
  if ($allowed) {
    $resp.Headers['Access-Control-Allow-Origin'] = $origin
    $resp.Headers['Vary'] = 'Origin'
  }
  $resp.Headers['Access-Control-Allow-Methods'] = 'GET, POST, DELETE, OPTIONS'
  $resp.Headers['Access-Control-Allow-Headers'] = 'Content-Type, X-API-Token, X-Pair-Code'
  # Chrome 96+ 的 Private Network Access：public 源（帖子页）访问 127.0.0.1 时
  # 预检会带 Access-Control-Request-Private-Network: true，响应必须明确许可。
  # 不补这一行，在开了 PNA/LNA 检查的 Chrome 上会被拦成 CORS 失败。
  if ($allowed -and [string]$ctx.Request.Headers['Access-Control-Request-Private-Network'] -eq 'true') {
    $resp.Headers['Access-Control-Allow-Private-Network'] = 'true'
  }
}

# ============ SEC-01：本机接口令牌 ============
# 问题：任意 localhost 端口的页面（任何本地开发服务、任何能被注入的本地页面）
# 都能直接调 /api/ai 花掉你的模型额度、调 /api/ai-key 读密钥状态。
# 做法：启动时生成一个只在本进程内存里的随机令牌，
#   · GET /api/token 只对「同源」请求发放（跨源页面拿不到响应体，CORS 会拦）
#   · 其余 /api/* 一律校验 X-API-Token（/api/health 例外，供启动器探活）
function Test-ApiToken($ctx) {
  if ($ctx.Request.Url.AbsolutePath -eq '/api/health') { return $true }
  # v1.9.2：B站控制台脚本推送端点用配对码鉴权（跨源页面拿不到 X-API-Token）
  # v2.6.2：抖音 / 小红书浏览器脚本推送同样用配对码（跨源页面拿不到令牌）
  if ($ctx.Request.Url.AbsolutePath -eq '/api/bili/import' -or
      $ctx.Request.Url.AbsolutePath -eq '/api/social/import' -or
      $ctx.Request.Url.AbsolutePath -eq '/api/social/account-import') {
    # v2.6.4：账号主页脚本推送「昵称/粉丝数/简介」，同样走配对码
    return (Test-PairCode $ctx)
  }
  $got = [string]$ctx.Request.Headers['X-API-Token']
  if (-not $got) { return $false }
  # 定长比较，避免逐字节比较带来的时序差异
  if ($got.Length -ne $script:apiToken.Length) { return $false }
  return [string]::Equals($got, $script:apiToken, [System.StringComparison]::Ordinal)
}

# ============ v1.9.2：浏览器脚本推送用的配对码 ============
# 场景：SESSDATA 是 HttpOnly，外部程序读不到；只能让浏览器自己发请求。
# 跨源页面拿不到 X-API-Token，所以用一个短配对码：前端页面生成并显示，
# 用户粘贴到 B站 控制台脚本里。码用后即焚，且 10 分钟过期。
$script:pairCode = ''
$script:pairCodeAt = $null
$script:pairCodeTtlMin = 10

function New-PairCode {
  # 6 位数字，避免混淆字母；用加密安全随机
  $bytes = New-Object byte[] 4
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $num = [Math]::Abs([BitConverter]::ToInt32($bytes, 0)) % 1000000
  $script:pairCode = $num.ToString('D6')
  $script:pairCodeAt = Get-Date
  return $script:pairCode
}

function Test-PairCode($ctx) {
  $given = [string]$ctx.Request.Headers['X-Pair-Code']
  if (-not $given) {
    # 兼容请求体里带 code
    try {
      $q = Get-QueryParamUtf8 $ctx 'code'
      if ($q) { $given = $q }
    } catch { }
  }
  if (-not $given) { return $false }
  if (-not $script:pairCode) { return $false }
  # 过期检查
  if ($script:pairCodeAt) {
    $age = ((Get-Date) - $script:pairCodeAt).TotalMinutes
    if ($age -gt $script:pairCodeTtlMin) {
      $script:pairCode = ''
      return $false
    }
  }
  if ($given.Length -ne $script:pairCode.Length) { return $false }
  return [string]::Equals($given, $script:pairCode, [System.StringComparison]::Ordinal)
}

# 只有「页面自己就是 8765 提供的」这种同源请求才配拿到令牌
function Test-SameOrigin($ctx) {
  $origin = [string]$ctx.Request.Headers['Origin']
  if (-not $origin) { return $true }   # curl / 启动器探活：浏览器页面一定会带 Origin
  foreach ($o in @("http://localhost:$Port", "http://127.0.0.1:$Port")) {
    if ([string]::Equals($origin, $o, [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
  }
  return $false
}

function Get-MimeType($ext) {
  switch ($ext.ToLower()) {
    '.html' { 'text/html; charset=utf-8' }
    '.js'   { 'application/javascript; charset=utf-8' }
    '.css'  { 'text/css; charset=utf-8' }
    '.json' { 'application/json; charset=utf-8' }
    '.webmanifest' { 'application/manifest+json; charset=utf-8' }
    '.png'  { 'image/png' }
    '.jpg'  { 'image/jpeg' }
    '.svg'  { 'image/svg+xml' }
    default { 'application/octet-stream' }
  }
}

function Send-Json($ctx, $obj) {
  $json = $obj | ConvertTo-Json -Depth 10 -Compress
  $bytes = [Text.Encoding]::UTF8.GetBytes($json)
  $r = $ctx.Response
  $r.ContentType = 'application/json; charset=utf-8'
  Set-Cors $ctx $r
  $r.ContentLength64 = $bytes.Length
  $r.OutputStream.Write($bytes, 0, $bytes.Length)
  $r.OutputStream.Close()
}

function Send-Error($ctx, $status, $message) {
  $r = $ctx.Response
  $r.StatusCode = $status
  Send-Json $ctx @{ ok = $false; error = $message }
}

# 读取请求体（带大小上限；超限返回 $null）
function Read-RequestBody($ctx, $maxBytes) {
  # SEC-03：ContentLength64 为 -1 表示 chunked（长度未知）。旧实现只判断了这一个头，
  # chunked 请求直接绕过上限，可以把任意大小的内容灌进内存。改为边读边计数，超限即停。
  if ($ctx.Request.ContentLength64 -gt $maxBytes) { return $null }
  $buf = New-Object byte[] 8192
  $ms = New-Object System.IO.MemoryStream
  $total = 0
  try {
    $stream = $ctx.Request.InputStream
    while ($true) {
      $read = $stream.Read($buf, 0, $buf.Length)
      if ($read -le 0) { break }
      $total += $read
      if ($total -gt $maxBytes) { return $null }
      $ms.Write($buf, 0, $read)
    }
    return [Text.Encoding]::UTF8.GetString($ms.ToArray())
  } catch {
    return $null
  } finally {
    $ms.Dispose()
  }
}

# ============ AI 密钥库（v1.6 · DPAPI） ============
# 密钥不再由浏览器明文保管：前端把 Key 交给本机服务，服务用 Windows DPAPI
# （DataProtectionScope=CurrentUser）加密后写入 _ai_key.dat。
# 该密文绑定【当前 Windows 用户 + 本机】，拷到别的机器/别的账户解不开。
# 对外接口只返回"有没有配"，永远不回传密钥本身。

function Get-AiKeyEntropy {
  return [Text.Encoding]::UTF8.GetBytes($script:aiKeyEntropy)
}

function Read-AiKeyStore {
  $empty = @{ deepseek = ''; doubao = ''; doubaoModel = ''; updatedAt = '' }
  if (-not (Test-Path $script:aiKeyPath)) { return $empty }
  try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $blob = [System.IO.File]::ReadAllBytes($script:aiKeyPath)
    if ($blob.Length -eq 0) { return $empty }
    $plain = [System.Security.Cryptography.ProtectedData]::Unprotect(
      $blob, (Get-AiKeyEntropy), [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
    $json = [Text.Encoding]::UTF8.GetString($plain)
    $obj = $json | ConvertFrom-Json
    return @{
      deepseek    = [string]$obj.deepseek
      doubao      = [string]$obj.doubao
      doubaoModel = [string]$obj.doubaoModel
      updatedAt   = [string]$obj.updatedAt
    }
  } catch {
    # 换了 Windows 用户 / 文件损坏 / 非 DPAPI 文件：按"没有密钥"处理，并留痕
    Write-Log 'WARN' "密钥库读取失败（将按未配置处理）: $($_.Exception.Message)"
    return $empty
  }
}

function Write-AiKeyStore($store) {
  try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $payload = @{
      deepseek    = [string]$store.deepseek
      doubao      = [string]$store.doubao
      doubaoModel = [string]$store.doubaoModel
      updatedAt   = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    } | ConvertTo-Json -Compress
    $plain = [Text.Encoding]::UTF8.GetBytes($payload)
    $blob = [System.Security.Cryptography.ProtectedData]::Protect(
      $plain, (Get-AiKeyEntropy), [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
    # 原子写（BE-03）：旧实现是「先删旧文件、再 Move 临时文件」，
    # 删完到 Move 成功之间有个窗口，此刻断电/异常就是密钥全丢。
    # File.Replace 是真正的原子替换；备份文件传 $null，不额外留档。
    $tmp = "$($script:aiKeyPath).tmp"
    [System.IO.File]::WriteAllBytes($tmp, $blob)
    if (Test-Path $script:aiKeyPath) {
      try {
        [System.IO.File]::Replace($tmp, $script:aiKeyPath, $null)
      } catch {
        # 某些文件系统（如个别网络盘）不支持 Replace，退化为 Move -Force
        Move-Item -LiteralPath $tmp -Destination $script:aiKeyPath -Force
      }
    } else {
      Move-Item -LiteralPath $tmp -Destination $script:aiKeyPath -Force
    }
    return $true
  } catch {
    Write-Log 'ERROR' "密钥库写入失败: $($_.Exception.Message)"
    return $false
  }
}

function Get-AiKeyStatus {
  $s = Read-AiKeyStore
  return @{
    ok          = $true
    # 只暴露"是否已配置"，不暴露内容；前端据此渲染状态灯
    saved       = @{
      deepseek = [bool]($s.deepseek -ne '')
      doubao   = [bool]($s.doubao -ne '')
    }
    doubaoModel = [string]$s.doubaoModel
    updatedAt   = [string]$s.updatedAt
    storage     = 'dpapi-current-user'
    file        = '_ai_key.dat'
  }
}

# ============ GitHub 同步凭据（v1.9.1 · DPAPI） ============
# 与 AI Key 同一套思路：token 交给本机服务用 DPAPI 加密后写 _gh_token.dat，
# 浏览器不再把明文 token 持久化到 localStorage（消除「XSS 直接读 localStorage 拿 token」）。
# GET /api/gh-token 默认只回「是否已配置 + repo/branch/path」；带 reveal=1 且通过令牌校验才回 token 本身。
function Get-GhTokenEntropy {
  return [Text.Encoding]::UTF8.GetBytes($script:ghTokenEntropy)
}

function Read-GhTokenStore {
  $empty = @{ token = ''; repo = ''; branch = 'main'; path = 'data/backup.json'; updatedAt = '' }
  if (-not (Test-Path $script:ghTokenPath)) { return $empty }
  try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $blob = [System.IO.File]::ReadAllBytes($script:ghTokenPath)
    if ($blob.Length -eq 0) { return $empty }
    $plain = [System.Security.Cryptography.ProtectedData]::Unprotect(
      $blob, (Get-GhTokenEntropy), [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
    $obj = ([Text.Encoding]::UTF8.GetString($plain)) | ConvertFrom-Json
    return @{
      token     = [string]$obj.token
      repo      = [string]$obj.repo
      branch    = if ($obj.branch) { [string]$obj.branch } else { 'main' }
      path      = if ($obj.path) { [string]$obj.path } else { 'data/backup.json' }
      updatedAt = [string]$obj.updatedAt
    }
  } catch {
    Write-Log 'WARN' "GitHub 凭据读取失败（将按未配置处理）: $($_.Exception.Message)"
    return $empty
  }
}

function Write-GhTokenStore($token, $repo, $branch, $filePath) {
  try {
    Add-Type -AssemblyName System.Security -ErrorAction Stop
    $payload = @{
      token     = [string]$token
      repo      = [string]$repo
      branch    = if ($branch) { [string]$branch } else { 'main' }
      path      = if ($filePath) { [string]$filePath } else { 'data/backup.json' }
      updatedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    } | ConvertTo-Json -Compress
    $plain = [Text.Encoding]::UTF8.GetBytes($payload)
    $blob = [System.Security.Cryptography.ProtectedData]::Protect(
      $plain, (Get-GhTokenEntropy), [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
    $tmp = "$($script:ghTokenPath).tmp"
    [System.IO.File]::WriteAllBytes($tmp, $blob)
    if (Test-Path $script:ghTokenPath) {
      try { [System.IO.File]::Replace($tmp, $script:ghTokenPath, $null) }
      catch { Move-Item -LiteralPath $tmp -Destination $script:ghTokenPath -Force }
    } else {
      Move-Item -LiteralPath $tmp -Destination $script:ghTokenPath -Force
    }
    return $true
  } catch {
    Write-Log 'ERROR' "GitHub 凭据写入失败: $($_.Exception.Message)"
    return $false
  }
}

# ============ Scheduler Functions ============

function Load-ScheduleConfig() {
  if (Test-Path $script:scheduleConfigPath) {
    try {
      $json = [System.IO.File]::ReadAllText($script:scheduleConfigPath, [Text.Encoding]::UTF8)
      return $json | ConvertFrom-Json
    } catch { return @{ tasks = @() } }
  }
  return @{ tasks = @() }
}

function Save-ScheduleConfig($config) {
  return (Save-JsonAtomic $script:scheduleConfigPath $config)
}

# BE-02：结构校验。合法形状只有一种：{ tasks: [ ... ] }（tasks 允许为 null=清空，
# 每个元素必须是带 name 或 id 的对象）。其它形状一律拒绝，不落盘。
function Test-ScheduleConfigShape($config) {
  if ($null -eq $config) { return $false }
  if ($config -isnot [System.Management.Automation.PSCustomObject]) { return $false }
  $prop = $config.PSObject.Properties['tasks']
  if ($null -eq $prop) { return $false }
  if ($null -eq $prop.Value) { return $true }
  foreach ($t in @($prop.Value)) {
    if ($null -eq $t) { return $false }
    if ($t -isnot [System.Management.Automation.PSCustomObject]) { return $false }
    if (-not $t.PSObject.Properties['name'] -and -not $t.PSObject.Properties['id']) { return $false }
  }
  return $true
}

function Load-ScheduleResults() {
  if (Test-Path $script:scheduleResultsPath) {
    try {
      $json = [System.IO.File]::ReadAllText($script:scheduleResultsPath, [Text.Encoding]::UTF8)
      return $json | ConvertFrom-Json
    } catch { return @{ results = @(); log = @() } }
  }
  return @{ results = @(); log = @() }
}

function Save-ScheduleResults($results) {
  return (Save-JsonAtomic $script:scheduleResultsPath $results)
}

function Add-ScheduleLog($level, $message) {
  $results = Load-ScheduleResults
  $entry = @{
    time = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    level = $level
    message = $message
  }
  $results.log = @($entry) + @($results.log | Select-Object -First 49)
  Save-ScheduleResults $results | Out-Null
}

# ============ 热点条目缓存 ============
# 旧实现把抓取结果写成 @{ eastmoney = @{ count = 30 } }，正文条目直接丢弃；
# 页面只认 localStorage，于是「定时任务跑了 90 条，页面依然是空的」。
# 这里单独落一份条目缓存，定时任务与手动抓取共用同一份数据。
# 结构：{ updatedAt, sources: [ { key, scrapeDate, fetchedAt, count, items:[...] } ] }
# scrapeDate 是**抓取日期**（YYYY-MM-DD），页面用它判定「今日是否已刷新」，
# 与卡片上的稿件发布时间（time，HH:mm）不是一个口径，不能互相替代。

function Load-HotCache() {
  if (Test-Path $script:hotCachePath) {
    try {
      $json = [System.IO.File]::ReadAllText($script:hotCachePath, [Text.Encoding]::UTF8)
      $obj = $json | ConvertFrom-Json
      if ($obj -and $obj.sources) { return $obj }
    } catch {
      Write-Log 'WARN' "热点缓存读取失败，按空缓存处理: $($_.Exception.Message)"
    }
  }
  return @{ updatedAt = ''; sources = @() }
}

# 按源整体替换（该源本次列表即权威快照），与其他源互不影响
function Update-HotCacheEntry($srcKey, $items) {
  if (-not $srcKey) { return $false }
  $list = @($items)
  if ($list.Count -eq 0) { return $false }
  $trimmed = @($list | Select-Object -First $script:hotCachePerSource)
  $now = Get-Date
  $cache = Load-HotCache
  $keep = @()
  foreach ($s in @($cache.sources)) {
    if ($s -and [string]$s.key -ne [string]$srcKey) { $keep += $s }
  }
  $entry = @{
    key        = [string]$srcKey
    scrapeDate = $now.ToString('yyyy-MM-dd')
    fetchedAt  = $now.ToString('yyyy-MM-dd HH:mm:ss')
    count      = $trimmed.Count
    items      = $trimmed
  }
  $new = @{
    updatedAt = $now.ToString('yyyy-MM-dd HH:mm:ss')
    sources   = @($keep + $entry)
  }
  return (Save-JsonAtomic $script:hotCachePath $new)
}

function Get-TaskNextRun($task) {
  # 无 schedule 配置的任务直接跳过（返回 $null）
  if (-not $task.schedule -or -not $task.schedule.freq) { return $null }
  $now = Get-Date
  if ($task.schedule.freq -eq 'interval') {
    $mins = [int]$task.schedule.minutes
    if ($mins -lt 1) { $mins = 5 }
    if ($task.lastRun) {
      # InvariantCulture：避免非 en-US 区域设置下解析失败
      # BE-04：lastRun 是脏数据时 ParseExact 会抛异常，而调用方每 30 秒重试一次，
      # 于是日志被同一条 WARN 刷满并触发轮转。这里自己吞掉并按"从未执行过"处理。
      $last = [DateTime]::MinValue
      $parsed = [DateTime]::TryParseExact([string]$task.lastRun, 'yyyy-MM-dd HH:mm:ss',
        [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None, [ref]$last)
      if (-not $parsed) {
        if (-not $script:badLastRunWarned) { $script:badLastRunWarned = @{} }
        $bk = [string]$task.id
        if (-not $script:badLastRunWarned.ContainsKey($bk)) {
          $script:badLastRunWarned[$bk] = $true
          Write-Log 'WARN' "任务 '$($task.name)' 的 lastRun 格式非法（'$($task.lastRun)'），已按未执行处理"
        }
        return $script:startTime.AddMinutes($mins)
      }
      return $last.AddMinutes($mins)
    }
    # 从未执行过：以服务启动时间为锚点，启动 N 分钟后触发。
    # 旧实现用 $now.AddMinutes($mins)，而 $now 每轮轮询都在前进，
    # 导致 nextRun 永远比 now 晚 N 分钟，条件 now >= nextRun 永不成立（任务永不触发）。
    return $script:startTime.AddMinutes($mins)
  }
  if ($task.schedule.freq -eq 'daily') {
    $time = $task.schedule.time
    if (-not $time) { $time = '09:00' }
    $hh = [int]($time -split ':')[0]
    $mm = [int]($time -split ':')[1]
    $next = (Get-Date).Date.AddHours($hh).AddMinutes($mm)
    if ($next -le $now) { $next = $next.AddDays(1) }
    return $next
  }
  # 不支持的频率：旧实现返回 $now.AddHours(1)，而 $now 每轮都在前进，
  # 这个"下次执行时间"永远追不上，任务静默永不触发且不留痕迹（D6）。
  # 现在明确返回 $null（界面显示为空），并只告警一次。
  if (-not $script:unschedWarned) { $script:unschedWarned = @{} }
  $key = [string]$task.id
  if (-not $script:unschedWarned.ContainsKey($key)) {
    $script:unschedWarned[$key] = $true
    Write-Log 'WARN' "任务 '$($task.name)' 的调度频率 '$($task.schedule.freq)' 后端不支持，已标记为不可调度"
  }
  return $null
}

function Invoke-ScheduleTask($task) {
  $runAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
  $result = @{
    taskId = $task.id
    taskName = $task.name
    type = $task.type
    runAt = $runAt
    status = 'failed'
    message = ''
    data = @{}
  }

  try {
    if ($task.type -eq 'hot-refresh' -or $task.type -eq 'hot-daily') {
      $sources = $task.sources
      # BE-05：默认源要和前端「刷新全部」的 4 个源一致，否则任务没填 sources 时
      # 会悄悄少抓财联社/"cls"，两边看到的热点条目对不上。
      if (-not $sources) { $sources = @('cls', 'eastmoney', 'sina', 'kr36') }
      $allItems = @()
      $sourceResults = @{}

      foreach ($src in @($sources)) {
        $items = @()
        if ($src -eq 'eastmoney') {
          $items = Scrape-Generic $script:sources.eastmoney 'EastMoney'
        } elseif ($src -eq 'sina') {
          $items = Scrape-Generic $script:sources.sina 'Sina' 'UTF-8'
        } elseif ($src -eq 'kr36') {
          $items = Scrape-RSS $script:sources.kr36 'ITHome'
        } elseif ($src -eq 'cls') {
          $items = Scrape-CLS
        }
        $sourceResults[$src] = @{ count = $items.Count; ok = ($items.Count -gt 0) }
        $allItems += $items
        # 条目落盘：只有计数的话页面拿不到正文，定时任务等于白跑
        if ($items.Count -gt 0) {
          if (-not (Update-HotCacheEntry $src $items)) {
            Write-Log 'WARN' "热点缓存写入失败（源 $src，$($items.Count) 条）"
          }
        }
      }

      # 0 条不再一律记 success：源全挂和「真的没新闻」必须能区分（D5）
      $okCount = @($sourceResults.Keys | Where-Object { $sourceResults[$_].ok }).Count
      $result.data = $sourceResults
      if ($allItems.Count -eq 0) {
        $errDetail = if ($script:lastScrapeError) { "（最后一次错误：$($script:lastScrapeError)）" } else { '' }
        $result.status = 'failed'
        $result.message = "All $($sources.Count) sources returned 0 items"
        Add-ScheduleLog 'error' "Task '$($task.name)' failed: 全部 $($sources.Count) 个源均返回 0 条$errDetail"
      } elseif ($okCount -lt @($sources).Count) {
        $result.status = 'warning'
        $result.message = "Scraped $($allItems.Count) items; $($okCount)/$(@($sources).Count) sources ok"
        Add-ScheduleLog 'warn' "Task '$($task.name)' partial: $($allItems.Count) items, $okCount/$(@($sources).Count) sources ok"
      } else {
        $result.status = 'success'
        $result.message = "Scraped $($allItems.Count) items from $($sources.Count) sources"
        Add-ScheduleLog 'info' "Task '$($task.name)' completed: $($allItems.Count) items"
      }
      $script:lastScrapeError = $null
    }
    elseif ($task.type -eq 'custom-fetch') {
      $url = $task.url
      if ($url) {
        # SSRF 校验：custom-fetch 的目标 URL 不允许指向内网/环回
        if (-not (Test-UrlAllowed $url)) {
          $result.message = "Blocked URL (private/loopback/non-http not allowed): $url"
          Add-ScheduleLog 'warn' "Task '$($task.name)' blocked unsafe URL: $url"
        } else {
          $items = Scrape-Generic $url 'Custom'
          $result.status = if ($items.Count -gt 0) { 'success' } else { 'warning' }
          $result.message = "Scraped $($items.Count) items from custom URL"
          $result.data = @{ url = $url; count = $items.Count }
          Add-ScheduleLog 'info' "Task '$($task.name)' scraped $url : $($items.Count) items"
        }
      } else {
        $result.message = 'No URL configured'
        Add-ScheduleLog 'warn' "Task '$($task.name)' has no URL"
      }
    }
    else {
      $result.message = "Unknown task type: $($task.type)"
      Add-ScheduleLog 'warn' "Task '$($task.name)' unknown type $($task.type)"
    }
  } catch {
    $result.status = 'error'
    $result.message = $_.Exception.Message
    Add-ScheduleLog 'error' "Task '$($task.name)' failed: $($_.Exception.Message)"
  }

  return $result
}

function Check-And-Run-Schedules() {
  if ($script:scheduleRunning) { return }
  $script:scheduleRunning = $true

  # 注意：本函数在主循环（主 runspace）中被轮询调用，
  # 之前的 Timer + Register-ObjectEvent 方案在独立 runspace 中执行，
  # 看不到自定义函数，调度实际不会生效。
  try {
    $config = Load-ScheduleConfig
    $now = Get-Date
    $changed = $false
    $newResults = @()

    foreach ($task in @($config.tasks)) {
      if (-not $task.enabled) { continue }
      $nextRun = $null
      # 单条任务解析失败不中断整轮调度
      try { $nextRun = Get-TaskNextRun $task } catch {
        Add-ScheduleLog 'warn' "Task '$($task.name)' schedule parse failed: $($_.Exception.Message)"
        continue
      }
      if ($null -eq $nextRun) { continue }
      if ($now -ge $nextRun) {
        # BE-01：不再在这里同步执行（会把主循环卡住最长约 60 秒）。
        # 丢进后台 runspace，立刻记 lastRun 防止下一轮重复入队，
        # 结果由 Complete-BackgroundTask 在跑完后写回 schedule_results。
        if (Start-BackgroundScheduleTask $task) {
          # 从 JSON 反序列化出来的任务是 PSCustomObject，没有 lastRun 就不能直接赋值（会抛异常，
          # 导致整轮调度中断、且下一轮又重复入队）。用 Add-Member -Force 兜住。
          $task | Add-Member -NotePropertyName lastRun -NotePropertyValue ($now.ToString('yyyy-MM-dd HH:mm:ss')) -Force
          $changed = $true
        }
        # 同一时刻只跑一个抓取，剩下的任务下一轮 tick 再排队
        break
      }
    }

    if ($changed) {
      # 关键：任务执行完（含 Add-ScheduleLog 落盘）之后重新加载 results，
      # 再追加本次结果。旧实现使用执行前的快照覆盖保存，会把刚写入的日志丢掉。
      $results = Load-ScheduleResults
      foreach ($r in $newResults) {
        $results.results = @($r) + @($results.results | Select-Object -First 99)
      }
      Save-ScheduleConfig $config | Out-Null
      Save-ScheduleResults $results | Out-Null
    }
  } finally {
    $script:scheduleRunning = $false
  }
}

# ============ Scraper Functions ============

# 财联社旧接口已 404 停用，source 键 cls 改接新浪 7x24 快讯 JSON
# 返回结构：{ result: { data: { feed: { list: [ { rich_text, create_time, docurl } ] } } } }
function Scrape-CLS {
  try {
    $resp = Invoke-WebRequest -Uri $script:sources.cls -UseBasicParsing -TimeoutSec 15
    $json = $resp.Content | ConvertFrom-Json
    $items = @()
    $list = $json.result.data.feed.list
    if ($list) {
      foreach ($d in @($list) | Select-Object -First 30) {
        $text = ([string]$d.rich_text) -replace '<[^>]+>', ''
        $text = ($text -replace '\s+', ' ').Trim()
        if (-not $text) { continue }
        $title = $text
        if ($title.Length -gt 60) { $title = $title.Substring(0, 60) + '...' }
        $summary = $text
        if ($summary.Length -gt 200) { $summary = $summary.Substring(0, 200) }
        $timeStr = ''
        if ($d.create_time) {
          try { $timeStr = [DateTime]::Parse([string]$d.create_time).ToString('HH:mm') } catch {}
        }
        $items += @{
          title   = $title
          summary = $summary
          url     = [string]$d.docurl
          time    = $timeStr
          source  = 'SinaLive'
        }
      }
    }
    return $items
  } catch {
    # 抓取失败必须留下原因：此前 catch { return @() } 让「源挂了」和「真的没有新闻」无法区分（D4）
    Write-Log 'WARN' "抓取失败 [新浪快讯]: $($_.Exception.Message)"
    $script:lastScrapeError = "新浪快讯 $($_.Exception.Message)"
    return @()
  }
}

# Extract text from an XML node (CDATA sections come back as XmlNode, not string)
function Get-XmlText($node) {
  if ($null -eq $node) { return '' }
  if ($node -is [System.Xml.XmlNode]) { return [string]$node.InnerText }
  return [string]$node
}

function Scrape-RSS($url, $sourceName) {
  try {
    $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 15
    $xml = [xml]$resp.Content
    $items = @()
    foreach ($it in $xml.rss.channel.item | Select-Object -First 30) {
      $title = (Get-XmlText $it.title).Trim()
      if (-not $title) { continue }
      # 注意括号：Get-XmlText 是函数，必须先求值再做 -replace，否则标签不会被剥离
      $plain = ((Get-XmlText $it.description) -replace '<[^>]+>', '') -replace '\s+', ' '
      $plain = $plain.Trim()
      if ($plain.Length -gt 200) { $plain = $plain.Substring(0, 200) }
      $timeStr = ''
      if ($it.pubDate) {
        try { $timeStr = ([System.DateTimeOffset]::Parse((Get-XmlText $it.pubDate))).LocalDateTime.ToString('HH:mm') } catch {}
      }
      $items += @{
        title   = $title
        summary = $plain
        url     = (Get-XmlText $it.link).Trim()
        time    = $timeStr
        source  = $sourceName
      }
    }
    return $items
  } catch {
    Write-Log 'WARN' "抓取失败 [$sourceName]: $($_.Exception.Message)"
    $script:lastScrapeError = "$sourceName $($_.Exception.Message)"
    return @()
  }
}

# ============ 热榜聚合抓取（v1.8.1 · 大陆免费源） ============
# 纯大陆网络实测：Google News RSS（墙）、Bing format=rss（已停用返回 HTML）、
# 百度 tn=newsrss（已废弃 500）、百度资讯 HTML（302 验证码）、搜狗新闻（302）、
# 微博热搜（403）、知乎搜索（需签名）、头条搜索（空数据）——
# 免费无 key 的「按任意关键词全文检索」在大陆已基本不可用。
# 仍稳定可用的免费大陆源是各平台「实时热榜」：头条热榜（带真实热度值 HotValue）与百度热搜（按排名）。
# 本函数抓取这两个热榜；关键词不再打上游，而是在抓到的热榜条目内做标题匹配过滤。
function Scrape-ToutiaoHotBoard {
  try {
    $hdr = @{ 'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36' }
    $resp = Invoke-WebRequest -Uri 'https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc' -UseBasicParsing -TimeoutSec 15 -Headers $hdr
    $data = $resp.Content | ConvertFrom-Json
    $list = @($data.data)
    if ($list.Count -eq 0) { return @() }
    $maxHot = 1.0
    foreach ($it in $list) { $v = 0.0; try { $v = [double]$it.HotValue } catch {}; if ($v -gt $maxHot) { $maxHot = $v } }
    $items = @()
    $idx = 0
    foreach ($it in $list) {
      $idx++
      $title = ([string]$it.Title).Trim()
      if (-not $title) { continue }
      $hotVal = 0.0
      try { $hotVal = [double]$it.HotValue } catch {}
      $heat = [Math]::Round(100.0 * $hotVal / $maxHot, 1)
      $items += [pscustomobject]@{
        title = $title; summary = ''; url = [string]$it.Url; source = '头条热榜'
        publishedAt = ''; ts = [long]0; rank = $idx; total = $list.Count; heat = $heat
      }
    }
    return @($items)
  } catch {
    Write-Log 'WARN' "头条热榜抓取失败: $($_.Exception.Message)"
    return @()
  }
}

function Scrape-BaiduHotBoard {
  try {
    $hdr = @{ 'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36' }
    $resp = Invoke-WebRequest -Uri 'https://top.baidu.com/api/board?platform=wise&tab=realtime' -UseBasicParsing -TimeoutSec 15 -Headers $hdr
    $data = $resp.Content | ConvertFrom-Json
    $items = @()
    foreach ($card in @($data.data.cards)) {
      foreach ($c in @($card.content)) {
        foreach ($w in @($c.content)) {
          if ($null -eq $w -or -not $w.word) { continue }
          $word = ([string]$w.word).Trim()
          if (-not $word) { continue }
          $rank = 1
          try { if ($w.index) { $rank = [int]$w.index } } catch {}
          $url = [string]$w.url
          if (-not $url) { $url = 'https://www.baidu.com/s?wd=' + [System.Uri]::EscapeDataString($word) }
          $items += [pscustomobject]@{
            title = $word; summary = ''; url = $url; source = '百度热搜'
            publishedAt = ''; ts = [long]0; rank = $rank; total = 30; heat = 0.0
          }
        }
      }
    }
    $total = [Math]::Max(1, $items.Count)
    foreach ($it in $items) { $it.heat = [Math]::Round(100.0 * ($total - $it.rank + 1) / $total, 1) }
    return @($items)
  } catch {
    Write-Log 'WARN' "百度热搜抓取失败: $($_.Exception.Message)"
    return @()
  }
}

function Scrape-NewsSearch {
  param([string]$Query)
  $all = @()
  $all += @(Scrape-ToutiaoHotBoard)
  $all += @(Scrape-BaiduHotBoard)
  if ($all.Count -eq 0) { return @() }

  # 标题规范化去重（跨源同一条只留一次，靠前的源优先）
  $seen = @{}
  $unique = @()
  foreach ($c in $all) {
    $key = (($c.title -replace '[^\p{L}\p{N}]', '')).ToLowerInvariant()
    if ($key -and -not $seen.ContainsKey($key)) { $seen[$key] = $true; $unique += $c }
  }

  # 关键词过滤：完整短语优先；无则拆词 OR 匹配（标题包含任一词即命中）
  $q = ($Query -replace '\s+', ' ').Trim()
  $filtered = @($unique)
  if ($q) {
    $direct = @($unique | Where-Object { ([string]$_.title).Contains($q) })
    if ($direct.Count -gt 0) {
      $filtered = $direct
    } else {
      $words = @($q -split '[ ，,、/|;；]+' | Where-Object { $_ })
      if ($words.Count -gt 0) {
        $filtered = @($unique | Where-Object {
          $t = [string]$_.title
          $hit = $false
          foreach ($w in $words) { if ($t.Contains($w)) { $hit = $true; break } }
          $hit
        })
      }
    }
  }

  $sha = [System.Security.Cryptography.SHA256]::Create()
  $out = @()
  foreach ($c in $filtered) {
    $idBytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes(($c.title + $c.url)))
    $idStr = ([BitConverter]::ToString($idBytes) -replace '-', '').Substring(0, 16).ToLowerInvariant()
    $out += [pscustomobject]@{
      id = $idStr; title = $c.title; summary = $c.summary; url = $c.url; source = $c.source
      publishedAt = $c.publishedAt; ts = $c.ts; heat = $c.heat; engagement = $null
    }
  }
  $sha.Dispose()
  return @($out)
}

# HttpWebRequest 版本：带超时（10s）、正确释放、响应大小上限（5MB）
# （旧 WebClient 版本无 Timeout 属性且从不 Dispose，慢源会挂默认 100 秒并泄漏 socket）
function Get-Html($url, $encodingName) {
  $req = [System.Net.HttpWebRequest][System.Net.WebRequest]::Create($url)
  $req.UserAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
  $req.Timeout = 10000
  $req.ReadWriteTimeout = 15000
  # 不强制 Proxy：使用系统代理设置（兼容需要代理才能出网的环境）
  $resp = $req.GetResponse()
  $ms = New-Object System.IO.MemoryStream
  try {
    $stream = $resp.GetResponseStream()
    $buffer = New-Object byte[] 65536
    $total = 0
    while (($n = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
      $total += $n
      if ($total -gt 5MB) { throw "Response too large (>5MB): $url" }
      $ms.Write($buffer, 0, $n)
    }
    $bytes = $ms.ToArray()
  } finally {
    $resp.Close()
    $ms.Dispose()
  }
  if ($encodingName) {
    $enc = [System.Text.Encoding]::GetEncoding($encodingName)
  } else {
    $enc = [System.Text.Encoding]::UTF8
  }
  return $enc.GetString($bytes)
}

function Scrape-Generic($url, $sourceName, $encodingName) {
  try {
    $html = Get-Html $url $encodingName
    $items = @()
    $seen = @{}

    # Use here-string for regex pattern to avoid quoting issues
    $pattern = @'
<a[^>]*href=["']([^"']+)["'][^>]*>([^<]{8,100})</a>
'@
    $regexMatches = [regex]::Matches($html, $pattern)
    foreach ($m in $regexMatches) {
      $href = $m.Groups[1].Value
      $text = $m.Groups[2].Value.Trim()
      if ($text.Length -lt 8) { continue }
      if ($seen[$text]) { continue }
      $seen[$text] = $true
      # Fix relative URLs
      if ($href.StartsWith('/')) {
        $uri = [System.Uri]$url
        $href = $uri.Scheme + '://' + $uri.Host + $href
      }
      if ($href -match '^https?://') {
        $items += @{
          title   = $text
          summary = ''
          url     = $href
          time    = ''
          source  = $sourceName
        }
      }
      if ($items.Count -ge 30) { break }
    }
    return $items
  } catch {
    Write-Log 'WARN' "抓取失败 [$sourceName]: $($_.Exception.Message)"
    $script:lastScrapeError = "$sourceName $($_.Exception.Message)"
    return @()
  }
}

function Handle-Scrape($ctx) {
  # 用 UTF-8 手动解码，避免中文 Windows 下 QueryString 按 GBK 解出乱码（同 Handle-HotSearch）
  $source = Get-QueryParamUtf8 $ctx 'source'
  $url = Get-QueryParamUtf8 $ctx 'url'
  $items = @()

  if ($url) {
    # SSRF 校验：禁止抓取内网/环回/非 http(s) 目标（含 file://）
    if (-not (Test-UrlAllowed $url)) {
      Send-Error $ctx 400 "URL not allowed (private/loopback/non-http targets are blocked)"
      return
    }
    $items = Scrape-Generic $url 'Custom'
  } elseif ($source -eq 'cls') {
    $items = Scrape-CLS
  } elseif ($source -eq 'eastmoney') {
    $items = Scrape-Generic $script:sources.eastmoney 'EastMoney'
  } elseif ($source -eq 'sina') {
    $items = Scrape-Generic $script:sources.sina 'Sina' 'UTF-8'
  } elseif ($source -eq 'kr36') {
    $items = Scrape-RSS $script:sources.kr36 'ITHome'
  }

  if ($items.Count -eq 0) {
    Send-Json $ctx @{ ok = $false; error = 'No content scraped'; items = @() }
  } else {
    # 手动抓取同样落缓存：否则换个浏览器/清空 localStorage 就看不到已经抓下来的条目
    $cacheKey = if ($url) { 'custom' } else { [string]$source }
    Update-HotCacheEntry $cacheKey $items | Out-Null
    Send-Json $ctx @{ ok = $true; count = $items.Count; items = $items }
  }
}

# HttpListener 的 QueryString 在中文 Windows 上用 ANSI(GBK) 解码 URL 编码的 UTF-8 字节，
# 导致中文参数乱码（"地震" → "鍦伴渿"）。此函数从原始 Query 手动按 UTF-8 提取并解码。
function Get-QueryParamUtf8($ctx, [string]$name) {
  $rawQuery = [string]$ctx.Request.Url.Query
  if (-not $rawQuery) { return '' }
  $rawQuery = $rawQuery.TrimStart('?')
  foreach ($pair in ($rawQuery -split '&')) {
    if (-not $pair) { continue }
    $kv = $pair -split '=', 2
    if ($kv.Count -eq 2 -and $kv[0] -eq $name) {
      return [System.Uri]::UnescapeDataString($kv[1])
    }
  }
  return ''
}

# ============ B站公开数据抓取（v1.9） ============
# 只走 B 站公开接口（无需登录/Cookie），返回体为 JSON。统一带 UA + Referer。
# 限流（code -799 / -412）时等待后重试一次，仍失败返回 $null 由调用方兜底。
# 参数一律强校验为正整数/短字符串，杜绝注入。

function Invoke-BiliApi {
  param([string]$Path, [hashtable]$Query = @{})
  $base = 'https://api.bilibili.com'
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append($base + $Path + '?')
  $first = $true
  foreach ($k in @($Query.Keys)) {
    if (-not $first) { [void]$sb.Append('&') }
    [void]$sb.Append([System.Uri]::EscapeDataString([string]$k) + '=' + [System.Uri]::EscapeDataString([string]$Query[$k]))
    $first = $false
  }
  $url = $sb.ToString()

  for ($attempt = 0; $attempt -lt 2; $attempt++) {
    try {
      $req = [System.Net.HttpWebRequest][System.Net.WebRequest]::Create($url)
      $req.UserAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
      $req.Referer = 'https://www.bilibili.com/'
      $req.Accept = 'application/json, text/plain, */*'
      $req.Headers['Accept-Language'] = 'zh-CN,zh;q=0.9'
      $req.Timeout = 10000
      $req.ReadWriteTimeout = 15000
      $resp = $req.GetResponse()
      $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
      $body = $sr.ReadToEnd()
      $sr.Close(); $resp.Close()
      $json = $body | ConvertFrom-Json
      if ($json.code -eq 0) { return $json.data }
      # 限流/请求频繁：退避重试一次
      if ($json.code -eq -799 -or $json.code -eq -412) {
        Write-Log 'WARN' "B站接口限流 code=$($json.code) path=$Path，等待重试"
        Start-Sleep -Milliseconds 1500
        continue
      }
      Write-Log 'WARN' "B站接口返回 code=$($json.code) path=$Path msg=$($json.message)"
      return $null
    } catch {
      Write-Log 'WARN' "B站接口请求失败 path=$Path : $($_.Exception.Message)"
      if ($attempt -eq 0) { Start-Sleep -Milliseconds 800; continue }
      return $null
    }
  }
  return $null
}

# v1.9.6：安全数值转换。B站 接口字段类型不稳定（card.attentions 是数组、
# 某些字段可能是字符串/对象），直接 [long] 强转会抛异常并让整个请求 500。
# 这两个函数把任何非数值输入安全退化为 0，绝不让脏数据打断整批推送。
function ConvertTo-SafeLong {
  param($Value)
  if ($null -eq $Value) { return [long]0 }
  # 数组/集合：绝不转换，直接退化为 0（典型：card.attentions）
  if ($Value -is [System.Array]) { return [long]0 }
  if ($Value -is [System.Collections.IEnumerable] -and -not ($Value -is [string])) { return [long]0 }
  $s = ([string]$Value).Trim()
  if ($s -eq '') { return [long]0 }
  $n = [long]0
  if ([long]::TryParse($s, [ref]$n)) { return $n }
  $dbl = [double]0
  if ([double]::TryParse($s, [ref]$dbl) -and -not [double]::IsNaN($dbl) -and -not [double]::IsInfinity($dbl)) {
    try { return [long][Math]::Round($dbl) } catch { return [long]0 }
  }
  return [long]0
}

# 计数类字段（粉丝/获赞/投稿）专用：非法值退化为 0，负数夹紧到 0。
# 粉丝数不可能是负数，若上游给了负数说明数据有问题，按 0 处理而不是原样存下来。
function ConvertTo-CountLong {
  param($Value)
  $n = ConvertTo-SafeLong $Value
  if ($n -lt 0) { return [long]0 }
  return $n
}

function ConvertTo-SafeInt {
  param($Value)
  $l = ConvertTo-SafeLong $Value
  if ($l -gt [int]::MaxValue) { return [int]::MaxValue }
  if ($l -lt [int]::MinValue) { return [int]::MinValue }
  return [int]$l
}

function Get-IntParam($ctx, [string]$name, [int]$default, [int]$min, [int]$max) {
  $raw = (Get-QueryParamUtf8 $ctx $name).Trim()
  if ($raw -eq '') { return $default }
  $v = 0
  if (-not [int]::TryParse($raw, [ref]$v)) { return $default }
  if ($v -lt $min) { $v = $min }
  if ($v -gt $max) { $v = $max }
  return $v
}

# 把 B 站返回的条目统一成热点条目形状（title/url/source/heat/rank）
function Convert-BiliHotItem($it, [string]$source, [int]$idx, [int]$total) {
  $title = ([string]$it.title).Trim()
  if (-not $title) { $title = ([string]$it.keyword).Trim() }
  if (-not $title) { $title = ([string]$it.name).Trim() }
  $bvid = ''
  if ($it.bvid) { $bvid = [string]$it.bvid }
  elseif ($it.aid) { $bvid = 'av' + [string]$it.aid }
  $url = if ($bvid) { "https://www.bilibili.com/video/$bvid" } else { 'https://www.bilibili.com' }
  $heat = 0.0
  try { if ($null -ne $it.hot) { $heat = [double]$it.hot } elseif ($null -ne $it.score) { $heat = [double]$it.score } } catch {}
  $stat = $null
  if ($it.stat) { $stat = $it.stat }
  return [pscustomobject]@{
    title   = $title
    summary = ''
    url     = $url
    source  = $source
    time    = ''
    heat    = $heat
    rank    = $idx
    total   = $total
    bvid    = $bvid
    stat    = $stat
  }
}

function Scrape-BiliHotSearch {
  $data = Invoke-BiliApi '/x/web-interface/search/square' @{ limit = 50 }
  if (-not $data -or -not $data.trending) { return @() }
  $list = @($data.trending.list)
  $items = @()
  $idx = 0
  foreach ($it in $list) {
    $idx++
    $title = ([string]$it.keyword).Trim()
    if (-not $title) { continue }
    $items += [pscustomobject]@{
      title = $title; summary = ''; url = 'https://search.bilibili.com/all?keyword=' + [System.Uri]::EscapeDataString($title)
      source = 'B站热搜'; time = ''; heat = 0.0; rank = $idx; total = $list.Count
      bvid = ''; stat = $null
    }
  }
  return @($items)
}

function Scrape-BiliRanking {
  param([int]$Rid = 0, [string]$Type = 'all')
  $rid = if ($Rid -lt 0) { 0 } else { $Rid }
  $data = Invoke-BiliApi '/x/web-interface/ranking/v2' @{ rid = $rid; type = $Type }
  if (-not $data -or -not $data.list) { return @() }
  $list = @($data.list)
  $items = @()
  $idx = 0
  foreach ($it in $list) {
    $idx++
    $items += Convert-BiliHotItem $it 'B站排行榜' $idx $list.Count
  }
  return @($items)
}

function Scrape-BiliPopular {
  $data = Invoke-BiliApi '/x/web-interface/popular' @{ ps = 50; pn = 1 }
  if (-not $data -or -not $data.list) { return @() }
  $list = @($data.list)
  $items = @()
  $idx = 0
  foreach ($it in $list) {
    $idx++
    $items += Convert-BiliHotItem $it 'B站热门' $idx $list.Count
  }
  return @($items)
}

# UP 主粉丝/获赞/投稿：relation/stat 与 space/upstat 均免 wbi 签名
function Scrape-BiliUpStat {
  param([long]$Mid)
  if ($Mid -le 0) { return $null }
  $rel = Invoke-BiliApi '/x/relation/stat' @{ vmid = $Mid }
  $up = Invoke-BiliApi '/x/space/upstat' @{ mid = $Mid }
  if (-not $rel) { return $null }
  $follower = 0; $following = 0
  try { $follower = [long]$rel.follower } catch {}
  try { $following = [long]$rel.following } catch {}
  $archive = 0; $likes = 0
  if ($up) {
    try { if ($null -ne $up.archive.count) { $archive = [long]$up.archive.count } } catch {}
    try { if ($null -ne $up.likes) { $likes = [long]$up.likes } } catch {}
  }
  return [pscustomobject]@{
    mid = $Mid; follower = $follower; following = $following
    archiveCount = $archive; likeCount = $likes
  }
}

function Scrape-BiliVideoStat {
  param([string]$Bvid)
  if (-not $Bvid -or $Bvid.Length -gt 32) { return $null }
  $data = Invoke-BiliApi '/x/web-interface/view' @{ bvid = $Bvid }
  if (-not $data) { return $null }
  $s = $data.stat
  $ownerName = ''
  $ownerMid = 0
  if ($data.owner) {
    $ownerName = [string]$data.owner.name
    try { $ownerMid = [long]$data.owner.mid } catch { $ownerMid = 0 }
  }
  $pubStr = ''
  if ($data.pubdate) {
    try { $pubStr = ([datetimeoffset]::FromUnixTimeSeconds([long]$data.pubdate)).ToLocalTime().ToString('yyyy-MM-dd HH:mm') } catch { $pubStr = '' }
  }
  return [pscustomobject]@{
    bvid = [string]$data.bvid
    aid  = [long]$data.aid
    title = [string]$data.title
    desc = [string]$data.desc
    pic  = [string]$data.pic
    owner = $ownerName
    ownerMid = $ownerMid
    pubdate = $pubStr
    duration = if ($data.duration) { [long]$data.duration } else { 0 }
    view = if ($s.view) { [long]$s.view } else { 0 }
    danmaku = if ($s.danmaku) { [long]$s.danmaku } else { 0 }
    like = if ($s.like) { [long]$s.like } else { 0 }
    coin = if ($s.coin) { [long]$s.coin } else { 0 }
    favorite = if ($s.favorite) { [long]$s.favorite } else { 0 }
    share = if ($s.share) { [long]$s.share } else { 0 }
    reply = if ($s.reply) { [long]$s.reply } else { 0 }
  }
}

# ============ B站 WBI 签名（v1.9.1） ============
# B站 raking/space 等接口要求 w_rid 签名。算法：nav 取 img_key/sub_key →
# 按固定重排表拼出 mixinKey → 参数排序拼串 + mixinKey 做 MD5。
# 注意：签名通过不代表拿到数据（未登录时可能返回 v_voucher 风控挑战），
# 调用方必须检查返回结构而不是只看 code。
$script:BILI_MIXIN_ORDER = @(46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52)

function Get-BiliWbiMixinKey {
  try {
    $hdr = @{
      'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
      'Referer'    = 'https://www.bilibili.com/'
    }
    $req = [System.Net.HttpWebRequest][System.Net.WebRequest]::Create('https://api.bilibili.com/x/web-interface/nav')
    $req.UserAgent = $hdr['User-Agent']
    $req.Referer = $hdr['Referer']
    $req.Timeout = 10000
    $resp = $req.GetResponse()
    $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
    $body = $sr.ReadToEnd()
    $sr.Close(); $resp.Close()
    $nav = $body | ConvertFrom-Json
    if (-not $nav.data -or -not $nav.data.wbi_img) { return $null }
    $imgKey = [System.IO.Path]::GetFileNameWithoutExtension(([System.Uri]$nav.data.wbi_img.img_url).AbsolutePath)
    $subKey = [System.IO.Path]::GetFileNameWithoutExtension(([System.Uri]$nav.data.wbi_img.sub_url).AbsolutePath)
    if (-not $imgKey -or -not $subKey) { return $null }
    $raw = $imgKey + $subKey
    $sb = New-Object System.Text.StringBuilder
    foreach ($i in $script:BILI_MIXIN_ORDER) {
      if ($i -lt $raw.Length) { [void]$sb.Append($raw[$i]) }
    }
    $mixed = $sb.ToString()
    if ($mixed.Length -lt 32) { return $null }
    return $mixed.Substring(0, 32)
  } catch {
    Write-Log 'WARN' "B站 WBI 密钥获取失败: $($_.Exception.Message)"
    return $null
  }
}

function Invoke-BiliWbiApi {
  param([string]$Path, [hashtable]$Query = @{})
  $mixinKey = Get-BiliWbiMixinKey
  if (-not $mixinKey) { return $null }
  # 加 wts 时间戳
  $wts = [int][double]::Parse((Get-Date -UFormat %s))
  $all = @{}
  foreach ($k in @($Query.Keys)) { $all[$k] = [string]$Query[$k] }
  $all['wts'] = [string]$wts
  # 按 key 排序拼 urlencode 串
  $keys = @($all.Keys | Sort-Object)
  $parts = @()
  foreach ($k in $keys) {
    $enc = [System.Uri]::EscapeDataString([string]$all[$k])
    # B站要求这几个字符必须大写转义，EscapeDataString 不会处理，需手动替换
    $enc = $enc.Replace('+', '%20').Replace("'", '%27').Replace('(', '%28').Replace(')', '%29').Replace('!', '%21').Replace('*', '%2A')
    $parts += ([System.Uri]::EscapeDataString($k) + '=' + $enc)
  }
  # 注意：局部变量绝不能叫 $query —— PowerShell 变量名不区分大小写，
  # 会覆盖 param 里的 [hashtable]$Query，导致把 hashtable 参数塞成字符串后崩掉。
  $queryString = ($parts -join '&')
  $md5 = [System.Security.Cryptography.MD5]::Create()
  $hashBytes = $md5.ComputeHash([Text.Encoding]::UTF8.GetBytes($queryString + $mixinKey))
  $md5.Dispose()
  $w_rid = ([BitConverter]::ToString($hashBytes) -replace '-', '').ToLowerInvariant()

  $url = 'https://api.bilibili.com' + $Path + '?' + $queryString + '&w_rid=' + $w_rid
  for ($attempt = 0; $attempt -lt 2; $attempt++) {
    try {
      $req = [System.Net.HttpWebRequest][System.Net.WebRequest]::Create($url)
      $req.UserAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
      $req.Referer = 'https://space.bilibili.com/'
      $req.Accept = 'application/json, text/plain, */*'
      $req.Headers['Accept-Language'] = 'zh-CN,zh;q=0.9'
      $req.Timeout = 10000
      $req.ReadWriteTimeout = 15000
      $resp = $req.GetResponse()
      $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
      $body = $sr.ReadToEnd()
      $sr.Close(); $resp.Close()
      $json = $body | ConvertFrom-Json
      if ($json.code -eq 0) { return $json.data }
      if ($json.code -eq -799 -or $json.code -eq -412 -or $json.code -eq -352) {
        Write-Log 'WARN' "B站 WBI 接口限流/风控 code=$($json.code) path=$Path"
        Start-Sleep -Milliseconds 1200
        continue
      }
      Write-Log 'WARN' "B站 WBI 接口 code=$($json.code) path=$Path msg=$($json.message)"
      return $null
    } catch {
      Write-Log 'WARN' "B站 WBI 请求失败 path=$Path : $($_.Exception.Message)"
      if ($attempt -eq 0) { Start-Sleep -Milliseconds 800; continue }
      return $null
    }
  }
  return $null
}

# UP 主投稿列表（WBI 接口）。返回 @{ items=@(...); total=N; blocked=$bool }
# blocked=true 表示签名通过但被风控（data 里只有 v_voucher），调用方应提示用户改用链接方式。
function Scrape-BiliUpVideos {
  param([long]$Mid, [int]$Ps = 30, [int]$Pn = 1, [string]$Keyword = '')
  if ($Mid -le 0) { return $null }
  if ($Ps -lt 1) { $Ps = 30 }
  if ($Ps -gt 50) { $Ps = 50 }
  if ($Pn -lt 1) { $Pn = 1 }
  $q = New-Object System.Collections.Hashtable
  $q['mid'] = [string]$Mid
  $q['ps'] = [string]$Ps
  $q['pn'] = [string]$Pn
  $q['order'] = 'pubdate'
  if ($Keyword) { $q['keyword'] = [string]$Keyword }
  $data = Invoke-BiliWbiApi -Path '/x/space/wbi/arc/search' -Query $q
  if (-not $data) {
    return [pscustomobject]@{ items = @(); total = 0; blocked = $true; reason = 'request-failed' }
  }
  # 风控挑战：data 只有 v_voucher，没有 list
  if (-not $data.list) {
    return [pscustomobject]@{ items = @(); total = 0; blocked = $true; reason = 'risk-control' }
  }
  $vlist = @()
  if ($data.list.vlist) { $vlist = @($data.list.vlist) }
  $items = @()
  foreach ($v in $vlist) {
    $created = ''
    try {
      if ($v.created) { $created = ([datetimeoffset]::FromUnixTimeSeconds([long]$v.created)).ToLocalTime().ToString('yyyy-MM-dd HH:mm') }
    } catch { $created = '' }
    $items += [pscustomobject]@{
      bvid     = [string]$v.bvid
      aid      = if ($v.aid) { [long]$v.aid } else { 0 }
      title    = [string]$v.title
      created  = $created
      length   = [string]$v.length
      play     = if ($v.play) { [long]$v.play } else { 0 }
      video_review = if ($v.video_review) { [long]$v.video_review } else { 0 }
      comment  = if ($v.comment) { [long]$v.comment } else { 0 }
      description = [string]$v.description
    }
  }
  $total = 0
  if ($data.page) { try { $total = [long]$data.page.count } catch { $total = $items.Count } }
  return [pscustomobject]@{ items = @($items); total = $total; blocked = $false; reason = '' }
}

# 批量按 BV 号抓详情（前端粘贴链接用）。逐个抓，失败项单独记录不中断整批。
function Get-BiliBatchVideos {
  param([string[]]$Bvids, [int]$MaxCount = 50)
  $out = @()
  $errors = @()
  $n = 0
  foreach ($bv in $Bvids) {
    if ($n -ge $MaxCount) { break }
    $b = ([string]$bv).Trim()
    if (-not $b) { continue }
    $n++
    $stat = Scrape-BiliVideoStat $b
    if ($stat) {
      $out += $stat
    } else {
      $errors += $b
    }
    # 温和限流：避免短时间大量请求被风控
    if ($n -lt $Bvids.Count) { Start-Sleep -Milliseconds 350 }
  }
  return [pscustomobject]@{ items = @($out); errors = @($errors); requested = $n }
}

function Scrape-BiliComments {
  param([long]$Oid, [int]$Pn = 1)
  if ($Oid -le 0) { return $null }
  if ($Pn -lt 1) { $Pn = 1 }
  if ($Pn -gt 3) { $Pn = 3 }
  $data = Invoke-BiliApi '/x/v2/reply' @{ type = 1; oid = $Oid; pn = $Pn; ps = 20; sort = 2 }
  if (-not $data) { return $null }
  $replies = @()
  if ($data.replies) { $replies = @($data.replies) }
  $out = @()
  foreach ($r in $replies) {
    $msg = ([string]$r.content.message).Trim()
    if (-not $msg) { continue }
    $out += [pscustomobject]@{
      rpid = [long]$r.rpid
      mid  = [long]$r.mid
      uname = [string]$r.member.uname
      message = $msg
      like = if ($r.like) { [long]$r.like } else { 0 }
      ctime = [long]$r.ctime
    }
  }
  return [pscustomobject]@{
    oid = $Oid
    pn = $Pn
    pageCount = if ($data.page.count) { [long]$data.page.count } else { 1 }
    total = if ($data.page.acount) { [long]$data.page.acount } else { 0 }
    comments = @($out)
  }
}

# 竞品快照落盘：每次同步追一条 {mid,name,follower,likeCount,archiveCount,at}
function Add-CompetitorSnapshot($mid, $name, $stat) {
  if (-not $stat) { return $false }
  $existing = @()
  if (Test-Path $script:competitorSnapshotsPath) {
    try {
      $obj = [System.IO.File]::ReadAllText($script:competitorSnapshotsPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
      if ($obj -and $obj.items) { $existing = @($obj.items) }
    } catch {
      Write-Log 'WARN' "竞品快照读取失败，按空处理: $($_.Exception.Message)"
    }
  }
  $now = Get-Date
  $entry = [pscustomobject]@{
    mid = [long]$mid
    name = [string]$name
    follower = [long]$stat.follower
    likeCount = [long]$stat.likeCount
    archiveCount = [long]$stat.archiveCount
    at = $now.ToString('yyyy-MM-dd HH:mm:ss')
  }
  $newItems = @($existing + $entry)
  # 只保留最近 200 条，避免无限增长
  if ($newItems.Count -gt 200) { $newItems = @($newItems | Select-Object -Last 200) }
  $new = @{ updatedAt = $now.ToString('yyyy-MM-dd HH:mm:ss'); items = $newItems }
  return (Save-JsonAtomic $script:competitorSnapshotsPath $new)
}

function Handle-HotSearch($ctx) {
  $q = (Get-QueryParamUtf8 $ctx 'q').Trim()
  $sort = Get-QueryParamUtf8 $ctx 'sort'
  $limit = 0
  try { $limit = [int](Get-QueryParamUtf8 $ctx 'limit') } catch { $limit = 0 }
  # 空关键词 = 全站热榜（用于「查看当前全网热搜」）；仅限制长度，不再强制必填
  if ($q.Length -gt 64) { Send-Error $ctx 400 'Keyword too long (max 64 chars)'; return }
  if ($limit -lt 1) { $limit = 30 }
  if ($limit -gt 50) { $limit = 50 }
  if ($sort -ne 'latest') { $sort = 'hot' }

  $cacheKey = ($sort + '|' + $q.ToLowerInvariant())
  $now = Get-Date
  # 内存缓存：10 分钟 TTL，命中即返回，避免高频搜索反复打上游
  if ($script:searchCache.ContainsKey($cacheKey)) {
    $cached = $script:searchCache[$cacheKey]
    if (($now - $cached.at).TotalMinutes -lt 10) {
      Send-Json $ctx @{ ok = $true; q = $q; sort = $sort; fetchedAt = $cached.at.ToString('yyyy-MM-dd HH:mm:ss'); cached = $true; items = $cached.items }
      return
    }
  }

  $items = @(Scrape-NewsSearch $q)
  if ($items.Count -eq 0) {
    Send-Json $ctx @{ ok = $false; error = 'No content for this keyword'; items = @() }
    return
  }

  if ($sort -eq 'latest') {
    $withTime = @($items | Where-Object { $_.publishedAt } | Sort-Object -Property ts -Descending)
    $noTime   = @($items | Where-Object { -not $_.publishedAt })
    $sorted = @($withTime + $noTime)
  } else {
    $sorted = @($items | Sort-Object -Property heat -Descending)
  }
  $trimmed = @($sorted | Select-Object -First $limit)

  $script:searchCache[$cacheKey] = @{ at = $now; items = $trimmed }
  Send-Json $ctx @{ ok = $true; q = $q; sort = $sort; fetchedAt = $now.ToString('yyyy-MM-dd HH:mm:ss'); cached = $false; items = $trimmed }
}

function Handle-AI($ctx) {
  # 请求体上限 1MB（防内存耗尽）
  $body = Read-RequestBody $ctx 1048576
  if ($null -eq $body) {
    Send-Error $ctx 413 'Request body too large (max 1MB)'
    return
  }
  $data = $body | ConvertFrom-Json

  $provider = $data.provider
  $apiKey = $data.apiKey
  $model = $data.model
  $messages = $data.messages

  # v1.6：请求里没带 Key 时，用本机 DPAPI 密钥库里的（前端不再持有明文密钥）。
  # 请求里带了 Key 时优先用请求里的 —— 支撑"仅本次会话使用、不落盘"的模式。
  $keySource = 'request'
  if (-not $apiKey -or ($provider -eq 'doubao' -and -not $model)) {
    $store = Read-AiKeyStore
    if (-not $apiKey) {
      if ($provider -eq 'deepseek') { $apiKey = $store.deepseek }
      elseif ($provider -eq 'doubao') { $apiKey = $store.doubao }
      $keySource = 'store'
    }
    if ($provider -eq 'doubao' -and -not $model) { $model = $store.doubaoModel }
  }

  if (-not $apiKey) {
    Send-Json $ctx @{ ok = $false; error = 'API Key not configured'; keySource = 'none' }
    return
  }

  $apiUrl = ''
  if ($provider -eq 'deepseek') {
    $apiUrl = 'https://api.deepseek.com/v1/chat/completions'
    if (-not $model) { $model = 'deepseek-chat' }
  } elseif ($provider -eq 'doubao') {
    $apiUrl = 'https://ark.cn-beijing.volces.com/api/v3/chat/completions'
    if (-not $model) {
      Send-Json $ctx @{ ok = $false; error = 'Doubao requires an Endpoint ID (ep-xxxxxxxx) created in Volcengine Ark. Set it in AI Settings.' }
      return
    }
  } else {
    Send-Json $ctx @{ ok = $false; error = "Unknown provider: $provider" }
    return
  }

  try {
    $reqBody = @{
      model       = $model
      messages    = $messages
      stream      = $false
      temperature = 0.7
    } | ConvertTo-Json -Depth 10

    # 用 HttpWebRequest 而非 Invoke-WebRequest：
    # PS 5.1 的 IWR 在响应头为 application/json（无 charset）时按 ISO-8859-1 解码，
    # 会把中文回复变成乱码。这里显式按 UTF-8 读取响应体。
    $ureq = [System.Net.HttpWebRequest]::Create($apiUrl)
    $ureq.Method = 'POST'
    $ureq.ContentType = 'application/json'
    $ureq.Headers['Authorization'] = "Bearer $apiKey"
    $ureq.Timeout = 60000
    $ureq.ReadWriteTimeout = 60000
    $bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($reqBody)
    $ureq.ContentLength = $bodyBytes.Length
    $reqStream = $ureq.GetRequestStream()
    $reqStream.Write($bodyBytes, 0, $bodyBytes.Length)
    $reqStream.Close()

    try {
      $uresp = $ureq.GetResponse()
      $sr = New-Object System.IO.StreamReader($uresp.GetResponseStream(), [System.Text.Encoding]::UTF8)
      $respText = $sr.ReadToEnd()
      $sr.Close()
      $uresp.Close()
    } catch [System.Net.WebException] {
      # 上游 4xx/5xx：把上游返回的错误 JSON 透出来，前端才能给出可读提示
      $errResp = $_.Exception.Response
      if ($errResp -ne $null) {
        $srErr = New-Object System.IO.StreamReader($errResp.GetResponseStream(), [System.Text.Encoding]::UTF8)
        $respText = $srErr.ReadToEnd()
        $srErr.Close()
        $errResp.Close()
      } else {
        throw
      }
    }

    $respJson = $respText | ConvertFrom-Json
    if ($respJson.error) {
      $upErr = $respJson.error.message
      if (-not $upErr) { $upErr = $respJson.error }
      Send-Json $ctx @{ ok = $false; error = "AI 上游返回错误：$upErr" }
      return
    }
    $content = $respJson.choices[0].message.content
    if (-not $content) {
      Send-Json $ctx @{ ok = $false; error = 'AI 上游返回空内容' }
      return
    }
    Send-Json $ctx @{ ok = $true; content = $content; model = $model; keySource = $keySource }
  } catch {
    $err = $_.Exception.Message
    Send-Json $ctx @{ ok = $false; error = "AI API error: $err" }
  }
}

# ============ Main loop ============
# 非阻塞等待请求 + 周期轮询调度器：
#   - 请求处理与调度都在主 runspace（函数与 $script: 变量全部可见）
#   - 不再使用 Register-ObjectEvent（其 -Action 在独立 runspace 执行，看不到自定义函数）
# 注意：BeginGetContext 的挂起句柄必须与 EndGetContext 配对。超时后要在【同一个】句柄上
# 继续等待，不能重新 Begin（否则请求会完成最老的挂起句柄，造成 EndGetContext 永久阻塞）。

# ============ BE-01：定时抓取移到后台 runspace ============
# 旧实现：调度 tick 在主循环里同步跑抓取，4 个源串行、每个 15s 超时，
# 抓取期间 /api/health、/api/ai 全部排队，页面最长卡约 60 秒。
# 现在把「到期任务的执行」丢进独立 runspace，主循环继续服务请求；
# 子 runspace 通过注入的「函数定义 + 脚本级变量」运行同一份代码，不复制业务逻辑。

$script:bgPS = $null
$script:bgRS = $null
$script:bgHandle = $null
$script:bgTaskName = ''

function New-BgBootstrap {
  $defs = @()
  foreach ($f in Get-ChildItem function:) {
    $file = $null
    try { $file = $f.ScriptBlock.File } catch { $file = $null }
    if ($file -and ($file -like '*_proxy_server.ps1')) {
      $defs += "function global:$($f.Name) {`n$($f.Definition)`n}"
    }
  }
  $vars = @{
    root                = $root
    Port                = $Port
    sources             = $script:sources
    hotCachePath        = $script:hotCachePath
    hotCachePerSource   = $script:hotCachePerSource
    aiKeyPath           = $script:aiKeyPath
    aiKeyEntropy        = $script:aiKeyEntropy
    logPath             = $script:logPath
    logMaxBytes         = $script:logMaxBytes
    scheduleConfigPath  = $script:scheduleConfigPath
    scheduleResultsPath = $script:scheduleResultsPath
    startTime           = $script:startTime
    SCHED_INTERVAL_SEC  = $script:SCHED_INTERVAL_SEC
    # Save-JsonAtomic / Update-HotCacheEntry 都依赖这个不带 BOM 的编码器，
    # 少了它子线程写文件会报「encoding 参数不能为 null」
    utf8NoBom           = $script:utf8NoBom
  }
  return @{ defs = ($defs -join "`n"); vars = $vars }
}

function Start-BackgroundScheduleTask($task) {
  if ($script:bgHandle -and -not $script:bgHandle.IsCompleted) { return $false }
  try {
    if (-not $script:bgBoot) { $script:bgBoot = New-BgBootstrap }
    if ($script:bgRS) { try { $script:bgRS.Close(); $script:bgRS.Dispose() } catch { } }
    $script:bgRS = [System.Management.Automation.Runspaces.RunspaceFactory]::CreateRunspace()
    $script:bgRS.Open()
    $script:bgPS = [PowerShell]::Create()
    $script:bgPS.Runspace = $script:bgRS
    # param 必须是脚本块的第一条语句，所以「函数定义」拼在 param 之后
    $head = 'param($__vars, $__task)'
    $tail = @'
# 注入脚本级变量。函数是用 `function global:` 注入的，它们内部的 $script: 解析到
# 全局作用域，所以这里必须同时写 Global 和 Script 两份，否则路径变量在子线程里是 $null。
foreach ($k in $__vars.Keys) {
  Set-Variable -Name $k -Value $__vars[$k] -Scope Global -Force
  Set-Variable -Name $k -Value $__vars[$k] -Scope Script -Force
}
$r = Invoke-ScheduleTask $__task
$r | ConvertTo-Json -Depth 8 -Compress
'@
    $script:bgPS.AddScript($head + "`n" + $script:bgBoot.defs + "`n" + $tail).AddArgument($script:bgBoot.vars).AddArgument($task) | Out-Null
    $script:bgHandle = $script:bgPS.BeginInvoke()
    $script:bgTaskName = [string]$task.name
    Write-Log 'INFO' "后台执行任务 '$($task.name)'（不阻塞请求）"
    return $true
  } catch {
    Write-Log 'WARN' "后台 runspace 启动失败，退回同步执行: $($_.Exception.Message)"
    return $false
  }
}

# 每轮 tick 调用：后台任务跑完就收结果，写回调度结果文件
function Complete-BackgroundTask {
  if (-not $script:bgHandle) { return }
  if (-not $script:bgHandle.IsCompleted) { return }
  $output = $null
  try { $output = $script:bgPS.EndInvoke($script:bgHandle) } catch {
    Write-Log 'ERROR' "后台任务失败: $($_.Exception.Message)"
  }
  # 子 runspace 里抛的异常进的是 Streams.Error，不会出现在 EndInvoke 的返回值里；
  # 不主动读一遍就会「任务跑了但没有任何结果」，日志上还完全看不出来。
  try {
    foreach ($er in $script:bgPS.Streams.Error) {
      Write-Log 'ERROR' "后台任务内部异常: $($er.ToString())"
    }
  } catch { }
  try {
    $text = ($output | ForEach-Object { [string]$_ }) -join ''
    if ($text) {
      $r = $text | ConvertFrom-Json
      $results = Load-ScheduleResults
      $results.results = @($r) + @($results.results | Select-Object -First 99)
      Save-ScheduleResults $results | Out-Null
    } else {
      Write-Log 'WARN' '后台任务没有返回结果（详见上面的内部异常）'
    }
  } catch {
    Write-Log 'ERROR' "后台任务结果写入失败: $($_.Exception.Message)"
  }
  try { $script:bgPS.Dispose() } catch { }
  try { $script:bgRS.Close(); $script:bgRS.Dispose() } catch { }
  $script:bgPS = $null; $script:bgRS = $null; $script:bgHandle = $null
  Write-Log 'INFO' '后台任务结束'
}

function Invoke-SchedulerTick() {
  Complete-BackgroundTask
  if (((Get-Date) - $script:schedulerLastCheck).TotalSeconds -ge $script:SCHED_INTERVAL_SEC) {
    $script:schedulerLastCheck = Get-Date
    try { Check-And-Run-Schedules } catch {
      Write-Log 'ERROR' "调度器异常: $($_.Exception.Message)"
      Write-Host "[Scheduler] error: $($_.Exception.Message)" -ForegroundColor Red
    }
  }
}

Write-Log 'INFO' "服务启动 v$($script:version) · 端口 $Port · 根目录 $root"

try {
  while ($listener.IsListening) {
    try {
      $async = $listener.BeginGetContext($null, $null)
    } catch {
      Write-Log 'ERROR' "BeginGetContext 失败，1 秒后重试: $($_.Exception.Message)"
      Start-Sleep -Milliseconds 1000
      continue
    }
    # 在同一个挂起句柄上等待，每 500ms 醒来跑一次调度 tick
    while (-not $async.AsyncWaitHandle.WaitOne(500)) {
      if (-not $listener.IsListening) { break }
      Invoke-SchedulerTick
    }
    if (-not $listener.IsListening) { break }

    # 客户端提前断开时 EndGetContext 会抛异常；此前没有任何捕获，整个进程随之退出（D1）
    $ctx = $null
    try { $ctx = $listener.EndGetContext($async) }
    catch {
      Write-Log 'WARN' "EndGetContext 异常（多为客户端提前断开）: $($_.Exception.Message)"
      continue
    }
    if (-not $ctx) { continue }

    $req = $ctx.Request
    $resp = $ctx.Response
    $path = $req.Url.AbsolutePath
    $method = $req.HttpMethod
    # HEAD：浏览器预检 / 内嵌预览 / 外部监控探活常用，与 GET 同路由但**不回响应体**。
    # 旧实现让 HEAD 落到静态分支照常写 body，HttpListener 会抛协议异常 → 连接被
    # 直接掐断（curl 表现为 "Empty reply from server"，code 000）。工具侧就会
    # 误判「服务没起」。这里只标记，不改变 $method，避免 /api/* 的 GET 分支被误命中。
    $isHead = ($method -eq 'HEAD')

    # 请求级异常隔离：单个请求的异常不再能带走整个服务
    try {

      # Host 头校验（防 DNS rebinding 等绑定类攻击）
      if (-not (Test-HostAllowed $ctx)) {
        $resp.StatusCode = 403
        $resp.Close()
        continue
      }

      # CORS preflight
      if ($method -eq 'OPTIONS') {
        Set-Cors $ctx $resp
        $resp.StatusCode = 204
        $resp.Close()
        continue
      }

      # API routes
      # SEC-01：令牌下发口。只认同源页面，跨源页面即使能发请求也读不到响应体。
      if ($path -eq '/api/token' -and $method -eq 'GET') {
        if (-not (Test-SameOrigin $ctx)) {
          Send-Error $ctx 403 'Token is only issued to the page served by this server'
          continue
        }
        Send-Json $ctx @{ ok = $true; token = $script:apiToken }
        continue
      }

      # 除 /api/health 外，所有 API 都要带令牌
      if ($path -like '/api/*' -and -not (Test-ApiToken $ctx)) {
        Write-Log 'WARN' "拒绝无令牌的 API 调用: $method $path (Origin=$($req.Headers['Origin']))"
        Send-Error $ctx 401 'Missing or invalid X-API-Token'
        continue
      }

      if ($path -eq '/api/scrape' -and $method -eq 'GET') {
        Handle-Scrape $ctx
        continue
      }
      if ($path -eq '/api/ai' -and $method -eq 'POST') {
        Handle-AI $ctx
        continue
      }
      if ($path -eq '/api/health' -and $method -eq 'GET') {
        Send-Json $ctx @{ ok = $true; server = 'proxy'; version = $script:version; scheduler = $true; rootId = $script:rootId }
        continue
      }

      # AI 密钥库（v1.6）：GET 只回"是否已配置"，POST 写入 DPAPI 文件 / 清除
      if ($path -eq '/api/ai-key' -and $method -eq 'GET') {
        Send-Json $ctx (Get-AiKeyStatus)
        continue
      }
      if ($path -eq '/api/ai-key' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 65536
        if ($null -eq $body) {
          Send-Error $ctx 413 'Request body too large (max 64KB)'
          continue
        }
        try { $kd = $body | ConvertFrom-Json } catch {
          Send-Error $ctx 400 'Invalid JSON'
          continue
        }
        $store = Read-AiKeyStore

        if ($kd.clear) {
          # clear: true / 'all' 清全部；也可以只清某个 provider
          $which = [string]$kd.clear
          if ($which -eq 'deepseek' -or $which -eq 'all') { $store.deepseek = '' }
          if ($which -eq 'doubao'   -or $which -eq 'all') { $store.doubao = ''; $store.doubaoModel = '' }
        }
        # 空字符串表示"保持不变"，避免用户在设置页留空就把已存的 Key 抹掉
        if ($kd.deepseek)    { $store.deepseek = ([string]$kd.deepseek).Trim() }
        if ($kd.doubao)      { $store.doubao = ([string]$kd.doubao).Trim() }
        if ($null -ne $kd.doubaoModel) { $store.doubaoModel = ([string]$kd.doubaoModel).Trim() }

        $okWrite = Write-AiKeyStore $store
        if (-not $okWrite) {
          Send-Error $ctx 500 'Failed to write key store'
          continue
        }
        Write-Log 'INFO' 'AI 密钥库已更新（DPAPI）'
        Send-Json $ctx (Get-AiKeyStatus)
        continue
      }

      # Schedule config API
      if ($path -eq '/api/schedule-config') {
        if ($method -eq 'GET') {
          Send-Json $ctx @{ ok = $true; config = (Load-ScheduleConfig) }
          continue
        }
        if ($method -eq 'POST') {
          $body = Read-RequestBody $ctx 1048576
          if ($null -eq $body) {
            Send-Error $ctx 413 'Request body too large (max 1MB)'
            continue
          }
          try { $config = $body | ConvertFrom-Json } catch {
            Send-Error $ctx 400 'Invalid JSON'
            continue
          }
          # BE-02：旧实现拿到什么就存什么。收到 `{}`（或任何没有 tasks 的 JSON）
          # 会写出一份 tasks 为空的配置，把用户的定时任务静默清空。
          if (-not (Test-ScheduleConfigShape $config)) {
            Send-Error $ctx 400 'Config must be an object with a "tasks" array'
            continue
          }
          $ok = Save-ScheduleConfig $config
          Send-Json $ctx @{ ok = $ok; message = if ($ok) { 'Config saved' } else { 'Failed to save' } }
          continue
        }
      }

      # Schedule results API
      if ($path -eq '/api/schedule-results' -and $method -eq 'GET') {
        Send-Json $ctx @{ ok = $true; data = (Load-ScheduleResults) }
        continue
      }

      # 关键词搜索：任意主题按关键词抓取最新/最热内容（v1.8）
      if ($path -eq '/api/hot-search' -and $method -eq 'GET') {
        Handle-HotSearch $ctx
        continue
      }

      # ============ B站公开数据（v1.9） ============
      if ($path -eq '/api/bili/hot-search' -and $method -eq 'GET') {
        $items = @(Scrape-BiliHotSearch)
        if ($items.Count -eq 0) {
          Send-Json $ctx @{ ok = $false; error = 'B站热搜抓取失败或暂被限流'; items = @() }
        } else {
          Update-HotCacheEntry 'bili' $items | Out-Null
          Send-Json $ctx @{ ok = $true; count = $items.Count; items = $items }
        }
        continue
      }
      if ($path -eq '/api/bili/ranking' -and $method -eq 'GET') {
        $rid = Get-IntParam $ctx 'rid' 0 0 500
        $type = (Get-QueryParamUtf8 $ctx 'type').Trim()
        if (-not $type) { $type = 'all' }
        $items = @(Scrape-BiliRanking $rid $type)
        if ($items.Count -eq 0) {
          Send-Json $ctx @{ ok = $false; error = 'B站排行榜抓取失败或暂被限流'; items = @() }
        } else {
          Update-HotCacheEntry 'bili' $items | Out-Null
          Send-Json $ctx @{ ok = $true; count = $items.Count; items = $items }
        }
        continue
      }
      if ($path -eq '/api/bili/popular' -and $method -eq 'GET') {
        $items = @(Scrape-BiliPopular)
        if ($items.Count -eq 0) {
          Send-Json $ctx @{ ok = $false; error = 'B站热门抓取失败或暂被限流'; items = @() }
        } else {
          Update-HotCacheEntry 'bili' $items | Out-Null
          Send-Json $ctx @{ ok = $true; count = $items.Count; items = $items }
        }
        continue
      }
      if ($path -eq '/api/bili/up-stat' -and $method -eq 'GET') {
        $mid = 0
        try { $mid = [long](Get-QueryParamUtf8 $ctx 'mid') } catch { $mid = 0 }
        if ($mid -le 0) { Send-Error $ctx 400 'Invalid mid'; continue }
        $stat = Scrape-BiliUpStat $mid
        if (-not $stat) {
          Send-Json $ctx @{ ok = $false; error = 'UP 主数据抓取失败或暂被限流'; data = $null }
        } else {
          Send-Json $ctx @{ ok = $true; data = $stat }
        }
        continue
      }
      if ($path -eq '/api/bili/video-stat' -and $method -eq 'GET') {
        $bvid = (Get-QueryParamUtf8 $ctx 'bvid').Trim()
        if (-not $bvid -or $bvid.Length -gt 32) { Send-Error $ctx 400 'Invalid bvid'; continue }
        $stat = Scrape-BiliVideoStat $bvid
        if (-not $stat) {
          Send-Json $ctx @{ ok = $false; error = '视频数据抓取失败或暂被限流'; data = $null }
        } else {
          Send-Json $ctx @{ ok = $true; data = $stat }
        }
        continue
      }
      # 生成一次性配对码（同源页面调用，带 X-API-Token）
      if ($path -eq '/api/bili/pair-code' -and $method -eq 'POST') {
        $code = New-PairCode
        Send-Json $ctx @{ ok = $true; code = $code; ttlMinutes = $script:pairCodeTtlMin
                          expiresAt = $script:pairCodeAt.AddMinutes($script:pairCodeTtlMin).ToString('yyyy-MM-dd HH:mm:ss') }
        continue
      }

      # 浏览器脚本推送导入（v1.9.2）：在 bilibili.com 页面控制台跑脚本，
      # fetch 同源接口拿到自己的投稿数据后 POST 到这里。这样绕开 SESSDATA 的
      # HttpOnly 限制（浏览器自己发请求，天然带 Cookie），也不暴露 Cookie 明文。
      if ($path -eq '/api/bili/import' -and $method -eq 'POST') {
        # v1.9.6：整个端点包 try/catch —— 任何意外都返回可读错误，
        # 而不是让外层兜底变成 500「internal server error」（用户无法自查）。
        try {
        $body = Read-RequestBody $ctx 4194304
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 4MB)'; continue }
        try { $d = $body | ConvertFrom-Json } catch { Send-Error $ctx 400 'Invalid JSON'; continue }
        if (-not $d.videos -or @($d.videos).Count -eq 0) {
          Send-Error $ctx 400 'videos is required'
          continue
        }
        # 落盘到 pending 文件，前端下次加载时合并（不做服务端业务逻辑，保持在浏览器 localStorage 单一真源）
        $pendingPath = Join-Path $root '_bili_pending_import.json'
        $payload = @{
          receivedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
          owner = [string]$d.owner
          ownerMid = [string]$d.ownerMid
          videos = @($d.videos)
        }
        # v1.9.5：账号统计（粉丝数 / 总获赞 / 投稿数）—— 浏览器脚本用 card 接口拉取
        # v1.9.6：**必须逐个字段安全转换**。B站 card 接口里 card.attentions 是数组，
        # 早期脚本把它当数字塞进 following，直接 [long] 强转会抛
        # 「无法将 System.Object[] 转换为 System.Int64」→ 整个请求 500。
        # 这里统一用 ConvertTo-SafeLong，任何非数字/数组/对象都退化为 0，绝不因脏数据崩掉整批推送。
        if ($d.stats) {
          try {
            $st = $d.stats
            $payload.stats = @{
              name = [string]$st.name
              follower = (ConvertTo-CountLong $st.follower)
              following = (ConvertTo-CountLong $st.following)
              likeNum = (ConvertTo-CountLong $st.likeNum)
              archiveCount = (ConvertTo-CountLong $st.archiveCount)
              level = (ConvertTo-SafeInt $st.level)
              face = [string]$st.face
              sign = [string]$st.sign
            }
          } catch {
            # 统计解析失败不影响视频数据落盘（视频才是主体，统计是加分项）
            Write-Log 'WARN' "stats 解析失败（已忽略，视频数据照常保存）: $($_.Exception.Message)"
          }
        }
        $saved = Save-JsonAtomic $pendingPath $payload
        $statMsg = if ($payload.stats) { " follower=$($payload.stats.follower) likeNum=$($payload.stats.likeNum)" } else { '' }
        Write-Log 'INFO' "浏览器推送 B站数据: owner=$($d.owner) mid=$($d.ownerMid) count=$(@($d.videos).Count)$statMsg saved=$saved"
        $out = @{ ok = $true; saved = $saved; count = @($d.videos).Count; owner = [string]$d.owner; hasStats = [bool]$payload.stats }
        Send-Json $ctx $out
        continue
        } catch {
          # 明确告知失败环节，方便用户/开发者定位，不再只回 500
          $msg = $_.Exception.Message
          Write-Log 'ERROR' "B站导入失败: $msg"
          try { Send-Error $ctx 500 ("B站导入失败: " + $msg) } catch { }
          continue
        }
      }
      if ($path -eq '/api/bili/pending-import' -and $method -eq 'GET') {
        $pendingPath = Join-Path $root '_bili_pending_import.json'
        if (Test-Path $pendingPath) {
          try {
            $raw = [System.IO.File]::ReadAllText($pendingPath, [Text.Encoding]::UTF8)
            $obj = $raw | ConvertFrom-Json
            Send-Json $ctx @{ ok = $true; exists = $true; data = $obj }
          } catch {
            Send-Json $ctx @{ ok = $false; exists = $false; error = $_.Exception.Message }
          }
        } else {
          Send-Json $ctx @{ ok = $true; exists = $false; data = $null }
        }
        continue
      }
      if ($path -eq '/api/bili/pending-import' -and $method -eq 'DELETE') {
        $pendingPath = Join-Path $root '_bili_pending_import.json'
        try { if (Test-Path $pendingPath) { Remove-Item $pendingPath -Force } } catch {}
        Send-Json $ctx @{ ok = $true; cleared = $true }
        continue
      }

      # v2.6.2：抖音 / 小红书登录态抓取 —— 浏览器脚本在已登录的帖子页运行，
      # 由浏览器自己发请求（天然带 Cookie），把帖子真实数据 POST 到这里落盘，
      # 前端「自动抓取填表」读取后自动填入样本表单。与 B站 import 同一套配对码。
      if ($path -eq '/api/social/import' -and $method -eq 'POST') {
        try {
        $body = Read-RequestBody $ctx 1048576
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 1MB)'; continue }
        try { $d = $body | ConvertFrom-Json } catch { Send-Error $ctx 400 'Invalid JSON'; continue }
        $platform = ([string]$d.platform).ToLowerInvariant()
        if ($platform -notin @('xhs','dy')) { Send-Error $ctx 400 'platform must be xhs or dy'; continue }
        if (-not $d.title) { Send-Error $ctx 400 'title is required'; continue }
        $pendingPath = Join-Path $root ('_social_pending_' + $platform + '.json')
        $payload = @{
          receivedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
          platform = $platform
          url = [string]$d.url
          title = [string]$d.title
          author = [string]$d.author
          followers = [string]$d.followers
          likes = [string]$d.likes
          saves = [string]$d.saves
          comments = [string]$d.comments
          pubDate = [string]$d.pubDate
          desc = [string]$d.desc
        }
        $saved = Save-JsonAtomic $pendingPath $payload
        Write-Log 'INFO' "浏览器推送社交数据: $platform title=$($payload.title) saved=$saved"
        Send-Json $ctx @{ ok = $true; saved = $saved; platform = $platform }
        continue
        } catch {
          $msg = $_.Exception.Message
          Write-Log 'ERROR' "社交导入失败: $msg"
          try { Send-Error $ctx 500 ("社交导入失败: " + $msg) } catch { }
          continue
        }
      }
      # v2.6.4：账号主页数据回传（昵称 / 粉丝数 / 简介 / 作品数）
      # 与帖子抓取分开落盘：帖子走 _social_pending_<platform>.json，
      # 账号走 _social_account_pending.json，互不覆盖。
      if ($path -eq '/api/social/account-import' -and $method -eq 'POST') {
        try {
          $body = Read-RequestBody $ctx 131072
          if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 128KB)'; continue }
          try { $d = $body | ConvertFrom-Json } catch { Send-Error $ctx 400 'Invalid JSON'; continue }
          $platform = ([string]$d.platform).ToLowerInvariant()
          if ($platform -notin @('xhs','dy')) { Send-Error $ctx 400 'platform must be xhs or dy'; continue }
          if (-not $d.name -and -not $d.followers) {
            Send-Error $ctx 400 'name or followers is required'; continue
          }
          $pendingPath = Join-Path $root '_social_account_pending.json'
          $payload = @{
            receivedAt = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
            platform   = $platform
            userUrl    = [string]$d.userUrl
            userId     = [string]$d.userId
            name       = [string]$d.name
            followers  = [string]$d.followers
            desc       = [string]$d.desc
            notes      = [string]$d.notes
          }
          $saved = Save-JsonAtomic $pendingPath $payload
          Write-Log 'INFO' "浏览器推送账号数据: $platform name=$($payload.name) fans=$($payload.followers) saved=$saved"
          Send-Json $ctx @{ ok = $true; saved = $saved; platform = $platform }
          continue
        } catch {
          $msg = $_.Exception.Message
          Write-Log 'ERROR' "账号数据导入失败: $msg"
          try { Send-Error $ctx 500 ("账号数据导入失败: " + $msg) } catch { }
          continue
        }
      }
      # 取回账号数据（拿到即清，一次性）
      if ($path -eq '/api/social/account-pending' -and $method -eq 'GET') {
        $pendingPath = Join-Path $root '_social_account_pending.json'
        if (Test-Path $pendingPath) {
          try {
            $raw = [System.IO.File]::ReadAllText($pendingPath, [Text.Encoding]::UTF8)
            $obj = $raw | ConvertFrom-Json
            try { Remove-Item $pendingPath -Force } catch {}
            Send-Json $ctx @{ ok = $true; exists = $true; data = $obj }
          } catch {
            Send-Json $ctx @{ ok = $false; exists = $false; error = $_.Exception.Message }
          }
        } else {
          Send-Json $ctx @{ ok = $true; exists = $false; data = $null }
        }
        continue
      }

      # 取回社交平台待导入的样本（拿到即清，一次性）
      if ($path -eq '/api/social/pending' -and $method -eq 'GET') {
        $platform = (Get-QueryParamUtf8 $ctx 'platform').ToLowerInvariant()
        if ($platform -notin @('xhs','dy')) { Send-Error $ctx 400 'platform must be xhs or dy'; continue }
        $pendingPath = Join-Path $root ('_social_pending_' + $platform + '.json')
        if (Test-Path $pendingPath) {
          try {
            $raw = [System.IO.File]::ReadAllText($pendingPath, [Text.Encoding]::UTF8)
            $obj = $raw | ConvertFrom-Json
            try { Remove-Item $pendingPath -Force } catch {}
            Send-Json $ctx @{ ok = $true; exists = $true; data = $obj }
          } catch {
            Send-Json $ctx @{ ok = $false; exists = $false; error = $_.Exception.Message }
          }
        } else {
          Send-Json $ctx @{ ok = $true; exists = $false; data = $null }
        }
        continue
      }

      # 批量按 BV 号抓取视频详情（前端粘贴链接/号用；单批上限 50）
      if ($path -eq '/api/bili/batch-videos' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 262144
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 256KB)'; continue }
        try { $d = $body | ConvertFrom-Json } catch { Send-Error $ctx 400 'Invalid JSON'; continue }
        $rawList = @()
        if ($d.bvids) { $rawList = @($d.bvids) }
        if ($rawList.Count -eq 0) { Send-Error $ctx 400 'bvids is required'; continue }
        if ($rawList.Count -gt 50) { $rawList = @($rawList | Select-Object -First 50) }
        # 逐个校验格式，防止异常输入
        $clean = @()
        foreach ($x in $rawList) {
          $s = ([string]$x).Trim()
          if ($s -match '^[Bb][Vv][A-Za-z0-9]{10}$' -or $s -match '^[Aa][Vv]\d+$') { $clean += $s }
        }
        if ($clean.Count -eq 0) { Send-Error $ctx 400 'No valid BV id in request'; continue }
        $res = Get-BiliBatchVideos $clean 50
        Send-Json $ctx @{ ok = $true; count = $res.items.Count; items = $res.items; errors = $res.errors; requested = $res.requested }
        continue
      }

      # UP 主投稿列表（WBI 签名；被风控时 blocked=true，前端应提示改用链接方式）
      if ($path -eq '/api/bili/up-videos' -and $method -eq 'GET') {
        $mid = 0
        try { $mid = [long](Get-QueryParamUtf8 $ctx 'mid') } catch { $mid = 0 }
        if ($mid -le 0) { Send-Error $ctx 400 'Invalid mid'; continue }
        $ps = Get-IntParam $ctx 'ps' 30 1 50
        $pn = Get-IntParam $ctx 'pn' 1 1 20
        $kw = (Get-QueryParamUtf8 $ctx 'keyword').Trim()
        $res = Scrape-BiliUpVideos $mid $ps $pn $kw
        if (-not $res) {
          Send-Json $ctx @{ ok = $false; error = '投稿列表抓取失败'; blocked = $true; items = @() }
        } elseif ($res.blocked) {
          Send-Json $ctx @{ ok = $false; blocked = $true; reason = $res.reason; error = 'B站风控拦截：未登录状态无法拉取投稿列表，请改用「粘贴视频链接」方式'; items = @() }
        } else {
          Send-Json $ctx @{ ok = $true; blocked = $false; total = $res.total; count = $res.items.Count; items = $res.items }
        }
        continue
      }

      if ($path -eq '/api/bili/comments' -and $method -eq 'GET') {
        $oid = 0
        try { $oid = [long](Get-QueryParamUtf8 $ctx 'oid') } catch { $oid = 0 }
        $pn = Get-IntParam $ctx 'pn' 1 1 3
        if ($oid -le 0) { Send-Error $ctx 400 'Invalid oid'; continue }
        $res = Scrape-BiliComments $oid $pn
        if (-not $res) {
          Send-Json $ctx @{ ok = $false; error = '评论抓取失败或暂被限流'; data = $null }
        } else {
          Send-Json $ctx @{ ok = $true; data = $res }
        }
        continue
      }
      # 竞品快照：前端录入竞品后调用，抓粉丝/获赞/投稿并追加快照
      if ($path -eq '/api/bili/competitor-snapshot' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 1048576
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 1MB)'; continue }
        try { $d = $body | ConvertFrom-Json } catch { Send-Error $ctx 400 'Invalid JSON'; continue }
        $mid = 0
        try { $mid = [long]$d.mid } catch { $mid = 0 }
        if ($mid -le 0) { Send-Error $ctx 400 'Invalid mid'; continue }
        $name = [string]$d.name
        $stat = Scrape-BiliUpStat $mid
        if (-not $stat) {
          Send-Json $ctx @{ ok = $false; error = 'UP 主数据抓取失败或暂被限流'; data = $null }
        } else {
          $saved = Add-CompetitorSnapshot $mid $name $stat
          Send-Json $ctx @{ ok = $true; saved = $saved; data = $stat }
        }
        continue
      }
      if ($path -eq '/api/bili/competitor-snapshots' -and $method -eq 'GET') {
        $items = @()
        $updatedAt = ''
        if (Test-Path $script:competitorSnapshotsPath) {
          try {
            $obj = [System.IO.File]::ReadAllText($script:competitorSnapshotsPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($obj) {
              if ($obj.items) { $items = @($obj.items) }
              if ($obj.updatedAt) { $updatedAt = [string]$obj.updatedAt }
            }
          } catch { Write-Log 'WARN' "竞品快照读取失败: $($_.Exception.Message)" }
        }
        Send-Json $ctx @{ ok = $true; updatedAt = $updatedAt; items = $items }
        continue
      }

      # 本地备份：业务数据落本机磁盘（不做云），换浏览器/清缓存后可从「数据导入」恢复
      if ($path -eq '/api/local-backup' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 5242880
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 5MB)'; continue }
        $saved = Save-LocalBackup $body
        Send-Json $ctx @{ ok = $saved }
        continue
      }
      if ($path -eq '/api/local-backup' -and $method -eq 'GET') {
        $latest = Get-LatestLocalBackup
        if ($null -eq $latest) {
          Send-Json $ctx @{ ok = $false; error = 'no backup' }
        } else {
          Send-Json $ctx @{ ok = $true; time = $latest.time.ToString('yyyy-MM-dd HH:mm:ss'); state = $latest.content }
        }
        continue
      }

      # GitHub 同步凭据（DPAPI 托管，前端不再明文持久化 token）
      if ($path -eq '/api/gh-token' -and $method -eq 'GET') {
        $store = Read-GhTokenStore
        $reveal = Get-QueryParamUtf8 $ctx 'reveal'
        $out = @{
          ok         = $true
          configured = [bool]($store.token -ne '')
          repo       = $store.repo
          branch     = $store.branch
          path       = $store.path
          updatedAt  = $store.updatedAt
          storage    = 'dpapi-current-user'
        }
        # 默认不回传 token；仅前端会话内取用时带 reveal=1（仍需 X-API-Token 通过，已在上方统一校验）
        if ($reveal -eq '1' -and $store.token) { $out.token = $store.token }
        Send-Json $ctx $out
        continue
      }
      if ($path -eq '/api/gh-token' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 65536
        if ($null -eq $body) { Send-Error $ctx 413 'Request body too large (max 64KB)'; continue }
        try {
          $d = $body | ConvertFrom-Json
          $saved = Write-GhTokenStore ([string]$d.token) ([string]$d.repo) ([string]$d.branch) ([string]$d.path)
          Send-Json $ctx @{ ok = $saved }
        } catch {
          Send-Error $ctx 400 ('invalid json: ' + $_.Exception.Message)
        }
        continue
      }

      # Hot cache API：页面启动/切到热点页时从这里合入定时任务抓到（以及手动抓取）的条目
      if ($path -eq '/api/hot-cache' -and $method -eq 'GET') {
        $cache = Load-HotCache
        Send-Json $ctx @{
          ok        = $true
          updatedAt = [string]$cache.updatedAt
          today     = (Get-Date).ToString('yyyy-MM-dd')
          sources   = @($cache.sources)
        }
        continue
      }

      # Schedule manual run API
      if ($path -eq '/api/schedule-run' -and $method -eq 'POST') {
        $body = Read-RequestBody $ctx 1048576
        if ($null -eq $body) {
          Send-Error $ctx 413 'Request body too large (max 1MB)'
          continue
        }
        $reqData = $body | ConvertFrom-Json
        $task = $reqData.task
        if ($task -and $task.type -eq 'custom-fetch' -and $task.url -and -not (Test-UrlAllowed $task.url)) {
          Send-Error $ctx 400 "Task URL not allowed (private/loopback/non-http targets are blocked)"
          continue
        }
        $result = Invoke-ScheduleTask $task
        # 先执行（内部 Add-ScheduleLog 已落盘），再加载、追加、保存 —— 与 Check-And-Run-Schedules 一致
        $results = Load-ScheduleResults
        $results.results = @($result) + @($results.results | Select-Object -First 99)
        Save-ScheduleResults $results | Out-Null
        Send-Json $ctx @{ ok = $true; result = $result }
        continue
      }

      # Schedule status API
      if ($path -eq '/api/schedule-status' -and $method -eq 'GET') {
        $config = Load-ScheduleConfig
        $results = Load-ScheduleResults
        $now = Get-Date
        $taskStatus = @()
        foreach ($task in @($config.tasks)) {
          $nextRun = $null
          try { $nextRun = Get-TaskNextRun $task } catch { $nextRun = $null }
          $taskStatus += @{
            id = $task.id
            name = $task.name
            enabled = $task.enabled
            nextRun = if ($nextRun) { $nextRun.ToString('yyyy-MM-dd HH:mm:ss') } else { '' }
            lastRun = $task.lastRun
          }
        }
        Send-Json $ctx @{ ok = $true; tasks = $taskStatus; schedulerRunning = $script:scheduleRunning }
        continue
      }

      # Static files
      # BE-06：AbsolutePath 是百分号编码的（/中文文件.js → /%E4%B8%AD...），
      # 旧实现直接拼路径，中文/空格文件名必然 404。先解码，解码失败再退回原值。
      $routePath = $path
      try { $routePath = [System.Uri]::UnescapeDataString($path) } catch { $routePath = $path }
      if ($routePath -eq '/' -or $routePath -eq '/analytics-platform.html') {
        $filePath = Join-Path $root 'analytics-platform.html'
      } else {
        $filePath = Join-Path $root $routePath.TrimStart('/')
      }

      # 路径规范化校验：解析后必须仍位于 $root 内（防目录穿越）
      # SEC-02：旧实现用 StartsWith($rootFull) 无尾分隔符，
      # `..\数据分析平台-evil\x` 这类兄弟目录会被误判为「在根目录内」。
      $sep = [System.IO.Path]::DirectorySeparatorChar
      $rootFull = [System.IO.Path]::GetFullPath($root).TrimEnd($sep)
      $fileFull = [System.IO.Path]::GetFullPath($filePath)
      $inside = ($fileFull -eq $rootFull) -or
                ($fileFull.StartsWith($rootFull + $sep, [System.StringComparison]::OrdinalIgnoreCase))
      if (-not $inside) {
        Write-Log 'WARN' "拒绝越界路径访问: $routePath"
        $resp.StatusCode = 403
        $resp.Close()
        continue
      }

      if (Test-Path $fileFull -PathType Leaf) {
        $ext = [System.IO.Path]::GetExtension($fileFull)
        # 不通过 HTTP 暴露脚本与内部配置：本机进程虽可直读磁盘，但没有理由让页面能取到
        $name = [System.IO.Path]::GetFileName($fileFull)
        $blockedExt = @('.ps1', '.bat', '.cmd', '.psm1', '.psd1', '.log', '.py', '.sh', '.vbs', '.reg', '.zip', '.tmp', '.bak', '.dat')
        # SEC-02：`_` 开头的一律是内部文件（_ai_key.dat / _schedule_config.json / _hot_cache.json / 日志），
        # 旧黑名单漏了 .dat，加密密钥文件能被直接下载。
        # v1.9.2：`.workbuddy/` 是开发者工作区（memory 笔记、tests、tmp），
        # 不该通过 HTTP 暴露；但 `bili-sync.js` 是给用户复制的公开脚本，单独放根目录。
        $relPath = $fileFull.Substring($rootFull.Length).TrimStart('\', '/')
        $isWorkbuddy = $relPath -like '.workbuddy\*' -or $relPath -like '.workbuddy/*'
        if ($ext -in $blockedExt -or $name.StartsWith('_') -or $isWorkbuddy) {
          $resp.StatusCode = 404
          $resp.Close()
          continue
        }
        $bytes = [System.IO.File]::ReadAllBytes($fileFull)
        $resp.ContentType = (Get-MimeType $ext)
        $resp.Headers['Cache-Control'] = 'no-cache, must-revalidate'
        $resp.ContentLength64 = $bytes.Length
        if ($isHead) {
          # HEAD 只回头部（Content-Length 照实给），写 body 会让 HttpListener 抛
          # 协议异常并直接断开连接，探活工具就会误判成「端口没人听」。
          $resp.OutputStream.Close()
        } else {
          $resp.OutputStream.Write($bytes, 0, $bytes.Length)
          $resp.OutputStream.Close()
        }
      } else {
        $resp.StatusCode = 404
        $resp.Close()
      }
    } catch {
      Write-Log 'ERROR' "请求处理异常 $method $path : $($_.Exception.Message)"
      try {
        $resp.StatusCode = 500
        Send-Json $ctx @{ ok = $false; error = 'internal server error' }
      } catch {
        try { $resp.Abort() } catch { }
      }
    }
  }
} catch {
  Write-Log 'ERROR' "主循环异常退出: $($_.Exception.Message)"
  Write-Log 'ERROR' $_.ScriptStackTrace
} finally {
  Write-Log 'INFO' '服务停止'
  if ($listener.IsListening) { $listener.Stop() }
  $listener.Close()
  Write-Host "Proxy server stopped" -ForegroundColor DarkGray
}
