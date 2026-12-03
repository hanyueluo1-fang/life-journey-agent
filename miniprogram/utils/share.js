// 分享能力统一配置 + 「复制链接」工具
// 说明：
//   1. 分享给好友：页面定义 onShareAppMessage，右上角「···」菜单和
//      <button open-type="share"> 都会走它
//   2. 分享到朋友圈：页面定义 onShareTimeline，右上角「···」菜单会出现「分享到朋友圈」
//   3. 复制链接：小程序本身没有可直接在浏览器打开的 H5 链接，这里复制一段带入口提示的分享文案；
//      如需生成真正的 URL Link / URL Scheme（任意环境可打开），需后端用 appid+secret 调微信
//      开放接口，可在云函数里实现后再替换 buildShareLinkText。
const SHARE_CONFIG = {
  title: '姨妈记录',
  desc: '记录经期、运动与身体状态，随时查看周期记录。',
  // 分享卡片点开后进入的页面路径（默认首页记录页）
  path: 'pages/record/index',
  // 分享卡片封面图（5:4，建议 500x400）。注意必须是相对项目根的相对路径，不能以 '/' 开头，
  // 也不能填绝对磁盘路径或 http(s) 远程图，否则 onShareTimeline / onShareAppMessage 拿到 path
  // 后找不到图，iOS 真机会整张图消失只剩占位。
  imageUrl: 'images/share.png'
};

// 生成 onShareAppMessage / onShareTimeline 的返回对象
function getShareMessage(options = {}) {
  const message = {
    title: options.title || SHARE_CONFIG.title,
    path: options.path || SHARE_CONFIG.path,
    imageUrl: options.imageUrl || SHARE_CONFIG.imageUrl
  };
  // 自检：发现 imageUrl 用了错误的绝对/根路径时立刻抛错，避免在 dev tools 看到 broken-icon
  // 排查不出问题时，console 里会看到这行 + 实际拿到的 imageUrl
  if (typeof wx !== 'undefined' && typeof wx.getFileSystemManager === 'function') {
    try {
      const fsm = wx.getFileSystemManager();
      fsm.access({
        path: message.imageUrl,
        success: () => console.log('[share] cover image ok:', message.imageUrl),
        fail: (err) => console.warn('[share] cover image NOT FOUND:', message.imageUrl, err)
      });
    } catch (e) {
      // 静默，不影响分享主流程
    }
  }
  return message;
}

// 生成「复制链接」要写入剪贴板的文本
function buildShareLinkText(options = {}) {
  const title = options.title || SHARE_CONFIG.title;
  const desc = options.desc || SHARE_CONFIG.desc;
  const path = options.path || SHARE_CONFIG.path;
  return `${title}\n${desc}\n微信搜索小程序「姨妈记录」即可使用（入口路径：${path}）`;
}

// 在当前页面显式开启右上角分享菜单（包含「转发给朋友」「分享到朋友圈」）
// 说明：App.onLaunch 里调用一次可全局生效，但真机上在每个页面 onShow 里再调用一次更稳，
//       尤其从后台切回、页面切换后不易丢状态。
function enableShareMenu() {
  if (typeof wx === 'undefined' || typeof wx.showShareMenu !== 'function') {
    return;
  }
  try {
    wx.showShareMenu({
      withShareTicket: true,
      menus: ['shareAppMessage', 'shareTimeline']
    });
  } catch (error) {
    console.warn('enableShareMenu failed', error);
  }
}

// 复制分享文案到剪贴板，返回 Promise
function copyShareLink(options = {}) {
  return new Promise((resolve, reject) => {
    if (typeof wx === 'undefined' || typeof wx.setClipboardData !== 'function') {
      reject(new Error('clipboard unavailable'));
      return;
    }
    const text = buildShareLinkText(options);
    wx.setClipboardData({
      data: text,
      success: () => resolve(text),
      fail: reject
    });
  });
}

module.exports = {
  SHARE_CONFIG,
  getShareMessage,
  buildShareLinkText,
  copyShareLink,
  enableShareMenu
};
