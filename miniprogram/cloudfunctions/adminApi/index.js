// adminApi：运营管理后台（网页版）的唯一后端入口，网页通过 @cloudbase/js-sdk 匿名登录调用。
// 一个函数承载全部管理动作（action 路由），统一口令鉴权：
//   stats      数据大盘：用户/记录/设置数量、经期开始数、近 30 天按天记录数、近 30 天运动分钟
//   listUsers  用户列表（按注册时间倒序分页，附每人记录数）
//   userDetail 某用户的 settings + 最近 100 条记录
//   wipeUser   清空指定用户的 records + settings（与 resetRecords 同口径：保留 yima_users 档案）
// 安全说明：网页端是匿名身份，没有可校验的 openid，所以靠口令把关。
// 口令只从云函数环境变量 ADMIN_KEY 读取，不写进源码；未配置时函数直接拒绝服务。
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();
const _ = db.command;
const $ = db.command.aggregate;

// 管理口令来自云开发控制台 → 云函数 → adminApi → 配置 → 环境变量 ADMIN_KEY。
// 仓库里不留口令；口令泄露后改环境变量重新部署即可作废旧口令。
const ADMIN_KEY = (process.env.ADMIN_KEY || '').trim();
if (!ADMIN_KEY) {
  throw new Error('ADMIN_KEY 未配置：请在云函数环境变量中设置管理口令');
}

function pad2(value) {
  return String(value).padStart(2, '0');
}

function formatDate(date) {
  return [date.getFullYear(), pad2(date.getMonth() + 1), pad2(date.getDate())].join('-');
}

async function stats() {
  const startDate = formatDate(new Date(Date.now() - 29 * 86400000));
  const [userCount, recordCount, settingsCount, periodStartCount, recent] = await Promise.all([
    db.collection('yima_users').count(),
    db.collection('yima_records').count(),
    db.collection('yima_settings').count(),
    db.collection('yima_records').where({ isPeriodStart: true }).count(),
    // date 是 'YYYY-MM-DD' 字符串，字符串比较即可；个人量级一次拉得下（上限 1000）
    db.collection('yima_records').where({ date: _.gte(startDate) }).limit(1000).get()
  ]);

  const byDay = {};
  let sportMinutes = 0;
  for (const rec of recent.data) {
    byDay[rec.date] = (byDay[rec.date] || 0) + 1;
    if (Array.isArray(rec.sportsDetail)) {
      for (const item of rec.sportsDetail) {
        sportMinutes += Number(item.minutes) || 0;
      }
    }
  }
  // 补齐最近 30 天每一天（没记录的补 0），前端直接画柱状图
  const last30 = [];
  for (let i = 29; i >= 0; i -= 1) {
    const key = formatDate(new Date(Date.now() - i * 86400000));
    last30.push({ date: key, count: byDay[key] || 0 });
  }

  return {
    userCount: userCount.total,
    recordCount: recordCount.total,
    settingsCount: settingsCount.total,
    periodStartCount: periodStartCount.total,
    last30RecordCount: recent.data.length,
    last30SportMinutes: sportMinutes,
    last30
  };
}

async function listUsers(payload = {}) {
  const pageSize = 20;
  const skip = Math.max(0, Number(payload.skip) || 0);
  const [users, grouped] = await Promise.all([
    db.collection('yima_users').orderBy('createdAt', 'desc').skip(skip).limit(pageSize).get(),
    db.collection('yima_records').aggregate().group({ _id: '$_openid', count: $.sum(1) }).end()
  ]);
  const countMap = {};
  for (const item of grouped.data) {
    countMap[item._id] = item.count;
  }
  return {
    pageSize,
    skip,
    users: users.data.map((user) => ({
      openid: user._openid,
      nickName: user.nickName || '微信用户',
      createdAt: user.createdAt || null,
      recordCount: countMap[user._openid] || 0
    }))
  };
}

async function userDetail(payload = {}) {
  const openid = payload.openid;
  if (!openid) {
    throw new Error('missing openid');
  }
  const [settings, records] = await Promise.all([
    db.collection('yima_settings').where({ _openid: openid }).limit(1).get(),
    db.collection('yima_records').where({ _openid: openid }).orderBy('date', 'desc').limit(100).get()
  ]);
  return {
    settings: settings.data[0] || null,
    records: records.data.map((rec) => ({
      date: rec.date,
      isPeriodStart: Boolean(rec.isPeriodStart),
      isPeriodEnd: Boolean(rec.isPeriodEnd),
      flowLevel: rec.flowLevel || '',
      pain: rec.pain,
      sports: Array.isArray(rec.sportsDetail) ? rec.sportsDetail : []
    }))
  };
}

async function wipeUser(payload = {}) {
  const openid = payload.openid;
  if (!openid) {
    throw new Error('missing openid');
  }
  // 只删该用户自己的行；yima_users 档案保留（用户重进小程序走首次设置）
  await db.collection('yima_records').where({ _openid: openid }).remove();
  await db.collection('yima_settings').where({ _openid: openid }).remove();
  return { wiped: openid };
}

exports.main = async (event = {}) => {
  // 口令不对一律拒绝，不泄露任何数据
  if (!event.adminKey || event.adminKey !== ADMIN_KEY) {
    return { ok: false, error: 'unauthorized' };
  }
  try {
    switch (event.action) {
      case 'stats':
        return { ok: true, data: await stats() };
      case 'listUsers':
        return { ok: true, data: await listUsers(event.payload || {}) };
      case 'userDetail':
        return { ok: true, data: await userDetail(event.payload || {}) };
      case 'wipeUser':
        return { ok: true, data: await wipeUser(event.payload || {}) };
      default:
        return { ok: false, error: `unknown action: ${event.action}` };
    }
  } catch (error) {
    return { ok: false, error: error.message || String(error) };
  }
};
