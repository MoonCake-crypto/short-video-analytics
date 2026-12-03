# 2026-11-17（傍晚）

## 修复：B站 导入成功但其它板块不显示（v1.9.3）

用户用浏览器一键同步导入了 18 条 B站 视频，界面提示"导入成功"，
但在总览/内容/优化/报告等**所有板块都看不到**。

### 根因（两个叠加，缺一不可）

**根因 1：time 存成了 Unix 时间戳**
- B站 接口返回 `pubdate` 是 Unix 秒级时间戳（如 `1794065647`）
- `applyBiliVideos` 里写成 `time: String(v.pubdate || '')` → 存成 `'1794065647'`
- 平台 `filterByTimeRange` 用的是**字符串比较**：
  ```js
  t >= from && t <= to   //  '1794065647' >= '2026-10-19'
  ```
  `'1' < '2'` → **恒为 false** → 18 条全部被时间筛选滤掉
- `parseContentTime('1794065647')` → `new Date()` 解析失败 → 返回 null

**根因 2：默认时间窗口只有 30 天**
- 用户 B站 视频跨度 **2024-03 ~ 2026-11（956 天）**
- 即使时间格式修好，默认「30D」窗口仍会滤掉绝大部分老视频
- 原界面只有 24H / 7D / 30D / 90D / 自定义，**没有"全部"选项**

### 修复内容

**1. 新增 `normalizeBiliTime(v)`**
- 兼容：Unix 秒级/毫秒级时间戳（数字或纯数字字符串）、已是 `YYYY-MM-DD HH:mm` 的字符串、纯日期
- 非法/空值返回 `''`（不是乱猜）
- 合理性校验：年份必须在 2000~2100 之间，否则丢弃

**2. 导入时改用规范化**
- `time: normalizeBiliTime(v.pubdate || v.created)`（原来 `String(v.pubdate || '')`）
- 注意同时兜底 `v.created`（投稿列表接口用 created，详情接口用 pubdate）

**3. 新增 `healContentTimes()` 启动自愈**
- 扫描 `CONTENT_LIST`，只处理「纯 9~13 位数字」的脏 time
- 转成标准格式并返回 `{fixed, total}`
- **不碰已经是标准格式的数据**（避免二次破坏）
- 在 `loadState()` 之后、`refreshAllData()` 之前调用（`runStartupSelfHeal()`）
- 有修复时自动 `saveState()` + toast 告知用户

**4. 时间范围新增「全部」和「1Y」**
- 按钮：`24H / 7D / 30D / 90D / 1Y / 全部 / 自定义`
- `filterByTimeRange` 开头加：`if(currentTimeRange === 'all') return list;`
- `getTimeRangeDays` 对 `all` 返回 null
- 新增 `timeRangeLabel()` 统一文案（修掉原来写死的 `'近' + currentTimeRange + '天'`，
  它会把 all 显示成"近 all 天"）
- 两处 `range: currentTimeRange === 'custom' ? ... : '近'+...+ '天'` 改用 `timeRangeLabel()`

### 测试
新增 `.workbuddy/tests/bili_time_heal_test.py` + `.js`（jsdom 真实加载 HTML），**18 条断言**：
- `normalizeBiliTime` 6 种输入格式
- `healContentTimes` 修复脏数据 + 不误伤正常数据
- 30 天窗口确实滤掉老视频（复现用户问题）
- 「全部」返回所有内容
- 时间范围按钮存在、`timeRangeLabel` 正确
- 内容表格能渲染、无运行时错误

全量 **16 个测试文件全绿**。

### 重要教训
**「导入成功」的提示不等于「数据可见」。**
导入链路要把数据规范化到平台统一的格式（尤其时间、平台枚举），
否则会在下游筛选/聚合环节被静默过滤，且没有任何报错——
用户只会看到"哪里都没有"，极难自查。

以后凡是新增数据源接入，必须同时验证：
1. 数据落库了（数量对）
2. **在默认视图下可见**（模拟用户第一眼看到的界面）
3. 时间/枚举等字段符合平台既有口径

### 版本
`$script:version = '1.9.3'`
GitHub 已推送，4 文件 SHA256 与本地一致。
