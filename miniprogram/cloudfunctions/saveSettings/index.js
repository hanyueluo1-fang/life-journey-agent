// saveSettings：按 _openid upsert yima_settings；返回最终 settings
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();

// 允许写入的白名单字段——避免客户端塞任意 key 到数据库
const ALLOWED_FIELDS = [
  'lastPeriodStart',
  'avgCycleDays',
  'avgPeriodDays',
  'remindBeforeDays',
  'reminderTime',
  'silentMode',
  'quietStart',
  'quietEnd',
  'sportsPreference'
];

function pickAllowed(payload = {}) {
  const out = {};
  ALLOWED_FIELDS.forEach((key) => {
    if (Object.prototype.hasOwnProperty.call(payload, key)) {
      out[key] = payload[key];
    }
  });
  return out;
}

function stripInternalFields(doc) {
  if (!doc) return doc;
  const { _id, _openid, createdAt, updatedAt, ...rest } = doc;
  return rest;
}

exports.main = async (event = {}) => {
  const { OPENID } = cloud.getWXContext();
  const patch = pickAllowed(event);
  const now = new Date();
  const settings = db.collection('yima_settings');
  const existing = await settings.where({ _openid: OPENID }).limit(1).get();

  if (existing.data.length) {
    await settings.doc(existing.data[0]._id).update({
      data: { ...patch, updatedAt: now }
    });
  } else {
    await settings.add({
      data: {
        _openid: OPENID,
        // 未提供的字段用默认值填充，避免读回来 undefined
        lastPeriodStart: '',
        avgCycleDays: 29,
        avgPeriodDays: 6,
        remindBeforeDays: 2,
        reminderTime: '21:00',
        silentMode: true,
        quietStart: '22:30',
        quietEnd: '07:30',
        sportsPreference: ['run', 'yoga', 'swim', 'walk'],
        ...patch,
        createdAt: now,
        updatedAt: now
      }
    });
  }

  const latest = await settings.where({ _openid: OPENID }).limit(1).get();
  return { settings: latest.data.length ? stripInternalFields(latest.data[0]) : null };
};
