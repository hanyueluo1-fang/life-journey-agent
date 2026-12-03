// 姨妈提醒计算：纯函数，输入 settings + records + 今天，输出「是否要提醒」和提醒文案
// 不改任何页面 UI，只在 app 层生命周期里根据这个结果弹 wx.showModal
const { addDays, diffDays, formatDate, formatLongDate, startOfDay, toDate } = require('./date');

/**
 * @param {object} settings - normalizeSettings 后的对象
 * @param {Array} records   - 全部记录（可含运动记录，我们只用经期端点）
 * @param {Date}  today     - 今天，方便测试时注入
 * @returns {{
 *   show: boolean,             // 是否需要弹提醒
 *   reason?: string,           // 为什么不弹（no-history/in-period/too-early/stale）
 *   daysUntil?: number,        // 距离预测经期还有几天（负数表示已迟）
 *   predictedStartKey?: string,// 预测经期开始日（yyyy-mm-dd），用来做去重节流
 *   message?: string           // 弹窗文案
 * }}
 */
function computeReminder(settings, records, today) {
  const now = startOfDay(today || new Date());
  const s = settings || {};
  const {
    lastPeriodStart,
    avgCycleDays,
    avgPeriodDays,
    remindBeforeDays
  } = s;

  // 没设置过 lastPeriodStart，没法预测
  if (!lastPeriodStart || !/^\d{4}-\d{2}-\d{2}$/.test(lastPeriodStart)) {
    return { show: false, reason: 'no-history' };
  }
  if (!avgCycleDays || !avgPeriodDays || !remindBeforeDays) {
    return { show: false, reason: 'no-config' };
  }

  // 用 records 判断"当前是否在经期内"——比只算 avgPeriodDays 准
  // 找出所有 isPeriodStart，取最新那一条，看今天是否落在它 [start, end/或 start + avgPeriodDays - 1] 之间
  const starts = (Array.isArray(records) ? records : [])
    .filter((r) => r && r.date && r.isPeriodStart)
    .sort((a, b) => (a.date < b.date ? 1 : -1));
  if (starts.length > 0) {
    const latestStart = toDate(starts[0].date);
    // 匹配一个 isPeriodEnd（记录日期 > start，且距离 start 不超过 avgPeriodDays * 2 天，防止把很久之后的 end 认成配对）
    const endsAfter = (Array.isArray(records) ? records : [])
      .filter((r) => r && r.date && r.isPeriodEnd && r.date >= starts[0].date)
      .sort((a, b) => (a.date < b.date ? -1 : 1));
    let periodEndInclusive;
    if (endsAfter.length > 0
        && diffDays(toDate(endsAfter[0].date), latestStart) <= avgPeriodDays * 2) {
      periodEndInclusive = toDate(endsAfter[0].date);
    } else {
      // 没标结束，认为经期还在进行，末尾兜底用 avgPeriodDays - 1 天
      periodEndInclusive = addDays(latestStart, avgPeriodDays - 1);
    }
    if (now >= latestStart && now <= periodEndInclusive) {
      return { show: false, reason: 'in-period' };
    }
  }

  // 预测下一次开始日：lastPeriodStart + avgCycleDays
  const anchor = toDate(lastPeriodStart);
  const predictedStart = addDays(anchor, avgCycleDays);
  const predictedStartKey = formatDate(predictedStart);
  const daysUntil = diffDays(predictedStart, now); // >0 表示还没到，=0 表示今天，<0 表示已迟

  // 太早，不提醒
  if (daysUntil > remindBeforeDays) {
    return { show: false, reason: 'too-early', daysUntil, predictedStartKey };
  }
  // 已迟太久（超过一个经期长度）说明这次预测过时了，也别再打扰
  if (daysUntil < -avgPeriodDays) {
    return { show: false, reason: 'stale', daysUntil, predictedStartKey };
  }

  let message;
  if (daysUntil > 0) {
    message = `预计 ${daysUntil} 天后（${formatLongDate(predictedStart)}）姨妈来潮，记得做好准备。`;
  } else if (daysUntil === 0) {
    message = '预计今天姨妈来潮，注意留意身体状况。';
  } else {
    message = `预计已迟 ${-daysUntil} 天，若已开始记得在记录页标记「开始」。`;
  }

  return {
    show: true,
    daysUntil,
    predictedStartKey,
    message
  };
}

module.exports = { computeReminder };
