# -*- coding: utf-8 -*-
"""三个页面的渲染输出测试（DOM 桩，不需要浏览器）。

验证 renderAudiencePage / renderOptimizePage / renderAlertsPage 真的把计算结果写进了 DOM：
· 有数据时：KPI 是算出来的数、建议带规则编号、告警带真实指标
· 无数据时：所有 KPI 与列表都显示 0，而不是留着示例文案

运行：python .workbuddy/tests/insight_render_test.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, 'analytics-platform.html')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # TEST-01：统一探测 node，不再硬编码某个用户的绝对路径
TMP = os.path.join(ROOT, '.workbuddy', 'tmp')
os.makedirs(TMP, exist_ok=True)

html = open(SRC, encoding='utf-8').read()


def extract_function(name):
    i = html.find('function ' + name + '(')
    if i < 0:
        raise SystemExit('未找到函数: ' + name)
    j = html.index('{', i)
    depth = 0
    k = j
    while k < len(html):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        k += 1
    raise SystemExit('函数未闭合: ' + name)


def extract_block(start_marker, open_ch, close_ch):
    i = html.find(start_marker)
    if i < 0:
        raise SystemExit('未找到: ' + start_marker)
    j = html.index(open_ch, i)
    depth = 0
    k = j
    while k < len(html):
        if html[k] == open_ch:
            depth += 1
        elif html[k] == close_ch:
            depth -= 1
            if depth == 0:
                return html[i:k + 1]
        k += 1
    raise SystemExit('未闭合: ' + start_marker)


parts = [
    """/* ---- DOM 桩：只记录渲染结果，不做真实布局 ---- */
