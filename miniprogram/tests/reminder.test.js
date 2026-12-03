// 姨妈提醒功能端到端测试
// 用法：node tests/reminder.test.js
const path = require('path');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const { useDemoDataSource } = require('./helpers/demo-env');
const { computeReminder } = require('../lib/reminder');
const { addDays, formatDate } = require('../lib/date');

const ROOT = path.resolve(__dirname, '..');
const rt = createMiniappRuntime(ROOT, useDemoDataSource);
const { wxState, sleep, assert, assertEq, test, summary } = rt;

// 构造一份"最近一次经期开始日 = 今天往前 X 天"的 settings + records
function buildContext(daysSinceLastStart, opts = {}) {
  const today = opts.today || new Date('2026-08-14');
  const avgCycleDays = opts.avgCycleDays || 30;
  const avgPeriodDays = opts.avgPeriodDays || 6;
  const remindBeforeDays = opts.remindBeforeDays || 3;
  const lastStart = addDays(today, -daysSinceLastStart);
  const startKey = formatDate(lastStart);
  const endKey = formatDate(addDays(lastStart, avgPeriodDays - 1));
  const records = opts.records !== undefined ? opts.records : [
    { date: startKey, isPeriodStart: true, isPeriod: true },
    // 只有 daysSinceLastStart > avgPeriodDays 才认为经期已结束
    ...(daysSinceLastStart >= avgPeriodDays
      ? [{ date: endKey, isPeriodEnd: true, isPeriod: true }]
      : [])
  ];
  return {
    today,
    settings: {
      lastPeriodStart: startKey,
      avgCycleDays,
      avgPeriodDays,
      remindBeforeDays
    },
    records
  };
}

