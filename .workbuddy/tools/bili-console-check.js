/**
 * B站 登录态自检 + 数据读取脚本（在 B站 页面控制台运行）
 *
 * 原理：SESSDATA 是 HttpOnly，document.cookie 读不到；
 *      但在 bilibili.com 页面里 fetch 同源接口时，浏览器会自动带上 Cookie。
 *      所以这里直接调用 B站 自己的 nav 接口，拿到登录用户信息。
 *
 * 使用方法：
 *   1. 浏览器打开 https://www.bilibili.com 并确认已登录
 *   2. 按 F12 → Console（控制台）
 *   3. 粘贴本文件全部内容，回车
 *   4. 复制输出的 JSON 发给助手
 */
(async function () {
  const out = { ok: false, step: 'init' };

  try {
    // ---- 1. 取登录信息（nav 接口会返回登录用户资料）----
    out.step = 'fetch-nav';
    const navResp = await fetch('https://api.bilibili.com/x/web-interface/nav', {
      credentials: 'include', // 关键：带上 Cookie
    });
    const nav = await navResp.json();

    if (nav.code !== 0) {
      out.error = 'nav 接口返回 code=' + nav.code + ' message=' + nav.message;
      out.hint = '请在 bilibili.com 页面（不是其它站点）运行，并确认已登录';
      console.log(JSON.stringify(out, null, 2));
      return;
    }
    if (!nav.data || !nav.data.isLogin) {
      out.error = '当前浏览器未登录 B站';
      out.hint = '请先在 bilibili.com 登录，再运行本脚本';
      console.log(JSON.stringify(out, null, 2));
      return;
    }

    const u = nav.data;
    out.ok = true;
    out.step = 'done';
    out.user = {
      mid: u.mid,                    // 用户 UID
      uname: u.uname,                // 昵称
      isLogin: u.isLogin,
      money: u.money,                // 硬币
      level_info: u.level_info,      // 等级
      vipStatus: u.vipStatus,        // 大会员状态
      vip_label: u.vip_label ? u.vip_label.text : '',
      face: u.face,                  // 头像（URL，不含隐私）
      sign: (u.sign || '').slice(0, 40),
    };

    // ---- 2. 顺便拉一次自己的粉丝/获赞数据 ----
    out.step = 'fetch-stat';
    try {
      const statResp = await fetch(
        'https://api.bilibili.com/x/relation/stat?vmid=' + u.mid,
        { credentials: 'include' }
      );
      const stat = await statResp.json();
      if (stat.code === 0) {
        out.relation = {
          follower: stat.data.follower,   // 粉丝数
          following: stat.data.following, // 关注数
        };
      }
      const upResp = await fetch(
        'https://api.bilibili.com/x/space/upstat?mid=' + u.mid,
        { credentials: 'include' }
      );
      const up = await upResp.json();
      if (up.code === 0) {
        out.upstat = {
          archive_view: up.data.archive ? up.data.archive.view : 0, // 总播放
          likes: up.data.likes,                                     // 总获赞
        };
      }
    } catch (e) {
      out.stat_error = e.message;
    }

    // ---- 3. 给出结论 ----
    console.log('========================================');
    console.log('B站 登录态验证成功');
    console.log('========================================');
    console.log('UID     :', out.user.mid);
    console.log('昵称    :', out.user.uname);
    console.log('粉丝数  :', out.relation ? out.relation.follower : '(未取到)');
    console.log('总获赞  :', out.upstat ? out.upstat.likes : '(未取到)');
    console.log('========================================');
    console.log('');
    console.log('【请复制下面这段 JSON 发给助手】');
    console.log(JSON.stringify(out, null, 2));
  } catch (e) {
    out.error = e.message;
    out.hint = '如果是在非 bilibili.com 页面运行，CORS 会拦截；请到 bilibili.com 页面重试';
    console.log(JSON.stringify(out, null, 2));
  }
})();
