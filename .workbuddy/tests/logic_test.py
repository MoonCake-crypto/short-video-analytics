# -*- coding: utf-8 -*-
"""从单文件前端中抽取纯函数，做无 DOM 的逻辑回归测试。

用法（在项目根目录或任意目录均可）：
    python .workbuddy/tests/logic_test.py
退出码 0 = 全部通过。改动 analytics-platform.html 后应重跑。
"""
import re, subprocess, sys, os, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # TEST-01：统一探测 node，不再硬编码某个用户的绝对路径
TMP = ROOT / '.workbuddy' / 'tmp'
TMP.mkdir(parents=True, exist_ok=True)

src = (ROOT / 'analytics-platform.html').read_text(encoding='utf-8')

def slice_between(start, end, include_end=False):
    i = src.index(start)
    j = src.index(end, i + len(start))
    return src[i: j + (len(end) if include_end else 0)]

chunks = []
chunks.append(slice_between('function safeId(v){', '/* 本地时区日期串'))
chunks.append(slice_between('function localDateStr(d){', '/* ============ 数据层'))
chunks.append(slice_between('function uid(prefix){', '/* ============ 数据层'))
chunks.append(slice_between('const COLUMN_MAP = {', '/* 从文件名提取账号信息'))
chunks.append(slice_between('function cleanNumeric(val){', '/* 日期字符串解析'))
chunks.append(slice_between('function normPlatform(v){', '/* Sheet 类型识别'))
chunks.append(slice_between('function parseCSVGrid(text){', 'function normalizeImportData(data){'))
chunks.append(slice_between('function migrateState(raw){', 'function loadState(){'))
chunks.append(slice_between('function contentBelongs(c, a){', '/* DEAD-01（2026-11-15）'))

harness = 'const SCHEMA_VERSION = 4; const MAX_SNAPSHOTS = 3; const EXPORT_KEEP = 60;\n' + '\n'.join(chunks)

