# -*- coding: utf-8 -*-
"""语法体检：把 analytics-platform.html 里所有内联 <script> 抽出来跑 node --check。

顺带做几项结构自检：
  - getElementById 引用但 HTML 里没有的 id（悬空引用）
  - 重复 id
  - onclick 里调用的函数没有定义
运行：python .workbuddy/tests/syntax_check.py
"""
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
fail = 0

# ---------- 1. 语法 ----------
scripts = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', html, re.S)
print('内联 script 块: %d' % len(scripts))
for i, s in enumerate(scripts):
    p = os.path.join(TMP, 'syntax_%d.js' % i)
    open(p, 'w', encoding='utf-8').write(s)
    r = subprocess.run([NODE, '--check', p], capture_output=True, text=True, encoding='utf-8')
    if r.returncode:
        fail += 1
        print('  [FAIL] 第 %d 块语法错误:\n%s' % (i + 1, (r.stderr or '')[:1200]))
    else:
        print('  [PASS] 第 %d 块语法正确（%d 行）' % (i + 1, s.count('\n') + 1))

# ---------- 2. id 引用 ----------
declared = set(re.findall(r'\bid="([^"]+)"', html))
used = set(re.findall(r"getElementById\(\s*'([^']+)'\s*\)", html))
used |= set(re.findall(r'getElementById\(\s*"([^"]+)"\s*\)', html))
dangling = sorted(u for u in used if u not in declared)
print('\ngetElementById 引用: %d 个，悬空: %d' % (len(used), len(dangling)))
if dangling:
    fail += 1
    print('  [FAIL] 悬空 id: %s' % dangling)
else:
    print('  [PASS] 没有引用不存在的 id')

dup = [k for k in set(re.findall(r'\bid="([^"]+)"', html)) if html.count('id="%s"' % k) > 1]
print('重复 id: %d' % len(dup))
if dup:
    fail += 1
    print('  [FAIL] 重复: %s' % dup)
else:
    print('  [PASS] 没有重复 id')

# ---------- 3. 内联事件里的函数 ----------
defined = set(re.findall(r'function\s+([A-Za-z_$][\w$]*)\s*\(', html))
defined |= set(re.findall(r'(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:function|\()', html))
defined |= set(re.findall(r'window\.([A-Za-z_$][\w$]*)\s*=', html))
calls = set()
for m in re.findall(r'on(?:click|change|input)="([^"]*)"', html):
    calls |= set(re.findall(r'(?<![\w.$])([A-Za-z_$][\w$]*)\s*\(', m))
builtin = {'if', 'for', 'while', 'return', 'this', 'function', 'document', 'event', 'alert',
           'confirm', 'prompt', 'typeof', 'Number', 'String', 'parseInt', 'parseFloat', 'Math',
           'var', 'let', 'const', 'new', 'switch', 'catch'}
missing = sorted(c for c in calls if c not in defined and c not in builtin)
print('\n内联事件调用函数: %d 个，未定义: %d' % (len(calls), len(missing)))
if missing:
    fail += 1
    print('  [FAIL] 未定义: %s' % missing)
else:
    print('  [PASS] 全部有定义')

print('\n%s' % ('全部通过' if fail == 0 else '失败 %d 项' % fail))
sys.exit(1 if fail else 0)
