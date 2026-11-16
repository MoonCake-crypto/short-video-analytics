# -*- coding: utf-8 -*-
"""API Key 明文问题（v1.6）回归测试。

背景：旧版把 DeepSeek / 豆包 Key 明文写进 localStorage 的主存档，且每做一次快照
就多存一份明文；备份 JSON 虽已剔除，但浏览器存储里始终是明文。

v1.6 的做法：Key 交给本机服务，用 Windows DPAPI(CurrentUser) 加密写入 _ai_key.dat，
前端只保留"是否已配置"的布尔状态；同时把旧存档/旧快照里的明文抠出来迁移并抹除。

三层验证：
  A. 静态接线：前后端到底改了没有、旧开关有没有残留
  B. DOM 桩：状态渲染 / keyHasAny / 旧明文清理函数的行为
  C. 在线：真的起一个服务，验证 DPAPI 落盘、非明文、Key 从库里取出来能转发上游

运行：python .workbuddy/tests/ai_key_test.py
      （C 部分找不到服务会自动 SKIP，不算失败；可用 AI_KEY_TEST_PROXY 指定地址）
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, 'analytics-platform.html')
PS1 = os.path.join(ROOT, '_proxy_server.ps1')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # TEST-01：统一探测 node，不再硬编码某个用户的绝对路径
TMP = os.path.join(ROOT, '.workbuddy', 'tmp')
os.makedirs(TMP, exist_ok=True)

html = open(SRC, encoding='utf-8').read()
ps1 = open(PS1, encoding='utf-8-sig').read()

passed = 0
failed = 0
skipped = []


def ok(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1
        print('  [PASS] ' + name)
    else:
        failed += 1
        print('  [FAIL] ' + name + (('  -> ' + str(extra)[:300]) if extra else ''))


def skip(name, why):
    skipped.append(name)
    print('  [SKIP] ' + name + '  (' + why + ')')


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


# ============================================================
# A. 静态接线
# ============================================================
print('=== A. 静态接线：旧开关是否彻底移除 ===')

ok('HTML 不再有 aiNoPersist 输入框', 'aiNoPersist' not in html)
ok('HTML 不再有 AI_NO_PERSIST 变量', 'AI_NO_PERSIST' not in html)
ok('HTML 不再有 toggleAiPersist', 'toggleAiPersist' not in html)
ok('新增 aiSessionOnly（仅本次会话）开关', 'id="aiSessionOnly"' in html and 'toggleAiSessionOnly' in html)
ok('设置页有「清除已保存的密钥」入口', 'clearAiKeys()' in html and 'function clearAiKeys' in html)
ok('设置页不再声称「密钥仅存于 localStorage」', '密钥仅存于本机浏览器 localStorage' not in html)
ok('设置页标明 DPAPI 与 _ai_key.dat', 'DPAPI' in html and '_ai_key.dat' in html)

print('=== A2. 序列化：密钥不写入 localStorage ===')
m = re.search(r'aiSettings:\s*\{[^}]*\}', html)
# AI-01 之后：dbModel（豆包 Endpoint ID，非敏感）允许落盘，dsKey/dbKey 必须恒空
_shell = m.group(0) if m else ''
ok('buildState 里 aiSettings 不写任何密钥',
   m is not None and "dsKey:''" in _shell and "dbKey:''" in _shell
   and 'AI_SETTINGS.dsKey' not in _shell and 'AI_SETTINGS.dbKey' not in _shell, _shell)
ok('loadState 不再从存档恢复密钥',
   'AI_SETTINGS = state.aiSettings' not in html and 'AI_SETTINGS = st.aiSettings' not in html)
ok('恢复备份只带回豆包模型 ID（不含 Key）',
   html.count('AI_SETTINGS.dbModel = st.aiSettings.dbModel') >= 1
   or html.count('AI_SETTINGS.dbModel = state.aiSettings.dbModel') >= 1)

print('=== A3. 请求链路：默认不带 apiKey ===')
ok('旧写法（无条件带 apiKey）已消失',
   'body: JSON.stringify({ provider, apiKey, model, messages })' not in html)
ok('新写法为条件附加', 'reqBody.apiKey = sessionKey' in html and 'JSON.stringify(reqBody)' in html)
ok('调用前会先查本机密钥库状态', 'await fetchAiKeyStatus()' in html)
ok('启动时执行旧明文清理', 'AI_LEGACY_KEYS = scrubLegacyAiKeys()' in html)
ok('启动时执行迁移落盘', 'migrateLegacyAiKeys()' in html)

print('=== A4. 后端：DPAPI 密钥库 ===')
_vm = re.search(r"^\s*\$script:version\s*=\s*'([0-9]+(?:\.[0-9]+)*)'", ps1, re.M)
_vt = tuple(int(x) for x in _vm.group(1).split('.')) if _vm else (0,)
ok('服务版本 >= 1.6', _vt >= (1, 6), _vm.group(1) if _vm else '未找到版本号')
ok('使用 DPAPI Protect', 'ProtectedData]::Protect' in ps1)
ok('使用 DPAPI Unprotect', 'Unprotect' in ps1)
ok('作用域为 CurrentUser', 'DataProtectionScope]::CurrentUser' in ps1)
ok('密文路径为 _ai_key.dat', "_ai_key.dat" in ps1)
ok('新增 /api/ai-key 路由', "path -eq '/api/ai-key'" in ps1)
ok('状态接口只回布尔，不构造含密钥的对象',
   'Get-AiKeyStatus' in ps1 and 'saved       = @{' in ps1)
ok('Handle-AI 未带 Key 时回落到密钥库', 'Read-AiKeyStore' in ps1 and "$apiKey = $store.deepseek" in ps1)
ok('请求带 Key 时优先用请求里的（会话模式）', "$keySource = 'request'" in ps1)
ok('响应带 keySource 便于自查', 'keySource = $keySource' in ps1)
ok('密钥库写入失败返回 500 而非静默', "Send-Error $ctx 500 'Failed to write key store'" in ps1)

print('=== A5. 泄密面回归：日志与备份 ===')
log_lines = [ln for ln in ps1.splitlines() if 'Write-Log' in ln]
leaky = [ln.strip() for ln in log_lines if 'apiKey' in ln or '$apiKey' in ln]
ok('日志语句不含 apiKey 变量', len(leaky) == 0, leaky[:3])
ok('全量备份仍强制清空 aiSettings', "st.aiSettings = { dsKey:'', dbKey:'', dbModel:'' }" in html)
ok('备份完成提示仍声明「不含 API Key」', '（不含 API Key）' in html)

# ============================================================
# B. DOM 桩：渲染与清理函数
# ============================================================
print('=== B. DOM 桩：状态渲染 / keyHasAny / 旧明文清理 ===')

STUB = r"""
const _els = {};
function _mk(id){
  const o = { id:id, className:'', style:{}, dataset:{},
    classList:{ add(){}, remove(){}, toggle(){}, contains(){ return false; } } };
  let _t = '';
  Object.defineProperty(o, 'textContent', { get(){ return _t; }, set(v){ _t = String(v); } });
  return o;
}
const document = { getElementById(id){ if(!_els[id]) _els[id] = _mk(id); return _els[id]; } };

