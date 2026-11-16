# -*- coding: utf-8 -*-
"""热点口径回归测试：验证「按源替换 / 重复项刷新日期 / 老档回填源键」三条修复。

运行：python .workbuddy/tests/hot_logic_test.py
退出码即结果（0 通过）。
"""
import os
import re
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


def extract_const(name):
    i = html.find('const ' + name + ' = {')
    if i < 0:
        raise SystemExit('未找到常量: ' + name)
    j = html.index('{', i)
    depth = 0
    k = j
    while k < len(html):
        if html[k] == '{':
            depth += 1
        elif html[k] == '}':
            depth -= 1
            if depth == 0:
                return html[i:k + 1] + ';'
        k += 1
    raise SystemExit('常量未闭合: ' + name)


parts = [
    extract_function('localDateStr'),
    extract_const('HOT_SRC_ALIAS'),
    'let HOT_TOPICS = [];',
    extract_function('hotSrcKey'),
    extract_function('normalizeHotTopics'),
    extract_function('ingestHotItems'),
]

TESTS = r'''
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; console.log('  [PASS] ' + name); }
  else { fail++; console.log('  [FAIL] ' + name + (extra ? '  -> ' + extra : '')); }
}
const TODAY = localDateStr();

console.log('=== 1. 源键映射（根因：展示名 vs 请求键不一致） ===');
ok('SinaLive -> cls', hotSrcKey({source:'SinaLive'}) === 'cls');
ok('EastMoney -> eastmoney', hotSrcKey({source:'EastMoney'}) === 'eastmoney');
ok('Sina -> sina', hotSrcKey({source:'Sina'}) === 'sina');
ok('ITHome -> kr36', hotSrcKey({source:'ITHome'}) === 'kr36');
ok('旧源 36KR -> kr36', hotSrcKey({source:'36KR'}) === 'kr36');
ok('Custom -> custom', hotSrcKey({source:'Custom'}) === 'custom');
ok('已有 _srcKey 优先', hotSrcKey({source:'Sina', _srcKey:'kr36'}) === 'kr36');
ok('未知源降级为小写', hotSrcKey({source:'FooBar'}) === 'foobar');

console.log('=== 2. 老存档回填 ===');
let legacy = normalizeHotTopics([
  {title:'a', source:'EastMoney', url:'u1'},
  {title:'b', source:'36KR', url:'u2'},
  {title:'c', source:'ITHome', url:'u3', _srcKey:'kr36'}
]);
ok('reconcile: 无 _srcKey 的补上', legacy[0]._srcKey === 'eastmoney');
ok('reconcile: 旧 36KR 归到 kr36', legacy[1]._srcKey === 'kr36');
ok('reconcile: 原有 _srcKey 不被覆盖', legacy[2]._srcKey === 'kr36');
ok('reconcile: 空输入安全', Array.isArray(normalizeHotTopics(null)) && normalizeHotTopics(null).length === 0);

console.log('=== 3. 按源替换（旧写法 filter(t=>t.source!==source) 永不生效） ===');
HOT_TOPICS = [];
let r1 = ingestHotItems([{title:'x1',source:'EastMoney',url:'a'},{title:'x2',source:'EastMoney',url:'b'}], 'eastmoney');
ok('首次入库 added=2', r1.added === 2 && HOT_TOPICS.length === 2, JSON.stringify(r1));
ok('首次入库全部打上 scrapeDate', HOT_TOPICS.every(t => t.scrapeDate === TODAY));
ok('首次入库打上 _srcKey', HOT_TOPICS.every(t => t._srcKey === 'eastmoney'));

let r2 = ingestHotItems([{title:'x3',source:'EastMoney',url:'c'}], 'eastmoney');
ok('二次抓取：旧同源条目被替换', HOT_TOPICS.length === 1 && HOT_TOPICS[0].url === 'c', 'len=' + HOT_TOPICS.length);
ok('二次抓取：added=1', r2.added === 1);

console.log('=== 4. 重复条目不产生副本，日期刷新为今日 ===');
HOT_TOPICS = [];
ingestHotItems([{title:'y1',source:'Sina',url:'s1'}], 'sina');
HOT_TOPICS[0].scrapeDate = '2026-01-01';          // 模拟历史日期
let r3 = ingestHotItems([{title:'y1',source:'Sina',url:'s1'}], 'sina');
ok('同源重抓：被整体替换（replaced=1）', r3.replaced === 1, JSON.stringify(r3));
ok('同源重抓：重新计入新增（added=1）', r3.added === 1, JSON.stringify(r3));
ok('同源重抓：日期刷新为今日', HOT_TOPICS[0].scrapeDate === TODAY, HOT_TOPICS[0].scrapeDate);
ok('同源重抓：不产生副本', HOT_TOPICS.length === 1);

console.log('=== 4b. 跨源重复 URL 只刷新日期 ===');
HOT_TOPICS = [];
ingestHotItems([{title:'dup',source:'SinaLive',url:'same'}], 'cls');
let r4 = ingestHotItems([{title:'dup',source:'Sina',url:'same'}], 'sina');
ok('跨源重复：updated=1', r4.updated === 1, JSON.stringify(r4));
ok('跨源重复：added=0', r4.added === 0);
ok('跨源重复：仍然只有 1 条', HOT_TOPICS.length === 1);
ok('跨源重复：归属更新为新源', HOT_TOPICS[0]._srcKey === 'sina');

console.log('=== 5. 跨源隔离 ===');
HOT_TOPICS = [];
ingestHotItems([{title:'k1',source:'SinaLive',url:'k1'}], 'cls');
ingestHotItems([{title:'e1',source:'EastMoney',url:'e1'}], 'eastmoney');
ok('两个源并存', HOT_TOPICS.length === 2);
ingestHotItems([{title:'k0',source:'SinaLive',url:'k0'}], 'cls');
ok('刷新 cls 不影响 eastmoney', HOT_TOPICS.length === 2 && HOT_TOPICS.some(t => t._srcKey === 'eastmoney'));

console.log('=== 6. 容量上限 ===');
HOT_TOPICS = [];
const many = [];
for(let i = 0; i < 320; i++) many.push({title:'t'+i, source:'ITHome', url:'u'+i});
ingestHotItems(many, 'kr36');
ok('超过 300 被截断', HOT_TOPICS.length === 300, 'len=' + HOT_TOPICS.length);
ok('保留最新（末尾）', HOT_TOPICS[HOT_TOPICS.length-1].url === 'u319');

console.log('=== 7. 新鲜度判定口径 ===');
HOT_TOPICS = [];
ingestHotItems([{title:'z1',source:'Sina',url:'z1'},{title:'z2',source:'Sina',url:'z2'}], 'sina');
let todayCnt = HOT_TOPICS.filter(t => t.scrapeDate === TODAY).length;
ok('今日抓取全部计入今日', todayCnt === 2);
HOT_TOPICS.push({title:'old', source:'36KR', url:'old1'});
let noDate = HOT_TOPICS.filter(t => !t.scrapeDate).length;
ok('无日期条数可被统计（旧版恒为 false 却无提示）', noDate === 1);
ok('无日期条目不计入今日', HOT_TOPICS.filter(t => t.scrapeDate === TODAY).length === 2);

console.log('');
console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail === 0 ? 0 : 1);
'''

harness = '\n\n'.join(parts) + '\n' + TESTS
out = os.path.join(TMP, 'hot_logic_test.js')
open(out, 'w', encoding='utf-8').write(harness)

res = subprocess.run([NODE, out], capture_output=True, text=True, encoding='utf-8')
print(res.stdout)
if res.returncode != 0:
    print(res.stderr[:3000])
sys.exit(res.returncode)
