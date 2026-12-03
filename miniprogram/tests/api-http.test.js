// HTTP 数据源契约测试
// 用法：node tests/api-http.test.js
const config = require('../utils/config');
const api = require('../utils/api');

// ---------- 极简 runner ----------
const stats = { passed: 0, failed: 0, failures: [] };
function assert(cond, msg) {
  if (!cond) throw new Error(msg || 'assertion failed');
}
function assertEq(actual, expected, msg) {
  if (actual !== expected) {
    throw new Error(`${msg || 'not equal'}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}
async function test(name, fn) {
  try {
    await fn();
    stats.passed++;
    console.log(`  ✓ ${name}`);
  } catch (err) {
    stats.failed++;
    stats.failures.push({ name, err });
    console.log(`  ✗ ${name}\n    ${err.message}`);
  }
}

function createWx({ handler, loginCode = 'test-code', loginHandler } = {}) {
  const storage = {};
  const requests = [];
  const logins = [];
  global.wx = {
    storage,
    requests,
    logins,
    setStorageSync(key, value) { storage[key] = value; },
    getStorageSync(key) { return storage[key]; },
    removeStorageSync(key) { delete storage[key]; },
    request(options) {
      requests.push(options);
      Promise.resolve().then(() => handler(options, requests.length, options.success, options.fail));
    },
    login(options) {
      logins.push(options);
      Promise.resolve().then(() => {
        if (loginHandler) {
          loginHandler(options, logins.length);
          return;
        }
        options.success({ code: loginCode });
      });
    },
    cloud: undefined
  };
}

function respondWith(data, statusCode = 200) {
  return (options, index, success) => {
    void index;
    success({ data, statusCode });
  };
}

async function waitForRequests(count) {
  for (let i = 0; i < 50 && global.wx.requests.length < count; i++) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function run() {
  console.log('HTTP 数据源契约测试\n');

  await test('六个业务方法映射到正确的 method + path，并带 Bearer token', async () => {
    const cloudResult = {
      settings: { avgCycleDays: 30 },
      records: [{ date: '2026-08-01' }],
      user: { openid: 'openid' }
    };
    createWx({ handler: respondWith(cloudResult) });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'stored-token';

    const payload = { monthKey: '2026-08', date: '2026-08-01', avgCycleDays: 30 };
    await api.bootstrap();
    await api.getMonthData(payload);
    await api.getInsights(payload);
    await api.saveRecord(payload);
    await api.saveSettings(payload);
    await api.resetRecords();
    await waitForRequests(6);

    const expected = [
      ['GET', '/bootstrap'],
      ['GET', '/records?month=2026-08'],
      ['GET', '/insights'],
      ['POST', '/records'],
      ['POST', '/settings'],
      ['POST', '/records/reset']
    ];
    assertEq(global.wx.requests.length, 6, '请求数量');
    global.wx.requests.forEach((request, index) => {
      assertEq(request.method, expected[index][0], `${expected[index][1]} method`);
      assertEq(request.url, config.apiBase + expected[index][1], `${expected[index][1]} path`);
      assertEq(request.header.Authorization, 'Bearer stored-token', `${expected[index][1]} token`);
      assertEq(request.timeout, 60000, `${expected[index][1]} timeout`);
    });
    assertEq(JSON.stringify(global.wx.requests[3].data), JSON.stringify(payload), 'saveRecord body');
    assertEq(JSON.stringify(global.wx.requests[4].data), JSON.stringify(payload), 'saveSettings body');
    assertEq(JSON.stringify(global.wx.requests[5].data), JSON.stringify({}), 'resetRecords body');
  });

  await test('非 2xx 响应抛错，消息包含状态码和服务端 error', async () => {
    createWx({ handler: respondWith({ error: 'server exploded' }, 500) });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'stored-token';

    let error = null;
    try {
      await api.bootstrap();
    } catch (caught) {
      error = caught;
    }
    assert(error instanceof Error, '应抛出 Error');
    assert(error.message.includes('500'), '错误消息应含状态码');
    assert(error.message.includes('server exploded'), '错误消息应含服务端 error');
  });

  await test('chat 请求会携带最近对话历史', async () => {
    createWx({ handler: respondWith({ answer: '回答' }) });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'stored-token';
    const history = [
      { role: 'user', content: '上次月经什么时候来的' },
      { role: 'assistant', content: '上次是 11 月 3 日' }
    ];

    await api.chat('那下次大概什么时候', history);
    await waitForRequests(1);

    assertEq(global.wx.requests[0].method, 'POST', 'chat method');
    assertEq(global.wx.requests[0].url, config.apiBase + '/chat', 'chat path');
    assertEq(
      JSON.stringify(global.wx.requests[0].data),
      JSON.stringify({ question: '那下次大概什么时候', history }),
      'chat body'
    );
  });

  await test('401 后清 token、重新 wx.login 换 token 并只重试一次', async () => {
    const responses = [
      { data: { error: 'token expired' }, statusCode: 401 },
      { data: { token: 'new-token', openid: 'openid', user: { openid: 'openid' } }, statusCode: 200 },
      { data: { user: { openid: 'openid' }, settings: { avgCycleDays: 30 } }, statusCode: 200 }
    ];
    createWx({ handler: (options, index, success) => success(responses[index - 1]) });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'expired-token';

    const result = await api.bootstrap();
    assertEq(result.user.openid, 'openid', 'bootstrap 返回 user');
    assertEq(global.wx.logins.length, 1, '只 wx.login 一次');
    assertEq(global.wx.requests.length, 3, '一次换 token + 一次重试');
    assertEq(global.wx.requests[1].url, config.apiBase + '/login', '换 token 地址');
    assertEq(global.wx.requests[1].data.code, 'test-code', 'login code');
    assertEq(global.wx.requests[2].header.Authorization, 'Bearer new-token', '重试新 token');
    assertEq(global.wx.storage[config.storageKeys.token], 'new-token', '新 token 已存储');
  });

  await test('401 换 token 后原请求仍失败时不继续重试', async () => {
    const responses = [
      { data: { error: 'token expired' }, statusCode: 401 },
      { data: { token: 'new-token' }, statusCode: 200 },
      { data: { error: 'still expired' }, statusCode: 401 }
    ];
    createWx({ handler: (options, index, success) => success(responses[index - 1]) });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'expired-token';

    let error = null;
    try {
      await api.getInsights();
    } catch (caught) {
      error = caught;
    }
    assert(error.message.includes('401'), '最终错误应含 401');
    assertEq(global.wx.logins.length, 1, '不应再次 wx.login');
    assertEq(global.wx.requests.length, 3, '不应第三次请求原接口');
  });

  await test('并发两个请求同时 401 时只刷新一次，并各自用新 token 重试成功', async () => {
    createWx({
      handler: (options, index, success) => {
        void index;
        if (options.url === config.apiBase + '/login') {
          success({ data: { token: 'new-token' }, statusCode: 200 });
          return;
        }
        if (options.header.Authorization === 'Bearer expired-token') {
          success({ data: { error: 'token expired' }, statusCode: 401 });
          return;
        }
        if (options.url === config.apiBase + '/insights') {
          success({ data: { settings: { avgCycleDays: 30 }, records: [] }, statusCode: 200 });
          return;
        }
        if (options.url === config.apiBase + '/records?month=2026-08') {
          success({ data: { settings: { avgCycleDays: 30 }, records: [], monthKey: '2026-08' }, statusCode: 200 });
          return;
        }
        success({ data: { error: 'unexpected request' }, statusCode: 500 });
      }
    });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'expired-token';

    const [insights, month] = await Promise.all([
      api.getInsights(),
      api.getMonthData({ monthKey: '2026-08' })
    ]);

    const loginRequests = global.wx.requests.filter((request) => request.url === config.apiBase + '/login');
    const retryRequests = global.wx.requests.filter((request) => request.header.Authorization === 'Bearer new-token');
    assertEq(global.wx.logins.length, 1, '并发 401 只应 wx.login 一次');
    assertEq(loginRequests.length, 1, '并发 401 只应 POST /login 一次');
    assertEq(retryRequests.length, 2, '两个原请求都应使用新 token 重试');
    assertEq(insights.settings.avgCycleDays, 30, '洞察请求重试成功');
    assertEq(month.monthKey, '2026-08', '月数据请求重试成功');
  });

  await test('换 token 失败会重置刷新 Promise，下一次 401 能再次刷新', async () => {
    let loginAttempts = 0;
    createWx({
      handler: (options, index, success) => {
        void index;
        if (options.url === config.apiBase + '/login') {
          loginAttempts++;
          if (loginAttempts === 1) {
            success({ data: { error: 'login exploded' }, statusCode: 500 });
            return;
          }
          success({ data: { token: 'recovered-token' }, statusCode: 200 });
          return;
        }
        if (!options.header.Authorization || options.header.Authorization === 'Bearer expired-token') {
          success({ data: { error: 'token expired' }, statusCode: 401 });
          return;
        }
        success({ data: { settings: { avgCycleDays: 31 }, records: [] }, statusCode: 200 });
      }
    });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'expired-token';

    let firstError = null;
    try {
      await api.getInsights();
    } catch (error) {
      firstError = error;
    }
    assertEq(firstError && firstError.statusCode, 500, '首次刷新失败应抛 /login 500');
    assertEq(global.wx.logins.length, 1, '首次失败只 wx.login 一次');

    const result = await api.getInsights();
    const loginRequests = global.wx.requests.filter((request) => request.url === config.apiBase + '/login');
    assertEq(global.wx.logins.length, 2, '下一次 401 应再次 wx.login');
    assertEq(loginRequests.length, 2, '下一次 401 应再次 POST /login');
    assertEq(result.settings.avgCycleDays, 31, '第二次刷新后的请求应成功');
  });

  await test('wx.login 失败也会重置刷新 Promise，下一次 401 能再次刷新', async () => {
    createWx({
      loginHandler: (options, attempt) => {
        if (attempt === 1) {
          options.fail(new Error('wx.login failed'));
          return;
        }
        options.success({ code: 'retry-code' });
      },
      handler: (options, index, success) => {
        void index;
        if (options.url === config.apiBase + '/login') {
          assertEq(options.data.code, 'retry-code', '第二次 wx.login 的 code 应被使用');
          success({ data: { token: 'recovered-token' }, statusCode: 200 });
          return;
        }
        if (!options.header.Authorization || options.header.Authorization === 'Bearer expired-token') {
          success({ data: { error: 'token expired' }, statusCode: 401 });
          return;
        }
        success({ data: { settings: { avgCycleDays: 32 }, records: [] }, statusCode: 200 });
      }
    });
    global.wx.storage['yima.dataSource'] = 'http';
    global.wx.storage[config.storageKeys.token] = 'expired-token';

    let firstError = null;
    try {
      await api.getInsights();
    } catch (error) {
      firstError = error;
    }
    assert(firstError && firstError.message.includes('wx.login failed'), '首次刷新应抛 wx.login 错误');
    assertEq(global.wx.logins.length, 1, '首次失败只 wx.login 一次');

    const result = await api.getInsights();
    const loginRequests = global.wx.requests.filter((request) => request.url === config.apiBase + '/login');
    assertEq(global.wx.logins.length, 2, '下一次 401 应再次 wx.login');
    assertEq(loginRequests.length, 1, '第二次登录成功后才请求 /login');
    assertEq(result.settings.avgCycleDays, 32, '第二次刷新后的请求应成功');
  });

  await test('dual 结果不一致时告警，但返回云函数结果', async () => {
    const originalWarn = console.warn;
    const warnings = [];
    console.warn = (...args) => warnings.push(args);
    const cloudResult = { settings: { avgCycleDays: 30 }, records: [{ date: '2026-08-01' }] };
    const httpResult = { settings: { avgCycleDays: 29 }, records: [] };
    createWx({ handler: respondWith(httpResult) });
    global.wx.storage['yima.dataSource'] = 'dual';
    global.wx.cloud = {
      callFunction(options) {
        return Promise.resolve({ result: cloudResult });
      }
    };

    try {
      const result = await api.getMonthData({ monthKey: '2026-08' });
      assertEq(result.settings.avgCycleDays, 30, '应返回 cloud 设置');
      assertEq(warnings.length, 1, '应告警一次');
      assertEq(warnings[0][0], '[契约漂移]', '告警前缀');
      assertEq(warnings[0][1], 'getMonthData', '告警云函数名');
      assertEq(warnings[0][2].cloud, cloudResult, '告警 cloud 结果');
      assertEq(warnings[0][2].http, httpResult, '告警 http 结果');
    } finally {
      console.warn = originalWarn;
    }
  });

  global.wx.removeStorageSync('yima.dataSource');
  console.log(`\nHTTP 数据源契约 — ${stats.passed} passed, ${stats.failed} failed`);
  if (stats.failed) {
    for (const failure of stats.failures) {
      console.log(`\nFAIL: ${failure.name}\n${failure.err.stack}`);
    }
    process.exit(1);
  }
}

run().catch((error) => {
  console.error(error);
  process.exit(1);
});
