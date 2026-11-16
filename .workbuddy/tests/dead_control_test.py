# -*- coding: utf-8 -*-
"""死控件回归测试（2026-10-23）。

背景：一轮审计发现 4 处控件没有绑定任何事件——点了没反应，也没报错：
  1. 概览页「多账号粉丝增长对比」面板的「导出」按钮
  2. 内容页「导出 CSV」按钮
  3. 内容页「全部/视频/图文」筛选下拉
  4. 导出页「重复导出」下拉（选了不会创建任务）

本文件把「死控件」变成可回归的断言，防止以后新增控件又忘接线。
分两部分：
  A. 静态结构检查（python 直接读 HTML，不需要 node）
  B. 纯函数行为检查（抽出函数在 node 里跑）

运行：python .workbuddy/tests/dead_control_test.py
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
js = '\n'.join(re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S))

passed = 0
failed = []


def ok(name, cond, detail=None):
    global passed
    if cond:
        passed += 1
        print('  PASS ' + name)
    else:
        failed.append(name)
        print('  FAIL ' + name + (('  -> ' + str(detail)) if detail is not None else ''))


def extract_function(src, name):
    i = src.find('function ' + name + '(')
    if i < 0:
        raise SystemExit('未找到函数: ' + name)
    j = src.index('{', i)
    depth = 0
    k = j
    while k < len(src):
        if src[k] == '{':
            depth += 1
        elif src[k] == '}':
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
        k += 1
    raise SystemExit('函数未闭合: ' + name)


print('=' * 66)
print('A. 静态结构检查：每个控件都必须有动作')
print('=' * 66)

# --- A1. button 必须带 onclick / data-* / id（id 交给事件委托也算有动作） ---
dead_buttons = []
for m in re.finditer(r'<button\b([^>]*)>(.*?)</button>', html, re.S):
    attrs = m.group(1)
    label = re.sub(r'<[^>]+>', '', m.group(2)).strip()
    if not label or len(label) > 30:
        continue
    if 'onclick' in attrs or 'data-' in attrs or 'id=' in attrs or 'disabled' in attrs:
        continue
    line = html[:m.start()].count('\n') + 1
    dead_buttons.append('L%d[%s]' % (line, label))
ok('没有无事件的按钮', not dead_buttons, dead_buttons)

# --- A2. select 必须带 onchange，或 id 被 JS 引用（由 JS 驱动） ---
dead_selects = []
for m in re.finditer(r'<select\b([^>]*)>(.*?)</select>', html, re.S):
    attrs = m.group(1)
    if 'onchange' in attrs:
        continue
    mid = re.search(r'id="([^"]+)"', attrs)
    line = html[:m.start()].count('\n') + 1
    if not mid:
        opts = re.findall(r'>([^<]+)</option>', m.group(2))[:3]
        dead_selects.append('L%d(无id)%s' % (line, opts))
        continue
    uid = mid.group(1)
    if ("'" + uid + "'") in js or ('"' + uid + '"') in js:
        continue
    dead_selects.append('L%d(id=%s)' % (line, uid))
ok('没有无事件的下拉框', not dead_selects, dead_selects)

# --- A3. onclick 里调用的函数必须存在 ---
banned = {'click', 'forEach', 'getElementById', 'querySelectorAll', 'var',
          'document', 'this', 'confirm', 'alert', 'push', 'find'}
calls = set()
for m in re.finditer(r'onclick="([^"]*)"', html):
    for f in re.findall(r'(?<![\w.])([A-Za-z_]\w*)\s*\(', m.group(1)):
        calls.add(f)


def defined(n):
    if re.search(r'(?:^|\n)\s*(?:async\s+)?function\s+' + n + r'\s*\(', js):
        return True
    if re.search(r'(?:^|\n)\s*(?:const|let|var)\s+' + n + r'\s*=', js):
        return True
    return False


missing = sorted(n for n in calls - banned if not defined(n))
ok('onclick 引用的函数全部有定义', not missing, missing)

# --- A4. 本轮修复的接线点 ---
wiring = [
    ('概览页导出按钮接了 exportCompareCSV',
     'onclick="exportCompareCSV()"' in html and 'function exportCompareCSV(' in js),
    ('内容页导出CSV按钮接了 exportContentCSV',
     'onclick="exportContentCSV()"' in html and 'function exportContentCSV(' in js),
    ('内容页筛选下拉接了 setContentFormatFilter',
     'onchange="setContentFormatFilter(this.value)"' in html and 'function setContentFormatFilter(' in js),
    ('重复导出下拉有真实 value 且被 createExportTask 读取',
     'id="exportSchedule"' in html and "getElementById('exportSchedule')" in js),
    ('导出任务执行不再弹「请用生成导出」的空提示',
     '导出类任务请使用页面顶部' not in js),
    ('新增账号有真实保存函数',
     'onclick="saveNewAccount()"' in html and 'function saveNewAccount(' in js),
    ('新增账号弹窗不再丢弃输入（有 id 的字段）',
     all(k in html for k in ['addAccountName', 'addAccountPlatform',
                             'addAccountFollowers', 'addAccountHealth', 'addAccountGrowth'])),
    ('platformLabel 不再把大写 XHS 误判成抖音',
     'function platformLabel(p)' in js and 'toLowerCase()' in extract_function(html, 'platformLabel')),
    ('saveNewAccount 不含未声明的函数调用',
     'renderAccounts?' not in js),
]

# --- A5. 未声明标识符的可选调用（xxx?.() 对未声明变量会抛 ReferenceError） ---
undeclared_opt = []
for m in re.finditer(r'(?<![\w.])([A-Za-z_]\w*)\?\.\(', js):
    nm = m.group(1)
    if not defined(nm):
        line = js[:m.start()].count('\n') + 1
        undeclared_opt.append('L%d(%s)' % (line, nm))
ok('没有对未声明标识符做可选调用', not undeclared_opt, undeclared_opt)
for name, cond in wiring:
    ok(name, cond)

print()
print('=' * 66)
print('B. 纯函数行为检查（node 沙箱）')
print('=' * 66)

FUNCS = ['contentFormatOf', 'exportNextRunAt', 'isExportTaskDue',
         'advanceExportTask', 'getContentTableList']
chunks = [extract_function(html, f) for f in FUNCS]
chunks.append(r"""
/* advanceExportTask 依赖这两个常量（生产代码里由同文件顶部定义） */
const EXPORT_FREQ_LABEL = { daily:'每日 09:00', weekly:'每周一 09:00', monthly:'每月 1 号 09:00' };
function showToast(){}

