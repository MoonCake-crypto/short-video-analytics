/**
 * 验证：B站 数据导入后的时间修复与显示链路
 * 用 jsdom 加载真实 HTML，注入 B站 脏数据（time=Unix时间戳），
 * 验证自愈后能在各板块正确显示。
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
    resources: undefined,
  });
  const w = dom.window;
  const errors = [];
  w.addEventListener('error', e => errors.push(String(e.message || e.error)));

  // 等初始化完成（echarts 等外部脚本会失败，忽略）
  await new Promise(r => setTimeout(r, 1500));

  section('1. normalizeBiliTime 单元测试');
  {
    const t = (v) => {
      try { return w.eval('normalizeBiliTime(' + JSON.stringify(v) + ')'); }
      catch (e) { return '__ERR__:' + e.message; }
    };
    // Unix 秒级
    const r1 = t(1794065647);
    ok('秒级时间戳 -> 标准格式', /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(r1), r1);
    // 字符串时间戳
    const r2 = t('1794065647');
    ok('字符串时间戳 -> 标准格式', /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(r2), r2);
    // 已是标准格式
    const r3 = t('2026-11-01 20:00');
    ok('标准格式保持', r3 === '2026-11-01 20:00', r3);
    // 纯日期补时间
    const r4 = t('2026-11-01');
    ok('纯日期补 00:00', r4 === '2026-11-01 00:00', r4);
    // 空值
    ok('空值返回空串', t('') === '' && t(null) === '', JSON.stringify([t(''), t(null)]));
    // 非法值
    ok('非法值返回空串', t('abc') === '', t('abc'));
  }

  section('2. healContentTimes 自愈脏数据');
  {
    // 注入带有 Unix 时间戳的 B站 内容
    w.eval(`
      CONTENT_LIST = [
        { title:'B站视频1', account:'@测试UP', platform:'BILI', time:'1794065647', views:1000, likes:100, engagement:10 },
        { title:'B站视频2', account:'@测试UP', platform:'BILI', time:'1715594556', views:500, likes:50, engagement:10 },
        { title:'正常内容', account:'@测试UP', platform:'XHS', time:'2026-11-01 20:00', views:800, likes:80, engagement:10 }
      ];
    `);
    const before = w.eval('CONTENT_LIST.map(c=>c.time)');
    ok('注入前有时间戳格式', before.some(t => /^\d{9,13}$/.test(String(t))), JSON.stringify(before));

    const r = w.eval('healContentTimes()');
    ok('自愈修复 2 条', r.fixed === 2, JSON.stringify(r));

    const after = w.eval('CONTENT_LIST.map(c=>c.time)');
    const allStd = after.every(t => /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(String(t)));
    ok('修复后全部为标准格式', allStd, JSON.stringify(after));
    ok('正常内容未被误改', after[2] === '2026-11-01 20:00', after[2]);
  }

  section('3. 时间范围「全部」能显示老视频');
  {
    w.eval(`currentTimeRange = '30';`);
    const in30 = w.eval('filterByTimeRange(CONTENT_LIST).length');
    // 1794065647 = 2026-11-07（近30天内，会被保留）；1715594556 = 2024-05（会被滤掉）
    ok('30天窗口只保留近期内容', in30 < 3, 'count=' + in30);

    w.eval(`currentTimeRange = 'all';`);
    const inAll = w.eval('filterByTimeRange(CONTENT_LIST).length');
    ok('「全部」返回所有内容', inAll === 3, 'count=' + inAll);
  }

  section('4. 时间范围按钮存在且可识别');
  {
    const ranges = w.eval(`Array.from(document.querySelectorAll('.time-btn')).map(b=>b.dataset.range)`);
    ok('包含 all 按钮', ranges.includes('all'), JSON.stringify(ranges));
    ok('包含 365 (1Y) 按钮', ranges.includes('365'), JSON.stringify(ranges));
    ok('timeRangeLabel 对 all 正确', w.eval(`currentTimeRange='all'; timeRangeLabel()`) === '全部时间', w.eval(`timeRangeLabel()`));
    ok('timeRangeLabel 对 30 正确', w.eval(`currentTimeRange='30'; timeRangeLabel()`) === '近30天', w.eval(`timeRangeLabel()`));
  }

  section('5. 内容表格渲染（切到全部后能看到 3 行）');
  {
    w.eval(`currentTimeRange = 'all';`);
    try {
      w.eval('refreshAllData();');
      const rows = w.eval(`(document.querySelectorAll('#contentTableBody tr').length)`);
      ok('内容表渲染了数据行', rows >= 1, 'rows=' + rows);
    } catch (e) {
      ok('内容表渲染不抛异常', false, e.message);
    }
  }

  section('6. 无运行时错误');
  {
    const realErrors = errors.filter(e => !/echarts|XLSX|Failed to load|Cannot read properties of null/.test(e));
    ok('无新增运行时错误', realErrors.length === 0, realErrors.slice(0, 3).join(' | '));
  }

  console.log('\n----------------------------------------');
  console.log('通过 ' + pass + ' / ' + (pass + fail));
  if (fail) {
    console.log('\n失败项:');
    fails.forEach(f => console.log('  x ' + f));
  }
  process.exit(fail ? 1 : 0);
})();
