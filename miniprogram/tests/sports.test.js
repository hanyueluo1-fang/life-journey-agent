// 运动记录功能测试（含「旅行按天计」）
// 用法：node tests/sports.test.js
const {
  SPORT_MAP,
  getSportUnit,
  getSportUnitLabel,
  normalizeSportDetail,
  normalizeSportsDetail
} = require('../lib/sports');
const { summarizeRecord } = require('../lib/cycle');

// ---------- 极简 runner（纯函数测试，不需要 wx 运行时） ----------
const stats = { passed: 0, failed: 0, failures: [] };
function assert(cond, msg) {
  if (!cond) throw new Error(msg || 'assertion failed');
}
function assertEq(actual, expected, msg) {
  if (actual !== expected) {
    throw new Error(`${msg || 'not equal'}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}
function test(name, fn) {
  try {
    fn();
    stats.passed++;
    console.log(`  ✓ ${name}`);
  } catch (err) {
    stats.failed++;
    stats.failures.push({ name, err });
    console.log(`  ✗ ${name}\n    ${err.message}`);
  }
}

console.log('运动记录功能测试\n');

// ---------- 单位元数据 ----------
test('旅行单位是「天」，其它运动默认「分钟」', () => {
  assertEq(getSportUnit('travel'), 'day', 'travel unit');
  assertEq(getSportUnitLabel('travel'), '天', 'travel unit label');
  assertEq(getSportUnit('run'), 'minute', 'run unit');
  assertEq(getSportUnitLabel('run'), '分钟', 'run unit label');
  assertEq(getSportUnitLabel('yoga'), '分钟', 'yoga unit label');
});

// ---------- normalizeSportDetail 归一化 ----------
test('普通运动：保留分钟，非法/零分钟被丢弃', () => {
  assertEq(normalizeSportDetail({ type: 'yoga', minutes: 30 }).minutes, 30, 'yoga minutes');
  assertEq(normalizeSportDetail({ type: 'yoga', minutes: 0 }), null, 'zero minutes → null');
  assertEq(normalizeSportDetail({ type: 'yoga', minutes: -5 }), null, 'negative → null');
  assertEq(normalizeSportDetail({ type: 'notype', minutes: 30 }), null, '未知类型 → null');
});

test('旅行：天数复用 minutes 字段存储，正常保留', () => {
  const out = normalizeSportDetail({ type: 'travel', minutes: 3 });
  assert(out, 'travel 应保留');
  assertEq(out.type, 'travel', 'type');
  assertEq(out.minutes, 3, '3 天存进 minutes');
  assertEq(out.distance, undefined, '旅行不带 distance');
});

test('需要距离的运动：保留一位小数的 distance', () => {
  const out = normalizeSportDetail({ type: 'run', minutes: 40, distance: 5.26 });
  assertEq(out.distance, 5.3, 'distance 四舍五入到 0.1');
});

test('normalizeSportsDetail 过滤整表非法项', () => {
  const list = normalizeSportsDetail([
    { type: 'run', minutes: 30, distance: 5 },
    { type: 'bad', minutes: 10 },
    { type: 'travel', minutes: 2 },
    { type: 'yoga', minutes: 0 }
  ]);
  assertEq(list.length, 2, '只剩 run + travel');
  assertEq(list[0].type, 'run', 'first');
  assertEq(list[1].type, 'travel', 'second');
});

// ---------- summarizeRecord：分钟合计要排除旅行 ----------
test('summarizeRecord 的 sportText：旅行天数不并入分钟合计', () => {
  const summary = summarizeRecord({
    date: '2026-08-10',
    sportsDetail: [
      { type: 'run', minutes: 30, distance: 5 },
      { type: 'yoga', minutes: 20 },
      { type: 'travel', minutes: 3 } // 3 天，不能算进分钟
    ]
  });
  // 30 + 20 = 50 分钟，travel 的 3 不并入
  assert(summary.sportText.indexOf('50分钟') > -1, `分钟合计应为 50，实际: ${summary.sportText}`);
  assert(summary.sportText.indexOf('3 项') > -1, `应显示 3 项，实际: ${summary.sportText}`);
});

console.log(`\n运动记录 — ${stats.passed} passed, ${stats.failed} failed`);
if (stats.failed) {
  for (const f of stats.failures) {
    console.log(`\nFAIL: ${f.name}\n${f.err.stack}`);
  }
  process.exit(1);
}