/* ---- 测试主体 ---- */
const _out = [];
function _t(name, cond, detail){
  _out.push((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : ('  -> ' + detail)));
  if(!cond) globalThis.__fail = true;
}

/* contentFormatOf：四种形式 + 空值 */
_t('短视频 → video', contentFormatOf({format:'短视频'}) === 'video', contentFormatOf({format:'短视频'}));
_t('视频 → video', contentFormatOf({format:'视频'}) === 'video');
_t('图文笔记 → image', contentFormatOf({format:'图文笔记'}) === 'image', contentFormatOf({format:'图文笔记'}));
_t('图文 → image', contentFormatOf({format:'图文'}) === 'image');
_t('未知形式 → other', contentFormatOf({format:'直播回放'}) === 'other', contentFormatOf({format:'直播回放'}));
_t('空 format → unknown', contentFormatOf({}) === 'unknown');
_t('null 安全 → unknown', contentFormatOf(null) === 'unknown');

/* exportNextRunAt：三种频率都必须落在未来，且是 9:00 */
const now = new Date('2026-10-23T14:53:00');
[['daily', 1], ['weekly', 7], ['monthly', 31]].forEach(([fq, maxDays]) => {
  const d = exportNextRunAt(fq, now.toISOString());
  _t('exportNextRunAt(' + fq + ') 在未来', d.getTime() > now.getTime(), d.toISOString());
  _t('exportNextRunAt(' + fq + ') 是 09:00', d.getHours() === 9 && d.getMinutes() === 0, d.toTimeString());
  const days = (d.getTime() - now.getTime()) / 86400000;
  _t('exportNextRunAt(' + fq + ') 间隔合理(<= ' + maxDays + ' 天)', days <= maxDays + 0.01, days.toFixed(2));
});
/* daily 具体值：今天 9:00 已过 → 明天 9:00 */
const d1 = exportNextRunAt('daily', now.toISOString());
_t('daily 从 14:53 算是明天 9:00', d1.getDate() === 24 && d1.getHours() === 9,
   d1.toISOString());
/* weekly 必须是周一 */
const w1 = exportNextRunAt('weekly', now.toISOString());
_t('weekly 落在周一', w1.getDay() === 1, 'getDay()=' + w1.getDay());
/* monthly 必须是 1 号 */
const m1 = exportNextRunAt('monthly', now.toISOString());
_t('monthly 落在 1 号', m1.getDate() === 1, 'getDate()=' + m1.getDate());