const STORAGE_KEY = 'analytics_platform_state_v1';
const SNAPSHOT_PREFIX = 'analytics_snapshot_';
let _store = {};
const localStorage = {
  get length(){ return Object.keys(_store).length; },
  key(i){ return Object.keys(_store)[i]; },
  getItem(k){ return (k in _store) ? _store[k] : null; },
  setItem(k, v){ _store[k] = String(v); },
  removeItem(k){ delete _store[k]; }
};
let AI_SETTINGS = { dsKey:'', dbKey:'', dbModel:'' };
let AI_KEY_STATUS = { deepseek:false, doubao:false, doubaoModel:'', updatedAt:'' };
let AI_LEGACY_KEYS = null;
let pass = 0, fail = 0;
function ok(name, cond, extra){
  if(cond){ pass++; console.log('  [PASS] ' + name); }
  else { fail++; console.log('  [FAIL] ' + name + (extra !== undefined ? '  -> ' + String(extra).slice(0,200) : '')); }
}
"""

BODY = r"""
/* ---- 1. 状态文案 ---- */
AI_SETTINGS = { dsKey:'', dbKey:'', dbModel:'' };
AI_KEY_STATUS = { deepseek:false, doubao:false, doubaoModel:'', updatedAt:'' };
renderAiKeyState();
ok('未配置 → dsKeyState 显示"未配置"', document.getElementById('dsKeyState').textContent.indexOf('未配置') >= 0, document.getElementById('dsKeyState').textContent);
ok('未配置 → 样式为空态', document.getElementById('dsKeyState').className === 'key-state empty', document.getElementById('dsKeyState').className);

