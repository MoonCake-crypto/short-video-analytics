# -*- coding: utf-8 -*-
"""服务端热点缓存合入回归测试。

验证四件事：
1. 定时任务抓到的条目能从 /api/hot-cache 合入页面（此前只存 count，条目被丢弃）
2. 缓存日期早于本地时**不覆盖**本地（否则昨天的缓存会把今天手动抓的结果冲掉）
3. 合入时保留缓存自己的 scrapeDate，不能统一盖成今天（否则「今日已刷新 N 条」是假的）
4. 同源重复合入不产生副本（按源键整体替换）

运行：python .workbuddy/tests/hot_cache_test.py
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
    """支持 async 声明：返回的切片从 'function' 起，需带上前面的 async。"""
    marker = 'function ' + name + '('
    i = html.find(marker)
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
                code = html[i:k + 1]
                if html[max(0, i - 6):i] == 'async ':
                    code = 'async ' + code
                return code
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
    'const PROXY_BASE = "http://localhost:8765";',
    extract_function('hotSrcKey'),
    extract_function('normalizeHotTopics'),
    extract_function('ingestHotItems'),
    extract_function('shouldAdoptServerCache'),
    'let SERVER_HOT_CACHE_AT = "";',
    extract_function('loadServerHotCache'),
]

TESTS = r'''
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; console.log('  [PASS] ' + name); }
  else { fail++; console.log('  [FAIL] ' + name + (extra ? '  -> ' + extra : '')); }
}

/* ---- 桩：页面渲染与存档与网络 ---- */
function saveState(){ SAVED++; }
let SAVED = 0;
function renderHotTopics(){}
function updateHotFreshness(){}
let PAYLOAD = null, FETCH_FAIL = false;
globalThis.fetch = async () => {
  if(FETCH_FAIL) throw new Error('connect ECONNREFUSED');
  return { ok: true, json: async () => PAYLOAD };
};
/* SEC-01 之后前端统一走 apiFetch（补 X-API-Token），这里保持同样的契约 */
globalThis.apiFetch = globalThis.fetch;

const TODAY = localDateStr();
const YDAY = (function(){ const d = new Date(); d.setDate(d.getDate() - 1);
  const p = n => (n < 10 ? '0' + n : '' + n); return d.getFullYear() + '-' + p(d.getMonth()+1) + '-' + p(d.getDate()); })();

function cacheOf(entries){
  return { ok: true, updatedAt: TODAY + ' 10:00:00', today: TODAY,
    sources: entries.map(e => ({ key: e.key, scrapeDate: e.date, fetchedAt: e.date + ' 10:00:00',
      count: e.items.length, items: e.items })) };
}

(async function(){
  console.log('=== 1. 采纳判定纯函数 ===');
  ok('今天 >= 今天 → 采纳', shouldAdoptServerCache(TODAY, [TODAY]) === true);
  ok('昨天 < 今天 → 不采纳', shouldAdoptServerCache(YDAY, [TODAY]) === false);
  ok('今天 > 昨天 → 采纳', shouldAdoptServerCache(TODAY, [YDAY]) === true);
  ok('本地空 → 采纳', shouldAdoptServerCache(YDAY, []) === true);
  ok('本地全无日期 → 采纳', shouldAdoptServerCache(YDAY, [null, '']) === true);
  ok('缓存无日期 → 不采纳（不伪造新鲜度）', shouldAdoptServerCache('', [TODAY]) === false);
  ok('缓存日期格式非法 → 不采纳', shouldAdoptServerCache('2026/10/23', []) === false);

  console.log('=== 2. 定时任务条目能进页面（核心缺口） ===');
  HOT_TOPICS = [];
  PAYLOAD = cacheOf([{ key:'eastmoney', date:TODAY, items:[
    {title:'e1', source:'EastMoney', url:'e1', time:'09:01'},
    {title:'e2', source:'EastMoney', url:'e2', time:'09:02'}] }]);
  let r = await loadServerHotCache();
  ok('采纳 1 个源', r.adopted === 1, JSON.stringify(r));
  ok('条目进入 HOT_TOPICS', HOT_TOPICS.length === 2, 'len=' + HOT_TOPICS.length);
  ok('打上源键', HOT_TOPICS.every(t => t._srcKey === 'eastmoney'));
  ok('落盘（saveState 被调用）', SAVED > 0, 'SAVED=' + SAVED);
  ok('记录缓存时间', SERVER_HOT_CACHE_AT !== '');

  console.log('=== 3. 昨天的缓存不能盖掉今天的数据 ===');
  HOT_TOPICS = [];
  ingestHotItems([{title:'fresh', source:'Sina', url:'f1'}], 'sina', TODAY);
  PAYLOAD = cacheOf([{ key:'sina', date:YDAY, items:[{title:'stale', source:'Sina', url:'s2'}] }]);
  let r2 = await loadServerHotCache();
  ok('不采纳', r2.adopted === 0, JSON.stringify(r2));
  ok('跳过计数 = 1', r2.skipped === 1, JSON.stringify(r2));
  ok('本地今日数据未被覆盖', HOT_TOPICS.length === 1 && HOT_TOPICS[0].url === 'f1');

  console.log('=== 4. 合入时保留缓存自己的抓取日期 ===');
  HOT_TOPICS = [];
  PAYLOAD = cacheOf([{ key:'kr36', date:YDAY, items:[{title:'k1', source:'ITHome', url:'k1'}] }]);
  await loadServerHotCache();
  ok('日期是缓存的昨天', HOT_TOPICS[0] && HOT_TOPICS[0].scrapeDate === YDAY, HOT_TOPICS[0] && HOT_TOPICS[0].scrapeDate);
  ok('不计入「今日已刷新」', HOT_TOPICS.filter(t => t.scrapeDate === TODAY).length === 0);

  console.log('=== 5. 同源重复合入不产生副本 ===');
  HOT_TOPICS = [];
  ingestHotItems([{title:'e1', source:'EastMoney', url:'e1'}], 'eastmoney', TODAY);
  PAYLOAD = cacheOf([{ key:'eastmoney', date:TODAY, items:[
    {title:'e1', source:'EastMoney', url:'e1'},
    {title:'e2', source:'EastMoney', url:'e2'}] }]);
  await loadServerHotCache();
  ok('数量为 2 而非 3', HOT_TOPICS.length === 2, 'len=' + HOT_TOPICS.length);
  ok('e2 已进入', HOT_TOPICS.some(t => t.url === 'e2'));

  console.log('=== 6. 多源并存与源键归一 ===');
  HOT_TOPICS = [];
  PAYLOAD = cacheOf([
    { key:'eastmoney', date:TODAY, items:[{title:'e', source:'EastMoney', url:'u-e'}] },
    { key:'sina', date:TODAY, items:[{title:'s', source:'Sina', url:'u-s'}] },
    { key:'kr36', date:TODAY, items:[{title:'k', source:'ITHome', url:'u-k'}] }]);
  let r6 = await loadServerHotCache();
  ok('三个源都采纳', r6.adopted === 3, JSON.stringify(r6));
  ok('三个源并存', HOT_TOPICS.length === 3, 'len=' + HOT_TOPICS.length);
  ok('kr36 归一到同一源键', HOT_TOPICS.filter(t => hotSrcKey(t) === 'kr36').length === 1);

  console.log('=== 7. 异常与空数据不破坏页面 ===');
  HOT_TOPICS = [];
  ingestHotItems([{title:'keep', source:'Sina', url:'keep'}], 'sina', TODAY);
  PAYLOAD = cacheOf([{ key:'sina', date:TODAY, items:[] }]);
  let r7 = await loadServerHotCache();
  ok('空 items 的源被跳过', r7.adopted === 0, JSON.stringify(r7));
  ok('本地数据保留', HOT_TOPICS.length === 1 && HOT_TOPICS[0].url === 'keep');

  FETCH_FAIL = true;
  let r8 = await loadServerHotCache();
  ok('后端未启动时静默降级（不抛异常）', r8.adopted === 0 && !!r8.error, JSON.stringify(r8));
  ok('降级后本地数据仍保留', HOT_TOPICS.length === 1);
  FETCH_FAIL = false;

  console.log('');
  console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
  process.exit(fail === 0 ? 0 : 1);
})();
'''

harness = '\n\n'.join(parts) + '\n' + TESTS
out = os.path.join(TMP, 'hot_cache_test.js')
open(out, 'w', encoding='utf-8').write(harness)

res = subprocess.run([NODE, out], capture_output=True, text=True, encoding='utf-8')
print(res.stdout)
if res.returncode != 0:
    print(res.stderr[:3000])
sys.exit(res.returncode)
