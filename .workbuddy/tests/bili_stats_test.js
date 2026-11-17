/**
 * B站 账号统计数据导入验证（v1.9.5）
 *
 * 验证浏览器脚本带回的 stats（粉丝数/总获赞/投稿数）
 * 能正确写入账号记录并在各显示点渲染。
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
  const dom = new JSDOM(html, { url: 'http://localhost:8765/', runScripts: 'dangerously', pretendToBeVisual: true });
  const w = dom.window;
  const errors = [];
  w.addEventListener('error', e => errors.push(String(e.message || e.error)));
  await new Promise(r => setTimeout(r, 1500));

  section('1. applyBiliStats 写入账号统计');
  {
    w.eval(`ACCOUNTS = []; CONTENT_LIST = []; currentAccount = null; currentTimeRange = 'all';`);
    const stats = {
      name: '惊鸿游猪', follower: 15234, following: 88, likeNum: 98765,
      archiveCount: 18, level: 5, face: 'https://example.com/a.jpg', sign: '测试签名'
    };
    const videos = [{
      bvid: 'BV1GJ411x7h7', title: '测试视频', view: 1000, like: 100, coin: 50,
      favorite: 30, share: 10, reply: 20, danmaku: 5,
      pubdate: 1794065647, duration: 213, owner: '惊鸿游猪'
    }];
    const res = w.eval(`(function(){
      try {
        const r = applyBiliVideos(${JSON.stringify(videos)}, '惊鸿游猪', 'append', ${JSON.stringify(stats)});
        return JSON.stringify({ added: r.added, statsApplied: r.statsApplied, acc: r.account });
      } catch(e) { return JSON.stringify({__err: e.message}); }
    })()`);
    const r = JSON.parse(res);
    ok('applyBiliVideos 不抛异常', !r.__err, r.__err);
    ok('视频已添加', r.added === 1, String(r.added));
    ok('statsApplied = true', r.statsApplied === true, String(r.statsApplied));
    ok('账号粉丝数 = 15234', r.acc && Number(r.acc.followers) === 15234, String(r.acc && r.acc.followers));
    ok('账号总获赞 = 98765', r.acc && Number(r.acc.likeNum) === 98765, String(r.acc && r.acc.likeNum));
    ok('账号投稿数 = 18', r.acc && Number(r.acc.archiveCount) === 18, String(r.acc && r.acc.archiveCount));
    ok('账号等级 = 5', r.acc && Number(r.acc.level) === 5, String(r.acc && r.acc.level));
    ok('账号 platform = bili', r.acc && r.acc.platform === 'bili', String(r.acc && r.acc.platform));
    ok('健康度按数据完整性计算(100)', r.acc && Number(r.acc.health) === 100, String(r.acc && r.acc.health));
  }

  section('2. 二次同步：增量计算 growth');
  {
    const stats2 = {
      name: '惊鸿游猪', follower: 16000, following: 90, likeNum: 100000,
      archiveCount: 19, level: 5
    };
    const videos2 = [{ bvid: 'BV1xx411c7mD', title: '第二个视频', view: 500, like: 50, coin: 10, favorite: 5, share: 2, reply: 3, danmaku: 1, pubdate: 1794000000, duration: 100, owner: '惊鸿游猪' }];
    const res = w.eval(`(function(){
      try {
        const r = applyBiliVideos(${JSON.stringify(videos2)}, '惊鸿游猪', 'append', ${JSON.stringify(stats2)});
        return JSON.stringify({ acc: r.account });
      } catch(e) { return JSON.stringify({__err: e.message}); }
    })()`);
    const r = JSON.parse(res);
    ok('粉丝数更新为 16000', Number(r.acc.followers) === 16000, String(r.acc.followers));
    const growthNum = parseFloat(String(r.acc.growth).replace(/[^-\d.]/g, ''));
    ok('growth 计算为正数 (约 +5.0%)', growthNum > 4.5 && growthNum < 5.5, String(r.acc.growth));
    ok('账号只有 1 个（没重复创建）', w.eval('ACCOUNTS.length') === 1, String(w.eval('ACCOUNTS.length')));
    ok('内容累计 2 条', w.eval('CONTENT_LIST.length') === 2, String(w.eval('CONTENT_LIST.length')));
  }

  section('3. 账号表格显示总获赞');
  {
    try { w.eval('renderAccountsTable();'); } catch (e) {}
    const tbody = String(w.eval(`(document.getElementById('accountsTableBody')||{}).innerHTML || ''`));
    ok('表格显示「获赞」', tbody.includes('获赞'), tbody.slice(0, 200));
    ok('表格显示 100,000', tbody.includes('100,000'), '');
    ok('表格显示 B站 标签', tbody.includes('BILI'), '');
  }

  section('4. 账号详情面板显示粉丝/总获赞/投稿数');
  {
    try { w.eval(`selectAccount(ACCOUNTS[0].id);`); } catch (e) {}
    const followers = String(w.eval(`(document.getElementById('adpFollowers')||{}).textContent || ''`));
    const likes = String(w.eval(`(document.getElementById('adpTotalLikes')||{}).textContent || ''`));
    const noteLabel = String(w.eval(`(document.getElementById('adpNoteCountLabel')||{}).textContent || ''`));
    const meta = String(w.eval(`(document.getElementById('adpMeta')||{}).textContent || ''`));
    ok('粉丝数显示 1.6w', followers.includes('1.6w') || followers.includes('16,000'), followers);
    ok('总获赞显示 10.0w', likes.includes('10.0w') || likes.includes('100,000'), likes);
    ok('B站 标签为「投稿数」', noteLabel === '投稿数', noteLabel);
    ok('adpMeta 显示 B站 而非抖音', meta.includes('B站') && !meta.includes('抖音'), meta);
  }

  section('5. 平台 KPI 卡片显示 B站');
  {
    w.eval(`currentAccount = null; currentTimeRange = 'all';`);
    try { w.eval('updateAllKPIs();'); } catch (e) {}
    const bili = String(w.eval(`(document.getElementById('kpiFollowers_bili')||{}).textContent || ''`));
    ok('B站粉丝卡显示 16,000', bili.replace(/[,]/g, '') === '16000', bili);
  }

  section('6. 数据校验不再误报 B站 platform 异常');
  {
    let issues = [];
    try {
      const r = w.eval(`(function(){
        try {
          const list = validateDataConsistency();
          return JSON.stringify((list||[]).filter(x => x.type === 'invalid_platform'));
        } catch(e) { return JSON.stringify([{__err:e.message}]); }
      })()`);
      issues = JSON.parse(r);
    } catch (e) { issues = [{ __err: e.message }]; }
    ok('无 invalid_platform 误报', issues.length === 0, JSON.stringify(issues));
  }

  section('7. 无运行时错误');
  {
    const real = errors.filter(e => !/echarts|XLSX|Failed to load|Cannot read prop/i.test(String(e)));
    ok('无新增运行时错误', real.length === 0, real.slice(0, 3).join(' | '));
  }

  console.log('\n----------------------------------------');
  console.log('通过 ' + pass + ' / ' + (pass + fail));
  if (fail) { console.log('\n失败项:'); fails.forEach(f => console.log('  x ' + f)); }
  process.exit(fail ? 1 : 0);
})();