/* isExportTaskDue */
_t('过去时间 → 到期', isExportTaskDue({nextAt:'2020-01-01T09:00:00.000Z'}) === true);
_t('未来时间 → 未到期', isExportTaskDue({nextAt:'2099-01-01T09:00:00.000Z'}) === false);
_t('无 nextAt → 未到期', isExportTaskDue({}) === false);
_t('nextAt 非法 → 未到期', isExportTaskDue({nextAt:'abc'}) === false);

/* advanceExportTask：推进后必须回到未来 */
const task = { id:'exp-daily', nextAt:'2020-01-01T09:00:00.000Z', next:'', lastRun:'' };
advanceExportTask(task);
_t('advanceExportTask 推进到未来',
   new Date(task.nextAt).getTime() > Date.now(), task.nextAt);
_t('advanceExportTask 写了 lastRun', !!task.lastRun, task.lastRun);
_t('advanceExportTask 更新了展示文案 next', !!task.next, task.next);

/* 重复执行两次不会卡在过去 */
advanceExportTask(task);
_t('连续推进仍在未来', new Date(task.nextAt).getTime() > Date.now(), task.nextAt);

console.log(_out.join('\n'));
if(globalThis.__fail) process.exitCode = 1;
""")

sandbox = '\n\n'.join(chunks)
sp = os.path.join(TMP, 'dead_control_test.js')
open(sp, 'w', encoding='utf-8').write(sandbox)
r = subprocess.run([NODE, sp], capture_output=True, text=True, encoding='utf-8')
print(r.stdout.strip())
if r.returncode != 0 and not r.stdout.strip():
    ok('B 段脚本未崩溃', False, (r.stderr or '').strip().split('\n')[-3:])
    print('STDERR:', (r.stderr or '')[:1500])

for line in r.stdout.strip().split('\n'):
    if line.startswith('PASS '):
        ok(line[5:], True)
    elif line.startswith('FAIL '):
        ok(line[5:].split('  ->')[0], False, line)

print()
print('=' * 66)
print('C. 新增账号行为检查（DOM 桩）')
print('=' * 66)

# saveNewAccount 之前只弹一句 toast，输入全丢弃；现在必须真的写进 ACCOUNTS
ADD_FUNCS = ['saveNewAccount', 'platformLabel']
add_chunks = [extract_function(html, f) for f in ADD_FUNCS]
add_chunks.insert(0, r"""
/* ---- 极简 DOM 桩：只支持 getElementById(id).value ---- */
const _FIELDS = {};
function _setField(id, v){ _FIELDS[id] = { value: v, focus(){}, blur(){} }; }
const document = {
  getElementById(id){ return _FIELDS[id] || null; }
};
let ACCOUNTS = [];
let _toasts = [];
let _refreshed = 0, _closed = 0, _saved = 0;
function showToast(msg, kind){ _toasts.push((kind || 'info') + ':' + msg); }
function refreshAllData(){ _refreshed++; }
function closeAddAccount(){ _closed++; }
function saveState(){ _saved++; }
""")
add_chunks.append(r"""
const _out2 = [];
function _t2(name, cond, detail){
  _out2.push((cond ? 'PASS ' : 'FAIL ') + name + (cond ? '' : ('  -> ' + detail)));
  if(!cond) globalThis.__fail2 = true;
}

/* 1. 正常添加 */
_setField('addAccountName', '  晚秋聊财商  ');
_setField('addAccountPlatform', 'xhs');
_setField('addAccountFollowers', '123456');
_setField('addAccountHealth', '85');
_setField('addAccountGrowth', '+2.3%');
saveNewAccount();
_t2('添加后账号数 +1', ACCOUNTS.length === 1, ACCOUNTS.length);
_t2('名称已去首尾空格', ACCOUNTS[0] && ACCOUNTS[0].name === '晚秋聊财商', ACCOUNTS[0] && ACCOUNTS[0].name);
_t2('粉丝数按数字存', ACCOUNTS[0] && ACCOUNTS[0].followers === 123456, ACCOUNTS[0] && ACCOUNTS[0].followers);
_t2('健康度按数字存', ACCOUNTS[0] && ACCOUNTS[0].health === 85, ACCOUNTS[0] && ACCOUNTS[0].health);
_t2('增长率保留原样', ACCOUNTS[0] && ACCOUNTS[0].growth === '+2.3%', ACCOUNTS[0] && ACCOUNTS[0].growth);
_t2('状态标为未授权 unknown', ACCOUNTS[0] && ACCOUNTS[0].status === 'unknown', ACCOUNTS[0] && ACCOUNTS[0].status);
_t2('有唯一 id', !!(ACCOUNTS[0] && ACCOUNTS[0].id), ACCOUNTS[0] && ACCOUNTS[0].id);
_t2('添加后刷新了视图', _refreshed === 1, _refreshed);
_t2('添加后关闭弹窗', _closed === 1, _closed);
_t2('添加后落盘', _saved === 1, _saved);
_t2('提示为成功', _toasts.length === 1 && _toasts[0].indexOf('success:') === 0, _toasts);
_t2('表单已清空', document.getElementById('addAccountName').value === '', document.getElementById('addAccountName').value);

