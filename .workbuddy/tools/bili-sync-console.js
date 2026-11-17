/**
 * ============================================================
 *  B站 一键同步脚本  ·  数据分析平台 v1.9.2
 * ============================================================
 *
 *  用途：把你在 B站 的全部投稿数据同步到本地数据分析平台。
 *
 *  为什么需要这个脚本？
 *    B站 的登录凭据 SESSDATA 是 HttpOnly，外部程序读不到（微软 Edge 还
 *    加了 App-Bound 加密，连 Cookie 数据库都解不开）。唯一合规且可行的
 *    方式是让浏览器自己发请求 —— 因为浏览器发请求时会自动带上登录态。
 *
 *  使用方法（3 步，约 30 秒）：
 *    1. 在我的平台「数据导入 → B站数据同步」里点「生成配对码」，
 *       得到 6 位数字（如 553608）。
 *    2. 浏览器打开 https://www.bilibili.com 并确认已登录，
 *       按 F12 → Console（控制台）标签。
 *    3. 把本文件全部内容粘贴进控制台，把下面 PAIR_CODE 改成你的配对码，
 *       回车执行。等它跑完即可。
 *
 *  说明：
 *    - 只读取你自己的公开投稿数据，不发送任何凭据到外部
 *    - 数据直接发到你本机的 localhost:8765，不出网
 *    - 配对码 10 分钟内有效，用完即失效
 * ============================================================
 */
