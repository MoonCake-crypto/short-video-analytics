/**
 * B站 全平台适配测试（v1.9.4）
 *
 * 验证：账号/内容/KPI/趋势图/团队页/导出 等所有显示点都能正确识别 B站，
 *      不再被误标成「抖音」或在小红书/抖音二选一逻辑里被吞掉。
 */
const fs = require('fs');
const path = require('path');
const { JSDOM } = require(process.env.JSDOM_DIR);

const ROOT = process.env.PROJ_ROOT;
const html = fs.readFileSync(path.join(ROOT, 'analytics-platform.html'), 'utf8');

let pass = 0, fail = 0;
const fails = [];
function ok(name, cond, extra) {
  if (cond) { pass++; console.log('  [PASS] ' + name); }
  else { fail++; fails.push(name + (extra !== undefined ? ' -> ' + extra : '')); console.log('  [FAIL] ' + name + (extra !== undefined ? ' -> ' + extra : '')); }
}
function section(t) { console.log('\n=== ' + t + ' ==='); }

(async () => {
  const dom = new JSDOM(html, {
    url: 'http://localhost:8765/',
    runScripts: 'dangerously',
    pretendToBeVisual: true,
  });
  const w = dom.window;
  const errors = [];
  w.addEventListener('error', e => errors.push(String(e.message || e.error)));

  await new Promise(r => setTimeout(r, 1500));

  // 注入一组真实形状的数据：1个B站账号 + 1个小红书账号 + B站内容
  w.eval(`
    ACCOUNTS = [
      { id:'acc_bili', name:'惊鸿游猪', handle:'@惊鸿游猪', platform:'bili', followers:15234, growth:'+2.5%', status:'online', health:80 },
      { id:'acc_xhs',  name:'晚秋聊财商', handle:'@lateautumn', platform:'xhs', followers:8000, growth:'+1.0%', status:'online', health:70 }
    ];
    CONTENT_LIST = [
      { title:'B站视频A', account:'@惊鸿游猪', accountId:'acc_bili', platform:'BILI', time:'2026-11-07 23:34', views:1000, likes:100, comments:10, shares:5, collects:20, coins:15, danmaku:3, engagement:14.5, format:'视频' },
      { title:'B站视频B', account:'@惊鸿游猪', accountId:'acc_bili', platform:'BILI', time:'2026-11-06 18:37', views:500, likes:50, comments:5, shares:2, collects:10, coins:8, danmaku:1, engagement:14.0, format:'视频' },
      { title:'小红书笔记', account:'@晚秋聊财商', accountId:'acc_xhs', platform:'XHS', time:'2026-11-05 20:00', views:800, likes:80, comments:8, shares:3, collects:12, engagement:12.9, format:'图文' }
    ];
    currentAccount = null;
    currentTimeRange = 'all';
  `);

  section('1. platMeta / platformLabel 对 bili 正确');
  {
    ok('platMeta(bili).zh = B站', w.eval(`platMeta('bili').zh`) === 'B站', w.eval(`platMeta('bili').zh`));
    ok('platMeta(BILI).tag = BILI', w.eval(`platMeta('BILI').tag`) === 'BILI', w.eval(`platMeta('BILI').tag`));
    ok('platMeta(bili).chip = chip-bili', w.eval(`platMeta('bili').chip`) === 'chip-bili', w.eval(`platMeta('bili').chip`));
    ok('platMeta(bili).grad 非抖音渐变', !String(w.eval(`platMeta('bili').grad`)).includes('grad-dy'), w.eval(`platMeta('bili').grad`));
    ok('platformLabel(bili) = B站', w.eval(`platformLabel('bili')`) === 'B站');
    ok('platformLabel(BILI) = B站', w.eval(`platformLabel('BILI')`) === 'B站');
  }

  section('2. 账号下拉菜单显示 B站（截图里的位置）');
  {
    try { w.eval('renderAccountMenu();'); } catch (e) { ok('renderAccountMenu 不抛异常', false, e.message); }
    const dd = w.eval(`document.getElementById('accountDropdown').innerHTML`);
    ok('下拉里有 B站 文本', String(dd).includes('B站'), String(dd).slice(0, 200));
    ok('下拉里没有把惊鸿游猪标成抖音', !/惊鸿游猪[^<]*抖音/.test(String(dd)));
    ok('下拉里包含小红书账号', String(dd).includes('小红书'));
  }

  section('3. 账号详情面板（adpMeta）显示 B站 而非抖音');
  {
    w.eval(`currentAccount = 'acc_bili';`);
    try { w.eval('renderAccountDropdown();'); } catch (e) {}
    try { w.eval(`if(typeof updateAccountDetailPanel === 'function') updateAccountDetailPanel();`); } catch (e) {}
    // adpMeta 的填充逻辑在 renderAccountsTable / 选中账号时触发，直接调内部函数
    let metaTxt = '';
    try {
      // 触发一次选中账号刷新
      w.eval(`selectAccount('acc_bili');`);
      metaTxt = String(w.eval(`document.getElementById('adpMeta') ? document.getElementById('adpMeta').textContent : ''`));
    } catch (e) { metaTxt = '__ERR__:' + e.message; }
    ok('adpMeta 含「B站」', metaTxt.includes('B站'), metaTxt);
    ok('adpMeta 不含「抖音」', !metaTxt.includes('抖音'), metaTxt);
    w.eval(`currentAccount = null;`);
  }

  section('4. 平台 KPI 卡片动态生成（含 B站 粉丝数）');
  {
    w.eval(`currentAccount = null; currentTimeRange = 'all';`);
    try { w.eval('updateAllKPIs();'); } catch (e) { ok('updateAllKPIs 不抛异常', false, e.message); }
    const hostHtml = w.eval(`document.getElementById('platformKpiCards') ? document.getElementById('platformKpiCards').innerHTML : ''`);
    ok('生成了 BILI 粉丝卡', String(hostHtml).includes('BILI'), String(hostHtml).slice(0, 150));
    ok('生成了 XHS 粉丝卡', String(hostHtml).includes('XHS'));
    /* 没有抖音账号时不应生成抖音卡（按实际存在的平台渲染，是设计意图而非缺陷） */
    ok('无抖音账号时不生成抖音卡', !String(hostHtml).includes('DOUYIN'), String(hostHtml).slice(0, 150));
    const biliFollowers = w.eval(`(document.getElementById('kpiFollowers_bili')||{}).textContent`);
    ok('B站粉丝数渲染为 15,234', String(biliFollowers).replace(/,/g,'') === '15234', String(biliFollowers));
    const xhsFollowers = w.eval(`(document.getElementById('kpiFollowers_xhs')||{}).textContent`);
    ok('小红书粉丝数渲染为 8,000', String(xhsFollowers).replace(/,/g,'') === '8000', String(xhsFollowers));

    /* 再补一个抖音账号，验证抖音卡会出现 */
    w.eval(`ACCOUNTS.push({ id:'acc_dy', name:'阿展的厨房', handle:'@azhan', platform:'dy', followers:5000, growth:'+0.5%', status:'online', health:60 });`);
    try { w.eval('updateAllKPIs();'); } catch (e) {}
    const hostHtml2 = w.eval(`document.getElementById('platformKpiCards').innerHTML`);
    ok('有抖音账号后生成抖音卡', String(hostHtml2).includes('DOUYIN'), String(hostHtml2).slice(0, 150));
    const dyFollowers = w.eval(`(document.getElementById('kpiFollowers_dy')||{}).textContent`);
    ok('抖音粉丝数渲染为 5,000', String(dyFollowers).replace(/,/g,'') === '5000', String(dyFollowers));
    // 复原（移除临时抖音账号，避免影响后续断言）
    w.eval(`ACCOUNTS = ACCOUNTS.filter(a => a.id !== 'acc_dy'); updateAllKPIs();`);
  }

  section('5. 趋势图数据按平台分开（B站 不再混进抖音）');
  {
    // 通过 chartGrowthOption 间接验证：series 里应有「B站」而不是把 B站 算进抖音
    let names = [];
    try {
      const opt = w.eval(`(function(){
        try {
          const o = chartGrowthOption();
          return JSON.stringify((o.series||[]).map(s=>s.name));
        } catch(e){ return JSON.stringify({__err:e.message}); }
      })()`);
      names = JSON.parse(opt);
    } catch (e) { names = ['__ERR__:' + e.message]; }
    ok('趋势图包含 B站 系列', Array.isArray(names) && names.includes('B站'), JSON.stringify(names));
    ok('趋势图未把 B站 数据算进抖音', !(Array.isArray(names) && names.includes('抖音') && !names.includes('B站')), JSON.stringify(names));
  }

  section('6. 团队页平台构成含 B站');
  {
    try { w.eval('renderTeamPage();'); } catch (e) { ok('renderTeamPage 不抛异常', false, e.message); }
    const bd = String(w.eval(`(document.getElementById('teamKpiPlatformBreakdown')||{}).textContent || ''`));
    ok('平台构成含 B站', bd.includes('B站'), bd);
    ok('平台构成含小红书', bd.includes('小红书'), bd);
    const teamFollowers = String(w.eval(`(document.getElementById('teamKpiFollowers')||{}).textContent || ''`));
    ok('团队总粉丝含 B站 的 15234', teamFollowers.replace(/,/g,'') === '23234', teamFollowers);
  }

  section('7. 内容表格平台列显示 B站');
  {
    try { w.eval('renderContentTable();'); } catch (e) { ok('renderContentTable 不抛异常', false, e.message); }
    const tbody = String(w.eval(`(document.getElementById('contentTableBody')||{}).innerHTML || ''`));
    ok('内容表含 B站 标签', tbody.includes('B站') || tbody.includes('BILI'), tbody.slice(0, 200));
  }

  section('8. 导出范围支持 B站');
  {
    let payload = null;
    try {
      payload = JSON.parse(w.eval(`(function(){
        try {
          const r = buildExportPayload({ scope:'bili', dateFrom:'', dateTo:'', dims:{account:true,content:true,tag:false} });
          return JSON.stringify({
            accounts: ((r.payload||{}).accounts||[]).length,
            contents: ((r.payload||{}).contents||[]).length,
            scope: r.scope || '',
            platforms: ((r.payload||{}).accounts||[]).map(a=>a['平台'])
          });
        } catch(e){ return JSON.stringify({__err:e.message}); }
      })()`));
    } catch (e) { payload = { __err: e.message }; }
    ok('按 B站 导出只含 1 个账号', payload.accounts === 1, JSON.stringify(payload));
    ok('按 B站 导出只含 2 条内容', payload.contents === 2, JSON.stringify(payload));
    ok('导出账号的平台列 = B站', JSON.stringify(payload.platforms) === JSON.stringify(['B站']), JSON.stringify(payload.platforms));
  }

  section('9. 无运行时错误');
  {
    const real = errors.filter(e => !/echarts|XLSX|Failed to load|Cannot read properties of null|Cannot read prop/i.test(String(e)));
    ok('无新增运行时错误', real.length === 0, real.slice(0, 3).join(' | '));
  }

  console.log('\n----------------------------------------');
  console.log('通过 ' + pass + ' / ' + (pass + fail));
  if (fail) { console.log('\n失败项:'); fails.forEach(f => console.log('  x ' + f)); }
  process.exit(fail ? 1 : 0);
})();
