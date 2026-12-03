// 小程序前端 → 数据源的薄封装
// 上线策略：
//   - cloud：真机 / 开发者工具调云函数，失败直接抛出，
//     由页面自行 try/catch（不做静默 fallback，避免"线上失败偷偷变成假数据"）
//   - http：调自有 HTTP API，并用 token 自动处理 401
//   - dual：云函数和 HTTP 都调用并比对，发现契约漂移只告警，不改变云函数结果
//   - demo：Node 测试环境走 utils/demo.js 的内存实现，
//     让 tests/*.test.js 能在纯 Node 里跑
const demo = require('./demo');
const config = require('./config');
const http = require('./http');
const { buildInsightsSummary } = require('../lib/cycle');

function isCloudAvailable() {
  return typeof wx !== 'undefined' && wx.cloud && typeof wx.cloud.callFunction === 'function';
}

const httpMappings = {
  bootstrap: () => ({ method: 'GET', path: '/bootstrap' }),
  getMonthData: (data) => ({ method: 'GET', path: `/records?month=${encodeURIComponent(data.monthKey || '')}` }),
  getInsights: () => ({ method: 'GET', path: '/insights' }),
  saveRecord: (data) => ({ method: 'POST', path: '/records', data }),
  saveSettings: (data) => ({ method: 'POST', path: '/settings', data }),
  resetRecords: () => ({ method: 'POST', path: '/records/reset', data: {} }),
  chat: (data) => ({
    method: 'POST',
    path: '/chat',
    data: { question: data.question, history: data.history || [] }
  }),
  getChatQuota: () => ({ method: 'GET', path: '/chat/quota' }),
  saveChatKey: (data) => ({ method: 'POST', path: '/chat/key', data }),
  deleteChatKey: () => ({ method: 'DELETE', path: '/chat/key', data: {} })
};

function normalizeForCompare(value) {
  return JSON.stringify(value, (key, item) => {
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      return Object.keys(item).sort().reduce((result, currentKey) => {
        result[currentKey] = item[currentKey];
        return result;
      }, {});
    }
    return item;
  });
}

async function callHttp(name, data = {}) {
  const mapping = httpMappings[name];
  if (!mapping) {
    throw new Error(`missing HTTP mapping for ${name}`);
  }
  return http.request(mapping(data));
}

async function callDemo(name, data = {}) {
  const fallback = demo[name];
  if (typeof fallback !== 'function') {
    throw new Error(`missing implementation for ${name}`);
  }
  return fallback(data);
}

async function callCloud(name, data = {}) {
  if (config.dataSource === 'http') {
    return callHttp(name, data);
  }

  if (config.dataSource === 'demo') {
    return callDemo(name, data);
  }

  if (config.dataSource === 'dual') {
    if (!isCloudAvailable()) {
      throw new Error('dual data source requires wx.cloud');
    }
    const [cloudResult, httpResult] = await Promise.all([
      wx.cloud.callFunction({ name, data }),
      callHttp(name, data)
    ]);
    if (!cloudResult || cloudResult.result === undefined) {
      throw new Error(`cloud function ${name} returned empty result`);
    }
    if (normalizeForCompare(cloudResult.result) !== normalizeForCompare(httpResult)) {
      console.warn('[契约漂移]', name, { cloud: cloudResult.result, http: httpResult });
    }
    return cloudResult.result;
  }

  if (isCloudAvailable()) {
    // 云函数调用失败就抛出，不再回落到 demo。
    // 页面调用方要用 try/catch + wx.showToast 兜底。
    const result = await wx.cloud.callFunction({ name, data });
    if (!result || result.result === undefined) {
      throw new Error(`cloud function ${name} returned empty result`);
    }
    return result.result;
  }

  // cloud 数据源在 Node 测试环境专用分支：直接走 demo 内存实现
  return callDemo(name, data);
}

async function bootstrap() {
  const result = await callCloud('bootstrap');
  return {
    user: result.user || null,
    settings: result.settings || null
  };
}

async function saveSettings(payload) {
  return callCloud('saveSettings', payload);
}

async function saveRecord(payload) {
  return callCloud('saveRecord', payload);
}

async function getMonthData(payload) {
  const result = await callCloud('getMonthData', payload);
  return {
    settings: result.settings || null,
    records: result.records || [],
    monthKey: result.monthKey || payload.monthKey || ''
  };
}

async function getInsights(payload) {
  const result = await callCloud('getInsights', payload);
  if (result && !result.summary) {
    return {
      ...result,
      summary: buildInsightsSummary(result.records || [], result.settings || {})
    };
  }
  return result;
}

async function resetRecords(payload) {
  return callCloud('resetRecords', payload);
}

async function chat(question, history = []) {
  return callCloud('chat', { question, history });
}

async function getChatQuota() {
  return callCloud('getChatQuota');
}

async function saveChatKey(provider, apiKey) {
  return callCloud('saveChatKey', { provider, apiKey });
}

async function deleteChatKey() {
  return callCloud('deleteChatKey');
}

async function login() {
  if (config.dataSource === 'cloud') {
    return callCloud('login');
  }
  return http.exchangeToken();
}

module.exports = {
  bootstrap,
  callCloud,
  chat,
  getChatQuota,
  getInsights,
  getMonthData,
  login,
  resetRecords,
  saveChatKey,
  deleteChatKey,
  saveRecord,
  saveSettings
};
