# -*- coding: utf-8 -*-
"""XSS 转义回归测试（P1-3）
目的：防止「未来新增的渲染代码」把用户可控字段裸插进 innerHTML。
做法：按「语句边界」精确提取 innerHTML 赋值表达式（引号配对，避免固定行窗误报），
      再检查其中 ${...} 插值是否为裸用户字段（无 esc/safeUrl/safeId 包裹）。

注：本测试是「防回归」而非「抓现存漏洞」——动态注入验证已确认当前 5 个渲染点无 XSS。
"""
import re, sys

PATH = r'D:/Aworkbuddy/任务/数据分析平台(1)/数据分析平台/analytics-platform.html'
src = open(PATH, encoding='utf-8').read()

USER_FIELDS = r'(name|title|tag|summary|account|handle|url|desc|text|nickname|word)'
BARE = re.compile(r'\$\{\s*[\w$]+(?:\[[^\]]+\])?\.' + USER_FIELDS + r'\s*\}')
SAFE = ('esc(', 'safeUrl(', 'safeId(', 'encodeURIComponent(', 'JSON.stringify(')


def extract_assignments(text):
    """提取所有 .innerHTML = <expr> 语句，正确处理引号（含模板字符串反引号）"""
    out = []
    i, n = 0, len(text)
    while True:
        m = re.search(r'\.innerHTML\s*=\s*', text[i:])
        if not m:
            break
        start = i + m.end()
        j, quote = start, None
        while j < n:
            ch = text[j]
            if quote:
                if ch == '\\':
                    j += 2
                    continue
                if ch == quote:
                    quote = None
            else:
                if ch in '"\'`':
                    quote = ch
                elif ch == ';':
                    break
            j += 1
        expr = text[start:j]
        line = text[:start].count('\n') + 1
        out.append((line, expr))
        i = j + 1
    return out


assignments = extract_assignments(src)
findings = []
for line, expr in assignments:
    for m in BARE.finditer(expr):
        snippet = m.group(0)
        # 该插值本身是否带消毒函数
        if any(w in snippet for w in SAFE):
            continue
        findings.append((line, snippet))

print(f'扫描 innerHTML 赋值语句: {len(assignments)} 处')
print('=== 裸插用户可控字段（真高危） ===')
if not findings:
    print('  未发现 —— 所有用户可控字段均经 esc/safeUrl/safeId 处理')
else:
    for line, s in findings:
        print(f'  L{line}: {s}')

# 内联事件里裸插字符串（onclick="fn('${x.name}')"）
EVENT_BARE = re.compile(r'on\w+="[^"]*\$\{\s*[\w$]+\.(name|title|tag|account|handle)\s*\}')
ev = [(i, line.strip()[:90]) for i, line in enumerate(src.split('\n'), 1) if EVENT_BARE.search(line)]
print()
print('=== 内联事件里裸插字符串字段 ===')
if not ev:
    print('  未发现')
else:
    for line, s in ev:
        print(f'  L{line}: {s}')

total = len(findings) + len(ev)
print()
print(f'RESULT: {total} 个高危插值点，{"通过" if total == 0 else "需修复"}')
sys.exit(0 if total == 0 else 1)
