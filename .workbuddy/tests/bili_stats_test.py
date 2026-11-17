# -*- coding: utf-8 -*-
"""B站 账号统计数据导入测试（v1.9.5）。

背景（用户要求）：
  「把粉丝数/总获赞也带回来」。原浏览器脚本只同步视频数据，
  账号的粉丝数/总获赞/投稿数没有带回，账号卡片显示 0 粉丝。

实现：
  浏览器脚本调 /x/web-interface/card?mid= 一次拿全
  （card.fans / like_num / archive_count，比 space/upstat 稳定且免 WBI 签名），
  随视频数据一起 POST 到 /api/bili/import，前端 applyBiliStats 写入账号。

本测试覆盖 7 组：
  1. applyBiliStats 写入账号统计（粉丝/获赞/投稿数/等级/健康度）
  2. 二次同步的 growth 增量计算 + 不重复建账
  3. 账号表格显示总获赞
  4. 账号详情面板显示粉丝/总获赞，B站 用「投稿数」文案
  5. 平台 KPI 卡片显示 B站 粉丝数
  6. 数据校验不再误报 B站 platform 异常
  7. 无运行时错误

jsdom 缺失时输出 SKIP。
用法：python .workbuddy/tests/bili_stats_test.py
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
JS_TEST = ROOT / '.workbuddy' / 'tests' / 'bili_stats_test.js'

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
    timeout=180,
)
print(r.stdout or '')
if r.returncode:
    if r.stderr:
        print(r.stderr[:3000])
sys.exit(r.returncode)
