const DEFAULT_DATA_SOURCE = 'http';
// http API 根地址。127.0.0.1 只用于模拟器；真机调试要换成局域网 IP；正式发布前必须换成 HTTPS 域名。
const DEFAULT_API_BASE = 'http://127.0.0.1:8099';
const DATA_SOURCE_STORAGE_KEY = 'yima.dataSource';
const API_BASE_STORAGE_KEY = 'yima.apiBase';
const DATA_SOURCE_VALUES = ['cloud', 'http', 'dual', 'demo'];
let localApiBaseWarningShown = false;

function readStorage(key) {
  if (typeof wx === 'undefined' || !wx || typeof wx.getStorageSync !== 'function') {
    return undefined;
  }

  try {
    return wx.getStorageSync(key);
  } catch (error) {
    return undefined;
  }
}

module.exports = {
  // 数据源：cloud 保持现状；http 切自有 API；dual 同时调两边比对；demo 供 Node 测试
  get dataSource() {
    const value = readStorage(DATA_SOURCE_STORAGE_KEY);
    return DATA_SOURCE_VALUES.includes(value) ? value : DEFAULT_DATA_SOURCE;
  },
  // http 模式的 API 根地址。真机调试要换成局域网 IP；正式包必须换成 HTTPS 线上域名
  get apiBase() {
    const value = readStorage(API_BASE_STORAGE_KEY);
    const apiBase = typeof value === 'string' && value.trim() !== '' ? value : DEFAULT_API_BASE;
    if (!localApiBaseWarningShown && (apiBase.includes('127.0.0.1') || apiBase.toLowerCase().includes('localhost'))) {
      localApiBaseWarningShown = true;
      console.warn('当前 API 指向本机，正式发布前需改为线上域名');
    }
    return apiBase;
  },
  storageKeys: {
    bootstrap: 'yima.bootstrap.cache',
    // 记录页月数据缓存：值形如 { [monthKey]: { settings, records, monthKey, cachedAt } }
    // 用于进页面先秒渲染上次的日历，再拉云端刷新，避免空白闪烁
    monthData: 'yima.monthData.cache',
    // 洞察页缓存：值形如 { settings, records, summary, cachedAt }
    insights: 'yima.insights.cache',
    // 提醒去重键：值形如 { predictedStartKey: '2026-09-04', shownAt: 'yyyy-mm-dd' }
    // 同一次预测只弹一次；一天最多弹一次
    reminderShown: 'yima.reminder.shown',
    // 自有 HTTP API 的登录态，后端 token 有效期 30 天
    token: 'yima.token'
  }
};
