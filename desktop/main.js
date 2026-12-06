/**
 * 数据分析平台 桌面端主进程
 *
 * 职责：
 *  1. 定位平台资源目录（开发态 = 仓库根；打包态 = resources/app-platform）
 *  2. 确保本机 8765 代理服务在跑：
 *       - 已有服务（健康检查通过）→ 直接复用
 *       - 没有 → 用 PowerShell 启动下载/打包进来的 _proxy_server.ps1，等待就绪
 *  3. 创建无边框桌面窗口，加载平台页面（http://127.0.0.1:8765/）
 *  4. 应用退出时：若服务是本进程拉起的，顺带停掉（避免残留下一个孤儿进程占端口）
 */
'use strict';

// 防御：某些宿主环境（如 AI 助手）注入 ELECTRON_RUN_AS_NODE=1，
// 会让 Electron 以纯 Node 模式运行（app 为 undefined）。桌面端必须
// 以正常 GUI 模式运行，这里在加载任何 Electron API 前清除它。
delete process.env.ELECTRON_RUN_AS_NODE;

const { app, BrowserWindow, shell, dialog } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn, execFile } = require('child_process');

const PORT = 8765;
const BASE = 'http://127.0.0.1:' + PORT;

/* ---------- 资源根目录 ---------- */
// 打包后 platform 文件在 resources/app-platform；开发态就是仓库根（desktop/..）
function platformRoot() {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, 'app-platform');
  }
  return path.resolve(__dirname, '..');
}

const HEALTH_TIMEOUT = parseInt(process.env.DSH_HEALTH_TIMEOUT || '30000', 10);

/* ---------- 工具 ---------- */
function healthCheck(timeout = 3000) {
  return new Promise((resolve) => {
    const req = http.get(BASE + '/api/health', { timeout }, (res) => {
      let body = '';
      res.on('data', (c) => { body += c; });
      res.on('end', () => {
        try {
          const d = JSON.parse(body);
          resolve(!!(d && d.ok));
        } catch (e) { resolve(false); }
      });
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

function waitForHealth(timeoutMs) {
  const start = Date.now();
  return new Promise((resolve) => {
    const tick = async () => {
      const ok = await healthCheck(2500);
      if (ok) return resolve(true);
      if (Date.now() - start > timeoutMs) return resolve(false);
      setTimeout(tick, 600);
    };
    tick();
  });
}

let startedByUs = false;
let proxyProc = null;

function spawnProxy(root) {
  return new Promise((resolve) => {
    const ps1 = path.join(root, '_proxy_server.ps1');
    // 从环境变量定位 PowerShell（Windows 恒有 SystemRoot；没有则用相对路径交给 spawn 的 PATH 解析）
    const sysRoot = process.env.SystemRoot || process.env.windir || '';
    const ps = sysRoot
      ? path.join(sysRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
      : 'powershell.exe';
    const args = [
      '-NoProfile', '-ExecutionPolicy', 'Bypass',
      '-File', ps1, '-Port', String(PORT),
    ];
    const child = spawn(ps, args, {
      cwd: root,
      windowsHide: true,
      stdio: 'ignore',
      detached: false,
    });
    child.on('error', (err) => {
      resolve({ ok: false, reason: '启动代理失败: ' + err.message });
    });
    child.on('exit', () => { proxyProc = null; });
    proxyProc = child;
    startedByUs = true;
    resolve({ ok: true });
  });
}

async function ensureProxy() {
  // 1) 已有服务？
  if (await healthCheck(2000)) return { ok: true, reused: true };
  // 2) 没有 → 启动自带脚本
  const root = platformRoot();
  await spawnProxy(root);
  const up = await waitForHealth(HEALTH_TIMEOUT);
  if (!up) {
    return {
      ok: false,
      reason: '本地服务启动失败（' + HEALTH_TIMEOUT / 1000 + '秒内未就绪）。\n请尝试：关闭杀毒软件后重试，或手动双击「启动数据分析平台.bat」验证端口 8765 可用。',
    };
  }
  return { ok: true, reused: false };
}

function stopProxyIfOurs() {
  if (startedByUs && proxyProc) {
    try {
      // 优雅结束：向 child 发 Ctrl-C 不现实，直接 Stop-Process 该 PID 树
      execFile('taskkill.exe', ['/PID', String(proxyProc.pid), '/T', '/F'], { windowsHide: true }, () => {});
    } catch (e) {}
    proxyProc = null;
  }
}

/* ---------- 窗口 ---------- */
function createWindow() {
  const win = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 720,
    title: '数据分析平台',
    backgroundColor: '#0f1115',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.setMenuBarVisibility(false);
  win.loadURL(BASE + '/');
  // 外链（帖子链接「打开原帖」）用系统浏览器，不在应用内打开
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, url) => {
    // 只允许在本机 8765 内导航
    if (!url.startsWith(BASE + '/')) {
      e.preventDefault();
      if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    }
  });
  return win;
}

/* ---------- 应用生命周期 ---------- */
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const w = BrowserWindow.getAllWindows()[0];
    if (w) { if (w.isMinimized()) w.restore(); w.focus(); }
  });

  app.whenReady().then(async () => {
    const st = await ensureProxy();
    if (!st.ok) {
      dialog.showErrorBox('数据分析平台', st.reason || '本地服务启动失败');
      app.quit();
      return;
    }
    createWindow();
  });

  app.on('window-all-closed', () => {
    stopProxyIfOurs();
    app.quit();
  });

  app.on('before-quit', () => stopProxyIfOurs());
  app.on('will-quit', () => stopProxyIfOurs());
}

/* ---------- 冒烟测试：DSH_SMOKE=1 用于 CI/人工快速验证（避免未知 CLI flag 传给 Chromium） ---------- */
function smokeDiag(msg) {
  try {
    const p = path.join(require('os').tmpdir(), 'dsh_desktop_smoke.log');
    fs.appendFileSync(p, new Date().toISOString() + ' ' + msg + '\n');
  } catch (e) {}
}
if (process.env.DSH_SMOKE === '1') {
  (async () => {
    try {
      smokeDiag('start root=' + platformRoot());
      const st = await ensureProxy();
      smokeDiag('ensureProxy ok=' + st.ok + ' reused=' + !!st.reused + ' reason=' + (st.reason || ''));
      const out = { ok: st.ok, reused: !!st.reused, base: BASE, root: platformRoot() };
      console.log('SMOKE ' + JSON.stringify(out));
      smokeDiag('SMOKE ' + JSON.stringify(out));
      process.exit(st.ok ? 0 : 1);
    } catch (e) {
      smokeDiag('ERROR ' + String(e && e.message || e));
      console.log('SMOKE ' + JSON.stringify({ ok: false, error: String(e && e.message || e) }));
      process.exit(1);
    }
  })();
  return;
}