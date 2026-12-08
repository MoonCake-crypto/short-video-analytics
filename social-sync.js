/**
 * ============================================================
 *  抖音 / 小红书 帖子数据抓取脚本  ·  数据分析平台 v2.6.3-fix
 * ============================================================
 *
 *  用途：你在平台「调研工作台 → 录入样本 → ⚡ 自动抓取填表」得到配对码后，
 *        在已经登录的 抖音 / 小红书 帖子页面运行本脚本，
 *        由浏览器自己发请求（自动带登录 Cookie），抓取当前帖子的真实数据
 *        （标题 / 作者 / 粉丝数 / 点赞 / 收藏 / 评论 / 发布时间 / 简介），
 *        推送回本地 8765 端口，平台自动填入样本表单。
 *
 *  ---- v2.6.3-fix 相对 v2.6.2 的改动（只改「读什么、怎么读」，接口不变）----
 *  1. 标题/互动数据支持多来源、多候选：__INITIAL_STATE__ 的 6 个已知容器
 *     + DOM 的 8 组备选选择器 + og:meta + document.title，全部兜底。
 *  2. 等页面注水：小红书详情页是 SPA，__INITIAL_STATE__.note.noteDetailMap
 *     首屏是空的 {}，要等前端拉到 /api/sns/web/v1/feed 才填。旧版粘上就跑，
 *     必然读到空标题。新版轮询 8 秒（默认），拿到就立刻返回。
 *  3. 按 URL 里的 noteId 精确取条目，不再 Object.keys(map)[0]（会取到推荐流里
 *     别的笔记，标题张冠李戴）。
 *  4. 标题读不到时不再笼统说「请在详情页运行」，而是打印逐项诊断，
 *     并区分「列表页 / 选择器失配 / 未注水 / 未登录」。
 *  5. 互动数把 "1.2万" / "3,456" / "2.1k" 归一成纯数字（平台输入框是 number）。
 *  6. 推送失败时区分：服务未启动 / CORS 或本地网络权限被拦 / 配对码失效 /
 *     服务端版本过旧（没有 /api/social/import）。手动 JSON 兜底保留。
 *
 *  接口约定完全不变：
 *    POST http://127.0.0.1:8765/api/social/import
 *    headers: { 'Content-Type': 'application/json', 'X-Pair-Code': <6位> }
 *    body:    { platform:'xhs'|'dy', title, author, followers, likes, saves,
 *               comments, pubDate, desc, url }
 *
 *  使用方法：
 *    1. 平台「调研工作台 → 录入样本」粘贴帖子链接 → 点「⚡ 自动抓取填表」，
 *       按提示得到 6 位配对码与本脚本内容。
 *    2. 在新标签页打开那条帖子的链接（确保已登录、页面能正常显示帖子）。
 *    3. 按 F12 → Console（控制台）→ 粘贴脚本，把 PAIR_CODE 改成配对码，回车。
 *    4. 等它提示「✓ 已推送」，回到平台页面点「④ 我已经跑完脚本，拉取数据」。
 *
 *  说明：
 *    - 只读取当前帖子页面的公开信息，不发送任何凭据到外部
 *    - 数据直接发到你本机的 localhost:8765，全程不出网
 *    - 配对码 10 分钟内有效，用完即失效
 */

// ================= 配置 =================
// ↓↓↓ 把这里改成平台显示给你的 6 位配对码 ↓↓↓
const PAIR_CODE = '请改成你的6位配对码';
// ↑↑↑ -----------------------------------------------------

const LOCAL_API = 'http://127.0.0.1:8765';

