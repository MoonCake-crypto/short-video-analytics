# 项目长期约定

## 技术栈
- 单文件前端：`analytics-platform.html`（原生 JS + ECharts，无构建）
- 本机代理：`_proxy_server.ps1`（PowerShell 5.1 + HttpListener，端口 8765）
- 启动入口：`启动数据分析平台.bat` → `_launcher.ps1`

## 必须遵守
- **`_proxy_server.ps1` 必须保存为 UTF-8 with BOM**。PS 5.1 读无 BOM 的 UTF-8 会按 GBK 解码中文，导致语法错误（报错行号会指向完全无关的位置）。编辑后务必校验 `b[:3] == b'\xef\xbb\xbf'` 并跑 `Parser::ParseFile`。
- **Edit 改 `.ps1` 后要查 BOM 前 6 字节 `b[:6].hex()`**：正常是 `efbbbf` + 内容（`efbbbf23204c`=`# L`）。出现 `efbbbfc3afc2bb...` 是「双重 BOM」（BOM 被二次 UTF-8 编码的 mojibake）——PowerShell 会把第二段当脚本内容，`$Port` 参数静默解析失败、服务启动 16ms 即停、stderr 报 `无法将"###"项识别为 cmdlet`。修法：去开头所有非 `#` 字节再 `b'\xef\xbb\xbf'+clean`。
- **PS1 读 URL 查询参数一律用 `Get-QueryParamUtf8($ctx,$name)`，禁止 `$ctx.Request.QueryString[...]`**。HttpListener 的 QueryString 在中文 Windows 按 ANSI(GBK) 解码 URL 编码的 UTF-8 字节 → 中文参数必乱码（「地震」→「鍦伴渿」）。该函数从 `$ctx.Request.Url.Query`（原始转义串）`-split '&'`+`-split '=',2` 取转义值，再 `[System.Uri]::UnescapeDataString()`。
- PS 5.1 的 `Invoke-WebRequest` 对 `application/json`（无 charset）按 ISO-8859-1 解码 → 中文乱码。所有取 JSON 的请求用 `HttpWebRequest` + `StreamReader(stream, UTF8)`。
- `HttpListener` 需同时注册 `localhost` 与 `127.0.0.1` 前缀，否则用 IP 访问会 400。
- `BeginGetContext` 的挂起句柄必须与 `EndGetContext` 配对；超时后在**同一个**句柄上继续 `WaitOne`，不能重复 `Begin`（会永久阻塞）。
- **助手拉起常驻服务只能用 `run_in_background` 的后台任务**：`Start-Process` 虽能成功，但子进程会随该次 tool call 结束被回收（日志里看不到「服务停止」，属于被杀而非优雅退出）。用户侧正常运行方式是双击 bat（从 Explorer 派生，不受此限）。
- **凡是含中文的 `.ps1` 都必须 UTF-8 with BOM**，不仅 `_proxy_server.ps1`。`Write` 工具写出的是无 BOM，写完要补。`启动数据分析平台.bat` 反过来：纯 ASCII + CRLF。
- 端口固定 8765，**禁止做自动换端口**：localStorage 按 origin 隔离，换端口等于换空库。
- HttpListener 下端口归属显示为 **System(PID 4)**（http.sys 持 socket）。查真实服务进程只能用 `Get-CimInstance Win32_Process | ? CommandLine -like '*_proxy_server.ps1*'`，`netstat` / `Get-NetTCPConnection` 看不出来（PID 4 是 System，不是服务）。

## 部署位置（v1.7.1 起）
- **唯一有效副本：`D:\Aworkbuddy\任务\数据分析平台(1)\数据分析平台\`**。原桌面副本 `C:\Users\16597\Desktop\数据分析平台(1)\` 已于 2026-10-23 22:52 前消失，不要再往那里部署。
- 部署 = 备份 → 结束旧进程 → 覆盖 `analytics-platform.html` / `_proxy_server.ps1` / `_launcher.ps1` / `启动数据分析平台.bat`。**数据文件不要覆盖**：`_ai_key.dat`（DPAPI 密钥库）、`_hot_cache.json`、`_schedule_config.json`、`_schedule_results.json`、`_local_backup/`（本地自动备份，业务数据兜底）。
- 数据主体在浏览器 localStorage（按 `http://localhost:8765` 这个 origin），换目录/换副本不影响；只有上面的服务端 json/dat 需要跟着目录走。

## 端口身份校验（ROOT-01，v1.7.1）
- `/api/health` 返回 `rootId`（绝对路径 SHA256 前 16 位）。启动器算同一个值比对，**不一致就说明端口上是"别的目录"起的进程**（典型：文件夹被搬走后残留的进程，它握着的 root 已不存在，所有静态文件 404）。
- 只按端口探活是错的：端口有响应 ≠ 这个目录的服务在跑。
- 版本号唯一来源 `$script:version = 'x.y.z'`。启动器正则必须 `^\s*\`$script:version\s*=\s*'([0-9]+(\.[0-9]+)*)'`，**禁止退回宽松的 `version = '([0-9.]+)'`** —— 它会被注释里的 `'...'` 命中（点全在字符类里），解析出 `"..."`，导致启动器把正常服务当旧进程杀掉。
- 前台查进程不要用 `netstat` / `Get-NetTCPConnection`（看到的是 System PID 4，http.sys 持 socket），用 `Get-CimInstance Win32_Process | ? CommandLine -like '*_proxy_server.ps1*'`。
- 沙箱拦截：`Invoke-CimMethod Win32_Process Create`（等效 Start-Process）与 `WScript.Shell` COM 都会被拒；助手拉起常驻服务只能用 `run_in_background`。