/* 2. 同名同平台不重复添加 */
_setField('addAccountName', '晚秋聊财商');
_setField('addAccountPlatform', 'xhs');
_setField('addAccountFollowers', '1');
saveNewAccount();
_t2('同名同平台不重复添加', ACCOUNTS.length === 1, ACCOUNTS.length);
_t2('重复时给出 warn', _toasts[_toasts.length - 1].indexOf('warn:') === 0, _toasts);

/* 3. 同名不同平台可以添加 */
_setField('addAccountName', '晚秋聊财商');
_setField('addAccountPlatform', 'dy');
_setField('addAccountFollowers', '999');
saveNewAccount();
_t2('同名不同平台可添加', ACCOUNTS.length === 2, ACCOUNTS.length);
_t2('平台正确落库', ACCOUNTS[1] && ACCOUNTS[1].platform === 'dy', ACCOUNTS[1] && ACCOUNTS[1].platform);

/* 4. 空名称拒绝 */
const before = ACCOUNTS.length;
_setField('addAccountName', '   ');
saveNewAccount();
_t2('空名称不添加', ACCOUNTS.length === before, ACCOUNTS.length);
_t2('空名称给出 warn', _toasts[_toasts.length - 1].indexOf('warn:') === 0, _toasts);

/* 5. 带 @ 前缀会自动去掉（与内容里的 @账号名 对齐） */
_setField('addAccountName', '@鹿思的旅行');
_setField('addAccountPlatform', 'xhs');
_setField('addAccountFollowers', '100');
saveNewAccount();
const last = ACCOUNTS[ACCOUNTS.length - 1];
_t2('名称去掉 @ 前缀', last && last.name === '鹿思的旅行', last && last.name);

/* 6. 完全不填粉丝数时按 0 处理，不产生 NaN */
_setField('addAccountName', '不填粉丝数的号');
_setField('addAccountPlatform', 'xhs');
delete _FIELDS['addAccountFollowers'];
delete _FIELDS['addAccountHealth'];
saveNewAccount();
const noNum = ACCOUNTS[ACCOUNTS.length - 1];
_t2('未填粉丝数按 0 处理（非 NaN）',
    noNum && noNum.followers === 0 && !isNaN(noNum.followers), noNum && noNum.followers);
_t2('未填健康度按 0 处理（非 NaN）',
    noNum && noNum.health === 0 && !isNaN(noNum.health), noNum && noNum.health);

/* 7. platformLabel 大小写 */
_t2('platformLabel(XHS) → 小红书', platformLabel('XHS') === '小红书', platformLabel('XHS'));
_t2('platformLabel(dy) → 抖音', platformLabel('dy') === '抖音', platformLabel('dy'));
_t2('platformLabel(空) → —', platformLabel('') === '—', platformLabel(''));
_t2('platformLabel(null) → —', platformLabel(null) === '—', platformLabel(null));
_t2('platformLabel(未知值) 原样返回', platformLabel('weibo') === 'weibo', platformLabel('weibo'));

console.log(_out2.join('\n'));
if(globalThis.__fail2) process.exitCode = 1;
""")

sp2 = os.path.join(TMP, 'add_account_test.js')
open(sp2, 'w', encoding='utf-8').write('\n\n'.join(add_chunks))
r2 = subprocess.run([NODE, sp2], capture_output=True, text=True, encoding='utf-8')
print(r2.stdout.strip())
if r2.returncode != 0 and not r2.stdout.strip():
    # node 崩溃时 stdout 是空的：必须显式记为失败，否则会「0 失败」假绿
    ok('C 段脚本未崩溃', False, (r2.stderr or '').strip().split('\n')[-3:])
    print('STDERR:', (r2.stderr or '')[:1200])
for line in r2.stdout.strip().split('\n'):
    if line.startswith('PASS '):
        ok(line[5:], True)
    elif line.startswith('FAIL '):
        ok(line[5:].split('  ->')[0], False, line)

print()
print('=' * 66)
print('RESULT: %d 通过, %d 失败' % (passed, len(failed)))
if failed:
    for f in failed:
        print('  - ' + f)
    sys.exit(1)
print('全部通过')
