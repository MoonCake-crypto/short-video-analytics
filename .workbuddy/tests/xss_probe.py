# -*- coding: utf-8 -*-
"""XSS 插值风险探测：扫描 analytics-platform.html 中 innerHTML 模板里的 ${...} 插值，
区分「已转义」与「裸变量」，为静态回归测试定规则。"""
import re, sys, collections

PATH = r'D:/Aworkbuddy/任务/数据分析平台(1)/数据分析平台/analytics-platform.html'
src = open(PATH, encoding='utf-8').read()

# 安全包裹：这些函数/写法视为已消毒
SAFE_WRAPPERS = ('esc(', 'safeUrl(', 'safeId(', 'fmtInt(', 'pct1(', 'fmtNum(',
                 'num(', 'encodeURIComponent(', 'JSON.stringify(', 'String(',
                 'Number(', 'parseInt(', 'parseFloat(', '.toFixed(',
                 '.toLocaleString(', '.length', 'padStart(', '.slice(', '.replace(')

# 纯数字/常量类插值（误报抑制）
SAFE_PATTERNS = [
    r'^\s*\d+\s*$',                     # 纯数字字面量
    r'^\s*(i|j|idx|n|k|realIdx|index)\s*$',   # 循环下标
    r'^\s*[a-zA-Z_$][\w$]*\.(views|likes|comments|shares|collects|followers|health|uses|heat|exposure|completion|engagement|ctr|danmaku|follows)\s*$',
    r'^\s*(ACCOUNTS|CONTENT_LIST|TAG_DATA|ALERT_HISTORY)\.length\s*$',
    r'^\s*count\s*$', r'^\s*[a-zA-Z_$][\w$]*\.length\s*$',
]

compiled_safe = [re.compile(p) for p in SAFE_PATTERNS]

def is_safe(expr):
    e = expr.strip()
    if any(w in e for w in SAFE_WRAPPERS):
        return True
    for p in compiled_safe:
        if p.match(e):
            return True
    return False

# 粗略提取 innerHTML 赋值语句（按行 + 跨行模板字符串）
lines = src.split('\n')
findings = []
for i, line in enumerate(lines, 1):
    if 'innerHTML' not in line:
        continue
    # 收集该行及后续最多 25 行（模板字符串常跨行）
    block = '\n'.join(lines[i-1:i+24])
    # 只取到该语句结束（以 `;` 结尾的粗判）
    for m in re.finditer(r'\$\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}', block):
        expr = m.group(1)
        if not expr.strip():
            continue
        if is_safe(expr):
            continue
        findings.append((i, expr.strip()[:90]))

# 内联事件 onclick/oninput 里的插值（最容易被用于注入）
event_findings = []
for i, line in enumerate(lines, 1):
    for ev in ('onclick=', 'onchange=', 'oninput=', 'onblur='):
        if ev in line:
            for m in re.finditer(r'\$\{([^{}]+)\}', line):
                expr = m.group(1).strip()
                # onclick 里只允许 safeId / 数字
                if any(w in expr for w in ('safeId(', 'Number(', 'parseInt(', 'realIdx', 'idx', '.length')):
                    continue
                if re.match(r'^\s*\d+\s*$', expr):
                    continue
                event_findings.append((i, expr[:80]))

# href/src 里的插值
attr_findings = []
for i, line in enumerate(lines, 1):
    for attr in ('href=', 'src='):
        if attr in line and '${' in line:
            for m in re.finditer(r'\$\{([^{}]+)\}', line):
                expr = m.group(1).strip()
                if 'safeUrl(' in expr or 'encodeURIComponent(' in expr:
                    continue
                if re.match(r'^\s*(icon-192|icon-512|manifest|sw\.js)', expr):
                    continue
                attr_findings.append((i, expr[:80]))

print('=== innerHTML 中未显式转义的插值（需人工复核） ===')
print('数量:', len(findings))
counter = collections.Counter(e for _, e in findings)
for expr, cnt in counter.most_common(40):
    print(f'  x{cnt:<3} {expr}')

print()
print('=== 内联事件里未消毒的插值 ===')
print('数量:', len(event_findings))
for ln, e in event_findings[:20]:
    print(f'  L{ln}: {e}')

print()
print('=== href/src 里未用 safeUrl 的插值 ===')
print('数量:', len(attr_findings))
for ln, e in attr_findings[:20]:
    print(f'  L{ln}: {e}')