(async function () {
  'use strict';

  const LOG_PREFIX = '%c[社交抓取]';
  const LOG_STYLE = 'color:#fe2c55;font-weight:bold';
  const log = (...a) => console.log(LOG_PREFIX, LOG_STYLE, ...a);

  /* 调试/自测可覆盖：window.__SOCIAL_SYNC_WAIT_MS__ / __SOCIAL_SYNC_POLL_MS__ */
  const WAIT_MS = Number(window.__SOCIAL_SYNC_WAIT_MS__ || 8000);
  const POLL_MS = Number(window.__SOCIAL_SYNC_POLL_MS__ || 400);

  if (!/^\d{6}$/.test(String(PAIR_CODE))) {
    console.error('[社交抓取] 配对码格式不对，应为 6 位数字。请到平台页面点「⚡ 自动抓取填表」重新获取。');
    return;
  }

  /* ---------------- 通用小工具 ---------------- */
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const txt = (el) => (el && typeof el.textContent === 'string' ? el.textContent.trim() : '');
  const attr = (el, name) => (el && el.getAttribute ? (el.getAttribute(name) || '') : '');
  const oneLine = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();

  /** 依次尝试多个选择器，返回第一个非空文本 */
  function firstText(selectors) {
    for (let i = 0; i < selectors.length; i++) {
      let el = null;
      try { el = document.querySelector(selectors[i]); } catch (e) { el = null; }
      const t = oneLine(txt(el));
      if (t) return t;
    }
    return '';
  }

  /** 依次尝试多个选择器，返回第一个能解析出数字的计数 */
  function firstCount(selectors) {
    for (let i = 0; i < selectors.length; i++) {
      let el = null;
      try { el = document.querySelector(selectors[i]); } catch (e) { el = null; }
      const n = parseCount(txt(el));
      if (n !== '') return n;
    }
    return '';
  }

  /**
   * "1.2万" / "3,456" / "2.1k" / "1.1w" / "赞" / "" → 纯数字字符串（读不出返回 ''）
   * 平台表单是 <input type="number">，"1.2万" 进去会被当非法值清空。
   */
  function parseCount(raw) {
    const s = oneLine(raw).replace(/,/g, '').replace(/\s+/g, '');
    if (!s) return '';
    const m = s.match(/([0-9]+(?:\.[0-9]+)?)\s*([万亿wWkK])?/);
    if (!m) return '';
    let n = parseFloat(m[1]);
    if (!isFinite(n)) return '';
    const unit = (m[2] || '').toLowerCase();
    if (unit === '万' || unit === 'w') n *= 10000;
    else if (unit === '亿') n *= 100000000;
    else if (unit === 'k') n *= 1000;
    return String(Math.round(n));
  }

  /** 秒/毫秒时间戳 → 2026-12-02；非法返回 '' */
  function toDateStr(ts) {
    let n = Number(ts);
    if (!isFinite(n) || n <= 0) return '';
    if (n < 1e12) n *= 1000;            // 10 位秒级 → 毫秒
    const d = new Date(n);
    if (isNaN(d.getTime())) return '';
    const p = (x) => String(x).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
  }

  /** 从 document.title / og:meta 里剥出干净标题 */
  function cleanDocTitle(raw) {
    let s = oneLine(raw);
    if (!s) return '';
    s = s.replace(/\s*[-–|｜]\s*小红书.*$/i, '')
         .replace(/^小红书\s*[-–|｜]\s*/i, '')
         .replace(/\s*[-–|｜]\s*抖音.*$/i, '')
         .replace(/\s*[-–|｜]\s*Douyin.*$/i, '');
    s = oneLine(s);
    /* 站点通用标语不是标题 */
    if (/^(小红书|抖音|RED|Douyin)(\s*[-–|｜].*)?$/i.test(s)) return '';
    if (/你的生活指南|你访问的页面不见了|小红书\s*-?\s*$/.test(s)) return '';
    return s;
  }

  function metaContent(names) {
    for (let i = 0; i < names.length; i++) {
      let el = null;
      try { el = document.querySelector(names[i]); } catch (e) { el = null; }
      const c = oneLine(attr(el, 'content'));
      if (c) return c;
    }
    return '';
  }

  /* ---------------- 0. 判断所在平台 ---------------- */
  let platform = '';
  const host = window.location.hostname;
  if (/(^|\.)(xiaohongshu\.com|rednote\.com|xhslink\.com)$/.test(host)) platform = 'xhs';
  else if (/(^|\.)(douyin\.com|iesdouyin\.com)$/.test(host)) platform = 'dy';
  if (!platform) {
    console.error('[社交抓取] 请在 小红书(xiaohongshu.com) 或 抖音(douyin.com) 的帖子页面运行本脚本。（当前域名：' + host + '）');
    return;
  }
  const platName = platform === 'xhs' ? '小红书' : '抖音';
  log('已识别平台：' + platName);

  /* ============================================================
     v2.10 硬闸门：抖音的 user/self 是「我自己的主页」
     ------------------------------------------------------------
     实测事故：用户在 user/self 上跑脚本，脚本读到页面顶部自己的
     粉丝数 109、自己主页标题「惊鸿游猪的抖音」，然后推送成功、
     静默写进台账 —— 用户看到 7/7 但数据全是自己的。
     这种情况**必须在抓取前就中止**，不能"尽力抓"。
     ============================================================ */
  if (platform === 'dy') {
    const idChk = dyIdentity();
    if (idChk.isSelf) {
      console.error('[社交抓取] 链接指向你自己账号的主页（/user/self），抓到的会是「你自己」的数据，已中止。');
      console.log('%c请换成目标博主的「视频链接」再跑：', 'color:#a08038;font-weight:bold');
      console.log('  · 详情页形式：https://www.douyin.com/video/<视频ID>');
      console.log('  · 弹层形式：在目标博主视频上点开播放，地址栏带 ?modal_id=<视频ID>');
      console.log('  获取方式：打开目标视频 → 复制地址栏，或点「分享 → 复制链接」。');
      console.log('提示：如果只是想看自己的数据，请用平台的「账号管理」，不要走样本抓取。');
      return;
    }
    if (!idChk.awemeId) {
      console.error('[社交抓取] 当前页面地址里没有视频 ID（既不是 /video/<id> 也没有 ?modal_id=<id>），无法确定要抓哪条视频，已中止。');
      console.log('当前地址：' + String(location.href).slice(0, 160));
      console.log('请直接打开目标视频页面（详情页或弹层）后再运行脚本。');
      return;
    }
  }

  /* ============================================================
   *  小红书
   * ============================================================ */

  /** 从 URL 取笔记 id（/explore/<24hex>、/discovery/item/<24hex>、?noteId=<24hex>） */
  function xhsNoteId() {
    const href = String(location.href || '');
    const m = href.match(/\/(?:explore|discovery\/item|note|user\/profile\/[^/?#]+)\/([0-9a-fA-F]{24})/)
           || href.match(/[?&](?:noteId|note_id)=([0-9a-fA-F]{24})/);
    return m ? m[1].toLowerCase() : '';
  }

  /** 把 Map / 普通对象 / 数组统一成 {key: value} 迭代器 */
  function entriesOf(container) {
    if (!container) return [];
    if (typeof container.entries === 'function' && typeof container.get === 'function') {
      try { return Array.from(container.entries()); } catch (e) { return []; }
    }
    if (Array.isArray(container)) return container.map((v, i) => [String(i), v]);
    if (typeof container === 'object') return Object.keys(container).map((k) => [k, container[k]]);
    return [];
  }

  /** 已知的 noteDetailMap 容器（不同版本挂在不同位置，全部试一遍） */
  function xhsDetailMaps(st) {
    const out = [];
    const add = (m) => { if (entriesOf(m).length) out.push(m); };
    try {
      add(st.note && st.note.noteDetailMap);
      add(st.noteDetailMap);
      add(st.AiNoteDetailStore && st.AiNoteDetailStore.noteDetailMap);   // 2026-10 新增的 AI 详情 store
      add(st.noteData && st.noteData.data && st.noteData.data.noteDetailMap);
      add(st.detail && st.detail.noteDetailMap);
      add(st.noteDetail && st.noteDetail.noteDetailMap);
    } catch (e) { /* 忽略单点异常，继续兜底 */ }
    return out;
  }

  /** entry 可能是 {note:…} / {noteCard:…} / 直接就是 note，统一取到 note 对象 */
  function unwrapNote(entry) {
    if (!entry || typeof entry !== 'object') return null;
    let n = entry.note || entry.noteCard || entry;
    if (n && !n.title && !n.desc && n.noteCard) n = n.noteCard;
    if (n && !n.title && !n.desc && n.note) n = n.note;
    return n && typeof n === 'object' ? n : null;
  }

  /** 从 note 对象映射成平台字段（粉丝数另行补取，见 resolveXhsFollowers） */
  function mapXhsNote(n) {
    if (!n) return null;
    const card = n.noteCard || n;
    const ii = n.interactInfo || card.interactInfo || {};
    const user = n.user || card.user || {};
    let title = oneLine(n.title || n.displayTitle || card.title || card.displayTitle || '');
    const desc = String(n.desc || card.desc || '');
    if (!title && desc) title = oneLine(desc.split('\n')[0]).slice(0, 60);   // 无标题图文：用正文首行
    let pubDate = '';
    const ts = (n.timeInfo && (n.timeInfo.timestamp || n.timeInfo.lastUpdateTime))
            || n.time || card.time || '';
    if (ts) pubDate = toDateStr(ts);
    return {
      title,
      author: oneLine(user.nickname || user.nickName || user.name || ''),
      /* 详情页里的 user 对象通常【没有】粉丝数，这里只是碰运气；
         真正的补取在 resolveXhsFollowers()，它在下面统一覆盖。 */
      followers: parseCount(user.fans || user.fansCount || user.followerCount || user.followers || ''),
      likes: parseCount(ii.likedCount != null ? ii.likedCount : ''),
      saves: parseCount(ii.collectedCount != null ? ii.collectedCount : (ii.collected != null ? ii.collected : '')),
      comments: parseCount(ii.commentCount != null ? ii.commentCount : ''),
      pubDate,
      desc: desc.slice(0, 500),
      /* 内部用，推送前会删掉 */
      __userId: oneLine(user.userId || user.user_id || user.id || ''),
    };
  }

  /* ============================================================
   *  粉丝数补取（详情页不含粉丝数，必须去作者主页 / 用户接口）
   * ============================================================
   * 为什么单独做：小红书笔记详情页的数据结构里，note.user 只有
   * nickname / userId / avatar，**没有粉丝数**。粉丝数只在作者主页
   * （userPageData.interactions 里那条「粉丝」）和 /api/sns/web/v1/user/otherinfo
   * 的返回里。所以旧脚本 followers 永远是空 —— 平台判定「粉丝上限」这条
   * 硬门槛从来没有生效过（researchJudge 里 followers===null 就跳过判定）。
   *
   * 三级兜底，任一命中即返回纯数字字符串（"1.2万" → "12000"）：
   *   ① 页面状态里已有的 userPageData（用户曾打开过该作者主页时存在）
   *   ② /api/sns/web/v1/user/otherinfo  （同源，自带登录 Cookie）
   *   ③ 直接抓 /user/profile/<id> 的 SSR HTML 里的 __INITIAL_STATE__
   * 全部同源请求，不跨域、不出网。
   */

  /** 从任意「interactions 数组」里挑出粉丝数（label 含「粉丝」） */
  function pickFansFromInteractions(list) {
    if (!Array.isArray(list)) return '';
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      if (!it) continue;
      const name = oneLine(it.name || it.type || it.title || '');
      const type = oneLine(it.type || '');
      if (/粉丝|fans/i.test(name) || type === 'fans') {
        const n = parseCount(it.count != null ? it.count : it.value);
        if (n !== '') return n;
      }
    }
    return '';
  }

  /** 从 userPageData 结构里取粉丝数（含 basicInfo / interactions 两种形态） */
  function pickFansFromUserPageData(upd) {
    if (!upd || typeof upd !== 'object') return '';
    const direct = parseCount(upd.fans || upd.fansCount || upd.followerCount || '');
    if (direct !== '') return direct;
    let hit = pickFansFromInteractions(upd.interactions);
    if (hit !== '') return hit;
    const bi = upd.basicInfo || {};
    hit = parseCount(bi.fans || bi.fansCount || bi.followerCount || '');
    if (hit !== '') return hit;
    /* 老结构：userPageData 被拆成 { interactions: [ {count}, ... ] }，上面已覆盖 */
    return '';
  }

  /** ① 页面状态 */
  function xhsFollowersFromState(userId) {
    try {
      const st = window.__INITIAL_STATE__;
      if (!st) return '';
      const upd = st.user && st.user.userPageData;
      let got = pickFansFromUserPageData(upd);
      if (got !== '') return got;
      /* 有些版本把主页数据挂在 user.userInfo 下 */
      got = pickFansFromUserPageData(st.user && st.user.userInfo);
      if (got !== '') return got;
      /* 详情页 note.user 上偶尔带 fans */
      got = parseCount((st.user && st.user.fans) || '');
      return got;
    } catch (e) { return ''; }
  }

  /** 带超时的同源 fetch（失败返回 null，绝不抛） */
  async function safeSameOriginFetch(url, asJson, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs || 4000);
    try {
      const r = await fetch(url, {
        credentials: 'include',
        cache: 'no-store',
        signal: ctrl.signal,
        headers: asJson ? { 'Accept': 'application/json' } : {},
      });
      if (!r.ok) return null;
      return asJson ? await r.json() : await r.text();
    } catch (e) {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  /** ② 用户接口 */
  async function xhsFollowersFromApi(userId) {
    if (!userId) return '';
    const urls = [
      '/api/sns/web/v1/user/otherinfo?target_user_id=' + encodeURIComponent(userId),
      '/api/sns/web/v1/user/otherinfo?target_user_id=' + encodeURIComponent(userId) + '&xsec_source=pc_search',
    ];
    for (let i = 0; i < urls.length; i++) {
      const d = await safeSameOriginFetch(urls[i], true, 4000);
      if (!d) continue;
      const data = d.data || d;
      let got = pickFansFromUserPageData(data);
      if (got !== '') return got;
      got = pickFansFromInteractions(data.interactions || (data.user && data.user.interactions));
      if (got !== '') return got;
    }
    return '';
  }

  /** ③ 作者主页 SSR HTML（把 __INITIAL_STATE__ 抠出来解析） */
  async function xhsFollowersFromProfileHtml(userId) {
    if (!userId) return '';
    const html = await safeSameOriginFetch('/user/profile/' + encodeURIComponent(userId), false, 6000);
    if (!html || typeof html !== 'string') return '';
    const i = html.indexOf('__INITIAL_STATE__=');
    if (i < 0) return '';
    let raw = html.slice(i + '__INITIAL_STATE__='.length);
    const end = raw.indexOf('</script>');
    if (end > 0) raw = raw.slice(0, end);
    raw = raw.trim().replace(/;$/, '');
    /* 小红书的状态是 JS 字面量：undefined / new Map() / new Set() 都不是合法 JSON。
       这些只出现在字符串外的结构位，直接替换成 null / {} 即可（正文里的同名字符串
       在引号内，这里是粗暴版但足以取数字字段）。 */
    raw = raw.replace(/\bundefined\b/g, 'null')
             .replace(/new Map\(\s*\)/g, '{}')
             .replace(/new Map\((\[[^\]]*\])\)/g, '$1')
             .replace(/new Set\(\s*\)/g, '[]')
             .replace(/new Set\((\[[^\]]*\])\)/g, '$1');
    let st = null;
    try { st = JSON.parse(raw); } catch (e) { st = null; }
    if (!st) return '';
    let got = pickFansFromUserPageData(st.user && st.user.userPageData);
    if (got !== '') return got;
    got = pickFansFromUserPageData(st.user && st.user.userInfo);
    return got;
  }

  /** ④ DOM 兜底：详情页作者区偶尔显示粉丝（新版才有） */
  function xhsFollowersFromDom() {
    const texts = [
      '.author-container .info .fans',
      '.author-wrapper .fans',
      '[class*="author"] [class*="fans"]',
      '[class*="fans-count"]',
      '[class*="follower"] .count',
    ];
    for (let i = 0; i < texts.length; i++) {
      let el = null;
      try { el = document.querySelector(texts[i]); } catch (e) { el = null; }
      const n = parseCount(txt(el));
      if (n !== '') return n;
    }
    /* 再退一步：作者整块文字里找「N 粉丝」 */
    let block = null;
    try { block = document.querySelector('.author-container, .author-wrapper, [class*="author-container"]'); } catch (e) { block = null; }
    const s = oneLine(txt(block));
    if (s) {
      const m = s.match(/([0-9][0-9.,]*\s*[万亿wWkK]?)\s*粉丝/);
      if (m) return parseCount(m[1]);
    }
    return '';
  }

  /** 统一入口：按 ④①②③ 的顺序找，找到就缓存（同一次运行只查一次） */
  let _followersCache = '';
  let _followersTried = false;
  async function resolveXhsFollowers(userId) {
    if (_followersTried && _followersCache !== '') return _followersCache;
    _followersTried = true;

    let got = xhsFollowersFromDom();
    if (got !== '') { _followersCache = got; return got; }
    got = xhsFollowersFromState(userId);
    if (got !== '') { _followersCache = got; return got; }
    got = await xhsFollowersFromApi(userId);
    if (got !== '') { _followersCache = got; return got; }
    got = await xhsFollowersFromProfileHtml(userId);
    if (got !== '') { _followersCache = got; return got; }
    return '';
  }

  /* 小红书详情页 DOM 选择器（当前版 + 历史版 + 通用兜底，按顺序尝试） */
  const XHS_SEL = {
    title: [
      '#detail-title',
      '.note-content .title',
      '.note-scroller .title',
      '[class*="detail-title"]',
      '.note-detail-mask .title',
      '.note-container .title',
      '[class*="note-detail"] h1',
      'h1',
    ],
    desc: [
      '#detail-desc',
      '.note-content .note-text',
      '.note-scroller .note-text',
      '.note-text',
      '[class*="detail-desc"]',
      '.desc',
    ],
    author: [
      '.author-container .info .username',
      '.author-wrapper .username',
      '.author-container .username',
      '.note-content .username',
      '.username',
      '.user-name',
      '[class*="author"] a[href*="/user/profile/"]',
    ],
    like: [
      '.interact-container .like-wrapper .count',
      '.engage-bar .like-wrapper .count',
      '.like-wrapper .count',
      '[class*="like-wrapper"] .count',
    ],
    collect: [
      '.interact-container .collect-wrapper .count',
      '.engage-bar .collect-wrapper .count',
      '.collect-wrapper .count',
      '[class*="collect-wrapper"] .count',
    ],
    comment: [
      '.interact-container .chat-wrapper .count',
      '.engage-bar .chat-wrapper .count',
      '.chat-wrapper .count',
      '[class*="chat-wrapper"] .count',
      '[class*="comment-wrapper"] .count',
    ],
    date: ['.note-content .date', '.bottom-container .date', '.date'],
  };

  function xhsDom() {
    const title = firstText(XHS_SEL.title)
      || metaContent(['meta[property="og:title"]', 'meta[name="og:title"]', 'meta[name="title"]'])
      || cleanDocTitle(document.title);
    const desc = firstText(XHS_SEL.desc)
      || metaContent(['meta[property="og:description"]', 'meta[name="description"]', 'meta[name="og:description"]']);
    return {
      title: oneLine(title),
      author: firstText(XHS_SEL.author),
      followers: '',
      likes: firstCount(XHS_SEL.like),
      saves: firstCount(XHS_SEL.collect),
      comments: firstCount(XHS_SEL.comment),
      pubDate: (function () { const d = firstText(XHS_SEL.date); const m = d.match(/\d{4}-\d{2}-\d{2}/); return m ? m[0] : ''; })(),
      desc: desc.slice(0, 500),
    };
  }

  async function scrapeXhs() {
    const wantId = xhsNoteId();
    let picked = null;
    let pickedUserId = '';
    /* 1) __INITIAL_STATE__：按 URL 的 noteId 精确取，取不到再按「有内容的条目」取 */
    const st = window.__INITIAL_STATE__;
    if (st && typeof st === 'object') {
      const maps = xhsDetailMaps(st);
      for (let i = 0; i < maps.length && !picked; i++) {
        const entries = entriesOf(maps[i]);
        if (wantId) {
          for (let k = 0; k < entries.length; k++) {
            const key = String(entries[k][0] || '').toLowerCase();
            if (key === wantId) { picked = unwrapNote(entries[k][1]); break; }
          }
        }
        if (!picked) {
          /* 没有 id 命中：退而求其次，取第一条真的有标题/正文的 */
          for (let k = entries.length - 1; k >= 0; k--) {
            const cand = unwrapNote(entries[k][1]);
            if (cand && (cand.title || cand.desc)) { picked = cand; break; }
          }
        }
      }
      /* 2) 老结构兜底：st.note / v2NoteData / detail 直接就是笔记对象 */
      if (!picked) picked = unwrapNote(st.note) || unwrapNote(st.v2NoteData) || unwrapNote(st.detail);
    }

    const mapped = mapXhsNote(picked);
    if (mapped && mapped.title) {
      pickedUserId = mapped.__userId || '';
      delete mapped.__userId;
      /* 粉丝数：详情页几乎从不带，必须补取。这里 await 一次即可 ——
         结果会缓存，多轮轮询不会重复请求。 */
      if (!mapped.followers) {
        const f = await resolveXhsFollowers(pickedUserId);
        if (f !== '') mapped.followers = f;
      }
      return mapped;
    }

    /* 3) DOM 兜底（标题可能来自 #detail-title，此时 note 对象仍可能拿到 userId） */
    const dom = xhsDom();
    if (!dom.followers) {
      const uid = pickedUserId || oneLine(
        (function () {
          try {
            const a = document.querySelector('.author-container a[href*="/user/profile/"], [class*="author"] a[href*="/user/profile/"]');
            const m = a && (a.getAttribute('href') || '').match(/\/user\/profile\/([0-9a-fA-F]{24})/);
            return m ? m[1] : '';
          } catch (e) { return ''; }
        })()
      );
      const f = await resolveXhsFollowers(uid);
      if (f !== '') dom.followers = f;
    }
    return dom;
  }

  /* ============================================================
   *  抖音（保持 v2.6.2 行为，仅补选择器兜底）
   * ============================================================ */
  /* ============================================================
   *  抖音
   * ============================================================ */
  /* v2.6.6：抖音网页版已移除 _ROUTER_DATA（实测 undefined），
     唯一能拿全字段的路径没了。这里补齐三条：
       ① 多源读取（_ROUTER_DATA / __INITIAL_STATE__ / _SSR_DATA / RENDER_DATA）
       ② DOM 全字段兜底（原来 followers/saves/comments/pubDate 写死空串）
       ③ 粉丝数三级补取（详情页没有粉丝数，和 922 行小红书同一个道理）
   ============================================================ */

  /** 从 URL 取抖音视频 id（/video/<id>、?modal_id=<id>、/share/video/<id>） */
  function dyVideoId() {
    const href = String(location.href || '');
    const m = href.match(/\/(?:video|share\/video|note)\/(\d{8,})/)
           || href.match(/[?&](?:modal_id|vid|aweme_id)=(\d{8,})/);
    return m ? m[1] : '';
  }

  /* ============================================================
   *  跨布局容器定位（v2.8）
   * ------------------------------------------------------------
   * 实测抖音有两种播放布局，锚点完全不同：
   *   ① 详情页 /video/<id>：
   *        [data-e2e="detail-video-info"]  ← 标题 + 4 数字 + 发布时间
   *   ② 弹层 / 推荐流（用户主页点开、jingxuan?modal_id=…）：
   *        没有 detail-video-info，只有
   *        [data-e2e="feed-active-video"][class*="video_<awemeId>"]
   *        它的 innerText 形如：
   *          00:00 / 00:36 倍速 智能 清屏 连播 33 抢首评 4 3 听抖音
   *          @趁热拿铁 · 9月27日 vlog：40mins IELTS📝 #…
   *        → 33/4/3 = 赞/评/藏，@xxx = 作者，· 9月27日 = 日期，后面是标题
   *
   * 所以用 **awemeId** 定位容器（class 里带 video_<awemeId>），一条选择器通吃。
   * ============================================================ */

  /* ============================================================
   *  目标身份解析（v2.10）
   * ------------------------------------------------------------
   * 从 URL 判断「你正在抓谁」：
   *   awemeId   —— /video/<id>、?modal_id=<id>
   *   secUid    —— /user/<secUid>
   *   isSelf    —— /user/self（当前登录账号自己的主页）
   *
   * 为什么要显式判 isSelf：实测在 user/self 页面上，
   * `parseDyAuthorCard()` 会读到页面顶部自己的粉丝数（109），
   * 并且 document.title = "惊鸿游猪的抖音" 会被当成帖子标题，
   * 于是把「我自己」的数据当成目标博主推送进台账。
   * 这种情况必须直接中止，而不是"尽力抓"。
   * ============================================================ */
  function dyIdentity() {
    const href = String(location.href || '');
    const id = { awemeId: '', secUid: '', isSelf: false, isUserPage: false, raw: href };

    const aw = href.match(/\/(?:video|note|share\/video)\/(\d{8,})/)
            || href.match(/[?&](?:modal_id|vid|aweme_id)=(\d{8,})/);
    if (aw) id.awemeId = aw[1];

    /* /user/self 或 /user/<自己的数字 uid> —— 都算"自己" */
    if (/\/user\/self(?:[/?#]|$)/.test(href)) {
      id.isSelf = true;
      id.isUserPage = true;
    }
    const us = href.match(/\/user\/([A-Za-z0-9_\-]{6,})/);
    if (us && us[1] !== 'self') {
      id.secUid = us[1];
      id.isUserPage = true;
    }
    return id;
  }

  /** 兼容旧调用点 */
  function dyAwemeId() { return dyIdentity().awemeId; }

  /** 找当前播放的容器：**必须先有 awemeId 才允许定位**
   *  v2.10：以前 awemeId 为空时直接退到 `[data-e2e="feed-active-video"]`，
   *  在 user/self 或推荐流页面上会命中「随便一个正在播的视频」，
   *  把别的卡片的赞/评/藏读进来（截图里 99/4/33 与目标 33/4/3 对不上就是这个）。
   *  现在：没有 awemeId 就返回 null，宁可报错也不抓错对象。 */
  function dyActiveContainer() {
    const aid = dyAwemeId();
    if (!aid) return null;
    try {
      const byId = document.querySelector('[class*="video_' + aid + '"]');
      if (byId) return byId;
    } catch (e) { /* 继续 */ }
    try {
      const byAttr = document.querySelector('[data-e2e-aweme-id="' + aid + '"]');
      if (byAttr) return byAttr;
    } catch (e) { /* 继续 */ }
    /* 详情页布局的容器（也有 awemeId） */
    try {
      const infoBar = document.querySelector('[data-e2e="detail-video-info"]');
      if (infoBar && String(infoBar.getAttribute('data-e2e-aweme-id') || '') === aid) return infoBar;
    } catch (e) { /* 继续 */ }
    return null;
  }

  /* ============================================================
   *  v2.17 互动数：改用语义锚点，杜绝「文本切片猜数字」
   * ------------------------------------------------------------
   * 实测锚点（用户主页+弹层布局）：
   *   点赞 [data-e2e="video-player-digg"]      = 61
   *   评论 [data-e2e="feed-comment-icon"]      = 2   ← 注意不是 video-player-comment
   *   收藏 [data-e2e="video-player-collect"]   = 6
   *   分享 [data-e2e="video-player-share"]     = 2
   *
   * 两个必须处理的坑：
   *   ① 页面滚动后会有多组同名锚点（下一条视频），必须取「视口内 y 最小」那组
   *   ② 弹层容器 rect 覆盖整个视口（x0 y0 w1576 h909），
   *      容器 innerText 里混着作品列表角标(99/61/190…)和下一条视频操作栏(1331/56…)
   *      → 绝不能再靠「容器里所有数字排序取前 4 个」
   * ============================================================ */
  const DY_ENGAGE_ANCHORS = {
    likes:    ['[data-e2e="video-player-digg"]', '[data-e2e="video-player-digg-count"]'],
    comments: ['[data-e2e="feed-comment-icon"]', '[data-e2e="video-player-comment"]', '[data-e2e="comment-count"]'],
    saves:    ['[data-e2e="video-player-collect"]', '[data-e2e="video-player-collect-count"]'],
    shares:   ['[data-e2e="video-player-share"]', '[data-e2e="video-player-share-count"]']
  };

  /** 在一组同名锚点里挑「视口内最靠上」的那个（= 当前正在播放的那条视频） */
  function dyPickTopInViewport(nodes) {
    const vh = window.innerHeight || 900;
    let best = null, bestY = Infinity;
    for (let i = 0; i < nodes.length; i++) {
      const e = nodes[i];
      const r = e.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) continue;      // 隐藏的不算
      if (r.top < -40 || r.top > vh) continue;           // 视口外的不算
      if (r.top < bestY) { bestY = r.top; best = e; }
    }
    return best;
  }

  /** 取锚点文本 → 数字（"2" / "1.2万" / "抢首评" 都要能处理） */
  function dyAnchorCount(el) {
    if (!el) return '';
    /* 优先取元素自身的纯数字子节点，避免把按钮文案算进来 */
    const raw = oneLine(el.innerText || el.textContent || '');
    if (!raw) return '';
    /* 「抢首评」「展开」这类非数字文案 → 返回 ''（交由上层判缺） */
    const m = raw.match(/(\d+(?:\.\d+)?\s*[万亿wWkK]?)/);
    if (!m) return '';
    return parseCount(m[1]);
  }

  /**
   * 用语义锚点取互动数。
   * 返回 { likes, comments, saves, shares, __hit:['digg','comment',...], __source }
   * 没命中的字段返回 ''（**不猜**）。
   */
  function parseDyEngageByAnchors() {
    const out = {};
    const hit = [];
    Object.keys(DY_ENGAGE_ANCHORS).forEach(function (k) {
      const sels = DY_ENGAGE_ANCHORS[k];
      let val = '';
      let usedSel = '';
      for (let i = 0; i < sels.length && val === ''; i++) {
        let nodes = [];
        try { nodes = Array.from(document.querySelectorAll(sels[i])); } catch (e) { nodes = []; }
        if (!nodes.length) continue;
        const el = dyPickTopInViewport(nodes);
        if (!el) continue;
        const n = dyAnchorCount(el);
        if (n !== '') { val = n; usedSel = sels[i]; }
      }
      if (val !== '') {
        out[k] = val;
        hit.push(k + '(' + usedSel.replace(/\[data-e2e="|"\]/g, '') + ')');
      }
    });
    out.__hit = hit;
    out.__source = hit.length ? 'anchors:' + hit.length + '/4' : '';
    return out;
  }

  /** 弹层布局解析：作者/日期/标题走文本，互动数走锚点 */


  function parseDyFeedActive() {
    const box = dyActiveContainer();
    if (!box) return null;

    const out = { __source: 'feed-active-video' };
    const aid = dyAwemeId();
    if (aid) out.__awemeId = aid;

    /* 用「可见文本」而不是 innerText —— 弹层里有大量隐藏菜单项
       （播放/倍速/清屏/截图…），innerText 会把它们混进来。
       这里取所有「有尺寸」的叶子文本，再拼成一行。 */
    let visible = '';
    try {
      const parts = [];
      const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT, null);
      let n;
      let guard = 0;
      while ((n = w.nextNode()) && guard++ < 8000) {
        const t = oneLine(n.nodeValue || '');
        if (!t) continue;
        const el = n.parentElement;
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;   // 跳过隐藏菜单
        parts.push(t);
      }
      visible = parts.join(' ');
    } catch (e) { visible = ''; }
    if (!visible) visible = oneLine(box.innerText || box.textContent || '');

    /* ---- 作者 + 日期 + 标题：锚定「@昵称 · 时间」 ---- */
    /* 实测例子：`… 听抖音 @趁热拿铁 · 9月27日 vlog：40mins IELTS📝 #…` */
    /* v2.14：日期要覆盖 4 种真实写法
         · 2024年5月17日   ← 实测弹层就是这种（之前漏了，导致整条解析失败）
         · 2024-05-17
         · 5月17日
         · 3天前 / 2小时前 / 昨天 / 前天 */
    const headM = visible.match(
      /@([^\s·@]{1,30})\s*[·]\s*((?:\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)|(?:\d{4}-\d{1,2}-\d{1,2})|(?:\d{1,2}\s*月\s*\d{1,2}\s*日)|(?:\d+\s*(?:天|小时|分钟|周)前)|昨天|前天)/);
    if (headM) {
      out.author = oneLine(headM[1]);
      const ds = dyParseDate(headM[2]);
      if (ds) {
        if (ds.date) out.pubDate = ds.date;
        out.pubRaw = ds.raw;
        if (ds.relative) out.pubRelative = true;
      }
      /* 标题 = 日期之后的所有内容（去掉尾部噪音） */
      const after = visible.slice(visible.indexOf(headM[0]) + headM[0].length);
      out.title = oneLine(after).replace(/\s*(消息|抢首评|听抖音|展开|收起)$/g, '').slice(0, 300);
    }

    /* ---- v2.17 互动数：**只用语义锚点**，不再从容器文本里猜 ---- */
    /* 为什么删掉旧的文本切片：
       实测容器 rect = x:0 y:0 w:1576 h:909（覆盖整个视口），容器 innerText 里混入
         · 右侧作品列表角标：6 / 61 / 190 / 75 / **99** / 61 / 57 / 144 / 154
         · 下一条视频操作栏：1331 / 56 / 295 / 48
       旧逻辑「连播…听抖音 切片 + 取前 4 个数字」拿到的序列是 [99, 61, 2, 6]，
       于是 likes=99、comments=61、saves=2 —— 正是截图里那组错值。
       正确值是 61 / 2 / 6 / 2，来自 4 个语义锚点。 */
    const eng = parseDyEngageByAnchors();
    if (eng.likes !== undefined)    out.likes = eng.likes;
    if (eng.comments !== undefined) out.comments = eng.comments;
    if (eng.saves !== undefined)    out.saves = eng.saves;
    if (eng.shares !== undefined)   out.shares = eng.shares;
    out.__engHit = eng.__hit || [];
    if (eng.__source) out.__source = eng.__source;

    /* ---- 兜底：如果连作者都没匹配到，退到「单个 @ 开头短文本」 ---- */
    if (!out.author) {
      const atM = visible.match(/@([^\s·@]{1,30})/);
      if (atM) out.author = oneLine(atM[1]);
    }

    /* ---- 取 secUid：弹层容器里的作者链接 → 用于补粉丝数 ---- */
    try {
      const links = box.querySelectorAll('a[href*="/user/"]');
      for (let i = 0; i < links.length; i++) {
        const href = links[i].getAttribute('href') || '';
        const m = href.match(/\/user\/([A-Za-z0-9_\-]{10,})/);
        if (m && m[1] !== 'self') { out.__secUid = m[1]; break; }
      }
    } catch (e) { /* 忽略 */ }
    /* ---- 兜底：标题若为空，用 document.title 去掉后缀 ---- */
    if (!out.title) {
      const dt = oneLine(cleanDocTitle(document.title) || '');
      /* 用户主页时 document.title 是「某某的抖音」，不能当标题 */
      if (dt && !/^\S+的抖音$/.test(dt)) out.title = dt;
    }
    return out;
  }

  /** 归一化视频链接：把 modal_id 形式改成 /video/<id>，避免同帖两条记录 */
  function dyCanonicalUrl() {
    const id = dyVideoId();
    const href = String(location.href || '');
    if (!id) return href;
    return 'https://www.douyin.com/video/' + id;
  }

  /** 把抖音的 aweme 结构映射成平台字段（_ROUTER_DATA / SSR 都长这样） */
  function mapDyAweme(v) {
    if (!v || typeof v !== 'object') return null;
    const stats = v.statistics || v.stats || {};
    const aut = v.author || {};
    const desc = String(v.desc || v.title || '');
    /* 发布时间：create_time 是秒级 */
    let pubDate = '';
    const ct = v.create_time != null ? v.create_time
             : (v.createTime != null ? v.createTime
             : (v.publish_time != null ? v.publish_time : ''));
    if (ct) pubDate = toDateStr(ct);
    return {
      title: oneLine(desc).slice(0, 200) || '（无文案）',
      author: oneLine(aut.nickname || aut.name || ''),
      /* 作者对象里通常有 follower_count（_ROUTER_DATA 时代就靠它） */
      followers: parseCount(
        aut.follower_count != null ? aut.follower_count
        : (aut.fans_count != null ? aut.fans_count
        : (aut.followerCount != null ? aut.followerCount : ''))
      ),
      likes: parseCount(stats.digg_count != null ? stats.digg_count : (stats.diggCount != null ? stats.diggCount : '')),
      saves: parseCount(stats.collect_count != null ? stats.collect_count : (stats.collectCount != null ? stats.collectCount : '')),
      comments: parseCount(stats.comment_count != null ? stats.comment_count : (stats.commentCount != null ? stats.commentCount : '')),
      shares: parseCount(stats.share_count != null ? stats.share_count : (stats.shareCount != null ? stats.shareCount : '')),
      pubDate,
      desc: desc.slice(0, 500),
      __secUid: oneLine(aut.sec_uid || aut.secUid || ''),
      __uid: oneLine(aut.uid || aut.user_id || ''),
      __cover: (function () {
        try {
          const c = v.video && v.video.cover;
          const u = (c && (c.url_list || c.urlList) || [])[0];
          return u ? String(u) : '';
        } catch (e) { return ''; }
      })(),
    };
  }

  /** 递归在任意对象里找「像 aweme 的节点」（有 statistics 或 author.nickname + desc） */
  function findAwemeDeep(root, depth) {
    if (!root || typeof root !== 'object' || (depth || 0) > 6) return null;
    const looksLikeAweme = (o) => o && typeof o === 'object' && (o.statistics || o.stats) && (o.author || o.desc != null);
    if (Array.isArray(root)) {
      for (let i = 0; i < Math.min(root.length, 5); i++) {
        const r = findAwemeDeep(root[i], (depth || 0) + 1);
        if (r) return r;
      }
      return null;
    }
    if (looksLikeAweme(root)) return root;
    /* item_list / aweme_list 是最常见的两层 */
    const lists = [root.item_list, root.aweme_list, root.awemeList, root.itemList];
    for (let i = 0; i < lists.length; i++) {
      if (Array.isArray(lists[i]) && lists[i][0]) return lists[i][0];
    }
    const keys = Object.keys(root);
    for (let i = 0; i < keys.length && i < 60; i++) {
      const v = root[keys[i]];
      if (v && typeof v === 'object') {
        const r = findAwemeDeep(v, (depth || 0) + 1);
        if (r) return r;
      }
    }
    return null;
  }

  /** 尝试所有已知的全局数据源 */
  function dyFromGlobals() {
    /* ① _ROUTER_DATA（老版本，现在多为 undefined，保留兼容） */
    try {
      const rd = window._ROUTER_DATA;
      if (rd) {
        const loader = rd.loaderData || {};
        const keys = ['video_(id)/page', 'video_id', 'note_(id)/page'];
        for (let i = 0; i < keys.length; i++) {
          const vd = loader[keys[i]];
          const it = vd && vd.videoInfoRes && vd.videoInfoRes.item_list && vd.videoInfoRes.item_list[0];
          if (it) {
            const m = mapDyAweme(it);
            if (m && m.title) return m;
          }
        }
        const deep = findAwemeDeep(rd, 0);
        const m0 = mapDyAweme(deep);
        if (m0 && m0.title) return m0;
      }
    } catch (e) { /* 继续下一个源 */ }

    /* ② __INITIAL_STATE__ / _SSR_DATA（灰度版本） */
    const candidates = [window.__INITIAL_STATE__, window._SSR_DATA, window.__SSR_DATA];
    for (let i = 0; i < candidates.length; i++) {
      try {
        const deep = findAwemeDeep(candidates[i], 0);
        const m = mapDyAweme(deep);
        if (m && m.title) return m;
      } catch (e) { /* 下一个 */ }
    }

    /* ③ RENDER_DATA（URL-encoded JSON） */
    try {
      const raw = window.RENDER_DATA || (document.getElementById('RENDER_DATA') || {}).textContent;
      if (raw) {
        const decoded = decodeURIComponent(String(raw));
        const obj = JSON.parse(decoded);
        const deep = findAwemeDeep(obj, 0);
        const m = mapDyAweme(deep);
        if (m && m.title) return m;
      }
    } catch (e) { /* 下一个 */ }

    return null;
  }

  /* ============================================================
   *  抖音 DOM 采集（v2.7，基于实测的真实锚点）
   * ============================================================
   * 为什么不能再用 class 选择器：
   *   实测抖音桌面版 class 绝大多数是构建期 hash（o2tLobnl / gAAzbmL3 / IWtlF6Qi），
   *   每次发版都会变；data-e2e="like-count" 这类属性也已经不存在。
   * 唯一稳定的是两个「语义锚点」：
   *   ① [data-e2e="detail-video-info"]  —— 标题 + 4 个互动数 + 发布时间 + awemeId
   *   ② 「粉丝」文本节点 —— 作者卡片 = 昵称 + 粉丝数 + 获赞
   * ============================================================ */

  /** 从任意文本里抽「发布时间：YYYY-MM-DD[ HH:mm]」或「N天前 / N月N日」 */
  function dyParseDate(txt) {
    const s = oneLine(txt);
    let m = s.match(/(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?/);
    if (m) {
      return {
        date: m[1] + '-' + String(m[2]).padStart(2, '0') + '-' + String(m[3]).padStart(2, '0'),
        time: m[4] ? (String(m[4]).padStart(2, '0') + ':' + m[5]) : '',
        raw: m[0]
      };
    }
    /* 相对时间：换算不出绝对日期，原样返回，让用户知道是哪种 */
    m = s.match(/(\d+)\s*(天|小时|分钟|周)前/);
    if (m) return { date: '', time: '', raw: m[0], relative: true };
    /* v2.14：先试「YYYY年M月D日」（带年，最准），再试「M月D日」（补当年） */
    m = s.match(/(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日/);
    if (m) {
      return { date: m[1] + '-' + String(m[2]).padStart(2, '0') + '-' + String(m[3]).padStart(2, '0'),
               time: '', raw: m[0] };
    }
    m = s.match(/(\d{1,2})\s*月\s*(\d{1,2})\s*日/);
    if (m) {
      const y = new Date().getFullYear();
      return { date: y + '-' + String(m[1]).padStart(2, '0') + '-' + String(m[2]).padStart(2, '0'),
               time: '', raw: m[0] };
    }
    if (/昨天/.test(s)) return { date: '', time: '', raw: '昨天', relative: true };
    if (/前天/.test(s)) return { date: '', time: '', raw: '前天', relative: true };
    return null;
  }

  /** document.title 兜底：只接受「像视频标题」的值
   *  实测 user/self 主页的 document.title = "惊鸿游猪的抖音"，
   *  去掉后缀剩「惊鸿游猪」，会被当成帖子标题写进台账。
   *  这里显式排除「某某的抖音」「抖音」「精选」这类主页/站点标题。 */
  function dyDocTitleFallback() {
    const raw = oneLine(cleanDocTitle(document.title) || '');
    if (!raw) return '';
    /* 主页标题：`<昵称>的抖音`（昵称里可能带空格/中英混排） */
    if (/^.{1,30}的抖音$/.test(raw)) return '';
    if (/^(抖音|抖音精选|精选|推荐|首页)$/.test(raw)) return '';
    /* 太短（<4 字）基本是站点名或昵称，不当标题 */
    if (raw.length < 4) return '';
    return raw;
  }

  /** 主锚点：detail-video-info */
  function parseDyInfoBar() {
    const box = document.querySelector('[data-e2e="detail-video-info"]');
    if (!box) return null;
    const out = { __source: 'detail-video-info', __awemeId: '' };

    try { out.__awemeId = oneLine(box.getAttribute('data-e2e-aweme-id') || ''); } catch (e) {}

    /* 标题：容器内的 h1 就是完整标题（实测确认） */
    const h1 = box.querySelector('h1');
    if (h1) out.title = oneLine(h1.textContent || '');

    const txt = oneLine((box.innerText || box.textContent || ''));

    /* 发布时间：实测文本里有「发布时间：2026-12-05 12:10」 */
    const dt = dyParseDate(txt);
    if (dt) {
      if (dt.date) out.pubDate = dt.date;
      if (dt.time) out.pubTime = dt.time;
      out.pubRaw = dt.raw;
      if (dt.relative) out.pubRelative = true;
    }

    /* 互动数：实测文本尾部「9693 1093 514 1356 举报 发布时间：…」
       这 4 个数字**依次是 点赞 / 评论 / 收藏 / 分享**。
       注意不能直接拿全文所有数字——标题里可能有集数（第21集），
       所以限定在「举报」之前、且排除标题里出现过的数字。 */
    const headPart = txt.split(/举报/)[0] || txt;
    /* 去掉标题前缀（h1 文本），剩下才是数字区 */
    let numPart = headPart;
    if (out.title) numPart = numPart.replace(out.title, ' ');
    const nums = (numPart.match(/(\d+(?:\.\d+)?\s*[万亿wWkK]?)/g) || [])
      .map(function (x) { return oneLine(x); })
      .filter(function (x) { return /^\d/.test(x); });

    if (nums.length >= 4) {
      out.likes = parseCount(nums[0]);
      out.comments = parseCount(nums[1]);
      out.saves = parseCount(nums[2]);
      out.shares = parseCount(nums[3]);
    } else if (nums.length >= 1) {
      /* 只有部分：按顺序尽力填，缺的留空（体检会报出来） */
      if (nums[0]) out.likes = parseCount(nums[0]);
      if (nums[1]) out.comments = parseCount(nums[1]);
      if (nums[2]) out.saves = parseCount(nums[2]);
      if (nums[3]) out.shares = parseCount(nums[3]);
    }
    return out;
  }

  /** 作者卡片：靠「粉丝」文本锚点，找它的兄弟数字 + 同级昵称
   *  v2.10 关键约束：只在**目标视频容器**内找，绝不扫全文。
   *  以前用 TreeWalker(document.body) 全文档找第一个「粉丝」，
   *  在 user/self 主页上命中的是页面顶部**自己**的粉丝数（109），
   *  于是把"我"的数据当成目标博主的。 */
  function parseDyAuthorCard() {
    const out = {};

    /* 0) 确定搜索范围：锚定目标视频，逐级放宽但**绝不退到 document.body**
     *    实测详情页：「粉丝 73 获赞 819」在 infoBar 的第 3 层祖先里，
     *    不在 infoBar 内部。所以要从容器本身开始向上找第一个含「粉丝」的祖先。 */
    const anchors = [];
    const active = dyActiveContainer();
    if (active) anchors.push(active);
    const infoBar = document.querySelector('[data-e2e="detail-video-info"]');
    if (infoBar && infoBar !== active) anchors.push(infoBar);
    const feedBox = document.querySelector('[data-e2e="feed-active-video"]');
    if (feedBox && feedBox !== active && feedBox !== infoBar) anchors.push(feedBox);
    if (!anchors.length) return out;

    /* 0.5) 最可靠：抖音自己的语义锚点 [data-e2e="user-info-fans"]（文本 "粉丝 3.0万"）
     *      只在「主页昵称 == 视频作者」时采用 —— 否则会把主页主人的粉丝数
     *      安到弹层里别人的视频上（相关推荐场景会串号）。 */
    try {
      const fansEl = document.querySelector('[data-e2e="user-info-fans"]');
      const infoEl = document.querySelector('[data-e2e="user-info"]');
      if (fansEl) {
        const fansTxt = oneLine(fansEl.innerText || fansEl.textContent || '');
        const fm0 = fansTxt.match(/粉丝\s*([0-9][0-9.,]*\s*[万亿wWkK]?)/)
                 || fansTxt.match(/([0-9][0-9.,]*\s*[万亿wWkK]?)/);
        if (fm0) {
          const profileName = infoEl ? oneLine((infoEl.innerText || '').split(/\s+/)[0] || '') : '';
          /* 视频作者：从目标容器里读（若已能拿到） */
          let videoAuthor = '';
          try {
            const ab = dyActiveContainer();
            if (ab) {
              const at = oneLine(ab.innerText || '').match(/@([^\s·@]{1,30})/);
              if (at) videoAuthor = oneLine(at[1]);
            }
          } catch (e) { /* 忽略 */ }
          const sameAuthor = profileName && videoAuthor
            && (profileName === videoAuthor
                || profileName.indexOf(videoAuthor) >= 0
                || videoAuthor.indexOf(profileName) >= 0);
          /* 只有确认同一个人（或拿不到视频作者时保守起见不用）才采信 */
          if (sameAuthor) {
            out.followers = parseCount(fm0[1]);
            out.author = out.author || videoAuthor;
            const likeEl = document.querySelector('[data-e2e="user-info-like"]');
            if (likeEl) {
              const lm = oneLine(likeEl.innerText || '').match(/([0-9][0-9.,]*\s*[万亿wWkK]?)/);
              if (lm) out.totalLikes = parseCount(lm[1]);
            }
            if (out.followers) return out;
          }
        }
      }
    } catch (e) { /* 继续走通用路径 */ }

    /* 1) 逐级找「粉丝」文本叶子：先容器本身，再向上 1..4 层祖先 */
    let fansNode = null;
    let scopeHit = null;
    const hasFansText = function (root) {
      if (!root) return null;
      try {
        const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
        let n2, g = 0;
        while ((n2 = w.nextNode()) && g++ < 20000) {
          const t = oneLine(n2.nodeValue || '');
          if (t === '粉丝' || /^粉丝$/.test(t)) return n2.parentElement;
        }
      } catch (e) { /* 忽略 */ }
      return null;
    };

    for (let ai = 0; ai < anchors.length && !fansNode; ai++) {
      let p = anchors[ai];
      for (let up = 0; up <= 4 && p; up++) {
        const hit = hasFansText(p);
        if (hit) {
          /* 只有这一层「粉丝」唯一，才认定是当前视频的作者卡片，
             避免把栅格里其它卡片的「粉丝」算进来 */
          const all = [];
          try {
            const w2 = document.createTreeWalker(p, NodeFilter.SHOW_TEXT, null);
            let n3, g2 = 0;
            while ((n3 = w2.nextNode()) && g2++ < 20000) {
              if (oneLine(n3.nodeValue || '') === '粉丝') all.push(n3.parentElement);
            }
          } catch (e) { /* 忽略 */ }
          if (all.length === 1) { fansNode = hit; scopeHit = p; break; }
          /* 多于 1 个：这层太宽（可能是网格），继续往上不合适，放弃 */
          break;
        }
        p = p.parentElement;
      }
    }
    if (!fansNode) return out;

    const row = fansNode.parentElement;
    if (!row) return out;

    /* 2) 粉丝数：同行里「粉丝」之后的下一个数字节点 */
    const rowText = oneLine(row.innerText || row.textContent || '');
    const fm = rowText.match(/粉丝\s*([0-9][0-9.,]*\s*[万亿wWkK]?)/);
    if (fm) out.followers = parseCount(fm[1]);

    /* 3) 获赞：同行里「获赞」后的数字 */
    const zm = rowText.match(/获赞\s*([0-9][0-9.,]*\s*[万亿wWkK]?)/);
    if (zm) out.totalLikes = parseCount(zm[1]);

    /* 4) 昵称：作者卡片往上找，取「不含粉丝/获赞数字」的第一个短文本 */
    let card = row.parentElement;
    for (let up = 0; up < 3 && card; up++) {
      const cands = Array.from(card.querySelectorAll('span,div,a'))
        .filter(function (e) { return e.children.length === 0; })
        .map(function (e) { return oneLine(e.textContent || ''); })
        .filter(function (t) {
          return t && t.length >= 1 && t.length <= 24
            && !/^(粉丝|获赞|关注|已关注|私信|分享|举报)$/.test(t)
            && !/^\d/.test(t) && !/^[·\s]/.test(t);
        });
      if (cands.length) { out.author = cands[0]; break; }
      card = card.parentElement;
    }

    /* 5) 作者主页链接（如果卡片里有 /user/） */
    if (card) {
      const a = card.querySelector('a[href*="/user/"]');
      if (a) {
        const href = a.getAttribute('href') || '';
        out.__userUrl = href.indexOf('//') === 0 ? ('https:' + href) : href;
      }
    }
    return out;
  }

  /**
   * 权威接口：/aweme/v1/web/aweme/detail/
   * ------------------------------------------------------------
   * v2.18 新增。实测（2026-12，登录态 headless Edge）：
   *   GET /aweme/v1/web/aweme/detail/?aweme_id=<id>&aid=6383  →  200
   *   aweme_detail.statistics = { digg:20861, comment:580, collect:3785, share:2087 }
   *   aweme_detail.author     = { nickname:'leslie认真生活', follower_count:29660 }
   *   aweme_detail.create_time= 1715943895  → 2024-05-17
   *
   * 为什么必须用它：DOM 上的互动数是**展示值**，抖音把 20861 渲染成「2.1万」，
   * 解析回来只能得到 21000；而弹层布局下 DOM 还会串到相邻视频的操作栏。
   * 接口给的是原始整数，且只有它能同时给出「精确发布日 + 作者粉丝」。
   * 接口拿不到（未登录 / 风控 / 改版）时一律返回 null，调用方退回 DOM，绝不抛错。
   */
  async function dyDetailApi(awemeId) {
    if (!awemeId) return null;
    const urls = [
      '/aweme/v1/web/aweme/detail/?aweme_id=' + encodeURIComponent(awemeId) + '&aid=6383',
      '/aweme/v1/web/aweme/detail/?aweme_id=' + encodeURIComponent(awemeId)
        + '&aid=1128&device_platform=webapp&version_code=170400',
    ];
    for (let i = 0; i < urls.length; i++) {
      const d = await safeSameOriginFetch(urls[i], true, 6000);
      if (!d) continue;
      const v = d.aweme_detail
        || (d.aweme_detail_list && d.aweme_detail_list[0])
        || (d.aweme_list && d.aweme_list[0])
        || null;
      if (!v) continue;
      const m = mapDyAweme(v);
      if (m && m.title) return m;
    }
    return null;
  }

  /** 从整页文本里找粉丝数（兜底）
   *  v2.15 修：原正则 `(数字)\s*粉丝` 在 "关注 57 粉丝 3.0万" 里会抓到 57（关注数）。
   *  抖音真实写法是「粉丝 3.0万」——粉丝在前、数字在后。
   *  现在优先按 `粉丝\s*数字` 匹配；`数字 粉丝` 只作最后兜底且排除「关注」。 */
  function dyFansFromText() {
    const txt = oneLine((document.body && document.body.innerText) || '');
    if (!txt) return '';

    /* ① 正确顺序：粉丝 3.0万 */
    let m = txt.match(/粉丝\s*([0-9][0-9.,]*\s*[万亿wWkK]?)/);
    if (m) { const n = parseCount(m[1]); if (n !== '') return n; }

    /* ② 兜底：3.0万 粉丝，但前面紧邻「关注」的不算（那是关注数） */
    const re = /(关注\s*)?([0-9][0-9.,]*\s*[万亿wWkK]?)\s*粉丝/g;
    let g;
    while ((g = re.exec(txt))) {
      if (g[1]) continue;                       // 「关注 57 粉丝」→ 跳过
      const n = parseCount(g[2]);
      if (n !== '') return n;
    }
    return '';
  }

  /**
   * 抖音粉丝数三级补取（v2.8 补回 —— 之前一次整段替换把它误删了，
   * 导致真实页面跑出 `resolveDyFollowers is not defined`，
   * 被 extractOnce 的 catch 吞成「本轮解析异常」，所有字段全空）：
   *   ① 页面文本「N 粉丝」
   *   ② 作者主页 SSR /user/<sec_uid>
   *   ③ 同源接口 /aweme/v1/web/user/profile/other/
   */
  async function resolveDyFollowers(secUid, uid) {
    const byText = dyFansFromText();
    if (byText !== '') return byText;

    /* ① 权威接口：视频详情里就带 author.follower_count（原始整数）
       实测 29660，与页面「粉丝 3.0万」一致；比下面任何兜底都准。 */
    try {
      const aid = dyIdentity().awemeId;
      if (aid) {
        const api = await dyDetailApi(aid);
        if (api && api.followers) return api.followers;
      }
    } catch (e) { /* 接口不可用，继续兜底 */ }

    /* ② 作者主页 SSR HTML */
    if (secUid || uid) {
      const paths = [];
      if (secUid) paths.push('/user/' + encodeURIComponent(secUid));
      if (uid) paths.push('/user/' + encodeURIComponent(uid));
      for (let i = 0; i < paths.length; i++) {
        const html = await safeSameOriginFetch(paths[i], false, 6000);
        if (!html || typeof html !== 'string') continue;
        const m = html.match(/([0-9][0-9.,]*\s*[万亿wWkK]?)\s*粉丝/);
        if (m) { const n = parseCount(m[1]); if (n !== '') return n; }
        const j = html.match(/"follower_count"\s*:\s*(\d+)/);
        if (j) return parseCount(j[1]);
      }
    }

    /* ③ 已删除 /aweme/v1/web/user/profile/other/ 这条兜底：
       实测它对 sec_user_id=…kLeSq9llYzacdKlS3aiLILL7IqKbzc5XkE9M2dks9 返回
       follower_count = 19146，而同一时刻 detail 接口的 author.follower_count = 29660、
       页面显示「粉丝 3.0万」。这个接口给的是过期/别人的粉丝数，
       采信它会把「不一定达标的账号」误判成达标，所以整条移除。 */
    return '';
  }

  /** 右侧竖排互动栏：连续 4 个同 x 的数字（兜底校验） */
  function parseDyEngageRail() {
    /* v2.9 关键约束：这个兜底只在**详情页布局**下成立。
       实测弹层页面里，x≈1023 那一列是下方网格的其它视频卡片，
       被误当成"竖排 4 个数字"后，把别的视频的点赞/收藏/分享灌进了当前样本
       （实测 shares 被写成 10000/45000）。
       所以：没有 detail-video-info 就直接放弃这条兜底。 */
    if (!document.querySelector('[data-e2e="detail-video-info"]')) return null;

    const nodes = Array.from(document.querySelectorAll('span'))
      .filter(function (e) {
        if (e.children.length) return false;
        if (!/^\d+(\.\d+)?\s*[万亿wWkK]?$/.test(oneLine(e.textContent || ''))) return false;
        const r = e.getBoundingClientRect();
        e.__rect = r;
        return r.width > 0 && r.x > window.innerWidth * 0.78;
      })
      .sort(function (a, b) { return a.__rect.y - b.__rect.y; });
    if (nodes.length < 4) return null;
    /* 取前 4 个 x 严格一致（±4px）的；不一致说明混了不同列 */
    const x0 = nodes[0].__rect.x;
    const pick = nodes.filter(function (e) { return Math.abs(e.__rect.x - x0) <= 4; }).slice(0, 4);
    if (pick.length < 4) return null;
    /* 额外校验：4 个必须纵向等距（同一竖排按钮列），否则放弃 */
    for (let i = 1; i < pick.length; i++) {
      if (pick[i].__rect.y - pick[i - 1].__rect.y < 40) return null;
    }
    const v = pick.map(function (e) { return parseCount(oneLine(e.textContent || '')); });
    if (v.some(function (x) { return x === ''; })) return null;
    return { likes: v[0], comments: v[1], saves: v[2], shares: v[3], __source: 'engage-rail' };
  }

  /** 收口：详情页布局 → 弹层布局 → 作者卡片 → 互动栏，逐级兜底并合并 */
  async function scrapeDyDom() {
    const info = parseDyInfoBar() || {};
    const feed = parseDyFeedActive() || {};
    const author = parseDyAuthorCard() || {};
    const rail = parseDyEngageRail() || {};

    /* 字段优先级：详情页 infoBar > 弹层 feedActive > 互动栏 rail > 作者卡片
       任何一个拿到就用，全空才算缺。 */
    const data = {
      title: oneLine(info.title || feed.title || '') || dyDocTitleFallback(),
      author: oneLine(author.author || feed.author || ''),
      followers: author.followers || '',
      likes: info.likes || feed.likes || rail.likes || '',
      saves: info.saves || feed.saves || rail.saves || '',
      comments: info.comments || feed.comments || rail.comments || '',
      shares: info.shares || feed.shares || rail.shares || '',
      pubDate: info.pubDate || feed.pubDate || '',
      desc: '',
      __pubRaw: info.pubRaw || feed.pubRaw || '',
      __totalLikes: author.totalLikes || '',
      __userUrl: author.__userUrl || '',
      __awemeId: info.__awemeId || feed.__awemeId || '',
      __sources: [
        info.__source, feed.__source,
        author.followers ? 'author-card' : '',
        rail.__source
      ].filter(Boolean).join('+')
    };
    /* 简介：标题之外的长文本（部分视频有） */
    try {
      const box = document.querySelector('[data-e2e="detail-video-info"]');
      const meta = document.querySelector('meta[name="description"]');
      data.desc = oneLine(meta ? meta.getAttribute('content') : '').slice(0, 500)
        || (box ? oneLine(box.innerText || '').slice(0, 300) : '');
    } catch (e) { /* 忽略 */ }

    /* 粉丝数若还没拿到，走三级补取；弹层布局要靠 feedActive 里抓到的 secUid */
    if (!data.followers) {
      const secUid = feed.__secUid || '';
      const f = await resolveDyFollowers(secUid, '');
      if (f !== '') data.followers = f;
    }
    return data;
  }

  /**
   * 权威接口覆盖（v2.18 / v2.19 提成共用函数）
   * ------------------------------------------------------------
   * 把 base（DOM 或 SSR 解析结果）用 /aweme/v1/web/aweme/detail/ 的原始值覆盖。
   *
   * 只覆盖非空字段：接口个别字段缺失（比如无分享的视频 share_count=0，
   * 或老视频没 desc）时保留 base 的值，绝不把已有数据冲成空。
   *
   * 失败静默退回 base —— 接口挂了只是「数字变粗」，不该让整次抓取失败。
   */
  async function dyApplyApiOverlay(base) {
    if (!base) return base;
    try {
      const aid = dyIdentity().awemeId || base.__awemeId || '';
      if (!aid) return base;
      const api = await dyDetailApi(aid);
      if (!api || !api.title) return base;
      const merged = Object.assign({}, base);
      const keys = ['title', 'author', 'followers', 'likes', 'saves', 'comments', 'shares', 'pubDate', 'desc'];
      for (let i = 0; i < keys.length; i++) {
        const k = keys[i];
        if (api[k] && String(api[k]).trim()) merged[k] = api[k];
      }
      merged.__awemeId = aid;
      merged.__secUid = api.__secUid || base.__secUid || '';
      merged.__sources = (base.__sources ? base.__sources + '+' : '') + 'aweme-detail-api';
      return merged;
    } catch (e) {
      return base;
    }
  }

  async function scrapeDy() {
    /* ① 全局数据源：实测现在全是 undefined，保留只为「万一哪天恢复 SSR」 */
    const fromGlobals = dyFromGlobals();
    if (fromGlobals && fromGlobals.title) {
      const secUid = fromGlobals.__secUid || '';
      const uid = fromGlobals.__uid || '';
      delete fromGlobals.__secUid;
      delete fromGlobals.__uid;
      delete fromGlobals.__cover;
      if (!fromGlobals.followers) {
        const f = await resolveDyFollowers(secUid, uid);
        if (f !== '') fromGlobals.followers = f;
      }
      fromGlobals.__sources = 'global-ssr';
      /* v2.19：SSR 路径同样要过权威接口覆盖。
         这里早退（return）会绕过 ③，等抖音哪天恢复 SSR，就会悄悄退回
         「2.1万」这种展示值。让两条路径共用一道覆盖，才不会留暗门。 */
      return await dyApplyApiOverlay(fromGlobals);
    }

    /* ② 真实可用的路径：DOM 语义锚点 */
    const dom = await scrapeDyDom();

    /* ③ 权威接口覆盖（v2.18）——DOM 是展示值，接口才是原始整数 */
    return await dyApplyApiOverlay(dom);
  }

  /* ============================================================
   *  1. 抓取（带「等注水」重试）
   * ============================================================ */
  async function extractOnce() {
    try { return (platform === 'xhs') ? await scrapeXhs() : await scrapeDy(); }
    catch (e) { console.warn('[社交抓取] 本轮解析异常：' + e.message); return null; }
  }

  let data = null;
  const deadline = Date.now() + WAIT_MS;
  let rounds = 0;
  while (true) {
    rounds++;
    const d = await extractOnce();
    if (d && d.title) { data = d; break; }
    if (d) data = d;                                   // 保留最后一轮，便于打印诊断
    if (Date.now() >= deadline) break;
    /* 页面还在注水（首屏 noteDetailMap 为 {}），等前端拉完 feed 再试 */
    await sleep(POLL_MS);
  }

  if (!data || !data.title) {
    /* 逐项诊断，替掉旧版那句会误导人的「请在帖子详情页运行」 */
    const st = window.__INITIAL_STATE__;
    const maps = (st && platform === 'xhs') ? xhsDetailMaps(st) : [];
    const mapCount = maps.reduce((n, m) => n + entriesOf(m).length, 0);
    const domTitle = firstText(XHS_SEL.title);
    const diag = {
      平台: platName,
      地址: String(location.href).slice(0, 160),
      轮询轮次: rounds,
      '__INITIAL_STATE__': st ? '有' : '无',
      'noteDetailMap 条目数': platform === 'xhs' ? mapCount : '—',
      '#detail-title 命中': platform === 'xhs' ? (domTitle ? '有' : '无') : '—',
      'document.title': oneLine(document.title).slice(0, 80),
    };
    console.error('[社交抓取] 没能从页面读到帖子标题。诊断如下：');
    console.log(diag);
    if (platform === 'xhs') {
      console.log('可能原因：① 这是列表页/首页（URL 里没有 24 位笔记 id）→ 点开笔记再跑；'
        + '② 详情页还在加载 → 等笔记正文出现后再跑，或把 WAIT_MS 调大；'
        + '③ 未登录 → 小红书会只给空壳，请先登录再打开笔记；'
        + '④ 页面改版导致选择器失配 → 把上面诊断里的 document.title 截图发我。');
    }
    console.log('兜底：请手动在页面确认能看到帖子的 标题 / 作者 / 点赞数，然后复制到平台的样本表单里。');
    return;
  }

  log('已读到帖子：' + data.title.slice(0, 30) + (data.title.length > 30 ? '…' : ''));
  if (data.likes) log('点赞：' + data.likes + ' · 收藏：' + (data.saves || '—') + ' · 评论：' + (data.comments || '—'));
  if (data.followers) log('作者粉丝：' + data.followers + (data.author ? '（' + data.author + '）' : ''));
  else log('作者粉丝：未取到（详情页不含粉丝数，且作者主页/接口也没拿到）→ 平台该列会留空，可手动补填');

  /* ============================================================
     v2.7：字段体检（三态 + 缺项清单 + 补法）
     ------------------------------------------------------------
     以前只有「N/6 项已取到」一句话，用户看到 0/6 也不知道为什么、
     更不知道下一步做什么。现在：
       · 明确列出每个字段的：是否取到 / 数据来源 / 取不到的原因 / 补法
       · 缺字段时不要只说"成功"，要单独给出「部分字段缺失」的结论
     ============================================================ */
  const FIELD_AUDIT = (function auditFields(){
    /* 实测：用户那条视频 detail-video-info 里只有 3 个数字（点赞/评论/收藏），
       分享位根本没渲染 —— 这是页面事实，不是抓取失败。
       所以把「分享」标为可选：有就展示，没有不报警。 */
    const items = [
      { k:'title',     zh:'标题',     from:'[data-e2e="detail-video-info"] h1',        required:true },
      { k:'author',    zh:'作者',     from:'作者卡片（「粉丝」锚点向上找昵称）',        required:true },
      { k:'followers', zh:'粉丝数',   from:'视频接口 author.follower_count / 作者主页',   required:true },
      { k:'likes',     zh:'点赞',     from:'视频接口 statistics.digg_count（DOM 锚点兜底）', required:true },
      { k:'comments',  zh:'评论',     from:'视频接口 statistics.comment_count（DOM 锚点兜底）', required:true },
      { k:'saves',     zh:'收藏',     from:'视频接口 statistics.collect_count（DOM 锚点兜底）', required:true },
      { k:'pubDate',   zh:'发布时间', from:'视频接口 create_time /「发布时间：…」',        required:true },
      { k:'shares',    zh:'分享',     from:'视频接口 statistics.share_count（部分视频无此项）', required:false },
    ];
    return items.map(function(it){
      const got = !!(data[it.k] && String(data[it.k]).trim());
      return Object.assign({ got: got }, it);
    });
  })();
  const gotCount = FIELD_AUDIT.filter(function(x){ return x.got; }).length;
  const requiredItems = FIELD_AUDIT.filter(function(x){ return x.required; });
  const requiredGot = requiredItems.filter(function(x){ return x.got; }).length;
  /* 只把「必需字段」的缺失算作问题；可选字段（分享）缺了不算 */
  const missingItems = requiredItems.filter(function(x){ return !x.got; });
  const optionalMissing = FIELD_AUDIT.filter(function(x){ return !x.required && !x.got; });

  if (missingItems.length === 0) {
    log('字段体检：必需 ' + requiredGot + '/' + requiredItems.length + ' 项已取到'
      + (optionalMissing.length ? '（可选字段「' + optionalMissing.map(function(x){ return x.zh; }).join('、') + '」页面无此项，正常）' : '')
      + ' — 数据完整');
  } else {
    log('字段体检：必需 ' + requiredGot + '/' + requiredItems.length + ' 项已取到（部分缺失）');
    missingItems.forEach(function(x){
      const reason = (x.k === 'followers')
        ? '详情页不含粉丝数，且作者主页/用户接口也没拿到'
        : (x.k === 'pubDate')
          ? '页面未渲染「发布时间」，或只有相对时间（N天前）无法换算绝对日期'
          : '页面该区域尚未渲染（未登录 / 还在加载 / 该视频确实没有这项）';
      const fix = (x.k === 'followers')
        ? '打开作者主页后重跑本脚本；或用平台「+ 添加账号拆解 → ⚡ 从主页补」；或手动填'
        : (x.k === 'pubDate')
          ? '手动填「发布日期」即可（不影响其它字段）'
          : '等页面完全加载后重跑；仍缺则是该视频确实没有这项数据';
      console.log('%c  · 缺 ' + x.zh + ' — ' + reason + ' | 补法：' + fix, 'color:#a08038');
    });
    /* 明确区分「抓取成功」与「字段完整」 */
    console.log('%c  ⚠ 注意：脚本已把能取到的字段推送成功，但上面 ' + missingItems.length
      + ' 项缺失，台账对应列会留空。', 'color:#a08038');
  }
  if (data.__sources) console.log('[社交抓取] 数据来源：' + data.__sources);
  if (data.__pubRaw && !data.pubDate) console.log('[社交抓取] 页面上的时间是「' + data.__pubRaw + '」（相对时间，无法换算绝对日期）');

  /* ============================================================
   *  2. 推送到本地平台（接口 / 头 / 端口 全部不变）
   * ============================================================ */
  /* ============================================================
     v2.10 推送前一致性校验（最后一道防线）
     ------------------------------------------------------------
     前面所有解析都对了，也要在这里再核一次：
       ① 抓到的 awemeId 必须等于 URL 里的 awemeId
       ② 抖音抓到的作者必须非空（空作者 = 没锁定目标对象）
     任一不符 → 中止推送并说明原因，绝不静默写台账。
     ============================================================ */
  if (platform === 'dy') {
    const idv = dyIdentity();
    const gotAid = String(data.__awemeId || '');
    if (idv.awemeId && gotAid && gotAid !== idv.awemeId) {
      console.error('[社交抓取] 一致性校验失败：抓到的是视频 ' + gotAid
        + '，但地址栏指向 ' + idv.awemeId + '，已中止推送。');
      console.log('这通常出现在推荐流/网格页面上 —— 请直接打开目标视频再重跑。');
      return;
    }
    if (!oneLine(data.author || '')) {
      console.error('[社交抓取] 一致性校验失败：没能确定目标作者（作者为空），已中止推送。');
      console.log('请确认：视频页已完全加载、作者头像与昵称已显示，然后重跑。');
      return;
    }
    /* 作者与页面 @作者 比对（弹层/详情页都能读到） */
    try {
      const box = dyActiveContainer();
      if (box) {
        const txt = oneLine(box.innerText || box.textContent || '');
        const atM = txt.match(/@([^\s·@]{1,30})/);
        if (atM) {
          const pageAuthor = oneLine(atM[1]);
          const gotAuthor = oneLine(data.author);
          /* 只要互相包含就算一致（昵称可能有省略号/后缀差异） */
          const okSame = pageAuthor === gotAuthor
            || pageAuthor.indexOf(gotAuthor) >= 0
            || gotAuthor.indexOf(pageAuthor) >= 0;
          if (!okSame) {
            console.error('[社交抓取] 一致性校验失败：抓到作者「' + gotAuthor
              + '」，但页面上是「' + pageAuthor + '」，已中止推送。');
            console.log('这条数据可能来自别的视频卡片，请直接打开目标视频重跑。');
            return;
          }
        }
      }
    } catch (e) { /* 校验失败不阻塞，但上面两项已足够 */ }
    console.log('[社交抓取] 一致性校验通过：视频 ' + (idv.awemeId || '—')
      + ' · 作者 ' + oneLine(data.author || '') + ' · 粉丝 ' + (data.followers || '—'));
  }

  /* 内部调试字段一律不推给平台，避免污染 /api/social/import 的 schema */
  delete data.__userId;
  delete data.__secUid;
  delete data.__uid;
  delete data.__cover;
  delete data.__pubRaw;
  delete data.__sources;
  delete data.__awemeId;
  delete data.__userUrl;
  delete data.__secUid;
  delete data.__pubRelative;
  delete data.__totalLikes;
  delete data.__pubTime;
  /* 抖音链接归一：modal_id 形式统一成 /video/<id>，
     否则同一条帖子会因为链接不同在台账里出现两次 */
  const finalUrl = (platform === 'dy') ? dyCanonicalUrl() : location.href;
  const payload = Object.assign({ platform }, data, { url: finalUrl });
  const payloadJson = JSON.stringify(payload);
  const manualFallback = () => {
    console.log('--- 兜底：手动复制下面 JSON 到平台（如浏览器无法直连本机）---');
    console.log(payloadJson);
  };

  let resp = null;
  try {
    resp = await fetch(LOCAL_API + '/api/social/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Pair-Code': String(PAIR_CODE) },
      body: payloadJson,
    });
  } catch (e) {
    console.error('[社交抓取] 无法连接本地平台（' + e.message + '）');
    console.log('请按顺序确认：'
      + '1) 平台已启动（双击「启动数据分析平台.bat」），浏览器打开 http://localhost:8765/api/health 能看到 {"ok":true}；'
      + '2) 本页是 https://www.xiaohongshu.com，脚本要跨源访问 127.0.0.1:8765 ——'
      + '   Chrome 138+ 会弹「本地网络访问」权限，若被拦，控制台会报 blocked by local network access / CORS；'
      + '3) 若是便携版老包，其 _proxy_server.ps1 里还没有 /api/social/import（表现是 404 而不是这句），请换 v2.6.2+ 的包。');
    manualFallback();
    return;
  }

  let res = null;
  try { res = await resp.json(); } catch (e) { res = null; }

  if (resp.ok && res && res.ok) {
    /* v2.7：区分「推送成功」与「字段完整」。
       以前无论缺多少字段都只说"抓取成功"，用户看到 0/6 + 成功 会直接懵。 */
    const needCnt = FIELD_AUDIT.filter(function(x){ return x.required; }).length;
    const gotCnt = FIELD_AUDIT.filter(function(x){ return x.required && x.got; }).length;
    const missCnt = needCnt - gotCnt;
    const titleShort = String(data.title || '').slice(0, 24);

    if (missCnt === 0) {
      console.log('%c✓ 抓取成功（字段完整 ' + gotCnt + '/' + needCnt + '）！已推送「' + titleShort + '」到本地平台。',
        'color:#4a8f6e;font-weight:bold');
      console.log('现在回到平台页面，点「④ 我已经跑完脚本，拉取数据」，样本表单里的字段会自动填好。');
    } else if (gotCnt > 0) {
      console.log('%c⚠ 已推送「' + titleShort + '」到本地平台，但**部分字段缺失**（' + gotCnt + '/' + needCnt + '）。',
        'color:#a08038;font-weight:bold');
      FIELD_AUDIT.filter(function(x){ return x.required && !x.got; }).forEach(function(x){
        const fix = (x.k === 'followers') ? '打开作者主页后重跑；或用「⚡ 从主页补」；或手动填'
                  : (x.k === 'pubDate')   ? '手动填「发布日期」'
                  : '等页面完全加载后重跑';
        console.log('     · 缺「' + x.zh + '」→ ' + fix);
      });
      console.log('   平台台账对应列会留空，不会拿别的数据顶替。');
    } else {
      console.log('%c✗ 已推送，但字段几乎全空（' + gotCnt + '/' + needCnt + '）—— 请检查页面是否已加载完成、是否登录。',
        'color:#b85858;font-weight:bold');
      console.log('   备用路径：① 等页面完全加载后重跑；② 到作者主页跑「⚡ 从主页补」补粉丝；③ 手动复制上面的 JSON 到平台。');
    }
    return;
  }

  const status = resp.status;
  if (status === 401) {
    console.error('[社交抓取] 推送被拒：配对码无效或已过期（10 分钟）。');
    console.log('请回平台页面重新点「⚡ 自动抓取填表」，把新配对码填到脚本第一行再跑。');
  } else if (status === 404) {
    console.error('[社交抓取] 推送失败 404：本机 8765 上的服务没有 /api/social/import 这个接口。');
    console.log('说明你跑的是旧版服务端（早期 _proxy_server.ps1 只做了 B站导入）。'
      + '请把 v2.6.2 及以上版本的 _proxy_server.ps1 覆盖到程序目录后重启平台；'
      + '注意 /api/health 里的 version 字段长期是 1.9.6，别用它判断新旧。');
  } else if (status === 400) {
    console.error('[社交抓取] 推送失败 400：' + ((res && res.error) || '服务端认为字段不合法'));
    console.log('常见原因：标题为空，或 platform 不是 xhs/dy。');
  } else {
    console.error('[社交抓取] 推送失败：HTTP ' + status + ' ' + ((res && res.error) || ''));
  }
  manualFallback();
})();