tests = r'''
/* ================= 断言 ================= */
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; }
  else { fail++; console.log('  ✗ ' + name + (extra ? '  → ' + extra : '')); }
}

/* --- 1. 平台自导出 CSV 无损回导 --- */
const exported = '\uFEFF## 账号数据\n' +
  '账号名,平台,句柄,粉丝数,状态,健康度,增长率,最后同步\n' +
  '晚秋聊财商,小红书,@lateautumn_finance,287432,在线,92,+2.3%,14:30\n' +
  '阿展的厨房,抖音,@azhan,1659681,离线,72,-0.7%,13:55\n' +
  '\n## 内容明细\n' +
  '标题,账号,平台,发布时间,观看量,点赞,评论,分享,完播率pct,互动率pct\n' +
  '"国庆出游｜人均200，含,逗号",@鹿思的旅行,XHS,2026-10-04 19:30,1240000,124000,3841,8726,78,11.2\n' +
  '"一条""带引号""的标题",@晚秋聊财商,DY,2026-10-06 20:15,5240000,982000,12427,21560,62,14.5\n' +
  '\n## 标签效果\n' +
  '标签,使用次数,互动率pct,趋势\n' +
  '#懒人料理,47,11.4,+34%\n';

const ds = parseCSVSmart(exported);
ok('分节识别出 accounts', ds.accounts && ds.accounts.length === 2, JSON.stringify(ds.accounts));
ok('分节识别出 content', ds.content && ds.content.length === 2, JSON.stringify(ds.content));
ok('分节识别出 tags', ds.tags && ds.tags.length === 1);
ok('账号列名映射 name', ds.accounts[0].name === '晚秋聊财商', ds.accounts[0].name);
ok('账号粉丝数', String(ds.accounts[0].followers) === '287432');
ok('内容引号内逗号不被切列', ds.content[0].title === '国庆出游｜人均200，含,逗号', ds.content[0].title);
ok('内容转义引号还原', ds.content[1].title === '一条"带引号"的标题', ds.content[1].title);
ok('内容「账号」映射为 account', ds.content[0].account === '@鹿思的旅行', ds.content[0].account);
ok('完播率pct → completion', String(ds.content[0].completion) === '78', ds.content[0].completion);
ok('互动率pct → engagement', String(ds.content[0].engagement) === '11.2');
ok('标签「互动率pct」映射为 eng', String(ds.tags[0].eng) === '11.4', ds.tags[0].eng);

/* --- 2. 归一化 --- */
ok('normPlatform 小红书', normPlatform('小红书') === 'xhs');
ok('normPlatform 抖音', normPlatform('抖音') === 'dy');
ok('normStatus 在线', normStatus('在线') === 'online');
ok('normStatus 离线', normStatus('离线') === 'offline');
ok('normStatus 警告', normStatus('警告') === 'warn');
ok('ensureAt 补 @', ensureAt('苏白穿搭志') === '@苏白穿搭志');
ok('ensureAt 不重复', ensureAt('@苏白穿搭志') === '@苏白穿搭志');

/* --- 3. 无分节单表 CSV 的猜测 --- */
const plain = '标题,账号,播放量,点赞\nA,@x,1000,10\nB,@y,2000,20\n';
const p = parseCSVSmart(plain);
ok('单表猜为 content', p.content && p.content.length === 2, JSON.stringify(Object.keys(p)));
ok('单表播放量→views', String(p.content[0].views) === '1000');

/* --- 4. v1 存档迁移 --- */
const v1 = {
  v: 1,
  currentAccount: 3,
  accounts: [
    {id: 1759561234567.8912, name: '甲', platform: 'xhs', handle: '@jia', health: 80},
    {id: 3, name: '乙', platform: 'xhs', health: 60}
  ],
  contentList: [{title: 'c1', account: '@乙', views: 10}],
  tagData: [], exportHistory: [{name: 'e1'}], schedules: [],
  alertHistory: [{alertId: 'a1'}], aiChat: [], hotTopics: []
};
const mig = migrateState(v1);
/* v1 存档会连续迁移 v1→v2→v3，最终必须落在当前 SCHEMA_VERSION 上 */
ok('迁移后版本为当前 SCHEMA_VERSION', mig.state.v === SCHEMA_VERSION, String(mig.state.v));
ok('浮点 id 字符串化且可被 safeId 接受', typeof mig.state.accounts[0].id === 'string' && safeId(mig.state.accounts[0].id) === mig.state.accounts[0].id, mig.state.accounts[0].id);
ok('数字 id 转字符串', mig.state.accounts[1].id === '3', String(mig.state.accounts[1].id));
ok('currentAccount 同步为字符串', mig.state.currentAccount === '3', String(mig.state.currentAccount));
ok('内容补 accountId', mig.state.contentList[0].accountId === '3', String(mig.state.contentList[0].accountId));
ok('迁移未丢告警历史', mig.state.alertHistory.length === 1);
ok('迁移记录 note', mig.notes.length >= 1, JSON.stringify(mig.notes));

/* --- 5. 高版本存档必须拒绝而不是静默丢弃 --- */
let threw = false;
try{ migrateState({v: 9, accounts: []}); }catch(e){ threw = true; }
ok('高版本存档抛错保护', threw);

/* --- 6. 内容↔账号关联 --- */
const A = {id: 'acc_1', name: '晚秋聊财商', handle: '@lateautumn_dy', platform: 'dy'};
const B = {id: 'acc_2', name: '晚秋聊财商', handle: '@lateautumn_finance', platform: 'xhs'};
ok('按主键关联', contentBelongs({accountId: 'acc_2', account: '@whatever'}, B) === true);
ok('按 handle 关联', contentBelongs({account: '@lateautumn_dy'}, A) === true);
ok('同名跨平台不互相污染（A不认领 B 的 handle）', contentBelongs({account: '@lateautumn_finance'}, A) === false);
ok('按 @名称 兜底', contentBelongs({account: '@晚秋聊财商'}, B) === true);

/* --- 7. uid 唯一性 --- */
const ids = new Set();
for(let i = 0; i < 5000; i++) ids.add(uid('acc'));
ok('5000 次 uid 无重复', ids.size === 5000, String(ids.size));
ok('uid 可被 safeId 接受', safeId(uid('acc')) !== null);

console.log('\n通过 ' + pass + ' / ' + (pass + fail));
if(fail) process.exit(1);
'''

js_path = TMP / 'logic_test.js'
js_path.write_text(harness + tests, encoding='utf-8')
# 显式 utf-8 解码：Windows 默认 GBK 会在中文/emoji 输出上抛 UnicodeDecodeError，
# 把真实失败信息整个吞掉（r.stderr 变成 None，后续 print 又抛 TypeError）。
r = subprocess.run([NODE, str(js_path)], capture_output=True, text=True,
                   encoding='utf-8', errors='replace')
print(r.stdout or '')
if r.returncode:
    if r.stderr:
        print(r.stderr[:4000])
sys.exit(r.returncode)
