# -*- coding: utf-8 -*-
"""B站 时间字段自愈回归测试（v1.9.3）。

背景（真实用户反馈）：
  用户用浏览器脚本同步了 18 条 B站 视频，提示"导入成功"，
  但在总览/内容/优化等所有板块都看不到。
  根因：B站 接口返回的 pubdate 是 Unix 时间戳，被 String() 存成 '1794065647'，
  而平台 filterByTimeRange 是字符串比较：
      '1794065647' >= '2026-10-19'  →  '1' < '2'  →  恒为 false
  所以全部内容都被时间筛选滤掉了。

本测试覆盖：
  1. normalizeBiliTime 各种输入格式
  2. healContentTimes 能修复历史脏数据且不误伤正常数据
  3. 「全部」时间范围能返回所有内容
  4. 时间范围按钮与文案

jsdom 缺失时输出 SKIP（与项目其它 DOM 测试一致）。
用法：python .workbuddy/tests/bili_time_heal_test.py
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _node import NODE  # noqa: E402

TMP = ROOT / '.workbuddy' / 'tmp'
JSDOM_DIR = TMP / 'jsdomenv' / 'node_modules' / 'jsdom'
JS_TEST = ROOT / '.workbuddy' / 'tests' / 'bili_time_heal_test.js'

if not JSDOM_DIR.is_dir():
    print('SKIP: jsdom not found (%s)' % JSDOM_DIR)
    sys.exit(0)

if not JS_TEST.is_file():
    print('FAIL: test script missing (%s)' % JS_TEST)
    sys.exit(1)

env = dict(os.environ)
env['JSDOM_DIR'] = str(JSDOM_DIR)
env['PROJ_ROOT'] = str(ROOT)
env['NODE_PATH'] = str(JSDOM_DIR.parent)
env['PYTHONIOENCODING'] = 'utf-8'

r = subprocess.run(
    [NODE, str(JS_TEST)],
    capture_output=True,
    text=True,
    encoding='utf-8',
    errors='replace',
    env=env,
    timeout=120,
)
print(r.stdout or '')
if r.returncode:
    if r.stderr:
        print(r.stderr[:3000])
sys.exit(r.returncode)
