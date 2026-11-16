# -*- coding: utf-8 -*-
"""洞察计算层回归测试：用户画像 / 优化建议 / 异常提醒。

验证点：
1. 空数据时画像指标全部为 0（不是 —、不是假数据），四个无数据源维度恒为 0
2. 兴趣分布按曝光加权、一稿多主题均摊不重复计数
3. 建议规则只在数据满足条件时命中，且不出现写死的预估涨幅
4. 告警规则按真实字段命中，指纹可复算、处理后能被过滤掉

运行：python .workbuddy/tests/insight_test.py
退出码即结果（0 通过）。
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
    extract_function('esc'),
    extract_function('localDateStr'),
    extract_block('const CATEGORY_KEYWORDS = {', '{', '}') + ';',
    extract_block('const DOW_NAMES = [', '[', ']') + ';',
    extract_block('const PRIORITY_ORDER = {', '{', '}') + ';',
    extract_function('num'),
    extract_function('fmtInt'),
    extract_function('pct1'),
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
]

TESTS = r'''
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; console.log('  [PASS] ' + name); }
  else { fail++; console.log('  [FAIL] ' + name + (extra !== undefined ? '  -> ' + extra : '')); }
}
function C(o){
  return Object.assign({ title:'测试内容', account:'@a', time:'2026-10-20 20:00', views:1000,
    likes:10, comments:2, shares:1, completion:60, engagement:5, format:'短视频' }, o);
}
const A = [{ id:'1', name:'@a', platform:'xhs', followers:1000, growth:'+1%', status:'online' }];

console.log('=== 1. 空数据：三项计算都必须是 0 / 空，而不是假数据 ===');
const p0 = computeAudienceProfile([], [], []);
ok('画像 hasData=false', p0.hasData === false);
ok('粉丝 0', p0.fans === 0);
ok('触达 0', p0.reach === 0);
ok('互动率 0', p0.avgEng === 0);
ok('完播率 0', p0.avgComp === 0);
ok('兴趣为空数组', Array.isArray(p0.interests) && p0.interests.length === 0);
ok('四个无数据源维度恒为 0', p0.unavailable.length === 4 && p0.unavailable.every(x => x.value === 0));
ok('空数据 0 条建议', computeSuggestions([], [], []).length === 0);
ok('空数据 0 项告警', computeAlerts([], []).length === 0);

console.log('=== 2. 画像：曝光加权 + 占比归一 ===');
const p1 = computeAudienceProfile(A, [C({ title:'A股复盘', views:300 }), C({ title:'今日穿搭', views:100 })], []);
const fin = p1.interests.find(x => x.name === '理财');
ok('理财曝光 300', fin && fin.views === 300, fin && fin.views);
ok('理财占比 75%', fin && Math.round(fin.share) === 75, fin && fin.share);
ok('触达合计 400', p1.reach === 400);
ok('互动率 =（20+4+2）/400 = 6.5%（两条内容合计）', Math.abs(p1.avgEng - 6.5) < 1e-9, p1.avgEng);

const p2 = computeAudienceProfile(A, [C({ title:'理财穿搭两不误', views:100 })], []);
const sumShare = p2.interests.reduce((s, x) => s + x.share, 0);
ok('一稿多主题均摊后占比合计 100%', Math.abs(sumShare - 100) < 1e-6, sumShare);
ok('多主题各占一半曝光', p2.interests.length === 2 && p2.interests.every(x => Math.abs(x.views - 50) < 1e-6));

console.log('=== 3. 画像：形式 / 深度 / 触达 ===');
const p3 = computeAudienceProfile(A, [
  C({ format:'短视频', views:600, engagement:12 }),
  C({ format:'图文笔记', views:400, engagement:2 }),
  C({ format:'图文笔记', views:0, engagement:0.5 })
], []);
ok('形式按曝光排序（短视频在前）', p3.formats[0].name === '短视频' && p3.formats[0].views === 600);
ok('形式曝光占比合计 100%', Math.abs(p3.formats.reduce((s, f) => s + f.share, 0) - 100) < 1e-6);
ok('互动深度分档合计 = 内容数', p3.depths.reduce((s, d) => s + d.n, 0) === 3);
ok('触达 TOP 有且仅有 1 个账号', p3.reachTop.length === 1 && p3.reachTop[0].views === 1000);

console.log('=== 4. 建议：时段差异命中，且不含写死涨幅 ===');
/* 同一「星期×小时」桶内样本 >=2 才参与比较，所以两个好样本必须同一星期几同一小时 */
const slotData = [
  C({ time:'2026-10-20 20:00', engagement:10 }),   // 周二 20 点
  C({ time:'2026-10-13 20:00', engagement:10 }),   // 上周二 20 点
  C({ time:'2026-10-19 10:00', engagement:2 }),    // 周一 10 点
  C({ time:'2026-10-12 10:00', engagement:2 })     // 上周一 10 点
];
const s1 = computeSuggestions(A, slotData, []);
ok('命中时段建议', s1.some(x => x.id === 's-slot'), s1.map(x => x.id).join(','));
const slot = s1.find(x => x.id === 's-slot');
ok('时段建议为 P0（10/2=5 倍）', slot && slot.priority === 'P0', slot && slot.priority);
ok('事实里带样本量', slot && slot.facts.join('|').indexOf('样本') >= 0);
ok('全文不含写死的预估涨幅', s1.every(x => JSON.stringify(x).indexOf('预估') < 0 && JSON.stringify(x).indexOf('92%') < 0));
ok('建议条数不超过 8', s1.length <= 8);

console.log('=== 5. 建议：数据相同时不硬凑结论 ===');
const flat = [C({ engagement:5 }), C({ engagement:5 }), C({ engagement:5 })];
const s2 = computeSuggestions(A, flat, []);
ok('无差异不产生时段建议', !s2.some(x => x.id === 's-slot'));
ok('无差异不产生形式建议', !s2.some(x => x.id === 's-format'));

console.log('=== 6. 告警：规则按真实字段命中 ===');
const al = computeAlerts(
  [{ id:'1', name:'@a', platform:'xhs', followers:1000, growth:'-2.5%', status:'offline' }],
  [C({ time:'2026-10-01 10:00', completion:20, views:5000, likes:0, comments:0, shares:0, engagement:0 })]
);
ok('离线 → critical', al.some(x => x.rule === 'ACCOUNT_OFFLINE' && x.severity === 'critical'));
ok('负增长 → critical', al.some(x => x.rule === 'GROWTH_NEG' && x.severity === 'critical'));
ok('完播 <35 → warning', al.some(x => x.rule === 'COMPLETION_LT_35' && x.severity === 'warning'));
ok('零互动 → info', al.some(x => x.rule === 'ZERO_ENG_VIEW_GT_1000' && x.severity === 'info'));
ok('超过 7 天未更新 → 命中', al.some(x => x.rule === 'STALE_GE_7D'));
ok('每条指纹可复算', al.every(x => x.fp === alertFingerprint(x)));
ok('严重程度排序：critical 在前', al[0].severity === 'critical');

console.log('=== 7. 告警：健康数据不误报 ===');
const healthy = computeAlerts(
  [{ id:'1', name:'@a', platform:'xhs', followers:1000, growth:'+2%', status:'online' }],
  [C({ time: new Date().toISOString().slice(0,10).replace(/-/g,'-') + ' 10:00', views:1000, likes:50, comments:10, shares:5, completion:70 })
   , C({ views:1200, likes:60, comments:12, completion:72 })
   , C({ views:1100, likes:55, comments:11, completion:68 })
   , C({ views:1050, likes:52, comments:9, completion:71 })
   , C({ views:1150, likes:58, comments:10, completion:69 })]
);
ok('无离线/负增长/掉更告警', !healthy.some(x => x.rule === 'ACCOUNT_OFFLINE' || x.rule === 'GROWTH_NEG' || x.rule === 'STALE_GE_7D'),
  healthy.map(x => x.rule).join(','));
ok('无完播告警', !healthy.some(x => x.rule === 'COMPLETION_LT_35'));

console.log('=== 8. 告警：处理状态按指纹过滤 ===');
const fp = al[0].fp;
const dismissed = [fp];
const remain = al.filter(x => dismissed.indexOf(x.fp) < 0);
ok('已处理条目被过滤', remain.length === al.length - 1, remain.length + '/' + al.length);
ok('过滤后其余条目不受影响', remain.every(x => x.fp !== fp));

console.log('=== 9. 数据缺口必须显式报出来 ===');
const gap = computeAlerts([], [C({ time:'', views:undefined })]);
ok('缺时间/缺曝光 → DATA_GAP', gap.some(x => x.rule === 'DATA_GAP'));

console.log('');
console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail === 0 ? 0 : 1);
'''

harness = '\n\n'.join(parts) + '\n' + TESTS
out = os.path.join(TMP, 'insight_test.js')
open(out, 'w', encoding='utf-8').write(harness)

res = subprocess.run([NODE, out], capture_output=True, text=True, encoding='utf-8')
print(res.stdout)
if res.returncode != 0:
    print(res.stderr[:3000])
sys.exit(res.returncode)
