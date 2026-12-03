const config = require('./config');

// 401 刷新在模块内共享：并发请求同时过期时只允许一次 wx.login + POST /login。
let tokenRefreshPromise = null;

// wx.request 的 Promise 包装，只负责收发，不处理 401 重试
function sendRequest({ method, path, data, header = {} }) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: config.apiBase + path,
      method,
      data,
      timeout: 60000,
      header,
      success: resolve,
      fail: reject
    });
  });
}

function getToken() {
  return wx.getStorageSync(config.storageKeys.token) || null;
}

function setToken(token) {
  wx.setStorageSync(config.storageKeys.token, token);
}

function clearToken() {
  wx.removeStorageSync(config.storageKeys.token);
}

function invalidateAppSession() {
  try {
    if (typeof getApp !== 'function') {
      return;
    }
    const app = getApp();
    if (app && typeof app.invalidateSession === 'function') {
      app.invalidateSession();
    }
  } catch (error) {
    console.warn('invalidate app session failed', error);
  }
}

function wxLogin() {
  return new Promise((resolve, reject) => {
    wx.login({
      success: resolve,
      fail: reject
    });
  });
}

function requestError(response) {
  const body = response && response.data;
  const serverError = body && body.error;
  const error = new Error(`HTTP ${response.statusCode}: ${serverError || 'request failed'}`);
  error.statusCode = response ? response.statusCode : 0;
  error.code = body && body.code;
  error.body = body;
  return error;
}

async function exchangeToken() {
  const loginResult = await wxLogin();
  if (!loginResult || !loginResult.code) {
    throw new Error('wx.login returned empty code');
  }

  const response = await sendRequest({
    method: 'POST',
    path: '/login',
    data: { code: loginResult.code }
  });
  if (!response || response.statusCode < 200 || response.statusCode >= 300) {
    throw requestError(response);
  }
  if (!response.data || !response.data.token) {
    throw new Error('HTTP login returned empty token');
  }

  const nextToken = response.data.token;
  const previousToken = getToken();
  setToken(nextToken);
  if (nextToken !== previousToken) {
    invalidateAppSession();
  }
  return response.data;
}

function refreshTokenOnce() {
  if (tokenRefreshPromise) {
    return tokenRefreshPromise;
  }

  clearToken();
  tokenRefreshPromise = exchangeToken().then(
    (result) => {
      tokenRefreshPromise = null;
      return result;
    },
    (error) => {
      tokenRefreshPromise = null;
      throw error;
    }
  );
  return tokenRefreshPromise;
}

async function request({ method = 'GET', path, data }) {
  const token = getToken();
  const header = token ? { Authorization: `Bearer ${token}` } : {};
  let response = await sendRequest({ method, path, data, header });

  // 401 只刷新一次：换 token 后重发原请求；第二次仍 401 就抛错，避免循环
  if (response && response.statusCode === 401) {
    // 其他并发请求可能已经换完 token：token 已变且没有进行中的刷新时直接重试。
    if (tokenRefreshPromise || getToken() === token) {
      await refreshTokenOnce();
    }
    const nextToken = getToken();
    response = await sendRequest({
      method,
      path,
      data,
      header: nextToken ? { Authorization: `Bearer ${nextToken}` } : {}
    });
  }

  if (!response || response.statusCode < 200 || response.statusCode >= 300) {
    throw requestError(response);
  }
  return response.data;
}

module.exports = {
  exchangeToken,
  request
};
