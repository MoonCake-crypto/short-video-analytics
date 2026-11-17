# -*- coding: utf-8 -*-
"""B站 全平台适配回归测试（v1.9.4）。

背景（用户截图反馈）：
  账号「惊鸿游猪」在账号下拉里被标成「抖音」，明明 platform 是 'bili'。
  根因：`${isXHS?'小红书':'抖音'}` 这种二选一写法遍布多处，
  以及 KPI 卡 / 趋势图 / 团队页 / 导出 都只硬编码了 xhs 和 dy。

本测试覆盖 9 组：
  1. platMeta/platformLabel 对 bili 正确
  2. 账号下拉菜单显示 B站（截图位置）
  3. 账号详情面板 adpMeta 显示 B站 而非抖音
  4. 平台 KPI 卡动态生成（含 B站 粉丝数，按实际平台渲染）
  5. 趋势图按平台分开（B站 不混进抖音）
  6. 团队页平台构成含 B站
  7. 内容表格平台列显示 B站
  8. 导出范围支持 B站
  9. 无运行时错误

jsdom 缺失时输出 SKIP。
用法：python .workbuddy/tests/bili_platform_adapter_test.py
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
JS_TEST = ROOT / '.workbuddy' / 'tests' / 'bili_platform_adapter_test.js'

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
