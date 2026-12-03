// getInsights：拉全部记录 + settings，服务端算 summary 返回
// lib/ 目录里的 date.js / cycle.js / sports.js 是从项目根 lib/ 同步过来的
// 改完项目根的 lib 后要跑 scripts/sync-cloudfunctions-lib.sh 再重传本函数
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();
const { buildInsightsSummary } = require('./lib/cycle');

function stripInternal(doc) {
  if (!doc) return doc;
  const { _id, _openid, createdAt, updatedAt, ...rest } = doc;
  return rest;
}

exports.main = async () => {
  const { OPENID } = cloud.getWXContext();

  // 记录一次拉全量。用户量大 or 单人记录条数超过 1000 后要改分页拉。
  // 但对当前"个人姨妈记录"场景，一年就 ~60 条 start/end，5 年 300 条，远够用。
  const recordsRes = await db.collection('yima_records')
    .where({ _openid: OPENID })
    .orderBy('date', 'asc')
    .limit(1000)
    .get();

  const settingsRes = await db.collection('yima_settings')
    .where({ _openid: OPENID })
    .limit(1)
    .get();

  const records = recordsRes.data.map(stripInternal);
  const settings = settingsRes.data.length ? stripInternal(settingsRes.data[0]) : null;

  return {
    settings,
    records,
    summary: buildInsightsSummary(records, settings || {})
  };
};
