const { buildInsightsSummary, normalizeSettings } = require('../lib/cycle');
const { normalizeSportsDetail } = require('../lib/sports');
const { formatDate } = require('../lib/date');
const { buildSeed } = require('./seed');

// ============================================================
// 演示场景开关：改这一行就能切换首次进入时的姨妈提醒剧本
// 改完后：开发者工具 → 「清缓存」→「全部清除」→ 重新编译
//
//   'empty'      完全空的状态（无经期记录、无 lastPeriodStart）——手动走一遍完整流程
//   'default'    距上次 8 天  / remindBefore=2 → 太早，不弹
//   'scene1'     距上次 26 天 / remindBefore=1 → 不弹（3>1，太早）；用户改到 3 后弹「3 天后」
//   'scene1-d1'  距上次 28 天 / remindBefore=1 → 直接弹「1 天后」，用来验证「提前 1 天」
//   'scene3'     距上次 26 天 / remindBefore=3 → 立刻弹「3 天后」；标记开始后不再弹
//   'today'      距上次 29 天 / remindBefore=3 → 弹「预计今天…」
//   'late'       距上次 32 天 / remindBefore=3 → 弹「已迟 3 天」
// avgCycle=29 → daysUntil = 29 - daysSinceLastStart
// ============================================================
const SCENARIO = 'empty';

const SCENARIO_PRESETS = {
  default:     { daysSinceLastStart: 8,  remindBeforeDays: 2 },
  scene1:      { daysSinceLastStart: 26, remindBeforeDays: 1 },
  'scene1-d1': { daysSinceLastStart: 28, remindBeforeDays: 1 },
  scene3:      { daysSinceLastStart: 26, remindBeforeDays: 3 },
  today:       { daysSinceLastStart: 29, remindBeforeDays: 3 },
  late:        { daysSinceLastStart: 32, remindBeforeDays: 3 }
};

const _preset = SCENARIO_PRESETS[SCENARIO] || SCENARIO_PRESETS.default;

// SCENARIO === 'empty' 时给一份干净的初始状态，方便用户手动走完整端到端流程
// 其它场景仍旧用种子数据造出对应剧本
const _seed = SCENARIO === 'empty'
  ? {
      settings: {
        lastPeriodStart: '',
        avgCycleDays: 29,
        avgPeriodDays: 6,
        remindBeforeDays: 2,
        reminderTime: '21:00',
        silentMode: true,
        quietStart: '22:30',
        quietEnd: '07:30',
        sportsPreference: ['run', 'yoga', 'swim', 'walk']
      },
      records: {}
    }
  : buildSeed({
      cycles: 6,
      avgCycle: 29,
      avgPeriod: 6,
      daysSinceLastStart: _preset.daysSinceLastStart,
      remindBeforeDays: _preset.remindBeforeDays
    });

const state = {
  user: {
    openid: 'demo-openid',
    nickName: '微信用户',
    avatarUrl: ''
  },
  settings: normalizeSettings(_seed.settings),
  records: _seed.records
};

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function normalizeDateKey(dateKey) {
  if (dateKey && /^\d{4}-\d{2}-\d{2}$/.test(dateKey)) {
    return dateKey;
  }
  return formatDate(new Date());
}

async function bootstrap() {
  return {
    user: clone(state.user),
    settings: clone(state.settings)
  };
}

async function saveSettings(payload = {}) {
  state.settings = normalizeSettings({
    ...state.settings,
    ...payload
  });
  return {
    settings: clone(state.settings)
  };
}

