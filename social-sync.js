/**
 * ============================================================
 *  抖音 / 小红书 帖子数据抓取脚本  ·  数据分析平台 v2.6.2
 * ============================================================
 *
 *  用途：你在平台「调研工作台 → 录入样本 → ⚡ 自动抓取填表」得到配对码后，
 *        在已经登录的 抖音 / 小红书 帖子页面（如 explore 页 / 视频页）运行本脚本，
 *        由浏览器自己发请求（自动带登录 Cookie），抓取当前帖子的真实数据
 *        （标题 / 作者 / 粉丝数 / 点赞 / 收藏 / 评论 / 发布时间 / 简介），
 *        推送回本地 8765 端口，平台自动填入样本表单。
 *
 *  为什么需要这个脚本？
 *    抖音 / 小红书 没有像 B站 那样的公开免登录接口，网页版数据大多需要登录态
 *    （尤其是小红书笔记的点赞/收藏数）。而登录 Cookie 是 HttpOnly + 加密（Edge
 *    App-Bound），外部程序读不到；唯一可行且合规的方式是让浏览器自己发请求。
 *
 *  使用方法：
 *    1. 平台「调研工作台 → 录入样本」粘贴帖子链接 → 点「⚡ 自动抓取填表」，
 *       按提示得到 6 位配对码与本脚本内容。
 *    2. 在新标签页打开那条帖子的链接（确保已登录、页面能正常显示帖子）。
 *    3. 按 F12 → Console（控制台）→ 粘贴脚本，把 PAIR_CODE 改成配对码，回车。
 *    4. 等它提示「✓ 已推送」，回到平台页面，样本表单即自动填好真实数据。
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
  const LOG_PREFIX = '%c[社交抓取]';
  const LOG_STYLE = 'color:#fe2c55;font-weight:bold';
  const log = (...a) => console.log(LOG_PREFIX, LOG_STYLE, ...a);

  if (!/^\d{6}$/.test(String(PAIR_CODE))) {
    console.error('[社交抓取] 配对码格式不对，应为 6 位数字。请到平台页面点「⚡ 自动抓取填表」重新获取。');
    return;
  }

  // ---------- 0. 判断所在平台 ----------
  let platform = '';
  let host = window.location.hostname;
  if (/(^|\.)xiaohongshu\.com$/.test(host)) platform = 'xhs';
  else if (/(^|\.)douyin\.com$/.test(host) || /(^|\.)iesdouyin\.com$/.test(host)) platform = 'dy';
  if (!platform) {
    console.error('[社交抓取] 请在 小红书(xiaohongshu.com) 或 抖音(douyin.com) 的帖子页面运行本脚本。（当前域名：' + host + '）');
    return;
  }
  const platName = platform === 'xhs' ? '小红书' : '抖音';
  log('已识别平台：' + platName);

  // ---------- 1. 按平台提取帖子信息 ----------
  async function scrapeXhs() {
    const url = location.href;
    // 优先从 __INITIAL_STATE__ 全局对象读（小红书登录态下该对象含完整笔记数据）
    if (window.__INITIAL_STATE__) {
      try {
        const st = window.__INITIAL_STATE__;
        const n = st.note || st.v2NoteData || st.detail || null;
        if (n && n.noteDetailMap) {
          // 新版结构：noteDetailMap 里按 noteId 存
          const key = Object.keys(n.noteDetailMap)[0];
          if (key && n.noteDetailMap[key]) {
            const nd = n.noteDetailMap[key].note || {};
            const note = nd.note || nd;
            const user = (note.user || {}).nickname || '';
            const title = (nd.title || note.title || note.desc || '').trim();
            const likeCount = note.interactInfo ? note.interactInfo.likedCount : '';
            const saveCount = note.interactInfo ? (note.interactInfo.collectedCount != null ? note.interactInfo.collectedCount : note.interactInfo.collected) : '';
            const commentCount = note.interactInfo ? note.interactInfo.commentCount : '';
            const pubTime = note.timeInfo ? (note.timeInfo.timestamp ? new Date(Number(note.timeInfo.timestamp) * 1000).toISOString().slice(0,10) : '') : '';
            const desc = note.desc || '';
            return { title, author: user, followers: '', likes: likeCount, saves: saveCount, comments: commentCount, pubDate: pubTime, desc };
          }
        }
        if (st.note && st.note.title) {
          const note = st.note;
          const likeCount = note.interactInfo ? note.interactInfo.likedCount : '';
          return {
            title: (note.title || '').trim(),
            author: (note.user || {}).nickname || '',
            followers: '',
            likes: likeCount,
            saves: note.interactInfo ? (note.interactInfo.collectedCount != null ? note.interactInfo.collectedCount : note.interactInfo.collected) : '',
            comments: note.interactInfo ? note.interactInfo.commentCount : '',
            pubDate: note.timeInfo ? (note.timeInfo.timestamp ? new Date(Number(note.timeInfo.timestamp) * 1000).toISOString().slice(0,10) : '') : '',
            desc: note.desc || ''
          };
        }
      } catch (e) { console.warn('[社交抓取] __INITIAL_STATE__ 解析失败：' + e.message); }
    }
    // DOM 兜底：从页面元素读
    try {
      const title = (document.title || '').replace(/ - 小红书.*$/i, '').trim()
        || (document.querySelector('#detail-desc, .title, h1') || {}).textContent || '';
      const author = (document.querySelector('.author-wrapper .username, .user-name, [class*="author"] a') || {}).textContent || '';
      const likeText = [];
      document.querySelectorAll('.engage-bar .engage-item, [class*="like"]').forEach(el => {
        const t = (el.textContent || '').trim();
        if (/^[0-9.万k]+$/.test(t)) likeText.push(t);
      });
      return {
        title, author: (author || '').trim(), followers: '',
        likes: likeText[0] || '', saves: likeText[1] || '', comments: likeText[2] || '',
        pubDate: '', desc: ''
      };
    } catch (e) {
      throw new Error('小红书页面解析失败：' + e.message);
    }
  }

  async function scrapeDy() {
    const url = location.href;
    // 抖音 SSR 数据在 window._ROUTER_DATA 或 __RENDER_DATA__
    if (window._ROUTER_DATA) {
      try {
        const rd = window._ROUTER_DATA;
        const loader = rd.loaderData || {};
        const vd = loader['video_(id)/page'] || loader['video_id'] || null;
        if (vd && vd.videoInfoRes && vd.videoInfoRes.item_list && vd.videoInfoRes.item_list[0]) {
          const v = vd.videoInfoRes.item_list[0];
          const stats = v.statistics || {};
          const author = (v.author || {}).nickname || '';
          const aut = (v.author || {});
          return {
            title: (v.desc || '').slice(0, 200),
            author,
            followers: aut.follower_count != null ? aut.follower_count : '',
            likes: stats.digg_count != null ? stats.digg_count : '',
            saves: stats.collect_count != null ? stats.collect_count : '',
            comments: stats.comment_count != null ? stats.comment_count : '',
            pubDate: v.create_time ? new Date(Number(v.create_time) * 1000).toISOString().slice(0,10) : '',
            desc: (v.desc || '').slice(0, 300)
          };
        }
      } catch (e) { console.warn('[社交抓取] _ROUTER_DATA 解析失败：' + e.message); }
    }
    // DOM 兜底
    try {
      const title = (document.title || '').trim();
      const author = (document.querySelector('.author-panel .name, [class*="author"] .name') || {}).textContent || '';
      const likes = (document.querySelector('[data-e2e="like-count"], .action-item .count') || {}).textContent || '';
      return { title, author: (author || '').trim(), followers: '', likes: (likes || '').trim(), saves: '', comments: '', pubDate: '', desc: '' };
    } catch (e) {
      throw new Error('抖音页面解析失败：' + e.message);
    }
  }

  let data;
  try {
    data = platform === 'xhs' ? await scrapeXhs() : await scrapeDy();
  } catch (e) {
    console.error('[社交抓取] ' + e.message);
    console.log('兜底：请手动在页面确认能看到帖子的 标题 / 作者 / 点赞数，然后复制到平台的样本表单里。');
    return;
  }
  if (!data.title) {
    console.error('[社交抓取] 没能从页面读到帖子标题。请在帖子详情页运行（不是列表页/首页）。');
    return;
  }
  log('已读到帖子：' + data.title.slice(0, 30) + (data.title.length > 30 ? '…' : ''));
  if (data.likes) log('点赞：' + data.likes + ' · 收藏：' + (data.saves || '—') + ' · 评论：' + (data.comments || '—'));

  // ---------- 2. 推送到本地平台 ----------
  try {
    const resp = await fetch(LOCAL_API + '/api/social/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Pair-Code': String(PAIR_CODE) },
      body: JSON.stringify(Object.assign({ platform }, data, { url: location.href })),
    });
    const res = await resp.json();
    if (res.ok) {
      console.log('%c✓ 抓取成功！已推送「' + data.title.slice(0, 24) + '」到本地平台。', 'color:#4a8f6e;font-weight:bold');
      console.log('现在回到平台页面，样本表单里的字段会自动填好。');
    } else {
      console.error('[社交抓取] 推送失败：' + (res.error || '未知错误'));
      console.log('如果配对码失效，请回平台重新点「⚡ 自动抓取填表」。');
    }
  } catch (e) {
    console.error('[社交抓取] 无法连接本地平台（' + e.message + '）');
    console.log('请确认：1) 平台已启动（双击「启动数据分析平台.bat」） 2) 端口 8765 可访问');
    console.log('--- 兜底：手动复制下面 JSON 到平台（如浏览器无法直连本机）---');
    console.log(JSON.stringify(Object.assign({ platform }, data, { url: location.href })));
  }
})();