// App bootstrap 缓存与 token 变更回归测试
// 用法：node tests/app-bootstrap-cache.test.js
const path = require('path');
const config = require('../utils/config');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');

const ROOT = path.resolve(__dirname, '..');
const httpCalls = [];
const rt = createMiniappRuntime(ROOT, (wxMock) => {
  wxMock.setStorageSync(config.storageKeys.token, 'old-token');
  wxMock.setStorageSync(config.storageKeys.bootstrap, {
    user: { openid: 'cached-old-user' },
    settings: { lastPeriodStart: '2026-11-20' }
  });
  wxMock.login = (options) => {
    options.success({ code: 'test-code' });
  };
  wxMock.request = (options) => {
    httpCalls.push(options);
    Promise.resolve().then(() => {
      if (options.url === config.apiBase + '/login') {
        options.success({ data: { token: 'new-token' }, statusCode: 200 });
        return;
      }
      if (options.url === config.apiBase + '/bootstrap') {
        if (options.header.Authorization === 'Bearer old-token') {
          options.success({
            data: {
              user: { openid: 'old-user' },
              settings: { lastPeriodStart: '2026-11-20' }
            },
            statusCode: 200
          });
          return;
        }
        if (options.header.Authorization === 'Bearer new-token') {
          options.success({
            data: {
              user: { openid: 'new-user' },
              settings: { lastPeriodStart: '2026-12-01' }
            },
            statusCode: 200
          });
          return;
        }
      }
      options.success({ data: { error: 'unexpected request' }, statusCode: 500 });
    });
  };
});
const { wxState, appInstance, assertEq, test, summary } = rt;
const api = require('../utils/api');

async function run() {
  console.log('App bootstrap 缓存与 token 变更测试\n');

  await test('换 token 后 bootstrap 内存与持久缓存失效，并重新拉取新身份数据', async () => {
    const first = await appInstance.bootstrap();
    assertEq(first.user.openid, 'old-user', '首次 bootstrap 应返回旧身份');
    assertEq(first.settings.lastPeriodStart, '2026-11-20', '首次 bootstrap 应返回旧设置');
    assertEq(appInstance.globalData.profile.openid, 'old-user', 'globalData.profile 应为旧身份');
    assertEq(httpCalls.filter((call) => call.url === config.apiBase + '/bootstrap').length, 1, '首次 bootstrap 请求一次');

    await api.login();

    assertEq(appInstance._bootstrapPromise, null, '换 token 后应清空 bootstrap Promise 缓存');
    assertEq(appInstance.globalData.profile, null, '换 token 后应清空 profile');
    assertEq(appInstance.globalData.settings, null, '换 token 后应清空 settings');
    assertEq(wxState.storage[config.storageKeys.bootstrap], undefined, '换 token 后应删除持久 bootstrap 缓存');

    const second = await appInstance.bootstrap();
    const bootstrapRequests = httpCalls.filter((call) => call.url === config.apiBase + '/bootstrap');
    assertEq(bootstrapRequests.length, 2, '旧缓存失效后应重新请求 bootstrap');
    assertEq(bootstrapRequests[0].header.Authorization, 'Bearer old-token', '首次请求使用旧 token');
    assertEq(bootstrapRequests[1].header.Authorization, 'Bearer new-token', '重新请求使用新 token');
    assertEq(second.user.openid, 'new-user', '重新 bootstrap 应返回新身份');
    assertEq(second.settings.lastPeriodStart, '2026-12-01', '重新 bootstrap 应返回新设置');
    assertEq(appInstance.globalData.profile.openid, 'new-user', 'globalData.profile 应更新为新身份');
    assertEq(appInstance.globalData.settings.lastPeriodStart, '2026-12-01', 'globalData.settings 应更新为新设置');
  });

  summary('App bootstrap 缓存');
}

run().catch((error) => {
  console.error(error);
  process.exit(1);
});
