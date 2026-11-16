# -*- coding: utf-8 -*-
"""统一解析 node 可执行文件路径。

背景（TEST-01）：早期测试脚本把 `C:/Users/Administrator/.workbuddy/.../node.exe`
写死在文件头，换一台机器（用户名不同 / 没装托管运行时）7 个测试里有 6 个直接
FileNotFoundError，等于没有回归网。

解析顺序：
  1. 环境变量 NODE_BIN（显式指定优先）
  2. 托管运行时 ~/.workbuddy/binaries/node/versions/*/node.exe（按版本号倒序）
  3. PATH 中的 node / node.exe
  4. 常见安装位置
  5. 兜底返回 'node'，让 subprocess 抛出可读的 FileNotFoundError
"""
import glob
import os
import shutil

_CANDIDATE_DIRS = [
    'C:/Program Files/nodejs/node.exe',
    'C:/Program Files (x86)/nodejs/node.exe',
    '/usr/local/bin/node',
    '/usr/bin/node',
]


def find_node():
    env = os.environ.get('NODE_BIN')
    if env and os.path.isfile(env):
        return env

    home = os.path.expanduser('~')
    versions = os.path.join(home, '.workbuddy', 'binaries', 'node', 'versions')
    found = glob.glob(os.path.join(versions, '*', 'node.exe'))
    found += glob.glob(os.path.join(versions, '*', 'bin', 'node'))
    found.sort(reverse=True)
    for p in found:
        if os.path.isfile(p):
            return p

    which = shutil.which('node') or shutil.which('node.exe')
    if which:
        return which

    for p in _CANDIDATE_DIRS:
        if os.path.isfile(p):
            return p
    return 'node'


NODE = find_node()

if __name__ == '__main__':
    print(NODE)
