// 端到端测试：验证「我的 → 编辑分区」跳转 & 单卡渲染 & 保存流程
// 用法：node tests/setup-edit.test.js
const path = require('path');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const { useDemoDataSource } = require('./helpers/demo-env');

const ROOT = path.resolve(__dirname, '..');
const rt = createMiniappRuntime(ROOT, useDemoDataSource);
const { wxState, loadPage, sleep, assert, assertEq, test, summary } = rt;

// 判断某张卡在当前 data 下是否会渲染（对应 setup.wxml 的 wx:if 条件）
function cardVisible(section, data) {
  return !data.isEdit || data.editSection === section;
}

async function run() {
  console.log('setup / profile edit section 端到端测试\n');

  // 前置：先让 app 有一份带 lastPeriodStart 的 settings（模拟"已完成首次设置"的用户）
  await rt.appInstance.saveSettings({
    lastPeriodStart: '2026-07-01',
    avgCycleDays: 35,
    avgPeriodDays: 6,
    reminderTime: '20:00',
    remindBeforeDays: 3,
    sportsPreference: ['run', 'yoga', 'swim', 'walk']
  });

  await test('profile 页 onShow 后 3 个分区数据都在', async () => {
    wxState.navigateToCalls.length = 0;
    const profile = loadPage('pages/profile/index.js');
    await profile.onShow();
    assertEq(profile.data.settings.avgCycleDays, 35, 'avgCycleDays');
    assertEq(profile.data.settings.avgPeriodDays, 6, 'avgPeriodDays');
    assertEq(profile.data.settings.reminderTime, '20:00', 'reminderTime');
    assertEq(profile.data.sportsPreferenceCount, 4, 'sportsPreferenceCount');
  });

  await test('点「周期参数 · 编辑」跳转 URL 带 section=cycle', async () => {
    wxState.navigateToCalls.length = 0;
    const profile = loadPage('pages/profile/index.js');
    await profile.onShow();
    profile.editSection({ currentTarget: { dataset: { section: 'cycle' } } });
    assertEq(wxState.navigateToCalls.length, 1, 'navigateTo called once');
    assertEq(wxState.navigateToCalls[0], '/pages/setup/index?section=cycle', 'url');
  });

  await test('点「提醒设置 · 编辑」跳转 URL 带 section=reminder', async () => {
    wxState.navigateToCalls.length = 0;
    const profile = loadPage('pages/profile/index.js');
    await profile.onShow();
    profile.editSection({ currentTarget: { dataset: { section: 'reminder' } } });
    assertEq(wxState.navigateToCalls[0], '/pages/setup/index?section=reminder', 'url');
  });

  await test('点「我的运动 · 编辑」跳转 URL 带 section=sports', async () => {
    wxState.navigateToCalls.length = 0;
    const profile = loadPage('pages/profile/index.js');
    await profile.onShow();
    profile.editSection({ currentTarget: { dataset: { section: 'sports' } } });
    assertEq(wxState.navigateToCalls[0], '/pages/setup/index?section=sports', 'url');
  });

  await test('setup ?section=cycle 只显示周期卡', async () => {
    wxState.titleCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'cycle' });
    assertEq(setup.data.isEdit, true, 'isEdit');
    assertEq(setup.data.editSection, 'cycle', 'editSection');
    assert(cardVisible('cycle', setup.data), '周期卡应可见');
    assert(!cardVisible('reminder', setup.data), '提醒卡不应可见');
    assert(!cardVisible('sports', setup.data), '运动卡不应可见');
    assertEq(wxState.titleCalls[0], '编辑周期', '导航栏标题');
  });

  await test('setup ?section=reminder 只显示提醒卡', async () => {
    wxState.titleCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'reminder' });
    assertEq(setup.data.editSection, 'reminder', 'editSection');
    assert(!cardVisible('cycle', setup.data), '周期卡不应可见');
    assert(cardVisible('reminder', setup.data), '提醒卡应可见');
    assert(!cardVisible('sports', setup.data), '运动卡不应可见');
    assertEq(wxState.titleCalls[0], '编辑提醒', '导航栏标题');
  });

  await test('setup ?section=sports 只显示运动卡', async () => {
    wxState.titleCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'sports' });
    assertEq(setup.data.editSection, 'sports', 'editSection');
    assert(!cardVisible('cycle', setup.data), '周期卡不应可见');
    assert(!cardVisible('reminder', setup.data), '提醒卡不应可见');
    assert(cardVisible('sports', setup.data), '运动卡应可见');
    assertEq(wxState.titleCalls[0], '编辑我的运动', '导航栏标题');
  });

  await test('setup 无 section 参数（已设置用户作为首页进入）→ reLaunch 到记录页', async () => {
    wxState.titleCalls.length = 0;
    wxState.reLaunchCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({});
    assertEq(wxState.reLaunchCalls.length, 1, '应 reLaunch 一次');
    assertEq(wxState.reLaunchCalls[0], '/pages/record/index', 'reLaunch 到记录页');
    // 没进入编辑态；遮罩保持到跳转（redirecting 未被关掉）
    assertEq(setup.data.isEdit, false, '不应进入编辑态');
    assertEq(setup.data.redirecting, true, '跳转前遮罩应保持');
  });

  await test('setup 传入非法 section（已设置用户）→ 同样 reLaunch 到记录页', async () => {
    wxState.reLaunchCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'evil' });
    assertEq(wxState.reLaunchCalls.length, 1, '应 reLaunch 一次');
    assertEq(wxState.reLaunchCalls[0], '/pages/record/index', 'reLaunch 到记录页');
  });

  await test('编辑 cycle 分区时提醒时间为空不会拦截保存', async () => {
    wxState.toastCalls.length = 0;
    wxState.navigateBackCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'cycle' });
    // 强制清空提醒时间，看是否会因跨分区校验被拦
    setup.setData({ 'form.reminderTime': '' });
    await setup.submit();
    await sleep(450); // submit 内部 setTimeout 400ms 后才 navigateBack
    const blockedByReminder = wxState.toastCalls.some((t) => (t.title || '').includes('提醒时间'));
    assert(!blockedByReminder, `不应因提醒时间拦截，toasts=${JSON.stringify(wxState.toastCalls)}`);
    assertEq(wxState.navigateBackCalls.length, 1, '应触发 navigateBack');
  });

  await test('编辑 cycle 分区时周期字段非法会被拦截', async () => {
    wxState.toastCalls.length = 0;
    wxState.navigateBackCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'cycle' });
    setup.setData({ 'form.avgCycleDays': 5 }); // 非法（< 15）
    await setup.submit();
    const blocked = wxState.toastCalls.some((t) => (t.title || '').includes('平均周期'));
    assert(blocked, `应因平均周期拦截，toasts=${JSON.stringify(wxState.toastCalls)}`);
    assertEq(wxState.navigateBackCalls.length, 0, '不应触发 navigateBack');
  });

  await test('编辑 reminder 分区时不校验周期字段', async () => {
    wxState.toastCalls.length = 0;
    wxState.navigateBackCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'reminder' });
    setup.setData({ 'form.avgCycleDays': 5 }); // 非法但不该拦
    await setup.submit();
    await sleep(450);
    const blocked = wxState.toastCalls.some((t) => (t.title || '').includes('平均周期'));
    assert(!blocked, `不应因平均周期拦截，toasts=${JSON.stringify(wxState.toastCalls)}`);
    assertEq(wxState.navigateBackCalls.length, 1, '应触发 navigateBack');
  });

  await test('编辑 sports 分区可切换运动偏好并保存', async () => {
    wxState.toastCalls.length = 0;
    wxState.navigateBackCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({ section: 'sports' });
    const before = setup.data.form.sportsPreference.slice();
    setup.toggleSportPref({ currentTarget: { dataset: { type: 'dance' } } });
    assert(setup.data.form.sportsPreference.includes('dance'), '应加入 dance');
    assert(setup.data.sportsPreferenceMap.dance === true, 'map 同步');
    await setup.submit();
    await sleep(450);
    assertEq(wxState.navigateBackCalls.length, 1, '应 navigateBack');
    // 校验真的持久化了
    const boot = await rt.appInstance.bootstrap(true);
    assert(boot.settings.sportsPreference.includes('dance'), '持久化后应含 dance');
    assertEq(boot.settings.sportsPreference.length, before.length + 1, '长度 +1');
  });

  await test('首次设置流程（无 section 且无 lastPeriodStart）仍要求完整校验', async () => {
    // 重置到"没有 lastPeriodStart"的状态
    await rt.appInstance.resetRecords({ preserveSettings: false });
    // app.bootstrap 有 memoized promise，重置后需要清一下才能读到新 settings
    rt.appInstance._bootstrapPromise = null;
    wxState.toastCalls.length = 0;
    const setup = loadPage('pages/setup/index.js');
    await setup.onLoad({});
    assertEq(setup.data.isEdit, false, '应为首次模式');
    await setup.submit();
    const t = wxState.toastCalls[0] || {};
    assert((t.title || '').includes('上次经期开始日期') || (t.title || '').includes('请填写'),
      `首次模式应拦截，toast=${JSON.stringify(t)}`);
  });

  summary();
}

run().catch((e) => { console.error(e); process.exit(1); });
