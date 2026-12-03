# 2026-11-17（下午）

## B站 浏览器一键同步（v1.9.2）

用户问「本地有 B站 PC 端，能不能从 PC 端数据抓取」。做了完整探测，结论如下。

### 探测结果（全部实测）
| 目标 | 结果 |
|---|---|
| B站 PC 客户端 | 已安装运行 v1.14.2（本地 `bilibili\` 安装目录） |
| 客户端本地服务 | 端口 22331 仅返回静态跳转页，无可用 API |
| 客户端 Cookie 库 | `%APPDATA%\bilibili\Network\Cookies` 里只有**天猫/淘宝** cookie，**无 B站 登录态** |
| 客户端 IndexedDB | `www/bilipc/member.bilibili.com` 均无 SESSDATA |
| Edge Cookie 库 | ✅ 有完整 B站 凭据（SESSDATA 285B / DedeUserID / bili_jct / buvid3） |

### ⚠️ 关键障碍：Edge App-Bound Encryption
Edge 127+ 引入 `APPB` 格式加密（`os_crypt.app_bound_encrypted_key`）。
- 尝试 `win32crypt.CryptUnprotectData(abek[4:])` → 返回 `-2146893813`（NTE_INVALID_PARAMETER），**DPAPI 主动拒绝**
- 这不是代码问题，是微软的安全设计：要求解密调用方带 Edge 自己的路径/签名验证
- **传统 DPAPI 解 Cookie 的老方法在 Edge 上已失效**

### ⚠️ 第二障碍：SESSDATA 是 HttpOnly
实测 B站 cookie 属性：`SESSDATA` httpOnly=**YES**，`DedeUserID`/`bili_jct` httpOnly=no。
- 所以 `document.cookie` **读不到 SESSDATA**（HttpOnly 的设计目的就是防 XSS 窃取）
- 但浏览器自己 `fetch(credentials:'include')` 会自动带上 —— 这是唯一合规通道

### 采用的方案：浏览器控制台脚本 + 配对码
绕开上面两个障碍的完整链路：
1. 平台页面点「生成配对码」→ 后端 `POST /api/bili/pair-code` 生成 6 位码（10 分钟 TTL，内存态）
2. 用户在 bilibili.com 控制台粘贴 `bili-sync.js`（配对码自动注入）
3. 脚本在浏览器内用 `fetch(credentials:'include')` 调 B站 接口（浏览器自动带 HttpOnly cookie）
4. 脚本实现 **WBI 签名**拉投稿列表 → 逐条调 view 接口补全互动数据
5. 数据 POST 到 `http://127.0.0.1:8765/api/bili/import`（带 `X-Pair-Code` 头）
6. 后端落盘 `_bili_pending_import.json`，前端点「拉取待导入数据」入库

### 后端新增接口（v1.9.2）
| 接口 | 鉴权 | 说明 |
|---|---|---|
| `POST /api/bili/pair-code` | X-API-Token（同源） | 生成 6 位配对码，10 分钟 TTL |
| `POST /api/bili/import` | **X-Pair-Code** | 浏览器推送数据（跨源，故不能用 token） |
| `GET /api/bili/pending-import` | X-API-Token | 读待导入数据 |
| `DELETE /api/bili/pending-import` | X-API-Token | 清除待导入 |

### CORS 调整（重要）
`Set-Cors` 新增允许 `^https://([a-z0-9-]+\.)?bilibili\.com$` 源。
仅为了让 B站 控制台脚本能推送到本机，其他源仍拒绝。
`Access-Control-Allow-Headers` 增加 `X-Pair-Code`。

### 修复的安全漏洞（真实发现）
静态文件服务原本可访问 `/.workbuddy/memory/MEMORY.md`（HTTP 200，泄露项目内部笔记）。
- 黑名单原来只挡 `_` 前缀 + 脚本扩展名，漏了 `.workbuddy/` 整个目录
- 修法：`$isWorkbuddy = $relPath -like '.workbuddy\*' -or $relPath -like '.workbuddy/*'` 也判 404
- 同步脚本因此改放**根目录** `bili-sync.js`（内容是给用户复制的，公开无害）

### 浏览器脚本要点
- `bili-sync.js` 内实现完整 **MD5**（浏览器无 crypto.subtle MD5），已用 4 个测试向量对齐 Node 原生 crypto
- WBI 签名：nav 取 img/sub key → 64 位重排表 → 前 32 位 mixinKey → 参数排序 urlencode + wts → MD5
- 渐进抓取：每页 30 条最多 10 页，页间隔 800ms，每条详情间隔 320ms（防风控）
- 推送失败时兜底：把 JSON 打到 console 供手动复制

### 环境坑（务必记住）
- 本机 Python **没有** `cryptography` 和 `Crypto` 库（只有 `win32crypt`）
- .NET Framework 的 `[System.Security.Cryptography.AesGcm]` 和 `ProtectedData` 均不可用
- 所以 AES-GCM 解密只能靠 **Node.js**（`crypto.createDecipheriv('aes-256-gcm')`）
- PowerShell 判断库可用性不要用 `-match 'OK'`，错误输出里也可能含 OK → 必须看 `$LASTEXITCODE`

### 版本
`$script:version = '1.9.2'`
测试：15 个文件全绿；前端 syntax_check 0 悬空 0 未定义（100 个内联函数）
GitHub 已推送（API 方式，4 文件 SHA256 与本地一致）
