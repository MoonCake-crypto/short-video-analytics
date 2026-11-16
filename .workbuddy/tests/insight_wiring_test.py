# -*- coding: utf-8 -*-
"""接线完整性测试：渲染函数引用的 DOM id 与 onclick 函数必须真实存在。

这一类错误在浏览器里是"静默失败"（getElementById 返回 null → 页面空白但不报错），
所以用静态检查把它变成确定性失败。

运行：python .workbuddy/tests/insight_wiring_test.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, 'analytics-platform.html')
html = open(SRC, encoding='utf-8').read()

# 三个页面渲染过程会写入的容器 / 指标位
REQUIRED_IDS = [
    'audienceSubtitle', 'audienceKpi', 'audienceTagCloud', 'chipTagSource',
    'chartInterest', 'chartFormatPref', 'chartDepth', 'chartReach',
    'chartAge', 'chartGender', 'chartSpend', 'chartGeo', 'chartActive',
    'optimizeSubtitle', 'optimizeBanner', 'chipSuggestionCount', 'suggestionList',
    'heatmapContainer', 'chartRadar',
    'alertsSubtitle', 'alertsContainer', 'alertsHistoryContainer',
    'kpiCritical', 'kpiWarning', 'kpiInfo', 'kpiResolved', 'kpiClosureRate',
    'alertHistoryCount', 'alertModalTitle', 'alertModalSub', 'alertModalBody', 'alertModalFoot', 'alertModal',
]

# 页面里 onclick 调用的处理函数
REQUIRED_FUNCS = [
    'regenSuggestions', 'openAlertHandler', 'executeAlertResolution', 'closeAlertModal',
    'switchAlertTab', 'renderAudiencePage', 'renderOptimizePage', 'renderAlertsPage',
    'computeAudienceProfile', 'computeSuggestions', 'computeAlerts', 'refreshInsightCharts',
    'runInsightTests',
]

fails = []

for i in REQUIRED_IDS:
    if ('id="%s"' % i) not in html:
        fails.append('缺少 DOM 容器: #%s' % i)

for f in REQUIRED_FUNCS:
    if ('function %s(' % f) not in html:
        fails.append('缺少函数: %s' % f)

# onclick 里出现的自定义函数名必须都已定义
called = set(re.findall(r'onclick="([A-Za-z_$][\w$]*)\s*\(', html))
builtins = {'this', 'event', 'confirm', 'alert'}
missing = sorted(n for n in called - builtins if ('function %s(' % n) not in html)
if missing:
    fails.append('onclick 调用了未定义的函数: ' + ', '.join(missing))

# 旧的三页静态假数据必须彻底清除（防止残留文案又被渲染出来）
FORBIDDEN = [
    ('5,847 条内容样本', '优化建议页的假样本量'),
    ('+18~32%', '优化建议页的假涨幅'),
    ('未接入画像数据源', '画像页旧的占位口径（已改为按维度显示 0）'),
    ('FOLLOW_LOSS_GT_0.5%_6H', '告警页的静态规则示例'),
    ('TOKEN_TTL_LT_48H', '告警页的静态规则示例'),
    ('美妆护肤 <span class="tag-meta">28.4%', '画像页的静态兴趣标签'),
    ('聚合 6 个账号粉丝构成', '画像页的静态副标题'),
]
for needle, why in FORBIDDEN:
    if needle in html:
        fails.append('仍残留静态假数据（%s）: %s' % (why, needle))

if fails:
    print('FAIL (%d)' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1)

print('接线检查通过：%d 个容器 / %d 个函数 / %d 处 onclick 全部有定义，无静态假数据残留'
      % (len(REQUIRED_IDS), len(REQUIRED_FUNCS), len(called)))
sys.exit(0)