async function run() {
  console.log('reminder（姨妈提醒）测试\n');

  // ---------- 纯函数 computeReminder ----------
  await test('还没到提醒窗口 → 不弹（reason=too-early）', () => {
    // 距离下次预测：30 - 20 = 10 天，提前 3 天窗口 → 太早
    const ctx = buildContext(20);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, false, 'show');
    assertEq(r.reason, 'too-early', 'reason');
    assertEq(r.daysUntil, 10, 'daysUntil');
  });

  await test('刚好进入提醒窗口 → 弹（daysUntil == remindBeforeDays）', () => {
    // 距离下次预测：30 - 27 = 3 天，remindBefore=3 → 恰好进窗
    const ctx = buildContext(27);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, true, 'show');
    assertEq(r.daysUntil, 3, 'daysUntil');
    assert(r.message.includes('3 天后'), `message: ${r.message}`);
    assert(r.predictedStartKey && /^\d{4}-\d{2}-\d{2}$/.test(r.predictedStartKey), 'predictedStartKey');
  });

  await test('窗口内间隔（daysUntil = 1）→ 弹', () => {
    const ctx = buildContext(29);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, true, 'show');
    assertEq(r.daysUntil, 1, 'daysUntil');
    assert(r.message.includes('1 天后'), r.message);
  });

  await test('今天就是预测日 → 弹（daysUntil == 0）', () => {
    const ctx = buildContext(30);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, true, 'show');
    assertEq(r.daysUntil, 0, 'daysUntil');
    assert(r.message.includes('今天'), r.message);
  });

  await test('已迟 2 天 → 弹', () => {
    const ctx = buildContext(32);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, true, 'show');
    assertEq(r.daysUntil, -2, 'daysUntil');
    assert(r.message.includes('已迟 2 天'), r.message);
  });

  await test('已迟太久（超过一个经期长度）→ 不弹（reason=stale）', () => {
    const ctx = buildContext(30 + 6 + 1); // 迟 7 天 > avgPeriodDays 6
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, false, 'show');
    assertEq(r.reason, 'stale', 'reason');
  });

  await test('当前正在经期中 → 不弹（reason=in-period）', () => {
    // 距离上次开始 2 天（还在 6 天经期内）
    const ctx = buildContext(2);
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, false, 'show');
    assertEq(r.reason, 'in-period', 'reason');
  });

  await test('没有 lastPeriodStart → 不弹（reason=no-history）', () => {
    const r = computeReminder(
      { lastPeriodStart: '', avgCycleDays: 30, avgPeriodDays: 6, remindBeforeDays: 3 },
      [],
      new Date('2026-08-14')
    );
    assertEq(r.show, false, 'show');
    assertEq(r.reason, 'no-history', 'reason');
  });

  await test('remindBeforeDays=1 时，2 天前不弹', () => {
    const ctx = buildContext(28, { remindBeforeDays: 1 });
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, false, 'show');
    assertEq(r.reason, 'too-early', 'reason');
  });

  await test('remindBeforeDays=1 时，1 天前刚好弹', () => {
    const ctx = buildContext(29, { remindBeforeDays: 1 });
    const r = computeReminder(ctx.settings, ctx.records, ctx.today);
    assertEq(r.show, true, 'show');
    assertEq(r.daysUntil, 1, 'daysUntil');
  });

  // ---------- app.checkReminder 集成 ----------
  await test('app.checkReminder：应弹时调 wx.showModal 并落 storage 去重键', async () => {
    // 装一份"到达提醒窗"的 settings（预测经期 3 天后到）
    // 通过 saveSettings 把数据灌进 demo 层
    const today = new Date('2026-08-14');
    const startDate = addDays(today, -27); // 距上次 27 天，还有 3 天到 30 天周期
    // 先清历史 records，避免种子数据干扰
    await rt.appInstance.resetRecords({ preserveSettings: false });
    rt.appInstance._bootstrapPromise = null;
    await rt.appInstance.saveSettings({
      lastPeriodStart: formatDate(startDate),
      avgCycleDays: 30,
      avgPeriodDays: 6,
      remindBeforeDays: 3,
      sportsPreference: ['run', 'yoga']
    });
    // 写一条对应的 start 记录，用 saveRecord
    await rt.appInstance.saveRecord({
      date: formatDate(startDate),
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true
    });
    await rt.appInstance.saveRecord({
      date: formatDate(addDays(startDate, 5)),
      periodPhase: 'end',
      isPeriod: true,
      isPeriodEnd: true
    });

    wxState.modalCalls.length = 0;
    delete wxState.storage['yima.reminder.shown'];

    const shown = await rt.appInstance.checkReminder(today);
    assertEq(shown, true, 'checkReminder 应返回 true');
    assertEq(wxState.modalCalls.length, 1, '应调用一次 showModal');
    assertEq(wxState.modalCalls[0].title, '姨妈提醒', 'modal.title');
    assert(wxState.modalCalls[0].content.includes('3 天后'), `content: ${wxState.modalCalls[0].content}`);
    assert(wxState.storage['yima.reminder.shown'], '应落 storage');
  });

  await test('app.checkReminder：同一次预测第二次调用不再弹（去重）', async () => {
    // 沿用上一条状态：storage 里已有 reminder.shown
    const today = new Date('2026-08-14');
    wxState.modalCalls.length = 0;
    const shown = await rt.appInstance.checkReminder(today);
    assertEq(shown, false, '第二次不应弹');
    assertEq(wxState.modalCalls.length, 0, 'showModal 不应被调用');
  });

  await test('app.checkReminder：换一次预测（新的 lastPeriodStart）后又能弹', async () => {
    const today = new Date('2026-09-30');
    // 装一份新的：距上次 27 天
    const newStart = addDays(today, -27);
    await rt.appInstance.saveSettings({
      lastPeriodStart: formatDate(newStart),
      avgCycleDays: 30,
      avgPeriodDays: 6,
      remindBeforeDays: 3,
      sportsPreference: ['run', 'yoga']
    });
    await rt.appInstance.saveRecord({
      date: formatDate(newStart),
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true
    });
    await rt.appInstance.saveRecord({
      date: formatDate(addDays(newStart, 5)),
      periodPhase: 'end',
      isPeriod: true,
      isPeriodEnd: true
    });

    wxState.modalCalls.length = 0;
    const shown = await rt.appInstance.checkReminder(today);
    assertEq(shown, true, '新预测应弹');
    assertEq(wxState.modalCalls.length, 1, 'showModal 调一次');
  });

  await test('app.checkReminder：当前正在经期中不弹', async () => {
    const today = new Date('2026-10-05');
    // 昨天刚开始经期
    const startDate = addDays(today, -1);
    await rt.appInstance.saveSettings({
      lastPeriodStart: formatDate(startDate),
      avgCycleDays: 30,
      avgPeriodDays: 6,
      remindBeforeDays: 3,
      sportsPreference: ['run', 'yoga']
    });
    await rt.appInstance.saveRecord({
      date: formatDate(startDate),
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true
    });
    delete wxState.storage['yima.reminder.shown'];
    wxState.modalCalls.length = 0;
    const shown = await rt.appInstance.checkReminder(today);
    assertEq(shown, false, '经期中不应弹');
  });

  summary();
}

run().catch((e) => { console.error(e); process.exit(1); });
