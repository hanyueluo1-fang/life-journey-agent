// 配置运行时覆盖测试
// 用法：node tests/config.test.js
const { useDemoDataSource } = require('./helpers/demo-env');
const storage = {};

global.wx = useDemoDataSource({
  getStorageSync(key) {
    return storage[key];
  }
});

const config = require('../utils/config');

const stats = { passed: 0, failed: 0, failures: [] };

function assertEq(actual, expected, msg) {
  if (actual !== expected) {
    throw new Error(`${msg}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function test(name, fn) {
  try {
    fn();
    stats.passed++;
    console.log(`  ✔ ${name}`);
  } catch (err) {
    stats.failed++;
    stats.failures.push({ name, err });
    console.log(`  ✘ ${name}\n    ${err.message}`);
  }
}

function setWxStorage(storage) {
  global.wx = {
    getStorageSync(key) {
      return storage[key];
    }
  };
}

function run() {
  console.log('配置运行时覆盖测试\n');

  test('无覆盖时使用默认数据源和 API 地址', () => {
    global.wx = undefined;
    assertEq(config.dataSource, 'http', '默认数据源');
    assertEq(config.apiBase, 'http://127.0.0.1:8099', '默认 API 地址');
  });

  test('合法覆盖立即生效', () => {
    setWxStorage({
      'yima.dataSource': 'http',
      'yima.apiBase': 'http://192.168.1.20:8099'
    });
    assertEq(config.dataSource, 'http', '覆盖后的数据源');
    assertEq(config.apiBase, 'http://192.168.1.20:8099', '覆盖后的 API 地址');
  });

  test('非法数据源和非字符串 API 地址回落默认值', () => {
    setWxStorage({
      'yima.dataSource': 'local',
      'yima.apiBase': 8099
    });
    assertEq(config.dataSource, 'http', '非法数据源应回落默认值');
    assertEq(config.apiBase, 'http://127.0.0.1:8099', '非字符串 API 地址应回落默认值');
  });

  test('空字符串覆盖回落默认值', () => {
    setWxStorage({
      'yima.dataSource': '',
      'yima.apiBase': ''
    });
    assertEq(config.dataSource, 'http', '空字符串数据源应回落默认值');
    assertEq(config.apiBase, 'http://127.0.0.1:8099', '空字符串 API 地址应回落默认值');
  });

  test('存储读取抛错时回落默认值', () => {
    global.wx = {
      getStorageSync() {
        throw new Error('storage unavailable');
      }
    };
    assertEq(config.dataSource, 'http', '读取异常时数据源应回落默认值');
    assertEq(config.apiBase, 'http://127.0.0.1:8099', '读取异常时 API 地址应回落默认值');
  });

  global.wx = undefined;
  console.log(`\n配置运行时覆盖 — ${stats.passed} passed, ${stats.failed} failed`);
  if (stats.failed) {
    for (const failure of stats.failures) {
      console.log(`\nFAIL: ${failure.name}\n${failure.err.stack}`);
    }
    process.exit(1);
  }
}

run();