(async function () {
  // ↓↓↓ 把这里改成平台显示给你的 6 位配对码 ↓↓↓
  const PAIR_CODE = '请改成你的6位配对码';
  // ↑↑↑ ------------------------------------------------------------

  const LOCAL_API = 'http://127.0.0.1:8765';
  const MAX_PAGES = 10; // 最多拉 10 页（每页 30 条，共约 300 条）

  const log = (...a) => console.log('%c[B站同步]', 'color:#e0608c;font-weight:bold', ...a);

  if (!/^\d{6}$/.test(String(PAIR_CODE))) {
    console.error('[B站同步] 配对码格式不对，应为 6 位数字。请到平台页面点「生成配对码」。');
    return;
  }

  // ---------- 0. 确认在 B站 域下 ----------
  if (!/(^|\.)bilibili\.com$/.test(location.hostname)) {
    console.error('[B站同步] 请在 https://www.bilibili.com 页面运行本脚本（当前域名：' + location.hostname + '）');
    return;
  }

  // ---------- 1. 取登录信息 ----------
  log('正在验证登录状态...');
  let mid, uname;
  try {
    const nav = await (await fetch('https://api.bilibili.com/x/web-interface/nav', {
      credentials: 'include',
    })).json();
    if (nav.code !== 0 || !nav.data || !nav.data.isLogin) {
      console.error('[B站同步] 未检测到登录状态。请先在 B站 登录，再运行本脚本。');
      return;
    }
    mid = nav.data.mid;
    uname = nav.data.uname;
    log('登录成功：' + uname + '（UID ' + mid + '）');
  } catch (e) {
    console.error('[B站同步] 获取登录信息失败：' + e.message);
    return;
  }

  // ---------- 2. 拉取投稿列表（WBI 签名）----------
  // B站 的投稿列表接口需要 w_rid 签名，这里实现完整签名逻辑
  async function getMixinKey() {
    const nav = await (await fetch('https://api.bilibili.com/x/web-interface/nav', {
      credentials: 'include',
    })).json();
    const imgUrl = nav.data.wbi_img.img_url;
    const subUrl = nav.data.wbi_img.sub_url;
    const imgKey = imgUrl.slice(imgUrl.lastIndexOf('/') + 1).split('.')[0];
    const subKey = subUrl.slice(subUrl.lastIndexOf('/') + 1).split('.')[0];
    const raw = imgKey + subKey;
    const order = [46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52];
    let mixed = '';
    for (const i of order) { if (i < raw.length) mixed += raw[i]; }
    return mixed.slice(0, 32);
  }

  async function signedFetch(path, params) {
    const mixinKey = await getMixinKey();
    const all = Object.assign({}, params, { wts: Math.floor(Date.now() / 1000) });
    const keys = Object.keys(all).sort();
    const query = keys.map(k => {
      let v = encodeURIComponent(String(all[k]));
      v = v.replace(/\+/g, '%20').replace(/'/g, '%27').replace(/\(/g, '%28')
           .replace(/\)/g, '%29').replace(/!/g, '%21').replace(/\*/g, '%2A');
      return encodeURIComponent(k) + '=' + v;
    }).join('&');
    // MD5(query + mixinKey)
    const w_rid = await md5(query + mixinKey);
    const url = 'https://api.bilibili.com' + path + '?' + query + '&w_rid=' + w_rid;
    return (await fetch(url, { credentials: 'include' })).json();
  }

  // 浏览器里没有内置 md5，用一个精简实现
  async function md5(str) {
    // 用 SubtleCrypto 没有 MD5，这里用纯 JS 实现
    function md5cycle(x, k) {
      let a = x[0], b = x[1], c = x[2], d = x[3];
      a = ff(a, b, c, d, k[0], 7, -680876936); d = ff(d, a, b, c, k[1], 12, -389564586);
      c = ff(c, d, a, b, k[2], 17, 606105819); b = ff(b, c, d, a, k[3], 22, -1044525330);
      a = ff(a, b, c, d, k[4], 7, -176418897); d = ff(d, a, b, c, k[5], 12, 1200080426);
      c = ff(c, d, a, b, k[6], 17, -1473231341); b = ff(b, c, d, a, k[7], 22, -45705983);
      a = ff(a, b, c, d, k[8], 7, 1770035416); d = ff(d, a, b, c, k[9], 12, -1958414417);
      c = ff(c, d, a, b, k[10], 17, -42063); b = ff(b, c, d, a, k[11], 22, -1990404162);
      a = ff(a, b, c, d, k[12], 7, 1804603682); d = ff(d, a, b, c, k[13], 12, -40341101);
      c = ff(c, d, a, b, k[14], 17, -1502002290); b = ff(b, c, d, a, k[15], 22, 1236535329);
      a = gg(a, b, c, d, k[1], 5, -165796510); d = gg(d, a, b, c, k[6], 9, -1069501632);
      c = gg(c, d, a, b, k[11], 14, 643717713); b = gg(b, c, d, a, k[0], 20, -373897302);
      a = gg(a, b, c, d, k[5], 5, -701558691); d = gg(d, a, b, c, k[10], 9, 38016083);
      c = gg(c, d, a, b, k[15], 14, -660478335); b = gg(b, c, d, a, k[4], 20, -405537848);
      a = gg(a, b, c, d, k[9], 5, 568446438); d = gg(d, a, b, c, k[14], 9, -1019803690);
      c = gg(c, d, a, b, k[3], 14, -187363961); b = gg(b, c, d, a, k[8], 20, 1163531501);
      a = gg(a, b, c, d, k[13], 5, -1444681467); d = gg(d, a, b, c, k[2], 9, -51403784);
      c = gg(c, d, a, b, k[7], 14, 1735328473); b = gg(b, c, d, a, k[12], 20, -1926607734);
      a = hh(a, b, c, d, k[5], 4, -378558); d = hh(d, a, b, c, k[8], 11, -2022574463);
      c = hh(c, d, a, b, k[11], 16, 1839030562); b = hh(b, c, d, a, k[14], 23, -35309556);
      a = hh(a, b, c, d, k[1], 4, -1530992060); d = hh(d, a, b, c, k[4], 11, 1272893353);
      c = hh(c, d, a, b, k[7], 16, -155497632); b = hh(b, c, d, a, k[10], 23, -1094730640);
      a = hh(a, b, c, d, k[13], 4, 681279174); d = hh(d, a, b, c, k[0], 11, -358537222);
      c = hh(c, d, a, b, k[3], 16, -722521979); b = hh(b, c, d, a, k[6], 23, 76029189);
      a = hh(a, b, c, d, k[9], 4, -640364487); d = hh(d, a, b, c, k[12], 11, -421815835);
      c = hh(c, d, a, b, k[15], 16, 530742520); b = hh(b, c, d, a, k[2], 23, -995338651);
      a = ii(a, b, c, d, k[0], 6, -198630844); d = ii(d, a, b, c, k[7], 10, 1126891415);
      c = ii(c, d, a, b, k[14], 15, -1416354905); b = ii(b, c, d, a, k[5], 21, -57434055);
      a = ii(a, b, c, d, k[12], 6, 1700485571); d = ii(d, a, b, c, k[3], 10, -1894986606);
      c = ii(c, d, a, b, k[10], 15, -1051523); b = ii(b, c, d, a, k[1], 21, -2054922799);
      a = ii(a, b, c, d, k[8], 6, 1873313359); d = ii(d, a, b, c, k[15], 10, -30611744);
      c = ii(c, d, a, b, k[6], 15, -1560198380); b = ii(b, c, d, a, k[13], 21, 1309151649);
      a = ii(a, b, c, d, k[4], 6, -145523070); d = ii(d, a, b, c, k[11], 10, -1120210379);
      c = ii(c, d, a, b, k[2], 15, 718787259); b = ii(b, c, d, a, k[9], 21, -343485551);
      x[0] = add32(a, x[0]); x[1] = add32(b, x[1]); x[2] = add32(c, x[2]); x[3] = add32(d, x[3]);
    }
    function cmn(q, a, b, x, s, t) { a = add32(add32(a, q), add32(x, t)); return add32((a << s) | (a >>> (32 - s)), b); }
    function ff(a, b, c, d, x, s, t) { return cmn((b & c) | ((~b) & d), a, b, x, s, t); }
    function gg(a, b, c, d, x, s, t) { return cmn((b & d) | (c & (~d)), a, b, x, s, t); }
    function hh(a, b, c, d, x, s, t) { return cmn(b ^ c ^ d, a, b, x, s, t); }
    function ii(a, b, c, d, x, s, t) { return cmn(c ^ (b | (~d)), a, b, x, s, t); }
    function md5blk(s) {
      const md5blks = [];
      for (let i = 0; i < 64; i += 4) {
        md5blks[i >> 2] = s.charCodeAt(i) + (s.charCodeAt(i + 1) << 8) +
                          (s.charCodeAt(i + 2) << 16) + (s.charCodeAt(i + 3) << 24);
      }
      return md5blks;
    }
    function add32(a, b) { return (a + b) & 0xFFFFFFFF; }
    const n = str.length;
    const state = [1732584193, -271733879, -1732584194, 271733878];
    let i;
    for (i = 64; i <= n; i += 64) { md5cycle(state, md5blk(str.substring(i - 64, i))); }
    str = str.substring(i - 64);
    const tail = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
    for (i = 0; i < str.length; i++) { tail[i >> 2] |= str.charCodeAt(i) << ((i % 4) << 3); }
    tail[i >> 2] |= 0x80 << ((i % 4) << 3);
    if (i > 55) { md5cycle(state, tail); for (i = 0; i < 16; i++) tail[i] = 0; }
    tail[14] = n * 8;
    md5cycle(state, tail);
    const hex = '0123456789abcdef';
    let out = '';
    for (i = 0; i < 4; i++) {
      for (let j = 0; j < 4; j++) {
        const byte = (state[i] >> (j * 8)) & 0xFF;
        out += hex[(byte >> 4) & 0xF] + hex[byte & 0xF];
      }
    }
    return out;
  }

  // ---------- 3. 逐页拉取 ----------
  const videos = [];
  let total = 0;
  for (let pn = 1; pn <= MAX_PAGES; pn++) {
    log('拉取第 ' + pn + ' 页...');
    let data;
    try {
      data = await signedFetch('/x/space/wbi/arc/search', { mid: mid, ps: 30, pn: pn, order: 'pubdate' });
    } catch (e) {
      console.warn('[B站同步] 第 ' + pn + ' 页请求异常：' + e.message);
      break;
    }
    if (!data || data.code !== 0 || !data.data || !data.data.list) {
      console.warn('[B站同步] 第 ' + pn + ' 页无数据（code=' + (data && data.code) + '）。');
      if (pn === 1) {
        console.error('[B站同步] 首页就失败，可能是签名或风控问题。请稍后重试，或用平台的「粘贴链接」方式。');
        return;
      }
      break;
    }
    const vlist = data.data.list.vlist || [];
    total = (data.data.page && data.data.page.count) || vlist.length;
    if (vlist.length === 0) break;
    for (const v of vlist) {
      videos.push({
        bvid: v.bvid,
        title: v.title,
        created: v.created,
        play: v.play,
        comment: v.comment,
        length: v.length,
        description: v.description || '',
      });
    }
    if (videos.length >= total) break;
    await new Promise(r => setTimeout(r, 800)); // 页间隔，降低风控概率
  }

  if (videos.length === 0) {
    console.error('[B站同步] 没拉到任何视频。');
    return;
  }
  log('共拉到 ' + videos.length + ' 条视频（账号总计约 ' + total + ' 条）');

  // ---------- 4. 逐条补全互动数据 ----------
  log('正在补全每条视频的播放/点赞/投币/收藏/弹幕...（约 ' + Math.ceil(videos.length * 0.35) + ' 秒）');
  const detailed = [];
  for (let i = 0; i < videos.length; i++) {
    const v = videos[i];
    try {
      const d = await (await fetch(
        'https://api.bilibili.com/x/web-interface/view?bvid=' + v.bvid,
        { credentials: 'include' }
      )).json();
      if (d.code === 0 && d.data) {
        const s = d.data.stat;
        detailed.push({
          bvid: d.data.bvid,
          aid: d.data.aid,
          title: d.data.title,
          owner: d.data.owner ? d.data.owner.name : uname,
          pubdate: d.data.pubdate,
          duration: d.data.duration,
          view: s.view, danmaku: s.danmaku, like: s.like, coin: s.coin,
          favorite: s.favorite, share: s.share, reply: s.reply,
        });
      } else {
        console.warn('[B站同步] ' + v.bvid + ' 详情失败 code=' + d.code);
      }
    } catch (e) {
      console.warn('[B站同步] ' + v.bvid + ' 请求异常：' + e.message);
    }
    if ((i + 1) % 10 === 0) log('  已完成 ' + (i + 1) + '/' + videos.length);
    await new Promise(r => setTimeout(r, 320));
  }

  log('数据补全完成：' + detailed.length + ' 条');

  // ---------- 5. 拉取 UP 主账号统计（粉丝数 / 总获赞 / 投稿数）----------
  // 用 /x/web-interface/card?mid= 一次拿全：card.fans / like_num / archive_count
  // 这个接口比 space/upstat 稳定（后者未登录常返回空对象）且无需 WBI 签名。
  log('正在拉取账号统计（粉丝数 / 总获赞）...');
  let stats = null;
  try {
    const cardResp = await (await fetch(
      'https://api.bilibili.com/x/web-interface/card?mid=' + mid,
      { credentials: 'include' }
    )).json();
    if (cardResp.code === 0 && cardResp.data) {
      const card = cardResp.data.card || {};
      /* ⚠ card.attentions 是「特别关注用户列表」数组，不是数字！
         真正的关注数在 cardResp.data.following（顶层）。
         早期版本误用 card.attentions 导致后端 [long] 强转数组 → 500。
         这里对所有数值字段做 Number() 兜底，非数字一律给 0。 */
      const numOf = v => {
        const n = Number(v);
        return isFinite(n) ? n : 0;
      };
      stats = {
        name: String(card.name || uname || ''),
        face: String(card.face || ''),
        level: numOf(card.level_info && card.level_info.current_level),
        sign: String(card.sign || '').slice(0, 120),
        follower: numOf(card.fans != null ? card.fans : cardResp.data.follower),
        following: numOf(cardResp.data.following),   // ← 用顶层 following，不是 card.attentions
        likeNum: numOf(cardResp.data.like_num),
        archiveCount: numOf(cardResp.data.archive_count),
      };
      log('  粉丝数：' + stats.follower.toLocaleString() +
          ' · 总获赞：' + stats.likeNum.toLocaleString() +
          ' · 投稿数：' + stats.archiveCount.toLocaleString());
    } else {
      console.warn('[B站同步] card 接口返回 code=' + cardResp.code + '，跳过账号统计');
    }
  } catch (e) {
    console.warn('[B站同步] 拉取账号统计失败：' + e.message + '（视频数据仍会正常推送）');
  }

  // ---------- 6. 推送到本地平台 ----------
  log('正在推送到本地平台...');
  try {
    const resp = await fetch(LOCAL_API + '/api/bili/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Pair-Code': String(PAIR_CODE) },
      body: JSON.stringify({
        owner: uname,
        ownerMid: String(mid),
        videos: detailed,
        stats: stats,   // v1.9.5：账号统计（粉丝/总获赞/投稿数）
      }),
    });
    const res = await resp.json();
    if (res.ok) {
      log('%c✓ 同步成功！' + res.count + ' 条视频已推送到本地平台。',
          'color:#4a8f6e;font-weight:bold');
      if (stats) {
        log('  同时带回账号数据：粉丝 ' + Number(stats.follower).toLocaleString() +
            ' · 总获赞 ' + Number(stats.likeNum).toLocaleString());
      }
      console.log('现在回到平台页面，点「拉取待导入数据」即可看到这些视频和账号数据。');
    } else {
      console.error('[B站同步] 推送失败：' + (res.error || '未知错误'));
      console.log('如果是配对码错误，请回平台重新点「生成配对码」。');
    }
  } catch (e) {
    console.error('[B站同步] 无法连接本地平台（' + e.message + '）');
    console.log('请确认：1) 平台已启动（双击「启动数据分析平台.bat」）2) 端口 8765 可访问');
    console.log('');
    console.log('--- 兜底方案：手动复制下面的 JSON 到平台 ---');
    console.log(JSON.stringify({ owner: uname, ownerMid: String(mid), videos: detailed, stats: stats }));
  }
})();
