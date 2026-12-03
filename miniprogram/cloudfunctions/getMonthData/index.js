// getMonthData：拉某月 ±1 的记录 + 当前 settings
// 前后各一个月是为了让记录页顶格显示的日历（6 行×7 列）可以画上/下月的边缘日
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();
const _ = db.command;

function stripInternal(doc) {
  if (!doc) return doc;
  const { _id, _openid, createdAt, updatedAt, ...rest } = doc;
  return rest;
}

function shiftMonthKey(monthKey, delta) {
  const [year, month] = monthKey.split('-').map(Number);
  const date = new Date(year, month - 1 + delta, 1);
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  return `${y}-${m}`;
}

function todayMonthKey() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  return `${y}-${m}`;
}

exports.main = async (event = {}) => {
  const { OPENID } = cloud.getWXContext();
  const monthKey = event.monthKey && /^\d{4}-\d{2}$/.test(event.monthKey)
    ? event.monthKey
    : todayMonthKey();
  const prevMonthKey = shiftMonthKey(monthKey, -1);
  const nextMonthKey = shiftMonthKey(monthKey, 1);
  const rangeStart = `${prevMonthKey}-01`;
  const rangeEnd = `${nextMonthKey}-31`;

  // 单次范围查询把 ±1 个月的记录一次拿出
  const recordsRes = await db.collection('yima_records')
    .where({
      _openid: OPENID,
      date: _.gte(rangeStart).and(_.lte(rangeEnd))
    })
    .orderBy('date', 'asc')
    .limit(200)
    .get();

  const settingsRes = await db.collection('yima_settings')
    .where({ _openid: OPENID })
    .limit(1)
    .get();

  return {
    settings: settingsRes.data.length ? stripInternal(settingsRes.data[0]) : null,
    records: recordsRes.data.map(stripInternal),
    monthKey
  };
};