async function saveRecord(payload = {}) {
  const dateKey = normalizeDateKey(payload.date);
  const current = state.records[dateKey] || { date: dateKey };
  const periodPhaseMap = {
    开始: 'start',
    进行中: 'ongoing',
    结束: 'end'
  };
  const hasPhase = Object.prototype.hasOwnProperty.call(payload, 'periodPhase');
  const periodPhase = hasPhase
    ? (periodPhaseMap[payload.periodPhase] || payload.periodPhase || '')
    : (current.periodPhase || '');
  const isPeriodStart = payload.isPeriodStart !== undefined
    ? Boolean(payload.isPeriodStart)
    : (periodPhase === 'start' || current.isPeriodStart || false);
  const isPeriodEnd = payload.isPeriodEnd !== undefined
    ? Boolean(payload.isPeriodEnd)
    : (periodPhase === 'end' || current.isPeriodEnd || false);
  const isPeriod = payload.isPeriod !== undefined
    ? Boolean(payload.isPeriod)
    : (isPeriodStart || isPeriodEnd || Boolean(periodPhase) || current.isPeriod || false);
  const mergeSports = Array.isArray(payload.sports)
    ? payload.sports.filter(Boolean)
    : current.sports || [];
  const hasSportsDetail = Object.prototype.hasOwnProperty.call(payload, 'sportsDetail');
  const nextSportsDetail = hasSportsDetail
    ? normalizeSportsDetail(payload.sportsDetail)
    : (Array.isArray(current.sportsDetail) ? current.sportsDetail : []);
  const next = {
    ...current,
    ...payload,
    date: dateKey,
    periodPhase,
    isPeriod,
    isPeriodStart,
    isPeriodEnd,
    symptoms: Array.isArray(payload.symptoms)
      ? payload.symptoms.filter(Boolean)
      : current.symptoms || [],
    sports: mergeSports,
    sportsDetail: nextSportsDetail
  };
  state.records[dateKey] = next;
  if (isPeriodStart) {
    // 只有当新标记的开始比现有 lastPeriodStart 更晚时，才更新 settings.lastPeriodStart
    // 避免用户回头补录早期数据时把"最近一次开始"往前推
    const prevStart = state.settings && state.settings.lastPeriodStart;
    if (!prevStart || dateKey > prevStart) {
      state.settings = normalizeSettings({
        ...state.settings,
        lastPeriodStart: dateKey
      });
    }
  }
  return {
    record: clone(next)
  };
}

function shiftMonthKey(monthKey, delta) {
  const [year, month] = monthKey.split('-').map(Number);
  const date = new Date(year, month - 1 + delta, 1);
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  return `${y}-${m}`;
}

async function getMonthData(payload = {}) {
  const monthKey = payload.monthKey || formatDate(new Date()).slice(0, 7);
  const prevMonthKey = shiftMonthKey(monthKey, -1);
  const nextMonthKey = shiftMonthKey(monthKey, 1);
  const records = Object.values(state.records)
    .filter((record) => {
      if (!record || !record.date) {
        return false;
      }
      const recordMonth = record.date.slice(0, 7);
      return recordMonth === monthKey
        || recordMonth === prevMonthKey
        || recordMonth === nextMonthKey;
    })
    .sort((left, right) => left.date < right.date ? -1 : 1);
  return {
    settings: clone(state.settings),
    records: clone(records),
    monthKey
  };
}

async function getInsights() {
  return {
    settings: clone(state.settings),
    summary: buildInsightsSummary(Object.values(state.records), state.settings),
    records: clone(Object.values(state.records))
  };
}

async function resetRecords(payload = {}) {
  const preserveSettings = payload.preserveSettings !== false;
  const preserveUser = payload.preserveUser !== false;
  const nextSettings = preserveSettings
    ? clone(state.settings)
    : normalizeSettings();
  const nextUser = preserveUser
    ? clone(state.user)
    : clone({
        openid: 'demo-openid',
        nickName: '微信用户',
        avatarUrl: ''
      });
  state.records = {};
  state.settings = nextSettings;
  state.user = nextUser;
  return {
    user: clone(state.user),
    settings: clone(state.settings),
    records: []
  };
}

module.exports = {
  bootstrap,
  saveSettings,
  saveRecord,
  getMonthData,
  getInsights,
  resetRecords
};
