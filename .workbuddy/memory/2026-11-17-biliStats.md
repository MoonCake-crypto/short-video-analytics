# 2026-11-17（晚）

## B站 同步带回粉丝数与总获赞（v1.9.5）

用户要求：「把粉丝数/总获赞也带回来」。
原来浏览器脚本只同步视频数据，账号的 followers 一直是 0。

### 接口选型（实测对比）
| 接口 | 结果 |
|---|---|
| `/x/relation/stat?vmid=` | ✅ 只有 follower/following |
| `/x/space/upstat?mid=` | ❌ 未登录返回 `data:{}` 空对象 |
| `/x/space/wbi/upstat` | ❌ 404，该路径不存在 |
| **`/x/web-interface/card?mid=`** | ✅ **一次拿全**，且免 WBI 签名 |

`card` 接口返回：
- `data.card.fans` = 粉丝数
- `data.like_num` = 总获赞
- `data.archive_count` = 投稿数
- `data.card.level_info.current_level` = 等级
- `data.card.name` / `face` / `sign` = 昵称/头像/签名

### 实现链路
1. **浏览器脚本** `bili-sync.js` 新增第 5 步：拉 `card` 接口 → 组装 `stats` 对象
2. **推送体** 增加 `stats` 字段
3. **后端** `/api/bili/import` 接收并落盘 `$payload.stats`，返回 `hasStats`
4. **前端** 新增 `applyBiliStats(account, stats)`：
   - 写入 `followers` / `following` / `likeNum` / `archiveCount` / `level` / `face` / `sign`
   - **自动算 growth**：用上一次的 followers 做基准算百分比
   - 健康度按数据完整性（粉丝/获赞/投稿三项有无）计算，不编造行业基线
5. `applyBiliVideos(videos, name, mode, stats)` 签名扩展第 4 参
6. `pullPendingBiliImport` 传入 stats，并在结果区展示同步到的三个数字

### 显示层扩展
- **账号表格**：粉丝数下方加一行小字「获赞 100,000」
- **账号详情面板**：新增「总获赞」KPI；B站 账号的「笔记数」标签改为「投稿数」
- **平台 KPI 卡**：B站 粉丝卡显示真实粉丝数

### 顺带修的 bug
`validateDataConsistency` 里 `if(a.platform!=='xhs'&&a.platform!=='dy')` 会把
**所有 B站 账号误报为「platform 值异常」**。改用 `normPlatform(a.platform) === 'other'` 判断。

### 测试
新增 `bili_stats_test.py` + `.js`（jsdom），**23 条断言**：
- `applyBiliStats` 写入全部字段 + 健康度计算
- 二次同步的 growth 增量（15234 → 16000 得到 +5.0%）+ 不重复建账
- 账号表格显示获赞
- 详情面板显示粉丝/总获赞、B站 用「投稿数」文案
- 平台 KPI 卡显示 B站 粉丝数
- 数据校验无 invalid_platform 误报

全量 **18 个测试文件全绿**。

### 踩坑
`Copy-Item` 把 `.workbuddy/tools/bili-sync-console.js`（未改的旧版）覆盖到根目录
`bili-sync.js`，导致前一次编辑白做。**正确顺序：先改源文件，再单向同步到根目录**。
`bili-sync.js` 是公开副本（供用户复制），`.workbuddy/tools/bili-sync-console.js` 是源。

### 版本
`$script:version = '1.9.5'`
GitHub 已推送，3 个核心文件 SHA256 与本地一致。
