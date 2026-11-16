# -*- coding: utf-8 -*-
"""
数据分析平台 · 便携包打包脚本
用法：python _package.py
产出：dist/数据分析平台_便携版_<日期>/  以及同名 .zip + .sha256.txt

设计约束：
- 只打包运行必需的 4 个文件 + vendor/ 依赖，剔除日志、报告、记忆、临时目录
- zip 使用 UTF-8 文件名标志（Python zipfile 自动置 0x800），避免 Windows 解压后中文乱码
"""
import os
import sys
import shutil
import hashlib
import zipfile
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, 'dist')

REQUIRED = [
    'analytics-platform.html',
    '_proxy_server.ps1',
    '_launcher.ps1',
    '启动数据分析平台.bat',
]
VENDOR = ['echarts.min.js', 'xlsx.full.min.js']
# 可选：热点条目缓存。带上它，新机器一启动就能看到已抓好的热点；
# 不带也能跑（首次抓取后自动生成）。
OPTIONAL = ['_hot_cache.json']

README = """数据分析平台 · 便携版 使用说明
================================================================

一、怎么启动
----------------------------------------------------------------
1. 把整个文件夹解压到任意位置（U 盘、桌面、D 盘都行，路径可以带中文和空格）。
2. 双击  启动数据分析平台.bat
3. 浏览器会自动打开 http://localhost:8765/

关闭方法：平台运行在一个后台 PowerShell 进程里，关闭浏览器不会停服务。
停止服务：任务管理器结束 powershell.exe，或重启电脑。

二、第一次在新电脑上用，注意这三件事
----------------------------------------------------------------
1) 如果压缩包是微信 / QQ / 邮件传过来的：
   先右键压缩包 → 属性 → 勾选「解除锁定」→ 确定，然后再解压。
   否则文件会被系统标记为「来自网络」，脚本会被拦截。
   （启动器会尝试自动解除，但不保证在所有电脑上生效）

2) 杀毒软件可能弹窗拦截：
   「隐藏窗口 + 监听本地端口 + 写文件」是典型的可疑行为组合，360 / 火绒
   有一定概率报毒。需要你手动放行一次。

3) 端口 8765 被占用时会弹窗提示占用程序，不会自动换端口。
   这是刻意设计：浏览器按「地址+端口」隔离存储空间，换端口等于换一个空数据库，
   原有数据会看起来"消失"。请关闭占用端口的程序后重试。

三、数据存在哪里（重要）
----------------------------------------------------------------
所有业务数据存在浏览器的 localStorage 里，绑定的是：
    这一台电脑 + 这一个浏览器 + http://localhost:8765

因此：
  · 换一台电脑 → 看到的是示例数据，不是你在别的机器上导入的数据
  · 换一个浏览器（Edge 换成 Chrome）→ 同样是空的
  · 清理浏览器数据 / 端口变化 → 也会看不到

代码可以拷着走，数据拷不走。需要迁移数据时：
    平台内「数据导出」→ 全量备份 JSON   →   在新机器「数据导入」还原

四、AI 的 API Key 存在哪里（v1.6）
----------------------------------------------------------------
浏览器里【不存】密钥。填 Key 时由本机服务用 Windows DPAPI 加密后写入
    _ai_key.dat
这份密文绑定「当前 Windows 用户 + 本机」：
  · 拷到别的电脑 → 解不开
  · 换个 Windows 账户打开 → 解不开
  · 用记事本打开 → 全是二进制乱码，看不到 Key
页面上只能读到「是否已配置」，读不到 Key 内容；日志里也不会出现 Key。

公用电脑想更保险：设置页勾「仅本次会话使用」→ 只留在内存，刷新即失效。
想彻底清除：设置页「清除已保存的密钥」。

注意：_ai_key.dat 不会打进本压缩包（包里不含任何密钥）。

五、断网能用吗
----------------------------------------------------------------
能。ECharts 和 SheetJS 已经放进 vendor/ 目录随包分发，不再依赖境外 CDN。
只有「AI 助手」需要联网（它要调用 DeepSeek），热点抓取也需要联网。

六、目录清单
----------------------------------------------------------------
  analytics-platform.html   平台主页面（单文件前端）
  _proxy_server.ps1         本地代理服务（静态页 + 热点抓取 + AI 转发 + 定时任务）
  _launcher.ps1             启动器（端口检测 / 单实例 / 失败弹窗）
  启动数据分析平台.bat        双击入口
  vendor/echarts.min.js     图表库 5.4.3
  vendor/xlsx.full.min.js   Excel 解析库 0.18.5

运行后自动生成（可随时删除）：
  _proxy_server.log         服务日志
  _launcher.log             启动日志（启动失败先看这个）
  _schedule_config.json     定时任务配置
  _schedule_results.json    定时任务执行记录（每次执行的状态与条数）
  _hot_cache.json           热点条目缓存（定时任务抓到的正文条目，页面启动时从这里合入）
  _ai_key.dat               AI 密钥库（Windows DPAPI 加密，绑当前用户+本机；换机解不开）
  data/                     预留数据目录

七、出问题怎么查
----------------------------------------------------------------
按顺序看：_launcher.log  →  _proxy_server.log
也可以手动在浏览器打开 http://localhost:8765/api/health ，
看到 {"ok":true,"server":"proxy","version":"1.7"} 说明服务是活的。

系统要求：Windows 10 / 11 + Windows PowerShell 5.1（系统自带，无需安装）
"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def human(n):
    for unit in ('B', 'KB', 'MB'):
        if n < 1024:
            return '%.1f %s' % (n, unit)
        n /= 1024.0
    return '%.1f GB' % n


def collect():
    """返回 [(源路径, 目标相对路径)]"""
    items = []
    for f in REQUIRED:
        src = os.path.join(ROOT, f)
        if not os.path.isfile(src):
            sys.exit('[FAIL] 缺少必需文件: %s' % f)
        items.append((src, f))
    for v in VENDOR:
        src = os.path.join(ROOT, 'vendor', v)
        if not os.path.isfile(src):
            sys.exit('[FAIL] 缺少 vendor 依赖: vendor/%s  (请先下载依赖)' % v)
        items.append((src, os.path.join('vendor', v)))
    for f in OPTIONAL:
        src = os.path.join(ROOT, f)
        if os.path.isfile(src):
            items.append((src, f))
    return items


def main():
    stamp = datetime.now().strftime('%Y%m%d')
    name = '数据分析平台_便携版_%s' % stamp
    stage = os.path.join(DIST, name)
    zip_path = os.path.join(DIST, name + '.zip')

    items = collect()

    if os.path.isdir(stage):
        shutil.rmtree(stage)
    os.makedirs(stage, exist_ok=True)

    for src, rel in items:
        dst = os.path.join(stage, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    # PKG-01：使用说明里写了 data/ 是「预留数据目录」，但打包脚本从来不建它，
    # 用户找不到目录还会以为包损坏。建目录 + 放一个说明文件（空目录进不了 zip）。
    data_dir = os.path.join(stage, 'data')
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, '把要导入的表格放这里.txt'), 'w', encoding='utf-8-sig', newline='\r\n') as f:
        f.write('这个目录是给你放待导入表格用的，平台本身不会自动读取它。\r\n'
                '导入方式：打开平台 → 数据导入 → 选择文件。\r\n'
                '可以随时清空或删除本目录，不影响运行。\r\n')

    readme_path = os.path.join(stage, '使用说明.txt')
    with open(readme_path, 'w', encoding='utf-8-sig', newline='\r\n') as f:
        f.write(README)

    # 完整性自检：HTML 里引用的 vendor 文件必须都在
    html = open(os.path.join(stage, 'analytics-platform.html'), encoding='utf-8').read()
    for v in VENDOR:
        ref = 'vendor/' + v
        if ref not in html:
            sys.exit('[FAIL] HTML 未引用 %s，依赖本地化可能未生效' % ref)
        if not os.path.isfile(os.path.join(stage, ref)):
            sys.exit('[FAIL] 包内缺少 %s' % ref)
    for bad in ('fonts.googleapis.com', 'cdn.jsdelivr.net'):
        if bad in html:
            print('[WARN] HTML 仍引用 %s（第 %d 字符处）' % (bad, html.find(bad)))

    # 打成 zip（zipfile 会对非 ASCII 名自动置 UTF-8 标志位 0x800）
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dirpath, _, files in os.walk(stage):
            for fn in files:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, os.path.dirname(stage))
                z.write(full, rel)

    digest = sha256(zip_path)
    sidecar = zip_path + '.sha256.txt'
    with open(sidecar, 'w', encoding='utf-8', newline='\r\n') as f:
        f.write('%s  %s\r\n' % (digest, os.path.basename(zip_path)))

    print('打包完成')
    print('  目录 : %s' % stage)
    print('  压缩 : %s  (%s)' % (zip_path, human(os.path.getsize(zip_path))))
    print('  SHA256: %s' % digest)
    print('  --- 包内文件 ---')
    total = 0
    for dirpath, _, files in os.walk(stage):
        for fn in sorted(files):
            full = os.path.join(dirpath, fn)
            sz = os.path.getsize(full)
            total += sz
            rel = os.path.relpath(full, stage)
            print('    %-40s %10s' % (rel, human(sz)))
    print('    合计 %s（%d 个文件）' % (human(total), sum(len(f) for _, _, f in os.walk(stage))))
    print()
    print('压缩比 %.0f%%' % (100.0 * os.path.getsize(zip_path) / total))


if __name__ == '__main__':
    main()
