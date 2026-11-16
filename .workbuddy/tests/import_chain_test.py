# -*- coding: utf-8 -*-
"""导入链路回归测试（P1 补强）
覆盖本轮新增/改动的关键路径，全部用 SheetJS 动态构造测试数据（不依赖桌面真实文件）：
  A 观看数据（KV+趋势）→ 账号 KPI/趋势/增长率
  B 笔记明细（双表头+单位值）→ content 解析、曝光与观看分离
  C applyImportedData → 时间转换、账号归属、fallback 不重复建账
  D GitHub token 不写 localStorage（P0-2 回归）

依赖 jsdom（.workbuddy/tmp/jsdomenv/node_modules）；缺失时输出 SKIP 而非 FAIL。
"""
import os, subprocess, sys, tempfile

ROOT = r'D:/Aworkbuddy/任务/数据分析平台(1)/数据分析平台'
HTML = os.path.join(ROOT, 'analytics-platform.html')
VENDOR = os.path.join(ROOT, 'vendor', 'xlsx.full.min.js')
JSDOM_MODULES = os.path.join(ROOT, '.workbuddy', 'tmp', 'jsdomenv', 'node_modules')

if not os.path.isdir(os.path.join(JSDOM_MODULES, 'jsdom')):
    print('SKIP: jsdom 未安装（.workbuddy/tmp/jsdomenv/node_modules/jsdom）')
    sys.exit(0)