AI_KEY_STATUS = { deepseek:true, doubao:false, doubaoModel:'ep-1', updatedAt:'2026-10-23 16:00:00' };
AI_SETTINGS = { dsKey:'', dbKey:'', dbModel:'' };
renderAiKeyState();
ok('已保存 → 标明 DPAPI 加密', document.getElementById('dsKeyState').textContent.indexOf('DPAPI') >= 0, document.getElementById('dsKeyState').textContent);
ok('已保存 → 样式为 ok', document.getElementById('dsKeyState').className === 'key-state ok', document.getElementById('dsKeyState').className);
ok('已保存 → 显示更新时间', document.getElementById('aiKeyUpdatedAt').textContent.indexOf('16:00:00') >= 0, document.getElementById('aiKeyUpdatedAt').textContent);
ok('未配置的豆包仍显示未配置', document.getElementById('dbKeyState').textContent.indexOf('未配置') >= 0);

AI_SETTINGS = { dsKey:'sk-session', dbKey:'', dbModel:'' };
renderAiKeyState();
ok('会话模式 → 标明未落盘', document.getElementById('dsKeyState').textContent.indexOf('未落盘') >= 0, document.getElementById('dsKeyState').textContent);
ok('会话模式 → 样式为 session', document.getElementById('dsKeyState').className === 'key-state session', document.getElementById('dsKeyState').className);
ok('会话模式的 Key 优先于已保存状态显示', document.getElementById('dsKeyState').textContent.indexOf('本次会话') >= 0);

/* ---- 2. keyHasAny ---- */
AI_SETTINGS = { dsKey:'', dbKey:'', dbModel:'' };
AI_KEY_STATUS = { deepseek:false, doubao:false, doubaoModel:'', updatedAt:'' };
ok('全空 → keyHasAny false', keyHasAny() === false);
AI_KEY_STATUS.deepseek = true;
ok('本机已存 → keyHasAny true', keyHasAny() === true);
AI_KEY_STATUS.deepseek = false;
AI_SETTINGS.dbKey = 'ark-x';
ok('仅会话 Key → keyHasAny true', keyHasAny() === true);
AI_SETTINGS = { dsKey:'', dbKey:'', dbModel:'' };

