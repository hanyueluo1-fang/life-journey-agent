// 端到端测试：记录页翻月时的「选中圈」行为
// 规则：圈只出现在「今天」（看本月时）和用户亲手点选的那天；
//      翻到其它月份不画任何圈，但选中日期保留（数据面板继续显示该天）。
// 回归背景：修复前翻到任何非本月都会自动选中当月 1 号（凭空出现圈）。
// 用法：node tests/record-month-nav.test.js
const path = require('path');
const { createMiniappRuntime } = require('./helpers/miniapp-runtime');
const { useDemoDataSource } = require('./helpers/demo-env');
const { formatDate, formatMonthKey, addMonths } = require('../lib/date');

const ROOT = path.resolve(__dirname, '..');
const rt = createMiniappRuntime(ROOT, useDemoDataSource);
const { wxState, loadPage, assert, assertEq, test, summary } = rt;

// 当前页面里被画了选中圈的格子（只统计本月内的，和 wxml 的渲染条件一致）
function selectedCells(page) {
  return page.data.cells.filter((cell) => cell.inMonth && cell.selected);
}

async function run() {
  console.log('记录页翻月选中圈 端到端测试\n');

  const todayKey = formatDate(new Date());
  const lastMonthKey = formatMonthKey(addMonths(new Date(), -1));
  const nextMonthKey = formatMonthKey(addMonths(new Date(), 1));

  await test('首次进入（本月）→ 今天带选中圈', async () => {
    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    const cells = selectedCells(page);
    assertEq(cells.length, 1, '本月应只有今天一个圈');
    assertEq(cells[0].dateKey, todayKey, '选中的应是今天');
    assertEq(page.data.selectedDate, todayKey, 'selectedDate');
  });

  await test('翻到上个月 → 没有任何圈，选中日期仍是今天', async () => {
    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    await page.prevMonth();
    assertEq(page.data.monthKey, lastMonthKey, '应显示上个月');
    assertEq(selectedCells(page).length, 0, '上个月不应凭空出现选中圈');
    assertEq(page.data.selectedDate, todayKey, '选中日期应保留为今天');
  });

  await test('从上个月翻回本月 → 今天重新带圈', async () => {
    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    await page.prevMonth();
    await page.nextMonth();
    const cells = selectedCells(page);
    assertEq(cells.length, 1, '回本月应只有今天一个圈');
    assertEq(cells[0].dateKey, todayKey, '选中的应是今天');
  });

  await test('在上个月点选一天 → 只有那天带圈；翻回本月 → 今天带圈', async () => {
    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    await page.prevMonth();
    const target = page.data.cells.find((cell) => cell.inMonth);
    await page.selectDay({ currentTarget: { dataset: { date: target.dateKey, inMonth: 'true' } } });
    const cells = selectedCells(page);
    assertEq(cells.length, 1, '点选后应只有一天带圈');
    assertEq(cells[0].dateKey, target.dateKey, '带圈的应是点选的那天');
    assertEq(page.data.selectedDate, target.dateKey, 'selectedDate 应切到点选日');
    // 翻回本月：点选日不在本月、今天在本月 → 今天带圈
    await page.nextMonth();
    const back = selectedCells(page);
    assertEq(back.length, 1, '回本月应只有今天一个圈');
    assertEq(back[0].dateKey, todayKey, '选中的应是今天');
  });

  await test('翻到下个月（未来月）→ 没有任何圈，也不会选中未来日期', async () => {
    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    await page.nextMonth();
    assertEq(page.data.monthKey, nextMonthKey, '应显示下个月');
    assertEq(selectedCells(page).length, 0, '未来月不应凭空出现选中圈');
    assertEq(page.data.selectedDate, todayKey, '选中日期应保留为今天');
    assertEq(page.data.isFutureSelected, false, '未点选未来日期时不应进入未来模式');
  });

  await test('翻月后卡片不跨月显示：未点选时不显示上月运动，点选后才显示', async () => {
    // 在上个月 15 号造一条跑步记录
    const lastMonthDay = `${lastMonthKey}-15`;
    await rt.appInstance.saveRecord({
      date: lastMonthDay,
      sportsDetail: [{ type: 'run', minutes: 30 }]
    });

    const page = loadPage('pages/record/index.js');
    await page.onLoad();
    await page.prevMonth();
    // 未点选：选中日期（今天）不在本月 → 卡片数据全部为空
    assertEq(page.data.isSelectedInView, false, '选中日期不在本月');
    assertEq(page.data.sportsDetail.length, 0, '未点选时不应显示运动记录');
    assertEq(page.data.sportOptions.length, 0, '运动图标区也应为空');
    assert(page.data.detailLine.indexOf('点选') > -1, `detailLine 应为点选提示，实际:${page.data.detailLine}`);

    // 点选上个月 15 号 → 该天的运动记录显示出来
    await page.selectDay({ currentTarget: { dataset: { date: lastMonthDay, inMonth: 'true' } } });
    assertEq(page.data.isSelectedInView, true, '点选后选中日期在本月');
    assertEq(page.data.sportsDetail.length, 1, '点选后应显示该天运动记录');
    assertEq(page.data.sportsDetail[0].type, 'run', '运动类型应为 run');
    assert(page.data.sportOptions.length > 0, '点选后运动图标区应显示');
  });

  summary();
}

run().catch((e) => { console.error(e); process.exit(1); });
