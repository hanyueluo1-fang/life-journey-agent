// saveRecord：按 (_openid, date) upsert 单条记录；
// 若这条是新的 isPeriodStart 且比现有 lastPeriodStart 更晚，同步更新 yima_settings.lastPeriodStart
const cloud = require('wx-server-sdk');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const db = cloud.database();

// 白名单：客户端不能塞任意 key 到 record
const RECORD_ALLOWED = [
  'periodPhase',
  'isPeriod',
  'isPeriodStart',
  'isPeriodEnd',
  'flowLevel',
  'pain',
  'note',
  'symptoms',
  'sportsDetail',
  'temperature',
  'mood',
  'moodLabel',
  'sports'
];

const PHASE_MAP = { 开始: 'start', 进行中: 'ongoing', 结束: 'end' };

function pickAllowed(payload = {}) {
  const out = {};
  RECORD_ALLOWED.forEach((key) => {
    if (Object.prototype.hasOwnProperty.call(payload, key)) {
      out[key] = payload[key];
    }
  });
  return out;
}

function normalizeSportsDetail(list) {
  if (!Array.isArray(list)) return [];
  return list
    .filter((entry) => entry && typeof entry === 'object' && entry.type)
    .map((entry) => {
      const minutes = Number(entry.minutes) || 0;
      const out = { type: String(entry.type), minutes };
      if (entry.distance !== undefined && entry.distance !== null && entry.distance !== '') {
        const distance = Number(entry.distance);
        if (!Number.isNaN(distance)) out.distance = distance;
      }
      return out;
    });
}

function stripInternalFields(doc) {
  if (!doc) return doc;
  const { _id, _openid, createdAt, updatedAt, ...rest } = doc;
  return rest;
}

exports.main = async (event = {}) => {
  const { OPENID } = cloud.getWXContext();
  const date = event.date;
  if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    throw new Error('invalid date: expected yyyy-mm-dd');
  }

  const patchRaw = pickAllowed(event);
  // 归一化 periodPhase（中文别名 → 英文枚举）
  if (Object.prototype.hasOwnProperty.call(patchRaw, 'periodPhase')) {
    patchRaw.periodPhase = PHASE_MAP[patchRaw.periodPhase] || patchRaw.periodPhase || '';
  }
  // 归一化 sportsDetail 里的数值
  if (Object.prototype.hasOwnProperty.call(patchRaw, 'sportsDetail')) {
    patchRaw.sportsDetail = normalizeSportsDetail(patchRaw.sportsDetail);
  }

  const now = new Date();
  const records = db.collection('yima_records');
  const existing = await records.where({ _openid: OPENID, date }).limit(1).get();

  let mergedRecord;
  if (existing.data.length) {
    const doc = existing.data[0];
    await records.doc(doc._id).update({ data: { ...patchRaw, updatedAt: now } });
    mergedRecord = { ...doc, ...patchRaw, updatedAt: now };
  } else {
    // 新增：补齐几个布尔字段的默认值，避免读回来是 undefined
    const inserted = {
      _openid: OPENID,
      date,
      periodPhase: '',
      isPeriod: false,
      isPeriodStart: false,
      isPeriodEnd: false,
      symptoms: [],
      sports: [],
      sportsDetail: [],
      ...patchRaw,
      createdAt: now,
      updatedAt: now
    };
    const addRes = await records.add({ data: inserted });
    mergedRecord = { _id: addRes._id, ...inserted };
  }

  // 若本次是 isPeriodStart 且比现有 lastPeriodStart 更晚，同步 settings.lastPeriodStart
  if (patchRaw.isPeriodStart || mergedRecord.isPeriodStart) {
    const settingsCol = db.collection('yima_settings');
    const settingsDoc = await settingsCol.where({ _openid: OPENID }).limit(1).get();
    if (settingsDoc.data.length) {
      const prev = settingsDoc.data[0].lastPeriodStart || '';
      if (!prev || date > prev) {
        await settingsCol.doc(settingsDoc.data[0]._id).update({
          data: { lastPeriodStart: date, updatedAt: now }
        });
      }
    } else {
      // settings 还不存在 → 先造一份，保证 checkReminder 有 anchor
      await settingsCol.add({
        data: {
          _openid: OPENID,
          lastPeriodStart: date,
          avgCycleDays: 29,
          avgPeriodDays: 6,
          remindBeforeDays: 2,
          reminderTime: '21:00',
          silentMode: true,
          quietStart: '22:30',
          quietEnd: '07:30',
          sportsPreference: ['run', 'yoga', 'swim', 'walk'],
          createdAt: now,
          updatedAt: now
        }
      });
    }
  }

  return { record: stripInternalFields(mergedRecord) };
};