/* ---- 3. 旧明文清理 ---- */
function stateWithKey(k, model){
  return JSON.stringify({ state:{ accounts:[{id:'a1'}], aiSettings:{ dsKey:k, dbKey:'', dbModel:model || '' } } });
}
_store = {};
_store[STORAGE_KEY] = stateWithKey('sk-OLD-FIRST', 'ep-old');
_store[SNAPSHOT_PREFIX + '1'] = stateWithKey('sk-OLD-SNAP1', 'ep-old');
_store[SNAPSHOT_PREFIX + '2'] = stateWithKey('sk-OLD-SNAP2', '');
const legacy = scrubLegacyAiKeys();
ok('能抠出旧密钥', legacy !== null && legacy.dsKey === 'sk-OLD-FIRST', JSON.stringify(legacy));
ok('主存档里的明文被抹掉', _store[STORAGE_KEY].indexOf('sk-OLD-FIRST') < 0, _store[STORAGE_KEY]);
ok('快照 1 里的明文被抹掉', _store[SNAPSHOT_PREFIX + '1'].indexOf('sk-OLD-SNAP1') < 0, _store[SNAPSHOT_PREFIX + '1']);
ok('快照 2 里的明文被抹掉', _store[SNAPSHOT_PREFIX + '2'].indexOf('sk-OLD-SNAP2') < 0, _store[SNAPSHOT_PREFIX + '2']);
ok('三份存储里再也搜不到任何 sk-', JSON.stringify(_store).indexOf('sk-') < 0, JSON.stringify(_store).slice(0,200));
ok('非敏感的豆包模型 ID 保留', JSON.parse(_store[STORAGE_KEY]).state.aiSettings.dbModel === 'ep-old');
ok('其余数据不受影响', JSON.parse(_store[STORAGE_KEY]).state.accounts.length === 1);

/* 没有旧密钥时不应误报 */
_store = {};
_store[STORAGE_KEY] = JSON.stringify({ state:{ aiSettings:{ dsKey:'', dbKey:'', dbModel:'ep-keep' } } });
const none = scrubLegacyAiKeys();
ok('无明文 → 返回 null', none === null, JSON.stringify(none));
ok('无明文 → 模型 ID 仍保留', JSON.parse(_store[STORAGE_KEY]).state.aiSettings.dbModel === 'ep-keep');

/* 非 JSON / 无关键不能把清理搞崩 */
_store = {};
_store['unrelated_key'] = 'not json at all';
_store[STORAGE_KEY] = 'BROKEN{';
const broken = scrubLegacyAiKeys();
ok('坏存档不会抛异常', true);
ok('坏存档返回 null', broken === null);

