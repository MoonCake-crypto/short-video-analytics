# -*- coding: utf-8 -*-
"""2026-11-15 检测轮次的回归测试（P0-1 / P1-1 / P1-2）。

覆盖三类本轮修复：
  1. P0-1 手工录入补 collects / format / exposure 三字段
  2. P1-1 周报 / 月报（自然周 / 自然月）
  3. P1-2 账号级粉丝画像（audience）+ 4 张画像图接真实数据

用 jsdom 加载真实 analytics-platform.html 跑真实渲染，不 mock 业务逻辑。
jsdom 缺失时输出 SKIP 而非 FAIL（与 import_chain_test 一致）。

用法：python .workbuddy/tests/detect_regression_test.py
退出码 0 = 全部通过。
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # noqa: E402

TMP = ROOT / '.workbuddy' / 'tmp'
TMP.mkdir(parents=True, exist_ok=True)
JSDOM_DIR = TMP / 'jsdomenv'

if not (JSDOM_DIR / 'node_modules' / 'jsdom').is_dir():
    print('SKIP: 未找到 jsdom（%s），跳过 DOM 回归' % (JSDOM_DIR / 'node_modules' / 'jsdom'))
    sys.exit(0)

JS = r'''
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(process.env.JSDOM_DIR);
const ROOT = process.env.PROJ_ROOT;
const html = fs.readFileSync(path.join(ROOT, 'analytics-platform.html'), 'utf8');

let pass = 0, fail = 0;
const fails = [];
function ok(name, cond, extra){
  if(cond){ pass++; }
  else { fail++; fails.push(name + (extra ? '  → ' + extra : '')); }
}
function section(t){ console.log('\n=== ' + t + ' ==='); }
/* 容错求值：被测函数还不存在时，让该条断言红掉而不是整份测试崩掉 */
function safeEval(w, expr, fallback){
  try { return w.eval(expr); }
  catch(e){ return fallback === undefined ? ('__ERR__:' + e.message) : fallback; }
}
function safeJSON(w, expr){
  const v = safeEval(w, expr, '__ERR__');
  if(typeof v === 'string' && v.indexOf('__ERR__') === 0){
    return { __err: v.slice(8) };
  }
  try { return JSON.parse(v); } catch(e){ return { __err: 'parse: ' + v }; }
}

function boot(){
  const errors = [];
  const dom = new JSDOM(html, {
    runScripts:'dangerously', url:'http://localhost:8765/', pretendToBeVisual:true,
    beforeParse(window){
      window.fetch = () => Promise.resolve({ ok:false, status:0,
        json:()=>Promise.resolve({}), text:()=>Promise.resolve('') });
      window.confirm = () => true;
      window.alert = () => {};
      window.prompt = (m,d) => d;
      window.matchMedia = window.matchMedia || (()=>({
        matches:false, addListener(){}, removeListener(){},
        addEventListener(){}, removeEventListener(){} }));
      window.URL.createObjectURL = () => 'blob:stub';
      window.URL.revokeObjectURL = () => {};
      window.onerror = (m,s,l) => { errors.push('onerror: ' + m + ' @' + l); };
      const ce = window.console.error;
      window.console.error = (...a) => { errors.push('console.error: ' + a.join(' ')); ce.apply(window.console, a); };
    }
  });
  return { w: dom.window, d: dom.window.document, errors };
}
const raf = ms => new Promise(r => setTimeout(r, ms));

const SEED2 = `
  ACCOUNTS=[
    {id:'a1',name:'小红书号',platform:'xhs',handle:'@xh',followers:10000,status:'online',
     health:90,growth:'+1%',lastSyncDate:'2026-11-10'},
    {id:'a2',name:'抖音号',platform:'dy',handle:'@dy',followers:30000,status:'online',
     health:80,growth:'+2%',lastSyncDate:'2026-11-12'}
  ];
  CONTENT_LIST=[]; TAG_DATA=[]; refreshAllData();
`;

(async () => {

  /* ================= P0-1 手工录入三字段 ================= */
  section('P0-1 手工录入补 collects / format / exposure');
  {
    const { w, d, errors } = boot();
    await raf(1100);
    w.eval(SEED2); await raf(300);

    ok('表单存在内容形式输入框', !!d.getElementById('manualFormat'), '缺少 #manualFormat');
    ok('表单存在曝光量输入框', !!d.getElementById('manualExposure'), '缺少 #manualExposure');
    ok('表单存在收藏数输入框', !!d.getElementById('manualCollects'), '缺少 #manualCollects');

    // 填表并提交
    d.getElementById('manualTitle').value = '手工笔记';
    d.getElementById('manualAccount').value = '@xh';
    d.getElementById('manualPlatform').value = 'XHS';
    d.getElementById('manualViews').value = '1000';
    d.getElementById('manualLikes').value = '50';
    d.getElementById('manualComments').value = '5';
    d.getElementById('manualShares').value = '2';
    d.getElementById('manualCompletion').value = '40';
    if(d.getElementById('manualExposure')) d.getElementById('manualExposure').value = '20000';
    if(d.getElementById('manualCollects')) d.getElementById('manualCollects').value = '30';
    if(d.getElementById('manualFormat'))  d.getElementById('manualFormat').value = '图文';
    w.eval('addManualContent()');
    await raf(300);

    const item = JSON.parse(w.eval('JSON.stringify(CONTENT_LIST[0] || null)'));
    ok('内容已入库', !!item);
    ok('exposure 落库为 20000（不是 undefined）', item && item.exposure === 20000, String(item && item.exposure));
    ok('collects 落库为 30（不是硬编码 0）', item && item.collects === 30, String(item && item.collects));
    ok('format 落库为「图文」', item && item.format === '图文', JSON.stringify(item && item.format));
    ok('platform 保持大写 XHS（与导入侧一致）', item && item.platform === 'XHS', String(item && item.platform));
    ok('contentFormatOf 识别为 image', w.eval('contentFormatOf(CONTENT_LIST[0])') === 'image',
       w.eval('contentFormatOf(CONTENT_LIST[0])'));

    // 下游：转化率列（必须定位到内容表 #contentTableBody，不是标签表）
    w.switchPage('content'); await raf(300);
    const rowHtml = d.querySelector('#contentTableBody tr');
    const rowText = rowHtml ? rowHtml.textContent.replace(/\s+/g,' ') : '';
    ok('转化率列出现数值（不再恒为 —）', /5\.0%/.test(rowText), rowText.slice(0,200));

    ok('P0-1 无运行时错误', errors.length === 0, errors.join(' | '));
  }

  /* ================= P1-1 周报 / 月报 ================= */
  section('P1-1 周报 / 月报（自然周 / 自然月）');
  {
    const { w, errors } = boot();
    await raf(1100);
    ok('generateWeeklyReport 已定义', w.eval('typeof generateWeeklyReport') === 'function',
       w.eval('typeof generateWeeklyReport'));
    ok('generateMonthlyReport 已定义', w.eval('typeof generateMonthlyReport') === 'function',
       w.eval('typeof generateMonthlyReport'));
    ok('naturalWeekRange 已定义', w.eval('typeof naturalWeekRange') === 'function',
       w.eval('typeof naturalWeekRange'));

    // 自然周：周三 2026-11-11 → 周一 11-09 ~ 周日 11-15
    const wkObj = safeJSON(w, "JSON.stringify(naturalWeekRange(new Date(2026,10,11)))");
    ok('自然周起点为周一', wkObj && wkObj.from === '2026-11-09', JSON.stringify(wkObj));
    ok('自然周终点为周日', wkObj && wkObj.to === '2026-11-15', JSON.stringify(wkObj));

    // 自然是周日当天：2026-11-15 是周日 → 仍属本周
    const wk2 = safeJSON(w, "JSON.stringify(naturalWeekRange(new Date(2026,10,15)))");
    ok('周日归入当周（不跳到下周）', wk2 && wk2.from === '2026-11-09' && wk2.to === '2026-11-15',
       JSON.stringify(wk2));

    // 跨年边界：2027-01-01 是周五 → 2026-12-28 ~ 2027-01-03
    const wk3 = safeJSON(w, "JSON.stringify(naturalWeekRange(new Date(2027,0,1)))");
    ok('跨年周正确（2026-12-28~2027-01-03）',
       wk3 && wk3.from === '2026-12-28' && wk3.to === '2027-01-03', JSON.stringify(wk3));

    // 自然月
    const mo = safeJSON(w, "JSON.stringify(naturalMonthRange(new Date(2026,10,15)))");
    ok('自然月起点为 1 号', mo && mo.from === '2026-11-01', JSON.stringify(mo));
    ok('自然月终点为月末', mo && mo.to === '2026-11-30', JSON.stringify(mo));

    // 2 月（2028 闰年）
    const mo2 = safeJSON(w, "JSON.stringify(naturalMonthRange(new Date(2028,1,10)))");
    ok('闰年 2 月月末为 29 号', mo2 && mo2.to === '2028-02-29', JSON.stringify(mo2));
    const mo3 = safeJSON(w, "JSON.stringify(naturalMonthRange(new Date(2026,1,10)))");
    ok('平年 2 月月末为 28 号', mo3 && mo3.to === '2026-02-28', JSON.stringify(mo3));

    ok('P1-1 无运行时错误', errors.length === 0, errors.join(' | '));
  }

  /* ================= P1-2 账号级画像 ================= */
  section('P1-2 账号级粉丝画像 + 4 图接真实数据');
  {
    const { w, d, errors } = boot();
    await raf(1100);
    w.eval(SEED2); await raf(300);

    // 无画像数据时必须仍是诚实空态（不能回退到示例值）
    const zeroAge = safeEval(w, "JSON.stringify(chartAgeOption().series[0].data)", '__ERR__');
    ok('无画像数据时年龄图仍为全 0', zeroAge === '[0,0,0,0,0]', String(zeroAge));

    // 录入账号级画像
    w.eval(`
      ACCOUNTS[0].audience = {
        age:    {'18-24':10,'25-30':40,'31-40':30,'41-50':15,'50+':5},
        gender: {'女':70,'男':28,'其他':2},
        spend:  {'低':20,'中':50,'高':30},
        geo:    {'上海':100,'北京':80,'广州':60},
        updatedAt: '2026-11-15 10:00'
      };
      refreshAllData();
    `);
    await raf(400);

    const ageData = safeJSON(w, "JSON.stringify(chartAgeOption().series[0].data)");
    ok('录入后年龄图出真实值', JSON.stringify(ageData) === '[10,40,30,15,5]', JSON.stringify(ageData));

    const gData = safeJSON(w, "JSON.stringify(chartGenderOption().series[0].data)");
    ok('录入后性别图出真实值', JSON.stringify(gData) === '[70,28,2]', JSON.stringify(gData));

    const sData = safeJSON(w, "JSON.stringify(chartSpendOption().series[0].data)");
    ok('录入后消费层级出真实值', JSON.stringify(sData) === '[20,50,30]', JSON.stringify(sData));

    // 多账号加权：只有 a1 有画像，a2 没有 → 结果应等于 a1 的分布（不被 0 稀释）
    w.eval('currentAccount = null; refreshAllData();');
    await raf(300);
    const ageAll = safeJSON(w, "JSON.stringify(chartAgeOption().series[0].data)");
    ok('多账号且仅一个号有画像时不被稀释', JSON.stringify(ageAll) === '[10,40,30,15,5]', JSON.stringify(ageAll));

    // 加权：a2 也加画像（权重按粉丝数 10000 : 30000）
    w.eval(`
      ACCOUNTS[1].audience = {
        age:    {'18-24':0,'25-30':0,'31-40':0,'41-50':0,'50+':100},
        gender: {'女':0,'男':100,'其他':0},
        spend:  {'低':0,'中':0,'高':100},
        geo:    {'深圳':10},
        updatedAt: '2026-11-15 10:00'
      };
      refreshAllData();
    `);
    await raf(400);
    const ageW = safeJSON(w, "JSON.stringify(chartAgeOption().series[0].data)");
    // 加权：a1(10000粉, 18-24=10) + a2(30000粉, 18-24=0) → 10*0.25 + 0*0.75 = 2.5
    ok('多账号按粉丝数加权（18-24 应=2.5）',
       Array.isArray(ageW) && Math.abs(ageW[0] - 2.5) < 0.1, JSON.stringify(ageW));
    // 50+：5*0.25 + 100*0.75 = 1.25 + 75 = 76.25
    ok('加权后 50+ 应=76.25',
       Array.isArray(ageW) && Math.abs(ageW[4] - 76.25) < 0.2, JSON.stringify(ageW));

    // 单账号筛选
    w.eval('currentAccount = "a2"; refreshAllData();');
    await raf(300);
    const ageA2 = safeJSON(w, "JSON.stringify(chartAgeOption().series[0].data)");
    ok('切到单账号 a2 时只显示该账号画像', JSON.stringify(ageA2) === '[0,0,0,0,100]', JSON.stringify(ageA2));

    ok('P1-2 无运行时错误', errors.length === 0, errors.join(' | '));
  }

  /* ================= schema v3 迁移 ================= */
  section('SCHEMA v2 → 最新版本迁移');
  {
    const { w } = boot();
    await raf(1100);
    const curVer = w.eval('SCHEMA_VERSION');
    ok('SCHEMA_VERSION 已升到 4', curVer === 4, String(curVer));
    const mig = safeJSON(w, `
      (function(){
        try{
          const r = migrateState({v:2, accounts:[{id:'x1',name:'老账号',platform:'xhs',followers:100}],
                                  contentList:[{title:'老内容',platform:'XHS'}]});
          return JSON.stringify({ok:true, v:r.state.v, accs:r.state.accounts.length,
                                 contents:r.state.contentList.length, notes:r.notes});
        }catch(e){ return JSON.stringify({ok:false, err:e.message}); }
      })()
    `);
    ok('v2 存档可迁移到当前版本', mig.ok === true, JSON.stringify(mig));
    ok('迁移后 v = 当前 SCHEMA_VERSION', mig.v === curVer, String(mig.v));
    ok('迁移不丢账号', mig.accs === 1, String(mig.accs));
    ok('迁移不丢内容', mig.contents === 1, String(mig.contents));
  }

  /* ================= 汇总 ================= */
  console.log('\n================================');
  console.log('通过 ' + pass + ' / ' + (pass + fail));
  if(fail){
    console.log('\n失败项：');
    fails.forEach(f => console.log('  ✗ ' + f));
    process.exit(1);
  }
  process.exit(0);
})();
'''

js_path = TMP / 'detect_regression_test.js'
js_path.write_text(JS, encoding='utf-8')

env = dict(os.environ)
env['JSDOM_DIR'] = str(JSDOM_DIR / 'node_modules' / 'jsdom')
env['PROJ_ROOT'] = str(ROOT)
env['PYTHONIOENCODING'] = 'utf-8'

r = subprocess.run([NODE, str(js_path)], capture_output=True, text=True,
                   encoding='utf-8', errors='replace', env=env)
print(r.stdout or '')
if r.returncode:
    if r.stderr:
        print(r.stderr[:4000])
    print('RESULT: FAILED')
else:
    print('RESULT: PASSED')
sys.exit(r.returncode)