## 前端请求层（v1.7.1 起，务必守住）
- 所有 `/api/*` 调用走 `apiFetch(path, opts)`；它内部**必须是原生 `fetch(PROXY_BASE + path, o)`**。
- **绝不能写成 `return apiFetch(path, o)`**：无限自递归 → 微任务队列排满 → 页面完全假死，且一条请求都发不出去（服务端零日志）。这个 bug 曾随 v1.7 发布出去。
- 全文件原生 `fetch(PROXY_BASE` 只允许 2 处：`ensureApiToken()` 取令牌、`apiFetch()` 发请求。`fix_regression` G4 钉住这个数字（统计前先剥注释）。
- 改这一类请求封装后，**必须跑 `fix_regression_test.py`**（G5 会真的在 node 里调一次 apiFetch，自递归会超时）。

## 前端依赖约定（v1.4 起）
- ECharts / SheetJS **本地优先**：`vendor/echarts.min.js`、`vendor/xlsx.full.min.js` 随包分发，加载器为「本地 → unpkg → cdnjs」。
- **jsdelivr 不要再用**：本机实测连接失败，会让首屏白等约 1.8s。
- 不引 Google Fonts，字体走系统栈（Inter → Segoe UI → 苹方/雅黑）。

## 热点数据口径（v1.4 起）
- 后端返回的是**展示名**（`SinaLive/EastMoney/Sina/ITHome/Custom`），请求用的是**源键**（`cls/eastmoney/sina/kr36`）。两者不同，任何按源比较的逻辑必须走 `hotSrcKey()` / `HOT_SRC_ALIAS`，**禁止直接写 `t.source !== source`**（大小写都不同，恒为 true）。
- 入库统一走 `ingestHotItems(items, srcKey)`，不要在各抓取函数里各写一套 push。
- `scrapeDate` 是**抓取日期**，卡片 `time` 是**上游稿件发布时间**（东财/新浪为空串）。UI 文案必须写明是哪一种，不能都叫「最新」。

## 平台字段双轨（v3 起，2026-11-15 钉死）
- **内容侧 `platform` 是大写 `XHS`/`DY`**（导入时 `platCode.toUpperCase()`）；**账号侧是小写 `xhs`/`dy`**。这是既定设计，不是 bug。
- 任何新代码读平台一律走 `platformLabel()` / `platMeta()` / `normPlatform()`，**禁止裸写 `c.platform === 'xhs'`**（内容侧恒为 false，会把数据算到错误平台）。
- 判断 UI 交互是否有 bug 前，**必须用 jsdom 真实派发 `el.click()`**；手工 eval 内联 handler 会把 `this` 绑成 null，产生假阳性。

## 画像口径（v3 起，2026-11-15）
- 平台后台只提供**整个账号**的粉丝画像，**没有单条笔记/单条视频的画像**。
- 画像只能挂在 `ACCOUNTS[].audience`，形状 `{age,gender,spend,geo,updatedAt}`，每维度 `{类别名:百分比}`。
- 汇总：多账号**按粉丝数加权**；**没有画像的账号不参与加权**（否则会凭空稀释）。
- 未录入时保持诚实 0 空态，**禁止填任何示例值**。

## 报告口径（v3 起，2026-11-15）
- 日报 = 当天；**周报 = 自然周（周一 00:00 ~ 周日 23:59）**；**月报 = 自然月（1 号 ~ 月末）**。不是滚动 7/30 天。
- 三种报告共用 `buildReportMarkdown(title, from, to, opts)`，必须写出区间与样本 N。
- 区间无数据时明确说「该区间无数据」，**不回退全量**。
- 报告里互动率分母是**观看量**，曝光转化率单独一行，两者不可混读。

## 已知限制
- 用户画像（年龄/性别/消费/地域）无真实数据源，图表为设计上的空态。KPI 卡已改为「—」+ 说明，**不要再填任何示例数值**。
- AI 需用户在页面「设置 API Key」填入自己的 DeepSeek / 豆包 Key，存于浏览器 localStorage。

## 数据层约定（v1.4 起）
- 存档 `v` 必须等于 `SCHEMA_VERSION`（当前 **3**）。改数据结构时**必须写迁移分支**，不允许 `if(v!==N) return false` 式静默丢弃。v1 存档会**链式迁移 v1→v2→v3**。
- 改 `SCHEMA_VERSION` 必须同步四处：`buildState` / `migrateState` / `applyBackupState` / `pushSnapshot`，**以及 `.workbuddy/tests/logic_test.py` harness 里的 `const SCHEMA_VERSION`**（它硬编码了版本号）。
- 账号 id 一律为字符串（`uid('acc')`）。内容与账号的关联判断只用 `contentBelongs(c,a)`，不要再写 `c.account === '@'+a.name`。
- 破坏性操作（替换导入/清除/恢复示例/删账号/恢复备份/改画像）必须先 `pushSnapshot()`。
- 导出/导入必须保持对称：导出侧写中文列名 + `## 分节`，导入侧靠 `COLUMN_MAP` + `CSV_SECTIONS` 还原。
- 改完前端跑 `.workbuddy/tests/` 下**全部 14 个**测试（含 `detect_regression_test.py`），改完 PS 跑 `Parser::ParseFile`。
- 测试脚本用 `subprocess.run(...)` 必须显式 `encoding='utf-8', errors='replace'`：Windows 默认 GBK 会在中文/emoji 输出上抛 `UnicodeDecodeError`，把真实失败信息吞掉（表现为 `r.stderr` 为 None 再抛 TypeError）。