console.log('RESULT: ' + pass + ' passed, ' + fail + ' failed');
if(fail > 0) process.exitCode = 1;
"""

js_parts = [
    STUB,
    extract_function(html, 'keyHasAny'),
    extract_function(html, 'renderAiKeyState'),
    extract_function(html, 'scrubLegacyAiKeys'),
    BODY,
]
js_path = os.path.join(TMP, '_ai_key_test.js')
open(js_path, 'w', encoding='utf-8').write('\n'.join(js_parts))

proc = subprocess.run([NODE, js_path], capture_output=True, text=True, encoding='utf-8')
out = (proc.stdout or '').strip()
print(out if out else '  <无输出>')
if proc.stderr and proc.stderr.strip():
    print('  stderr: ' + proc.stderr.strip()[:500])
# 判据：只有"非零退出且 stdout 为空"才算崩溃（断言失败时会非零退出但仍有输出）
if proc.returncode != 0 and not out:
    failed += 1
    print('  [FAIL] node 执行崩溃')
m2 = re.search(r'RESULT: (\d+) passed, (\d+) failed', out)
if m2:
    passed += int(m2.group(1))
    failed += int(m2.group(2))

# ============================================================
# C. 在线：真的起一个服务验证 DPAPI 落盘与转发
# ============================================================
print('=== C. 在线验证：DPAPI 落盘 / 非明文 / Key 从库里取出来能转发 ===')

BASE = os.environ.get('AI_KEY_TEST_PROXY', '')


_TOKEN = {'v': None}


def _token():
    """SEC-01 之后所有 /api/* 都要带令牌；令牌只发给同源页面，urllib 不带 Origin 所以能取到"""
    if _TOKEN['v'] is None:
        try:
            req = urllib.request.Request(BASE.rstrip('/') + '/api/token')
            with urllib.request.urlopen(req, timeout=3) as r:
                _TOKEN['v'] = (json.loads(r.read().decode('utf-8')) or {}).get('token') or ''
        except Exception:
            _TOKEN['v'] = ''
    return _TOKEN['v']


def http(method, path, payload=None, timeout=8):
    url = BASE.rstrip('/') + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    tk = _token()
    if tk:
        headers['X-API-Token'] = tk
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


if not BASE:
    for cand in ('http://localhost:8767', 'http://localhost:8765'):
        try:
            req = urllib.request.Request(cand + '/api/health')
            with urllib.request.urlopen(req, timeout=2) as r:
                d = json.loads(r.read().decode('utf-8'))
            if d.get('version') in ('1.6', '1.7'):
                BASE = cand
                break
        except Exception:
            continue

if not BASE:
    skip('在线部分', '未找到 v1.6 服务（用 AI_KEY_TEST_PROXY 指定）')
else:
    print('  使用服务: ' + BASE)
    try:
        h = http('GET', '/api/health')
        ok('健康检查为 v1.6', h.get('version') in ('1.6', '1.7'), h)
        st = http('GET', '/api/ai-key')
        ok('状态接口 ok 且暴露 storage=dpapi-current-user', st.get('ok') is True and st.get('storage') == 'dpapi-current-user', st)
        ok('状态接口不含密钥字段名', 'dsKey' not in json.dumps(st) and 'dbKey' not in json.dumps(st), st)
        ok('saved 里只有布尔值',
           all(isinstance(v, bool) for v in (st.get('saved') or {}).values()), st)

        fake = 'sk-YZTEST-7788'
        http('POST', '/api/ai-key', {'deepseek': fake, 'doubaoModel': 'ep-test-1'})
        st2 = http('GET', '/api/ai-key')
        ok('写入后 saved.deepseek=true', (st2.get('saved') or {}).get('deepseek') is True, st2)
        ok('状态响应不回显密钥', fake not in json.dumps(st2), st2)

        keyfile = os.path.join(ROOT, '_ai_key.dat')
        ok('密钥文件已生成', os.path.isfile(keyfile))
        if os.path.isfile(keyfile):
            blob = open(keyfile, 'rb').read()
            ok('文件里没有明文密钥', fake.encode() not in blob, 'len=%d' % len(blob))
            ok('文件里没有 deepseek 字样（整体加密）', b'deepseek' not in blob)
            ok('头部是 DPAPI blob 魔数', blob[:8] == bytes.fromhex('01000000d08c9ddf'), blob[:16].hex())

        # 关键一条：不给 apiKey，看后端能不能从库里取出来用
        try:
            r = http('POST', '/api/ai', {
                'provider': 'deepseek', 'model': 'deepseek-chat',
                'messages': [{'role': 'user', 'content': 'hi'}]
            }, timeout=30)
            err = json.dumps(r)
            if '****7788' in err:
                ok('未传 apiKey 时后端从密钥库取出并转发（上游回显 ****7788）', True)
            elif 'not configured' in err:
                ok('未传 apiKey 时后端从密钥库取出并转发', False, '后端说未配置，说明没读到库')
            else:
                skip('上游转发断言', '上游未回显可用指纹：' + err[:120])
        except Exception as e:
            skip('上游转发断言', '网络不可达：%s' % e)

        # 清除
        http('POST', '/api/ai-key', {'clear': 'all'})
        st3 = http('GET', '/api/ai-key')
        ok('清除后 saved.deepseek=false', (st3.get('saved') or {}).get('deepseek') is False, st3)
        r2 = http('POST', '/api/ai', {
            'provider': 'deepseek', 'model': 'deepseek-chat',
            'messages': [{'role': 'user', 'content': 'hi'}]
        })
        ok('清除后调用返回 not configured + keySource=none',
           r2.get('error') == 'API Key not configured' and r2.get('keySource') == 'none', r2)
    except urllib.error.URLError as e:
        skip('在线部分', '连接失败：%s' % e)

print()
print('=' * 60)
print('RESULT: %d passed, %d failed%s' % (passed, failed, (', %d skipped' % len(skipped)) if skipped else ''))
if failed:
    print('存在失败项')
    sys.exit(1)
print('全部通过')
