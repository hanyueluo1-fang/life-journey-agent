// 经期记录月历 + 数据洞察功能测试
// 用法：node tests/cycle.test.js
// 覆盖 lib/cycle.js 的核心纯函数：buildMonthModel（月历状态/经期区间）
// 和 buildInsightsSummary（平均周期/经期、运动统计）
const {
  buildMonthModel,
  buildInsightsSummary,
  getCycleState
} = require('../lib/cycle');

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

// 从月历模型里按 dateKey 找 cell
function findCell(model, dateKey) {
  return model.cells.find((c) => c.dateKey === dateKey) || null;
}

const SETTINGS = { avgCycleDays: 30, avgPeriodDays: 6, remindBeforeDays: 3 };

console.log('经期记录月历 + 数据洞察功能测试\n');

// ========== 功能①：经期记录与月历 ==========

test('标记开始+结束后，区间内为经期，端点有 boundary', () => {
  const records = [
    { date: '2026-08-03', isPeriodStart: true, isPeriod: true },
    { date: '2026-08-07', isPeriodEnd: true, isPeriod: true }
  ];
  const model = buildMonthModel(new Date('2026-08-15'), SETTINGS, records, '2026-08-15');
  assertEq(findCell(model, '2026-08-03').state, 'period', '开始日是经期');
  assertEq(findCell(model, '2026-08-03').periodBoundary, 'start', '开始边界');
  assertEq(findCell(model, '2026-08-05').state, 'period', '区间内是经期');
  assertEq(findCell(model, '2026-08-07').state, 'period', '结束日是经期');
  assertEq(findCell(model, '2026-08-07').periodBoundary, 'end', '结束边界');
});

test('回归：标记结束后，结束日之后不应再显示预测经期', () => {
  // 这是本会话前面修的 bug：8/3 开始、8/7 结束（实际 5 天），
  // 8/8、8/9 不该因为 avgPeriodDays=6 还被涂成预测经期
  const records = [
    { date: '2026-08-03', isPeriodStart: true, isPeriod: true },
    { date: '2026-08-07', isPeriodEnd: true, isPeriod: true }
  ];
  const model = buildMonthModel(new Date('2026-08-15'), SETTINGS, records, '2026-08-15');
  assert(findCell(model, '2026-08-08').state !== 'period', '8/8 不应是经期');
  assert(findCell(model, '2026-08-08').state !== 'predicted', '8/8 不应是预测经期');
});

test('未标记结束时，经期区间按 avgPeriodDays 兜底展开', () => {
  const records = [
    { date: '2026-08-10', isPeriodStart: true, isPeriod: true }
  ];
  const model = buildMonthModel(new Date('2026-08-12'), SETTINGS, records, '2026-08-12');
  assertEq(findCell(model, '2026-08-10').state, 'period', '开始日是经期');
  // 未闭合区间，最新区间应标记为 open
  assert(model.latestPeriodRange && model.latestPeriodRange.open, '最新区间应为 open');
});

test('未来的预测经期：锚点往后一个周期应出现 predicted', () => {
  // 8/1 开始一次经期，周期 30 天 → 下次预测约 8/31 开始
  const records = [
    { date: '2026-08-01', isPeriodStart: true, isPeriod: true },
    { date: '2026-08-06', isPeriodEnd: true, isPeriod: true }
  ];
  const state = getCycleState('2026-08-31', SETTINGS, {
    '2026-08-01': records[0],
    '2026-08-06': records[1]
  });
  assertEq(state.state, 'predicted', '8/31 应为预测经期');
});

// ========== 功能③：数据洞察 ==========

test('buildInsightsSummary：用真实区间算平均周期/经期', () => {
  const records = [
    // 第 1 次：7/1 - 7/5（5 天）
    { date: '2026-07-01', isPeriodStart: true, isPeriod: true },
    { date: '2026-07-05', isPeriodEnd: true, isPeriod: true },
    // 第 2 次：7/29 - 8/2（5 天），距上次开始 28 天
    { date: '2026-07-29', isPeriodStart: true, isPeriod: true },
    { date: '2026-08-02', isPeriodEnd: true, isPeriod: true }
  ];
  const summary = buildInsightsSummary(records, SETTINGS);
  assertEq(summary.totalRecords, 4, '记录量');
  assertEq(summary.avgCycleDays, 28, '平均周期=28（7/1→7/29）');
  assertEq(summary.avgPeriodDays, 5, '平均经期=5 天');
});

test('buildInsightsSummary：无足够区间时回落到设置默认值', () => {
  const summary = buildInsightsSummary([], SETTINGS);
  assertEq(summary.avgCycleDays, 30, '回落 avgCycleDays');
  assertEq(summary.avgPeriodDays, 6, '回落 avgPeriodDays');
  assertEq(summary.totalRecords, 0, '记录量 0');
});

test('运动统计：按年聚合，旅行天数不并入分钟总和', () => {
  const records = [
    { date: '2026-08-01', sportsDetail: [{ type: 'run', minutes: 30, distance: 5 }] },
    { date: '2026-08-02', sportsDetail: [{ type: 'yoga', minutes: 20 }] },
    { date: '2026-08-03', sportsDetail: [{ type: 'travel', minutes: 3 }] }
  ];
  const summary = buildInsightsSummary(records, SETTINGS);
  const year = summary.sportsStats.yearBuckets.find((b) => b.key === '2026');
  assert(year, '应有 2026 年桶');
  assertEq(year.totalCount, 3, '总次数 3');
  // 分钟总和只算 run+yoga = 50，travel 的 3 天不并入
  assertEq(year.totalMinutes, 50, 'totalMinutes 应排除旅行天数');
  const travelRow = year.rows.find((r) => r.type === 'travel');
  assertEq(travelRow.unit, 'day', '旅行行 unit=day');
  assertEq(travelRow.unitLabel, '天', '旅行行 unitLabel=天');
});

test('运动统计：按月聚合分桶正确', () => {
  const records = [
    { date: '2026-07-10', sportsDetail: [{ type: 'run', minutes: 30, distance: 5 }] },
    { date: '2026-08-10', sportsDetail: [{ type: 'run', minutes: 40, distance: 6 }] }
  ];
  const summary = buildInsightsSummary(records, SETTINGS);
  assertEq(summary.sportsStats.monthBuckets.length, 2, '两个月桶');
  const aug = summary.sportsStats.monthBuckets.find((b) => b.key === '2026-08');
  assertEq(aug.totalMinutes, 40, '8 月 40 分钟');
});

console.log(`\n经期月历 + 数据洞察 — ${stats.passed} passed, ${stats.failed} failed`);
if (stats.failed) {
  for (const f of stats.failures) {
    console.log(`\nFAIL: ${f.name}\n${f.err.stack}`);
  }
  process.exit(1);
}