const _els = {};
function _mk(id){
  const o = { id:id, style:{}, dataset:{},
    classList:{ add(){}, remove(){}, toggle(){}, contains(){ return false; } } };
  let _html = '', _text = '';
  Object.defineProperty(o, 'innerHTML', {
    get(){ return _html; },
    set(v){ _html = String(v); }          /* 真实 DOM 会把赋值强制转成字符串 */
  });
  Object.defineProperty(o, 'textContent', {
    get(){ return _text; },
    set(v){ _text = String(v); }
  });
  return o;
}
const document = {
  body:{ dataset:{ role:'op' } },
  getElementById(id){
    if(id.indexOf('chart') === 0) return null;      // 图表另测，这里只测文本/列表渲染
    if(!_els[id]) _els[id] = _mk(id);
    return _els[id];
  },
  querySelector(sel){
    if(sel.indexOf('nav-badge') >= 0){ if(!_els['__badge']) _els['__badge'] = _mk('__badge'); return _els['__badge']; }
    if(!_els['__q_' + sel]) _els['__q_' + sel] = _mk('__q');
    return _els['__q_' + sel];
  },
  querySelectorAll(){ return []; }
};
const _toasts = [];
function showToast(msg, type){ _toasts.push(String(msg)); }
function saveState(){}
function initChart(){}
function refreshInsightCharts(){}
function renderHeatmap(){}
function renderAlertHistory(){}
let ACCOUNTS = [], CONTENT_LIST = [], TAG_DATA = [];
function getFilteredAccounts(){ return ACCOUNTS; }
function getFilteredContentList(){ return CONTENT_LIST; }
let alertCount = 0;""",
    extract_function('esc'),
    extract_function('localDateStr'),
    extract_function('localDateTimeStr'),
    # v1.9：computeSuggestions / renderOptimizePage 用 platMeta 渲染平台 chip，
    # 必须把 platformLabel / platMeta 一起抽进来（含 PLAT_META 常量）。
    extract_function('platformLabel'),
    extract_block('const PLAT_META = {', '{', '}') + ';',
    extract_function('platMeta'),
    extract_block('const CATEGORY_KEYWORDS = {', '{', '}') + ';',
    extract_block('const DOW_NAMES = [', '[', ']') + ';',
    extract_block('const PRIORITY_ORDER = {', '{', '}') + ';',
    extract_function('num'),
    extract_function('fmtInt'),
    extract_function('pct1'),
    extract_function('nowHM'),
    extract_function('parseContentTime'),
    extract_function('medianOf'),
    extract_function('metricsOf'),
    extract_function('engOf'),
    extract_function('detectCategories'),
    extract_function('confidenceOf'),
    extract_function('computeAudienceProfile'),
    extract_function('computeSuggestions'),
    extract_function('alertFingerprint'),
    'const STALE_DAYS = 7;',
    extract_function('stalenessDays'),
    extract_function('computeAlerts'),
    'let AUDIENCE_PROFILE = null;',
    # P1-2（2026-11-15）：renderAudiencePage 末尾会调用画像覆盖徽标，
    # 它依赖 hasAudienceData / audienceCoverage，必须一起抽出来
    extract_function('hasAudienceData'),
    extract_function('audienceCoverage'),
    extract_function('updateAudienceCoverageChip'),
    extract_function('renderAudiencePage'),
    'let CURRENT_SUGGESTIONS = [];',
    extract_function('renderOptimizePage'),
    'let ALERT_HISTORY = [];',
    'let DISMISSED_ALERTS = [];',
    'let CURRENT_ALERTS = [];',
    'let ALERT_INDEX = {};',
    extract_block('const SCAN_RULES = [', '[', ']') + ';',
    extract_function('renderAlertsPage'),
]

TESTS = r'''
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; console.log('  [PASS] ' + name); }
  else { fail++; console.log('  [FAIL] ' + name + (extra !== undefined ? '  -> ' + String(extra).slice(0, 200) : '')); }
}
function C(o){
  return Object.assign({ title:'测试内容', account:'@a', platform:'XHS', time:'2026-10-22 20:00',
    views:1000, likes:10, comments:2, shares:1, completion:60, engagement:5, format:'短视频' }, o);
}
const text = id => (document.getElementById(id).innerHTML || '') + '|' + (document.getElementById(id).textContent || '');

/* ---------- 场景 A：有数据 ---------- */
ACCOUNTS = [
  { id:'1', name:'@a', platform:'xhs', followers:12000, growth:'+1.2%', status:'online' },
  { id:'2', name:'@b', platform:'xhs', followers:3000, growth:'-1.5%', status:'online' }
];
/* 12 条真实形状的样本：覆盖「同星期同时段可对比」「两种形式」「低效内容」「低完播」「缺时间字段」 */
CONTENT_LIST = [
  C({ title:'A股复盘：三大指数收涨', account:'@a', views:3000, likes:90, comments:20, shares:10, engagement:8, completion:70, time:'2026-10-20 20:00', format:'短视频' }),
  C({ title:'A股周策略笔记', account:'@a', views:2800, likes:85, comments:18, shares:9, engagement:8, completion:68, time:'2026-10-13 20:00', format:'短视频' }),
  C({ title:'通勤穿搭三套', account:'@a', views:1000, likes:10, comments:2, shares:1, engagement:2, completion:40, time:'2026-10-19 10:00', format:'图文笔记' }),
  C({ title:'梨形身材穿搭', account:'@a', views:900, likes:9, comments:2, shares:1, engagement:2, completion:45, time:'2026-10-12 10:00', format:'图文笔记' }),
  C({ title:'基金定投入门', account:'@a', views:600, likes:3, comments:1, shares:0, engagement:1, completion:25, time:'2026-10-22 20:00', format:'短视频' }),
  C({ title:'懒人料理一锅出', account:'@a', views:200, likes:1, comments:0, shares:0, engagement:0.5, completion:30, time:'2026-10-18 12:00', format:'图文笔记' }),
  C({ title:'快手菜十分钟', account:'@a', views:150, likes:0, comments:0, shares:0, engagement:0, completion:30, time:'2026-10-17 12:00', format:'图文笔记' }),
  C({ title:'周末探店咖啡', account:'@b', views:1200, likes:10, comments:2, shares:1, engagement:1, completion:50, time:'2026-10-21 20:00', format:'短视频' }),
  C({ title:'咖啡店测评', account:'@b', views:1100, likes:12, comments:3, shares:1, engagement:1.2, completion:55, time:'2026-10-20 10:00', format:'图文笔记' }),
  C({ title:'懒人料理合集', account:'@b', views:1300, likes:40, comments:20, shares:10, engagement:4, completion:60, time:'2026-10-22 12:00', format:'短视频' }),
  C({ title:'理财小知识', account:'@b', views:2000, likes:60, comments:15, shares:8, engagement:6, completion:65, time:'2026-10-19 20:00', format:'短视频' }),
  C({ title:'周末Citywalk攻略', account:'@b', views:1000, likes:5, comments:1, shares:0, engagement:0.6, completion:30, time:'2026-10-16 12:00', format:'图文笔记' }),
  C({ title:'缺时间的记录', account:'@b', views:800, likes:5, comments:1, shares:0, engagement:1, completion:50, time:'', format:'图文笔记' })
];
TAG_DATA = [{ tag:'#懒人料理', uses:47, eng:11.4, trend:'+34%' }, { tag:'#A股', uses:18, eng:14.5, trend:'+87%' }];

renderAudiencePage();
const aud = text('audienceKpi');
ok('画像 KPI 渲染了 4 张卡', (document.getElementById('audienceKpi').innerHTML.match(/kpi-card/g) || []).length === 4);
ok('覆盖粉丝 = 15,000', aud.indexOf('15,000') >= 0, aud.slice(0, 200));
ok('内容触达 = 16,050（13 条曝光合计）', aud.indexOf('16,050') >= 0, aud.slice(0, 200));
ok('互动率用曝光加权口径', aud.indexOf('（赞+评+转）/ 曝光') >= 0);
ok('副标题带样本数 13', text('audienceSubtitle').indexOf('13 条内容样本') >= 0, text('audienceSubtitle'));
ok('标签池用真实标签表', text('audienceTagCloud').indexOf('#懒人料理') >= 0, text('audienceTagCloud'));
ok('标签来源标注为标签表', document.getElementById('chipTagSource').textContent.indexOf('标签表') >= 0);

renderOptimizePage();
const sugHtml = document.getElementById('suggestionList').innerHTML;
ok('建议列表非空', sugHtml.length > 100);
ok('命中时段建议 s-slot', CURRENT_SUGGESTIONS.some(x => x.id === 's-slot'), CURRENT_SUGGESTIONS.map(x => x.id).join(','));
ok('命中形式建议 s-format', CURRENT_SUGGESTIONS.some(x => x.id === 's-format'), CURRENT_SUGGESTIONS.map(x => x.id).join(','));
ok('命中低效内容建议 s-loweff', CURRENT_SUGGESTIONS.some(x => x.id === 's-loweff'));
ok('每条建议带规则编号', sugHtml.indexOf('规则：') >= 0);
ok('不出现写死的预估涨幅', sugHtml.indexOf('预估') < 0);
ok('建议数 chip 与数组一致', document.getElementById('chipSuggestionCount').textContent === (CURRENT_SUGGESTIONS.length + ' 条'),
  document.getElementById('chipSuggestionCount').textContent + ' vs ' + CURRENT_SUGGESTIONS.length);
ok('副标题带计算时间', text('optimizeSubtitle').indexOf('计算于') >= 0, text('optimizeSubtitle'));

renderAlertsPage();
const alertHtml = document.getElementById('alertsContainer').innerHTML;
ok('告警列表渲染出条目', (alertHtml.match(/alert-item/g) || []).length >= 1);
ok('命中负增长告警', CURRENT_ALERTS.some(x => x.rule === 'GROWTH_NEG'), CURRENT_ALERTS.map(x => x.rule).join(','));
ok('命中完播告警', CURRENT_ALERTS.some(x => x.rule === 'COMPLETION_LT_35'));
ok('命中数据缺口告警', CURRENT_ALERTS.some(x => x.rule === 'DATA_GAP'));
ok('告警带规则编号与指标', alertHtml.indexOf('规则：') >= 0 && alertHtml.indexOf('计算时间：') >= 0);
ok('KPI 严重数 = 计算值', document.getElementById('kpiCritical').textContent === String(CURRENT_ALERTS.filter(a => a.severity === 'critical').length));
ok('闭环率是百分数', /闭环率 \d+%/.test(document.getElementById('kpiClosureRate').textContent), document.getElementById('kpiClosureRate').textContent);
ok('副标题写命中项数', text('alertsSubtitle').indexOf('命中 ' + CURRENT_ALERTS.length + ' 项') >= 0, text('alertsSubtitle'));
ok('alertCount 与计算值一致', alertCount === CURRENT_ALERTS.length);

/* ---------- 场景 B：清空数据 ---------- */
ACCOUNTS = [];
CONTENT_LIST = [];
TAG_DATA = [];
ALERT_HISTORY = [];
DISMISSED_ALERTS = [];

renderAudiencePage();
const aud0 = document.getElementById('audienceKpi').innerHTML;
ok('空数据：4 张卡仍然渲染', (aud0.match(/kpi-card/g) || []).length === 4);
ok('空数据：粉丝显示 0', aud0.indexOf('>0<') >= 0, aud0.slice(0, 240));
ok('空数据：互动率 0.0%', aud0.indexOf('0.0%') >= 0);
ok('空数据：副标题说明没有数据', text('audienceSubtitle').indexOf('没有内容数据') >= 0, text('audienceSubtitle'));
ok('空数据：标签池显示空态文案', text('audienceTagCloud').indexOf('暂无标签数据') >= 0, text('audienceTagCloud'));

renderOptimizePage();
ok('空数据：0 条建议', CURRENT_SUGGESTIONS.length === 0 && document.getElementById('suggestionList').innerHTML.indexOf('0 条建议') >= 0);
ok('空数据：banner 写 0 条', document.getElementById('optimizeBanner').innerHTML.indexOf('0 条建议') >= 0);
ok('空数据：chip 显示 0 条', document.getElementById('chipSuggestionCount').textContent === '0 条');

renderAlertsPage();
ok('空数据：0 项异常', CURRENT_ALERTS.length === 0);
ok('空数据：严重/警告/提示都是 0',
  document.getElementById('kpiCritical').textContent === '0' &&
  document.getElementById('kpiWarning').textContent === '0' &&
  document.getElementById('kpiInfo').textContent === '0');
ok('空数据：空态卡片写明 0 项异常', document.getElementById('alertsContainer').innerHTML.indexOf('当前 0 项异常') >= 0);
ok('空数据：闭环率 0%', document.getElementById('kpiClosureRate').textContent === '闭环率 0%', document.getElementById('kpiClosureRate').textContent);

console.log('');
console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail === 0 ? 0 : 1);
'''

harness = '\n\n'.join(parts) + '\n' + TESTS
out = os.path.join(TMP, 'insight_render_test.js')
open(out, 'w', encoding='utf-8').write(harness)

res = subprocess.run([NODE, out], capture_output=True, text=True, encoding='utf-8')
print(res.stdout)
if res.returncode != 0:
    print(res.stderr[:3000])
sys.exit(res.returncode)
