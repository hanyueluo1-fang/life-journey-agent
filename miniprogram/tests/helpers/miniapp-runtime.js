// 小程序运行时桩：把 wx.* / App / Page / getApp 全部 mock 掉，让页面 .js 能在纯 Node 里跑
// 用法见 tests/setup-edit.test.js 或 .claude/skills/miniapp-test/SKILL.md
const path = require('path');

/**
 * 创建一份微信运行时 stub，并把 app.js 加载进来。
 * @param {string} projectRoot 项目根目录（包含 app.js 的目录）
 * @returns {{ wxState, appInstance, loadPage, sleep, assert, assertEq, test, run }}
 */
function createMiniappRuntime(projectRoot, configureWx = () => {}) {
  // ---------- wx.* 记录器 ----------
  const wxState = {
    storage: {},             // 模拟 wx.setStorageSync 的存储
    navigateToCalls: [],     // wx.navigateTo 的 url 列表
    navigateBackCalls: [],   // wx.navigateBack 的参数列表
    reLaunchCalls: [],       // wx.reLaunch 的 url 列表
    redirectToCalls: [],     // wx.redirectTo 的 url 列表
    toastCalls: [],          // wx.showToast 的参数列表
    modalCalls: [],          // wx.showModal 的参数列表（用 lastModal.success 来手动触发回调）
    titleCalls: [],          // wx.setNavigationBarTitle 的 title 列表
    previewImageCalls: []    // wx.previewImage 的参数列表
  };

  global.wx = {
    cloud: undefined,
    setStorageSync(k, v) { wxState.storage[k] = v; },
    getStorageSync(k) { return wxState.storage[k]; },
    removeStorageSync(k) { delete wxState.storage[k]; },
    navigateTo(opt) { wxState.navigateToCalls.push(opt.url); },
    navigateBack(opt) { wxState.navigateBackCalls.push(opt || {}); },
    reLaunch(opt) { wxState.reLaunchCalls.push(opt.url); },
    redirectTo(opt) { wxState.redirectToCalls.push(opt.url); },
    showToast(opt) { wxState.toastCalls.push(opt); },
    showModal(opt) { wxState.modalCalls.push(opt); },
    setNavigationBarTitle(opt) { wxState.titleCalls.push(opt.title); },
    previewImage(opt) { wxState.previewImageCalls.push(opt); }
  };

  configureWx(global.wx);

  // ---------- App / getApp ----------
  let appInstance = null;
  global.App = (config) => {
    appInstance = Object.assign({ globalData: {} }, config);
    if (typeof appInstance.onLaunch === 'function') {
      appInstance.onLaunch.call(appInstance);
    }
  };
  global.getApp = () => appInstance;

  // ---------- Page / Component ----------
  let capturedPage = null;
  global.Page = (config) => { capturedPage = config; };
  global.Component = () => {};             // 组件系不参与逻辑测试，空实现即可
  global.getCurrentPages = () => [];

  // 加载业务 app.js（会触发 App({...})）
  require(path.join(projectRoot, 'app.js'));

  /**
   * 加载并装配一个 Page 实例。
   * 会自动清 require 缓存，保证每次拿到干净页面。
   * @param {string} relPath 相对项目根的路径，比如 'pages/setup/index.js'
   * @returns {object} 有 data / setData / 以及页面里所有函数（已 bind 到实例）
   */
  function loadPage(relPath) {
    const abs = require.resolve(path.join(projectRoot, relPath));
    delete require.cache[abs];
    capturedPage = null;
    require(abs);
    if (!capturedPage) throw new Error(`Page not registered by ${relPath}`);
    // 深拷贝 data，避免测试用例互相污染
    const page = { data: JSON.parse(JSON.stringify(capturedPage.data || {})) };
    // 模拟 setData：支持 'form.avgCycleDays' 这种 path key
    page.setData = (patch) => {
      for (const key of Object.keys(patch)) {
        if (key.includes('.')) {
          const parts = key.split('.');
          let cur = page.data;
          for (let i = 0; i < parts.length - 1; i++) {
            if (cur[parts[i]] == null) cur[parts[i]] = {};
            cur = cur[parts[i]];
          }
          cur[parts[parts.length - 1]] = patch[key];
        } else {
          page.data[key] = patch[key];
        }
      }
    };
    // 把页面上的所有方法 bind 到实例
    for (const key of Object.keys(capturedPage)) {
      if (typeof capturedPage[key] === 'function' && key !== 'setData') {
        page[key] = capturedPage[key].bind(page);
      }
    }
    return page;
  }

  // ---------- 测试小工具 ----------
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function assert(cond, msg) {
    if (!cond) throw new Error(msg || 'assertion failed');
  }
  function assertEq(actual, expected, msg) {
    if (actual !== expected) {
      throw new Error(`${msg || 'not equal'}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
    }
  }

  // 极简 test runner：不引入依赖，避免要装 npm 包
  const stats = { passed: 0, failed: 0, failures: [] };
  function test(name, fn) {
    return Promise.resolve()
      .then(fn)
      .then(() => { stats.passed++; console.log(`  ✓ ${name}`); })
      .catch((err) => {
        stats.failed++;
        stats.failures.push({ name, err });
        console.log(`  ✗ ${name}\n    ${err.message}`);
      });
  }
  function summary(suiteName) {
    console.log(`\n${suiteName || ''}${suiteName ? ' — ' : ''}${stats.passed} passed, ${stats.failed} failed`);
    if (stats.failed) {
      for (const f of stats.failures) {
        console.log(`\nFAIL: ${f.name}\n${f.err.stack}`);
      }
      process.exit(1);
    }
  }

  return {
    wxState,
    get appInstance() { return appInstance; },
    loadPage,
    sleep,
    assert,
    assertEq,
    test,
    summary
  };
}

module.exports = { createMiniappRuntime };