JS = r'''
const fs = require('fs');
const { JSDOM } = require('jsdom');
const XLSX = require(__VENDOR__);
const html = fs.readFileSync(__HTML__, 'utf8');

const jsonOk = (o) => Promise.resolve({ ok:true, status:200, json:()=>Promise.resolve(o) });
const dom = new JSDOM(html, {
  runScripts: 'dangerously', url: 'http://localhost:8765/', pretendToBeVisual: true,
  beforeParse(window){
    window.XLSX = XLSX;
    window.fetch = (url, opts) => {
      const u = String(url);
      if (u.indexOf('/api/token') >= 0) return jsonOk({ ok:true, token:'test-token' });
      if (u.indexOf('/api/gh-token') >= 0) {
        if (opts && opts.method === 'POST') return jsonOk({ ok:true });
        return jsonOk({ ok:true, configured:true, repo:'u/r', branch:'main', path:'data/backup.json' });
      }
      return jsonOk({ ok:false });
    };
    window.confirm = () => true; window.alert = () => {};
    window.matchMedia = window.matchMedia || (()=>({matches:false,addListener(){},removeListener(){},addEventListener(){},removeEventListener(){}}));
  }
});
const w = dom.window, d = w.document;

let pass = 0, fail = 0;
function ok(name, cond, extra){
  if (cond) { pass++; console.log('PASS ' + name); }
  else { fail++; console.log('FAIL ' + name + (extra !== undefined ? ' -> ' + String(extra).slice(0,120) : '')); }
}

setTimeout(async () => {
  // ========== A. 观看数据（KV + 趋势） ==========
  const wbA = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wbA, XLSX.utils.aoa_to_sheet([
    ['指标','数值'], ['曝光',1000], ['观看',200], ['封面点击率(%)',25],
    ['平均观看时长(s)',30], ['总完播率(%)',40], ['观看环比(%)',4558]
  ]), '账号总体观看数据');
  XLSX.utils.book_append_sheet(wbA, XLSX.utils.aoa_to_sheet([
    ['日期','数值'], ['2026年11月01日',100], ['2026年11月02日',120]
  ]), '曝光趋势');
  XLSX.utils.book_append_sheet(wbA, XLSX.utils.aoa_to_sheet([
    ['日期','数值'], ['2026年11月01日',10], ['2026年11月02日',12]
  ]), '观看趋势');

  const rA = w.smartParseXlsxWorkbook(wbA, '近30日观看数据.xlsx', { name:'测试账号', platform:'xhs' });
  const a = (rA.accounts && rA.accounts[0]) || {};
  ok('A1 账号名指定生效', a.name === '测试账号', a.name);
  ok('A2 平台=xhs', a.platform === 'xhs', a.platform);
  ok('A3 KPI 曝光=1000', a.__kpi && a.__kpi.totalViews === 1000, a.__kpi && a.__kpi.totalViews);
  ok('A4 KPI 观看=200', a.__kpi && a.__kpi.totalWatches === 200);
  ok('A5 KPI 点击率=25', a.__kpi && a.__kpi.ctr === 25);
  ok('A6 KPI 均时长=30', a.__kpi && a.__kpi.avgWatchSec === 30);
  ok('A7 趋势 views 2 条', !!(a.__timeseries && a.__timeseries.views && Object.keys(a.__timeseries.views).length === 2));
  ok('A8 增长率=0%（观看环比不冒充粉丝增长）', a.growth === '0%', a.growth);

  // ========== B. 笔记明细（双表头 + 带单位） ==========
  const wbB = XLSX.utils.book_new();
  const fakeHeader = new Array(13).fill('最多导出排序后前1000条笔记');
  XLSX.utils.book_append_sheet(wbB, XLSX.utils.aoa_to_sheet([
    fakeHeader,
    ['笔记标题','首次发布时间','体裁','曝光','观看量','封面点击率','点赞','评论','收藏','涨粉','分享','人均观看时长','弹幕'],
    ['笔记A','2026年11月01日10时30分00秒','图文',500,100,'25%',10,3,2,1,1,30,0],
    ['笔记B','2026年11月02日20时15分00秒','视频',800,150,'30%',20,5,3,2,2,45,1]
  ]), 'Sheet1');

  const rB = w.smartParseXlsxWorkbook(wbB, '笔记列表明细表.xlsx', { name:'测试账号', platform:'xhs' });
  ok('B1 content 2 条', rB.content.length === 2, rB.content.length);
  ok('B2 双表头被跳过（标题=笔记A）', rB.content[0] && rB.content[0].title === '笔记A', rB.content[0] && rB.content[0].title);
  ok('B3 曝光存 exposure=500', rB.content[0] && rB.content[0].exposure === 500, rB.content[0] && rB.content[0].exposure);
  ok('B4 观看量存 views=100', rB.content[0] && rB.content[0].views === 100, rB.content[0] && rB.content[0].views);
  ok('B5 曝光与观看未混淆', !!rB.content[0] && rB.content[0].exposure !== rB.content[0].views);

  // ========== C. applyImportedData ==========
  w.eval('ACCOUNTS=[]; CONTENT_LIST=[]; TAG_DATA=[]');
  w.applyImportedData(
    { accounts:[{ name:'测试账号', platform:'xhs', followers:0, status:'online', health:75, growth:'0%' }], content: rB.content },
    'replace', 'all'
  );
  const acctLen = w.eval('ACCOUNTS.length');
  const contLen = w.eval('CONTENT_LIST.length');
  const t0 = w.eval('CONTENT_LIST[0].time');
  const orphan = w.eval('CONTENT_LIST.filter(function(c){return !c.accountId;}).length');
  ok('C1 只建 1 个账号（fallback 不重复建账）', acctLen === 1, acctLen);
  ok('C2 content 落库 2 条', contLen === 2, contLen);
  ok('C3 时间转 YYYY-MM-DD HH:mm', /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(String(t0)), t0);
  ok('C4 无孤儿内容', orphan === 0, orphan);
  ok('C5 账号名=测试账号', w.eval('ACCOUNTS[0].name') === '测试账号');

  // ========== D. GitHub token 不写 localStorage（P0-2 回归） ==========
  try {
    d.getElementById('ghToken').value = 'ghp_SHOULD_NOT_PERSIST';
    d.getElementById('ghRepo').value = 'u/r';
    await w.saveGhConfig();
    const stored = String(w.localStorage.getItem('ap_gh_sync') || '');
    ok('D1 localStorage 不含明文 token', stored.indexOf('ghp_SHOULD_NOT_PERSIST') < 0, stored);
    ok('D2 localStorage 保留 repo', stored.indexOf('u/r') >= 0, stored);
  } catch (e) {
    ok('D1 localStorage 不含明文 token', false, e.message);
  }

  console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
  process.exit(fail === 0 ? 0 : 1);
}, 700);
'''

js = (JS
      .replace('__VENDOR__', repr(VENDOR).replace("'", "'"))
      .replace('__HTML__', repr(HTML).replace("'", "'")))

fd, path = tempfile.mkstemp(suffix='.js', dir=os.path.dirname(os.path.abspath(__file__)))
os.close(fd)
with open(path, 'w', encoding='utf-8') as f:
    f.write(js)

node = None
for cand in [
    r'C:/Users/16597/.workbuddy/binaries/node/versions/22.22.2-6/node.exe',
    'node',
]:
    if os.path.exists(cand) or cand == 'node':
        node = cand
        break

env = dict(os.environ, NODE_PATH=JSDOM_MODULES)
try:
    r = subprocess.run([node, path], capture_output=True, text=True, timeout=90, env=env)
    out = (r.stdout or '') + (r.stderr or '')
    print(out.strip())
    sys.exit(r.returncode)
finally:
    try:
        os.remove(path)
    except Exception:
        pass
