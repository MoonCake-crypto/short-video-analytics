# -*- coding: utf-8 -*-
"""本轮修复（2026-10-23 代码审查 41 项）的回归测试。

设计：从 analytics-platform.html 里抽真实函数源码，配最小 DOM/localStorage 桩，
在 node 下跑断言。不复制业务代码，改 HTML 后这里自动跟着变。

覆盖：
  A. 测试基建自检（TEST-01：不能再硬编码某个用户的 node 绝对路径）
  B. P0：IMP-01 备份导入、SNAP-01 快照闸门、UI-01 画像页容器
  C. P1：ACC-01/02/03、EXP-01、IMP-02、IMP-03、UI-02、SNAP-02
  D. P2/P3：UI-03/04/05/06/07、AI-01、EXP-02、LOGIC-01/02
运行：python .workbuddy/tests/fix_regression_test.py
"""
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, 'analytics-platform.html')
TMP = os.path.join(ROOT, '.workbuddy', 'tmp')
os.makedirs(TMP, exist_ok=True)

sys.path.insert(0, HERE)
from _node import NODE  # noqa: E402

html = open(SRC, encoding='utf-8').read()

passed = 0
failed = 0


def ok(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1
        print('  [PASS] ' + name)
    else:
        failed += 1
        print('  [FAIL] ' + name + ('  -> ' + str(extra) if extra else ''))
    return bool(cond)


def section(title):
    print('\n== ' + title + ' ==')


def extract(name):
    """按大括号配平抽取 function name(...){...} 的源码"""
    m = re.search(r'^function\s+' + re.escape(name) + r'\s*\(', html, re.M)
    if not m:
        return None
    i = html.index('{', m.end() - 1)
    depth = 0
    for j in range(i, len(html)):
        ch = html[j]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return html[m.start():j + 1]
    return None


# =====================================================================
section('A. 测试基建 (TEST-01)')
# =====================================================================
hard = []
NEEDLES = ['Users/' + 'Administrator']
for f in sorted(glob.glob(os.path.join(HERE, '*.py'))):
    if os.path.basename(f).startswith('_'):
        continue
    txt = open(f, encoding='utf-8').read()
    if any(n in txt for n in NEEDLES):
        hard.append(os.path.basename(f))
ok('A1 没有测试脚本硬编码 Administrator 的 node 路径', not hard, hard)
ok('A2 _node.py 存在并可被导入', os.path.isfile(os.path.join(HERE, '_node.py')))
ok('A3 NODE 指向真实存在的可执行文件', os.path.isfile(NODE), NODE)


# =====================================================================
# 抽函数 + 跑 node
# =====================================================================
def node_run(js, tag, timeout=None):
    p = os.path.join(TMP, 'fixreg_' + tag + '.js')
    open(p, 'w', encoding='utf-8').write(js)
    try:
        r = subprocess.run([NODE, p], capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    except subprocess.TimeoutExpired:
        print('  ---- node 超时（%ss）----' % timeout)
        return None
    if r.returncode:
        print('  ---- node stderr ----')
        print((r.stderr or '')[:2000])
    return r


def fail_on_js(r, name):
    ok(name, r.returncode == 0 and '[FAIL]' not in (r.stdout or ''), (r.stdout or '')[-600:])


# =====================================================================
section('B. P0 修复')
# =====================================================================

# --- IMP-01：备份 JSON 走「数据导入」不能丢内容 ---
fn = extract('normalizeImportData')
ok('B1.1 normalizeImportData 存在', fn is not None)
if fn:
    js = r'''
const out = [];
function __log(x){ out.push(x); }
function pick(){}
let STATE = null;
''' + fn + r'''
/* 模拟 exportFullBackup 产出的文档 */
const backup = {kind:'full-backup', schema:2, state:{
  v:2, accounts:[{id:'acc_1', name:'A'}],
  contentList:[{title:'c1'},{title:'c2'}],
  tagData:[{tag:'#x'}], hotTopics:[{title:'h1'}],
  alertHistory:[{title:'a1'}], aiChat:[], schedules:[], exportHistory:[]
}};
let r = normalizeImportData(backup);
console.log(JSON.stringify(r));
'''
    r = node_run(js, 'imp01')
    fail_on_js(r, 'B1.2 备份文档能被解析（不抛异常）')
    if r.returncode == 0:
        try:
            d = json.loads((r.stdout or '{}').strip().splitlines()[-1])
        except Exception:
            d = {}
        ok('B1.3 备份导入能捞到 contentList', len(d.get('content') or []) == 2, d.get('content'))
        ok('B1.4 备份导入能捞到 tagData', len(d.get('tags') or []) == 1, d.get('tags'))

# --- SNAP-01：快照失败必须阻断破坏性操作 ---
ok('B2.1 snapshotGate 已实现', 'function snapshotGate' in html)
if 'function snapshotGate' in html:
    js = r'''
let localStorage = (function(){
  let store = {};
  return {
    setItem(k,v){ if(String(k).indexOf('analytics_snapshot_') === 0) throw new Error('QuotaExceededError'); store[k]=v; },
    getItem(k){ return store[k] === undefined ? null : store[k]; },
    removeItem(k){ delete store[k]; },
    key(i){ return Object.keys(store)[i]; },
    get length(){ return Object.keys(store).length; }
  };
})();
const SNAPSHOT_PREFIX = 'analytics_snapshot_';
const MAX_SNAPSHOTS = 3;
const toasts = [];
function showToast(m,t){ toasts.push((t||'info') + '|' + m); }
function buildState(){ return {v:2}; }
function localDateTimeStr(){ return '2026-10-23 20:00'; }
''' + extract('listSnapshots') + '\n' + extract('pruneSnapshots') + '\n' + extract('pushSnapshot') + '\n' + extract('snapshotGate') + r'''
console.log(JSON.stringify({snap: pushSnapshot('t'), gate: snapshotGate('删除前'), toasts}));
'''
    r = node_run(js, 'snap01')
    fail_on_js(r, 'B2.2 快照失败路径不抛异常')
    if r.returncode == 0:
        d = json.loads((r.stdout or '{}').strip().splitlines()[-1])
        ok('B2.3 快照失败返回 null', d.get('snap') is None, d.get('snap'))
        ok('B2.4 快照失败时闸门返回 false', d.get('gate') is False, d.get('gate'))
        ok('B2.5 快照失败有 error 提示', any(t.startswith('error') for t in d.get('toasts') or []), d.get('toasts'))

# --- UI-01：画像页容器拆分 ---
carriers = [ln for ln in html.splitlines() if 'data-clearable="audience-tags"' in ln]
ok('B3.1 audience-tags 可清除区只包住标签云',
   bool(carriers) and all('audienceTagCloud' in ln for ln in carriers), carriers[:2])
ok('B3.2 标签 TOP5 有独立容器', 'id="tagRankingList"' in html)
ok('B3.3 renderTagRanking 渲染到独立容器',
   "renderTagRanking(document.getElementById('tagRankingList'))" in html)


# =====================================================================
section('C. P1 修复')
# =====================================================================

# --- ACC-02：删除账号不再引用未定义变量（先定义后使用） ---
seg = extract('deleteAccount') or ''
i_def = seg.find('removedAlerts')
i_use = seg.rfind('removedAlerts')
ok('C1.1 deleteAccount 里 removedAlerts 先定义后使用',
   i_def != -1 and i_use > i_def, (i_def, i_use))

# --- ACC-01：缺 followers 不崩 ---
fn = extract('updateAccountPicker')
ok('C1.2 updateAccountPicker 对 followers 做了兜底',
   fn is not None and 'toLocaleString' in fn and ('Number(' in fn or '||0' in fn or 'Number.isFinite' in fn))

# --- ACC-03：编辑账号不再无条件重写 handle ---
fn = extract('saveEditAccount')
ok('C1.3 handle 改成有条件重写（空值或仍是自动生成值才更新）',
   fn is not None and re.search(r"if\s*\(\s*!a\.handle[^)]*\)\s*a\.handle\s*=", fn) is not None)

# --- IMP-02：未知平台不再冒充小红书 ---
fn = extract('normPlatform')
if fn:
    js = fn + r'''
console.log(JSON.stringify([normPlatform(''), normPlatform('bilibili'), normPlatform('小红书'), normPlatform('dy'), normPlatform('抖音')].map(String)));
'''
    r = node_run(js, 'imp02')
    if r.returncode == 0:
        vals = json.loads((r.stdout or '[]').strip().splitlines()[-1])
        ok('C2.1 空平台不再返回 xhs', vals[0] != 'xhs', vals)
        ok('C2.2 未知平台(bilibili)不再返回 xhs', vals[1] != 'xhs', vals)
        ok('C2.3 小红书/抖音仍正确', vals[2] == 'xhs' and vals[3] == 'dy' and vals[4] == 'dy', vals)

# --- IMP-03：状态往返不篡改 ---
fn = extract('normStatus')
if fn:
    js = fn + r'''
const st = ['online','warn','unknown','offline'];
console.log(JSON.stringify(st.map(s => normStatus(s))));
'''
    r = node_run(js, 'imp03')
    if r.returncode == 0:
        vals = json.loads((r.stdout or '[]').strip().splitlines()[-1])
        ok('C3.1 四种内部状态往返一致', vals == ['online', 'warn', 'unknown', 'offline'], vals)
ok('C3.2 导出多写了状态码列', '状态码' in html)

# --- EXP-01：导出日期不再硬编码 ---
ok('C4.1 导出页日期输入框不再写死 2026-09-09',
   not re.search(r'id="exportDateFrom"[^>]*value="\d{4}-\d{2}-\d{2}"', html))
ok('C4.2 存在 initExportDates()', 'function initExportDates' in html)

# --- UI-02：热点导入写 format 而不是 type，且不再强挂第一个账号 ---
fn = extract('importHotTopic')
ok('C5.1 importHotTopic 使用 format 字段', fn is not None and re.search(r"format\s*:\s*'热点'", fn) is not None)
ok('C5.2 importHotTopic 不再强挂 ACCOUNTS[0]', fn is not None and 'ACCOUNTS[0]' not in fn)

# --- SNAP-02：restoreSnapshot 与 buildState 对称 ---
fn = extract('restoreSnapshot')
if fn:
    for key in ['ALERT_HISTORY', 'HOT_TOPICS', 'AI_CHAT', 'DISMISSED_ALERTS']:
        ok('C6 restoreSnapshot 恢复 ' + key, key in fn)


# =====================================================================
section('D. P2/P3 修复')
# =====================================================================

# --- UI-03：标签进度条不再 NaN ---
fn = extract('renderTagTable')
ok('D1 renderTagTable 的 max 有 0 兜底',
   fn is not None and re.search(r'Math\.max\([\s\S]{0,160}?,\s*0\s*\)', fn) is not None)

# --- UI-04：替换单选补 class（必须落在 label 的 class 属性里，而不是只在 onclick 选择器里出现） ---
_i = html.find('name="importMode" value="replace"')
_before = html[max(0, _i - 600):_i]
ok('D2 导入模式「替换」的 label 带 class="mode-radio"',
   'class="mode-radio"' in _before, _before[-160:])

# --- UI-06：全选框能随行勾选回退 ---
ok('D3 存在 syncContentCheckAll()', 'function syncContentCheckAll' in html)

# --- UI-07：空态 colspan 与列数一致 ---
ok('D4 内容表空态 colspan=14（转化率列加入后列数 13→14）', 'colspan="14"' in html)

# --- UI-09：接收人不再是必填假控件（无推送通道，就不该拦保存） ---
fn = extract('saveSchedule')
ok('D5 saveSchedule 不再强制要求接收人',
   fn is not None and not re.search(r"接收人不能为空", fn))

# --- LOGIC-01：推进任务不再从 id 反推频率 ---
fn = extract('advanceExportTask')
ok('D6 advanceExportTask 用 freqKey 而不是解析 id', fn is not None and 'freqKey' in fn)

# --- LOGIC-02：每月 31 号不溢出到次月 ---
fn = extract('_calcNextRun')
if fn:
    js = r'''
const out = [];
function _test(freq, nowStr){
  const RealDate = Date;
  class FakeDate extends RealDate {
    constructor(...a){ if(a.length === 0) super(nowStr); else super(...a); }
  }
  global.Date = FakeDate;
  const r = _calcNextRun(freq);
  global.Date = RealDate;
  return r;
}
''' + fn + r'''
console.log(JSON.stringify([_test('每月31号 09:00','2026-01-31T10:00:00'), _test('每月31号 09:00','2026-03-31T10:00:00')]));
'''
    r = node_run(js, 'logic02')
    if r.returncode == 0:
        vals = json.loads((r.stdout or '[]').strip().splitlines()[-1])
        ok('D7 每月31号：1月底的下一次仍是 2 月（不溢出到 3 月）', vals[0].startswith('2026-02-'), vals)
        ok('D7b 每月31号：3月底的下一次是 4-30', vals[1].startswith('2026-04-30'), vals)


# =====================================================================
section('E. 后端加固（_proxy_server.ps1）')
# =====================================================================
ps1 = open(os.path.join(ROOT, '_proxy_server.ps1'), encoding='utf-8-sig').read()

ok('E1 请求体上限改为边读边计数（chunked 也不能绕过）',
   'TotalBytes' not in ps1 and 'if ($total -gt $maxBytes)' in ps1)
ok('E2 静态路径校验带尾分隔符（防兄弟目录穿越）',
   'TrimEnd($sep)' in ps1 and 'StartsWith($rootFull + $sep' in ps1)
ok('E3 静态文件拦 _ 开头的内部文件与 .dat', "'.dat'" in ps1 and "StartsWith('_')" in ps1)
ok('E4 静态路由做了 URL 解码（中文文件名可用）', 'UnescapeDataString' in ps1)
ok('E5 后端默认抓取源与前端一致（含 cls）',
   "@('cls', 'eastmoney', 'sina', 'kr36')" in ps1)
ok('E6 调度配置有结构校验', 'function Test-ScheduleConfigShape' in ps1
   and 'Test-ScheduleConfigShape $config' in ps1)
ok('E7 密钥库用 File.Replace 原子替换', 'File]::Replace($tmp, $script:aiKeyPath' in ps1)
ok('E8 lastRun 用 TryParseExact，脏数据不再刷日志',
   'TryParseExact' in ps1 and 'badLastRunWarned' in ps1)
ok('E9 定时抓取移入后台 runspace', 'function Start-BackgroundScheduleTask' in ps1
   and 'function Complete-BackgroundTask' in ps1 and 'Complete-BackgroundTask' in ps1.split('function Invoke-SchedulerTick')[1])
ok('E10 接口令牌：生成 / 校验 / 下发 / 前端附带',
   '$script:apiToken = [guid]::NewGuid()' in ps1 and 'function Test-ApiToken' in ps1
   and "'/api/token'" in ps1 and 'X-API-Token' in html and 'async function apiFetch' in html)
ok('E11 前端只有 apiFetch 封装里出现原生 fetch（取令牌 2 处）',
   re.sub(r'/\*[\s\S]*?\*/', '', html).count('fetch(PROXY_BASE') == 2,
   re.sub(r'/\*[\s\S]*?\*/', '', html).count('fetch(PROXY_BASE'))


# =====================================================================
# F  ROOT-01：端口上的服务必须真的是「这个目录」起的
#    背景：桌面副本被删/搬走后，旧进程仍在 8765 应答，但 $root 已不存在，
#    所有静态文件 404；启动器只比版本号 → 判定「已在运行」→ 打开一个 404 页。
# =====================================================================
launcher = open(os.path.join(ROOT, '_launcher.ps1'), encoding='utf-8-sig').read()

ok('F1 服务端暴露 rootId（绝对路径哈希，不泄露路径）',
   'function Get-RootId' in ps1 and 'SHA256' in ps1 and 'rootId = $script:rootId' in ps1)
ok('F2 版本号收敛为单一来源 $script:version',
   "$script:version = '" in ps1 and 'version = $script:version' in ps1)
ok('F3 启动器也实现了 Get-RootId（算法必须与服务端一致）',
   'function Get-RootId' in launcher and 'SHA256' in launcher)
ok('F4 启动器比对 rootId，不再只看端口有没有响应',
   'rootStale' in launcher and '"rootId"' in launcher and 'rootStale -or $verStale' in launcher)
ok('F5 目录不一致时给出可理解的解释（而不是静默打开 404）',
   '来自不同目录' not in launcher and '目录不一致' in launcher and '文件夹被移动或删除' in launcher)

# VER-01：真实事故 —— 旧模式 "version = '([0-9.]+)'" 命中了注释里的
# `version = '...'`（"..." 三个点全在 [0-9.]+ 内），解析出 "..." →
# 启动器判定「版本不一致」→ 把正在正常运行的服务当旧进程杀掉。
_ver_re = re.compile(r"^\s*\$script:version\s*=\s*'([0-9]+(\.[0-9]+)*)'", re.M)
_ver_hits = _ver_re.findall(ps1)
# 版本号单一来源：从 _proxy_server.ps1 里实际抓到的值就是期望值，
# 不再硬编码 '1.8.1'（升版本后测试才不会误报）。
_expected_ver = _ver_hits[0][0] if _ver_hits else None
ok('F6 版本号正则只认 $script:version 赋值行，且必须数字开头',
   len(_ver_hits) == 1 and _expected_ver is not None and bool(re.fullmatch(r'\d+(\.\d+)*', _expected_ver)), _ver_hits[:3])
_loose = re.findall(r"version = '([0-9.]+)'", ps1)
ok('F7 宽松模式命中的内容必须都是合法版本号（"..." 这类点串不算）',
   all(re.fullmatch(r'\d+(\.\d+)*', v) for v in _loose if not v.startswith('$script')),
   _loose[:4])
ok('F8 启动器抓版本时带了行首锚点与 $script: 前缀',
   '^\\s*\\`$script:version' in launcher)


# =====================================================================
# G  REC-01：apiFetch 自递归 —— 页面「完全卡死」的真实原因
#    v1.7 批量替换 fetch(PROXY_BASE → apiFetch( 时，把封装函数自己内部的
#    尾部调用也换掉了，于是 apiFetch 无限 await 自己：微任务队列永远排满，
#    主线程被占死 → 页面完全无响应，而且服务端一条请求都收不到。
#    这类 bug 静态看代码很难发现，必须真的跑一次才知道它到底发没发请求。
# =====================================================================
def extract_async(name):
    """同 extract()，但兼容 async function 前缀"""
    m = re.search(r'^(?:async\s+)?function\s+' + re.escape(name) + r'\s*\(', html, re.M)
    if not m:
        return None
    i = html.index('{', m.end() - 1)
    depth = 0
    for j in range(i, len(html)):
        ch = html[j]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return html[m.start():j + 1]
    return None


_af = extract_async('apiFetch')
_af_code = re.sub(r'/\*[\s\S]*?\*/', '', _af or '')          # 去块注释：注释里提到函数名不算自调用
_af_code = re.sub(r'(?m)^\s*//.*$', '', _af_code)
html_code = re.sub(r'/\*[\s\S]*?\*/', '', html)              # 统计原生 fetch 时同样忽略注释
ok('G1 apiFetch 函数体抽得到', _af is not None)
ok('G2 apiFetch 内部用原生 fetch 发请求', 'fetch(PROXY_BASE + path' in _af_code)
ok('G3 apiFetch 内部不再自调用（自递归 = 页面卡死）',
   'apiFetch(' not in _af_code[_af_code.index('{') + 1:], _af_code[-200:])
ok('G4 全文件原生 fetch 只有两处：取令牌 + 真正发请求',
   html_code.count('fetch(PROXY_BASE') == 2, html_code.count('fetch(PROXY_BASE'))

if _af:
    js = r'''
globalThis.PROXY_BASE = 'http://127.0.0.1:8765';
const calls = [];
globalThis.fetch = (url, o) => {
  calls.push({ url: url, headers: (o && o.headers) || {}, cache: o && o.cache });
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) });
};
async function ensureApiToken(){ return 'tk-123'; }
''' + _af + r'''
(async () => {
  const r = await apiFetch('/api/health', { cache: 'no-store' });
  console.log(JSON.stringify({ n: calls.length, url: calls[0] && calls[0].url,
    token: calls[0] && calls[0].headers['X-API-Token'], cache: calls[0] && calls[0].cache, ok: !!(r && r.ok) }));
})();
'''
    r = node_run(js, 'api_fetch', timeout=20)
    if r is None:
        ok('G5 apiFetch 能在有限时间内完成（不自递归）', False, '超时：说明又变回了自递归')
    else:
        fail_on_js(r, 'G5 apiFetch 能在有限时间内完成（不自递归）')
        d = {}
        if r.returncode == 0:
            try:
                d = json.loads((r.stdout or '{}').strip().splitlines()[-1])
            except Exception:
                d = {}
        ok('G6 只发出 1 次请求且拼了完整 URL', d.get('n') == 1 and d.get('url') == 'http://127.0.0.1:8765/api/health', d)
        ok('G7 请求头带上了 X-API-Token', d.get('token') == 'tk-123', d)
        ok('G8 调用方的其它选项（cache）被保留', d.get('cache') == 'no-store', d)


# =====================================================================
section('H. 清除数据 → 正式使用')
# =====================================================================
# 背景：用户要「清空示例数据、开始正式使用」。清除必须真的清干净、且不能
# 出现「清完刷新又回来」的假象；同时热点是抓取来的公开资讯，不该被误清。
_cad = extract('clearAllData')
ok('H1 clearAllData 函数体抽得到', _cad is not None)

if _cad:
    js = r'''
let ACCOUNTS = [{id:'1', name:'A'}];
let CONTENT_LIST = [{title:'c'}];
let TAG_DATA = [{tag:'#t'}];
let EXPORT_HISTORY = [{name:'e'}];
let ALERT_HISTORY = [{title:'a'}];
let SCHEDULES = [{name:'s'}];
let HOT_TOPICS = [{title:'h1'},{title:'h2'},{title:'h3'}];
let AI_CHAT = [{role:'user'}];
let AI_SETTINGS = { dsKey:'sk-live', dbKey:'', dbModel:'x' };
let RESEARCH_PROJECTS = [{id:'rp1', name:'调研1'}];
let COMPETITORS = [];
let COMMENT_ANALYSIS = {};
let researchCurrentProjectId = 'rp1';
let dataSource = 'sample';
let currentAccount = '1';
let alertCount = 4;
let DISMISSED_ALERTS = ['fp1','fp2'];
const localStorage = { removeItem(){}, getItem(){ return null; }, setItem(){} };

const toasts = [];
function showToast(m,l){ toasts.push([l, m]); }
function confirm(){ return true; }
function snapshotGate(){ return true; }
function refreshAllData(){}
function updateHotFreshness(){}
function updateImportPageStatus(){}
function renderBackupPanel(){}
let syncArg = 'not-called';
function syncScheduleToBackend(silent){ syncArg = silent; }

const _caps = {};
function _stub(){ return { textContent:'', innerHTML:'', style:{}, className:'' }; }
const document = { getElementById(id){ return _caps[id] || (_caps[id] = _stub()); } };

''' + _cad + r'''

clearAllData();
const first = {
  accounts: ACCOUNTS.length, content: CONTENT_LIST.length, tags: TAG_DATA.length,
  exports: EXPORT_HISTORY.length, alerts: ALERT_HISTORY.length, schedules: SCHEDULES.length,
  hot: HOT_TOPICS.length, aiChat: AI_CHAT.length, dismissed: DISMISSED_ALERTS.length,
  dataSource: dataSource, current: currentAccount, syncArg: syncArg,
  toast: toasts.length ? toasts[toasts.length-1][1] : ''
};
/* 再点一次：只剩热点，应当被判定为「没有可清除的业务数据」而不是真的又清一遍 */
clearAllData();
const second = {
  toast: toasts.length ? toasts[toasts.length-1][1] : '',
  hot: HOT_TOPICS.length
};
console.log(JSON.stringify({first, second}));
'''
    r = node_run(js, 'clear')
    fail_on_js(r, 'H2 清除流程能在无 DOM 环境下跑通（不抛异常）')
    d = {}
    if r is not None and r.returncode == 0:
        try:
            d = json.loads((r.stdout or '{}').strip().splitlines()[-1])
        except Exception:
            d = {}
    f = d.get('first') or {}
    s = d.get('second') or {}
    ok('H3 账号/内容/标签/导出历史/告警历史/定时任务全部清空',
       f.get('accounts') == 0 and f.get('content') == 0 and f.get('tags') == 0
       and f.get('exports') == 0 and f.get('alerts') == 0 and f.get('schedules') == 0, f)
    ok('H4 状态切到 empty（刷新后不会再回落示例数据）', f.get('dataSource') == 'empty', f.get('dataSource'))
    ok('H5 热点不被清除（否则服务端缓存会在下次加载时把它合回来）',
       f.get('hot') == 3, f.get('hot'))
    ok('H6 「已处理告警」指纹一并清空（残留会吞掉新导入数据的告警）',
       f.get('dismissed') == 0, f.get('dismissed'))
    ok('H7 清除后把空任务列表同步给后端调度器（避免僵尸任务）',
       f.get('syncArg') is True, f.get('syncArg'))
    ok('H8 提示文案说明热点与 API Key 被保留',
       '热点' in (f.get('toast') or '') and '保留' in (f.get('toast') or ''), f.get('toast'))
    ok('H9 只有热点时再次清除 → 判定为「没有可清除的业务数据」',
       '没有可清除的业务数据' in (s.get('toast') or ''), s.get('toast'))
    ok('H10 第二次调用没有误删热点', s.get('hot') == 3, s.get('hot'))

_sync = extract_async('syncScheduleToBackend')
ok('H11 调度同步支持静默模式（清除流程不再叠一条 toast）',
   _sync is not None and 'silent' in _sync and 'if(!silent)' in _sync)


# =====================================================================
section('I. 删除账号加固')
# =====================================================================
_da = extract('deleteAccount')
ok('I1 deleteAccount 联动清理段包在 try/catch 里（不再静默失败）',
   _da is not None and 'try{' in _da and 'catch(err){' in _da)
ok('I2 异常时通过顶栏 + toast 双路暴露真实原因',
   _da is not None and '__reportGlobalError(' in _da and '删除账号时出错' in _da)
ok('I3 异常时先把内存状态落盘，再重绘表格（避免「内存删了、界面没变」）',
   _da is not None and 'saveState()' in _da and 'refreshAllData()' in _da)
ok('I4 账号面板计数是动态 id，不再是写死的「· 6」',
   'id="accountsPanelTitle"' in html and 'id="accountsOnlineChip"' in html)
ok('I5 renderAccountsTable 会刷新面板计数',
   'accountsPanelTitle' in extract('renderAccountsTable') and
   "ACCOUNTS.length + ' 正常'" not in html and '已绑定账号 · ' in extract('renderAccountsTable'))
ok('I6 全局异常横幅存在（window.onerror / unhandledrejection 可见）',
   'id="globalErrorBanner"' in html and '__reportGlobalError' in html and
   "addEventListener('unhandledrejection'" in html)

# =====================================================================
section('J. 导入自动建账（账号关联）')
# =====================================================================
# 根因：内容引用的账号不存在时旧逻辑只 orphan++ 不建账；只用 data.accounts[0] 当兜底；
# 内容带 accountId 主键时又被忽略 → 无账号导入内容成孤儿、多账号导入只剩第一个。
AID = extract('applyImportedData')
ok('J1 applyImportedData 抽得到', AID is not None)

if AID:
    _parts = [extract(n) for n in ['safeId','uid','cleanNumeric','normPlatform','normStatus','isStatusCode','ensureAt']]
    bundle = '\n'.join([p for p in _parts if p] + [AID])
    js = r'''
let __uidSeq = 0;
let ACCOUNTS = [];
let CONTENT_LIST = [];
let TAG_DATA = [];
let dataSource = 'empty';
let pendingFile = { name: 'test.csv' };
function localDateTimeStr(){ return '2026-10-24 11:00'; }
function confirm(){ return true; }
function snapshotGate(){ return true; }
function showToast(){}
function refreshAllData(){}
function updateImportPageStatus(){}
function renderBackupPanel(){}
const document = { getElementById(){ return null; } };
''' + bundle + r'''

/* 场景 A：无账号，内容引用 3 个不同账号名 → 应自动建 3 个账号并正确关联 */
applyImportedData({ content: [
  { title:'a1', account:'晚秋聊财商', platform:'xhs', views:100 },
  { title:'a2', account:'苏白穿搭志', platform:'xhs', views:200 },
  { title:'a3', account:'阿展的厨房', platform:'dy', views:300 }
]}, 'append', 'all');
const A = {
  n: ACCOUNTS.length,
  names: ACCOUNTS.map(a=>a.name),
  linked: CONTENT_LIST.every(c => c.accountId && ACCOUNTS.some(a=>String(a.id)===String(c.accountId)))
};

/* 场景 B：2 个账号(带主键) + 内容带 accountId → 必须按主键关联，不能全落第一个 */
ACCOUNTS = [{id:'acc_x', name:'甲', platform:'xhs', handle:'@甲', followers:0, status:'online', health:0, growth:'0%'},
            {id:'acc_y', name:'乙', platform:'dy', handle:'@乙', followers:0, status:'online', health:0, growth:'0%'}];
CONTENT_LIST = [];
applyImportedData({ content: [
  { title:'b1', accountId:'acc_y', platform:'dy', views:100 },
  { title:'b2', accountId:'acc_x', platform:'xhs', views:200 }
]}, 'append', 'all');
const B = {
  ids: CONTENT_LIST.map(c=>c.accountId),
  names: CONTENT_LIST.map(c => { const a = ACCOUNTS.find(x=>String(x.id)===String(c.accountId)); return a ? a.name : null; })
};
console.log(JSON.stringify({ A, B }));
'''
    r = node_run(js, 'impacct')
    fail_on_js(r, 'J2 导入流程在无 DOM 环境跑通（不抛异常）')
    d = {}
    if r is not None and r.returncode == 0:
        try:
            d = json.loads((r.stdout or '{}').strip().splitlines()[-1])
        except Exception:
            d = {}
    A = d.get('A') or {}
    B = d.get('B') or {}
    ok('J3 无账号导入内容 → 自动创建 3 个账号', A.get('n') == 3, A)
    ok('J4 三个账号名全部保留（不丢后续账号）',
       sorted(A.get('names') or []) == ['晚秋聊财商','苏白穿搭志','阿展的厨房'], A.get('names'))
    ok('J5 每条内容都关联到真实账号(accountId 非空且指向存在账号)', A.get('linked') is True, A)
    ok('J6 多账号 + accountId 主键 → 分别关联到正确账号(不落第一个)',
       (B.get('names') or []) == ['乙','甲'] and (B.get('ids') or []) == ['acc_y','acc_x'], B)

# =====================================================================
print('\n通过 %d / %d' % (passed, passed + failed))
if failed:
    print('失败 %d 项' % failed)
sys.exit(1 if failed else 0)
