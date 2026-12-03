// 提醒功能——跨页面端到端测试
// 覆盖场景：用户在设置页改 remindBeforeDays → 保存 → 回记录页 → onShow → 弹窗按新规则
// 用法：node tests/reminder-e2e.test.js
const path = require('path');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const { useDemoDataSource } = require('./helpers/demo-env');
const { addDays, formatDate } = require('../lib/date');

const ROOT = path.resolve(__dirname, '..');
const rt = createMiniappRuntime(ROOT, useDemoDataSource);
const { wxState, loadPage, sleep, assert, assertEq, test, summary } = rt;

// 造一份"距今 N 天前有一次经期开始"的干净数据
async function seedContext({ daysSinceLastStart, avgCycle = 30, avgPeriod = 6, remindBeforeDays = 3 }) {
  await rt.appInstance.resetRecords({ preserveSettings: false });
  rt.appInstance._bootstrapPromise = null;

  const startDate = addDays(new Date(), -daysSinceLastStart);
  await rt.appInstance.saveSettings({
    lastPeriodStart: formatDate(startDate),
    avgCycleDays: avgCycle,
    avgPeriodDays: avgPeriod,
    remindBeforeDays,
    reminderTime: '21:00',
    sportsPreference: ['run', 'yoga']
  });
  await rt.appInstance.saveRecord({
    date: formatDate(startDate),
    periodPhase: 'start',
    isPeriod: true,
    isPeriodStart: true
  });
  // 只有经期已经过完时才补一条 end
  if (daysSinceLastStart >= avgPeriod) {
    await rt.appInstance.saveRecord({
      date: formatDate(addDays(startDate, avgPeriod - 1)),
      periodPhase: 'end',
      isPeriod: true,
      isPeriodEnd: true
    });
  }
  // 清一下上次残留的去重键
  delete wxState.storage['yima.reminder.shown'];
  wxState.modalCalls.length = 0;
}

async function run() {
  console.log('reminder 端到端跨页面测试\n');

  // ------------------------------------------------------------------
  // 场景 1：用户在设置页把 remindBeforeDays 从 1 改成 3 →
  //         回到记录页应该立刻弹（原本不该弹的日子进了新窗口）
  // ------------------------------------------------------------------
  await test('设置页改 remindBeforeDays=3 后，daysUntil=3 的记录页立刻弹', async () => {
    // 距今 27 天前一次开始，avgCycle=30 → daysUntil=3
    await seedContext({ daysSinceLastStart: 27, remindBeforeDays: 1 });

    // 先在原设置下打开记录页：remindBeforeDays=1，daysUntil=3 → 应不弹
    let record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 0, '默认 remindBeforeDays=1 时不应弹');

    // 用户去设置页把 remindBeforeDays 改到 3 并保存
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'reminder' });
    // remindBeforeDays 3 由 toggleReminder 循环得到；当前是 1 → 变 2 → 变 3
    setup.toggleReminder();
    setup.toggleReminder();
    assertEq(setup.data.form.remindBeforeDays, 3, 'toggle 到 3');
    await setup.submit();
    await sleep(450); // submit 内部 setTimeout 400ms navigateBack

    // 用户 navigateBack 回到记录页 → onShow 再触发
    delete wxState.storage['yima.reminder.shown']; // 之前那次没弹，键也没写，这行只是保险
    wxState.modalCalls.length = 0;
    record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '新规则下应弹一次');
    assert(wxState.modalCalls[0].content.includes('3 天后'),
      `文案应是"3 天后"，实际=${wxState.modalCalls[0].content}`);
  });

  // ------------------------------------------------------------------
  // 场景 2：记录页反复 onShow（模拟用户切 tab 来回），只弹第一次
  // ------------------------------------------------------------------
  await test('记录页反复 onShow 只弹一次（切 tab 不打扰）', async () => {
    await seedContext({ daysSinceLastStart: 28, remindBeforeDays: 3 });

    const record = loadPage('pages/record/index.js');
    // 第 1 次 onShow：应弹
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '第 1 次 onShow 应弹');

    // 第 2 次：切回 → 不弹
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '第 2 次不应弹');

    // 第 3 次：还是不弹
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '第 3 次不应弹');
  });

  // ------------------------------------------------------------------
  // 场景 3：用户在记录页手动标了"今天开始经期"→ 应立刻停止弹（in-period）
  // ------------------------------------------------------------------
  await test('用户标记"今天开始"后，下次 onShow 不再弹（in-period）', async () => {
    // 场景准备：daysUntil=2，本应弹
    await seedContext({ daysSinceLastStart: 28, remindBeforeDays: 3 });
    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '进窗应弹');

    // 用户在真实产品里点了"标记开始"（我们直接调 saveRecord 模拟）
    const todayKey = formatDate(new Date());
    await rt.appInstance.saveRecord({
      date: todayKey,
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true
    });
    // saveRecord 会把 lastPeriodStart 推到今天 → 新一次预测出现，同时今天在经期中
    // 这时 storage 里旧的去重键可能还在，但因为 in-period 会先拦
    wxState.modalCalls.length = 0;
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 0, '经期中不该弹');
  });

  // ------------------------------------------------------------------
  // 场景 4：用户走一个完整周期——弹 → 标记开始 → 静默一个周期 → 下次预测又弹
  // ------------------------------------------------------------------
  await test('完整周期回归：弹 → 标记开始 → 下一次预测再弹', async () => {
    // 起点：daysUntil=3 弹了
    await seedContext({ daysSinceLastStart: 27, remindBeforeDays: 3 });
    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '起点应弹');

    // 用户 3 天后来了，标记开始
    const startKey = formatDate(new Date());
    await rt.appInstance.saveRecord({
      date: startKey,
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true
    });
    // 经期结束，补一条 end 记录
    await rt.appInstance.saveRecord({
      date: formatDate(addDays(new Date(), 5)),
      periodPhase: 'end',
      isPeriod: true,
      isPeriodEnd: true
    });

    // 现在过了 27 天（下一次窗口），模拟：把 settings.lastPeriodStart 保持不变，
    // 但让 checkReminder 用一个新的 "today" 走。我们直接调 app.checkReminder(future)
    wxState.modalCalls.length = 0;
    const futureToday = addDays(new Date(), 27);
    // 注意：去重键还在旧的 predictedStartKey；换新 last 后 predictedStartKey 变，键失效
    const shown = await rt.appInstance.checkReminder(futureToday);
    assertEq(shown, true, '下一次预测应重新弹');
    assertEq(wxState.modalCalls.length, 1, 'modal 调用一次');
  });

  // ------------------------------------------------------------------
  // 场景 5：把 remindBeforeDays 改小（3 → 1）后，本来该弹的现在不该弹
  // ------------------------------------------------------------------
  await test('remindBeforeDays 从 3 改成 1 后，daysUntil=3 的日子不再弹', async () => {
    // 起点：daysUntil=3，remindBeforeDays=3 → 应弹
    await seedContext({ daysSinceLastStart: 27, remindBeforeDays: 3 });
    // 但先不弹，直接改设置
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'reminder' });
    // 原本 3，toggleReminder 从 3 变 1（>= 3 时归 1）
    setup.toggleReminder();
    assertEq(setup.data.form.remindBeforeDays, 1, 'toggle 应到 1');
    await setup.submit();
    await sleep(450);

    // 回记录页 onShow：daysUntil=3, remindBefore=1 → 太早，不弹
    delete wxState.storage['yima.reminder.shown'];
    wxState.modalCalls.length = 0;
    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 0, '缩小窗口后不该弹');
  });

  // ------------------------------------------------------------------
  // 场景 6：数据被清空后再进入不炸（no-history 应静默）
  // ------------------------------------------------------------------
  await test('清空数据后进入记录页不炸不弹（no-history）', async () => {
    await rt.appInstance.resetRecords({ preserveSettings: false });
    rt.appInstance._bootstrapPromise = null;
    delete wxState.storage['yima.reminder.shown'];
    wxState.modalCalls.length = 0;

    const record = loadPage('pages/record/index.js');
    // 不应 throw
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 0, '无历史时不该弹');
  });

  // ------------------------------------------------------------------
  // 场景 7：storage 中残留一个别的 predictedStartKey，遇到新预测能弹
  // ------------------------------------------------------------------
  await test('陈旧的去重键不会阻止新一次预测的弹窗', async () => {
    await seedContext({ daysSinceLastStart: 27, remindBeforeDays: 3 });
    // 手动塞一个陈旧的去重键，指向一个跟当前预测不同的日期
    wxState.storage['yima.reminder.shown'] = {
      predictedStartKey: '2020-01-01',
      shownAt: '2020-01-01'
    };
    wxState.modalCalls.length = 0;

    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '陈旧键不应影响新预测');
    // 且去重键会被更新为当前预测
    const shown = wxState.storage['yima.reminder.shown'];
    assert(shown && shown.predictedStartKey !== '2020-01-01', '去重键应被更新');
  });

  // ------------------------------------------------------------------
  // 场景 8：文案内容按 daysUntil 分档
  // ------------------------------------------------------------------
  await test('文案：daysUntil=0 时应说"今天"', async () => {
    await seedContext({ daysSinceLastStart: 30, remindBeforeDays: 3 });
    // 但注意 daysSinceLastStart=30 大概等于 avgCycle=30 → daysUntil=0
    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '预测日当天应弹');
    assert(wxState.modalCalls[0].content.includes('今天'),
      `文案应含"今天"，实际=${wxState.modalCalls[0].content}`);
  });

  await test('文案：daysUntil<0 时应说"已迟"', async () => {
    await seedContext({ daysSinceLastStart: 32, remindBeforeDays: 3 });
    const record = loadPage('pages/record/index.js');
    await record.onShow();
    await sleep(30);
    assertEq(wxState.modalCalls.length, 1, '已迟 2 天应弹');
    assert(wxState.modalCalls[0].content.includes('已迟'),
      `文案应含"已迟"，实际=${wxState.modalCalls[0].content}`);
  });

  summary('reminder e2e');
}

run().catch((e) => { console.error(e); process.exit(1); });
