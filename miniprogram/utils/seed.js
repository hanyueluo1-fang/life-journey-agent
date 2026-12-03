// 演示数据种子：生成过去 ~6 个月的周期记录 + 运动记录，塞进 state 里
// 目的：小程序首次打开、或点了"清空测试数据"后，还能看到丰富的日历/洞察内容
const { addDays, formatDate, toDate } = require('../lib/date');
const { normalizeSportsDetail } = require('../lib/sports');

// 可预测的伪随机（用日期字符串做种子），保证每次进入 demo 数据都一样，方便测试
function hashSeed(str) {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash + str.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}
function rand(seed, min, max) {
  return min + (hashSeed(seed) % (max - min + 1));
}
function chance(seed, pct) {
  return (hashSeed(seed) % 100) < pct;
}

// 演示用运动池（按用户偏好优先，其它偶尔穿插）
const SPORT_POOL = [
  { type: 'run',   minutes: [25, 45], distance: [3.0, 6.5] },
  { type: 'walk',  minutes: [30, 60], distance: [2.0, 5.0] },
  { type: 'yoga',  minutes: [30, 60] },
  { type: 'swim',  minutes: [30, 50] },
  { type: 'cycle', minutes: [40, 80], distance: [8.0, 18.0] },
  { type: 'gym',   minutes: [40, 70] },
  { type: 'dance', minutes: [30, 60] }
];

function pickSport(seed) {
  const idx = hashSeed(seed) % SPORT_POOL.length;
  const s = SPORT_POOL[idx];
  const minutes = rand(seed + '-m', s.minutes[0], s.minutes[1]);
  const entry = { type: s.type, minutes };
  if (s.distance) {
    // 距离精确到 0.1
    const d = s.distance[0] + ((hashSeed(seed + '-d') % 100) / 100) * (s.distance[1] - s.distance[0]);
    entry.distance = Math.round(d * 10) / 10;
  }
  return entry;
}

/**
 * 生成种子数据
 * @param {object} opts
 * @param {Date}   [opts.today]              今天日期（默认 new Date()）
 * @param {number} [opts.cycles]             生成多少个完整周期（默认 6，约半年）
 * @param {number} [opts.avgCycle]           平均周期天数（默认 29）
 * @param {number} [opts.avgPeriod]          平均经期天数（默认 6）
 * @param {number} [opts.daysSinceLastStart] 最近一次经期距今多少天（默认 8）
 * @param {number} [opts.remindBeforeDays]   提前几天提醒（默认 2）
 * @returns {{ settings: object, records: object }} 可直接塞进 demo state
 */
function buildSeed(opts = {}) {
  const today = opts.today || new Date();
  const cycles = opts.cycles || 6;
  const avgCycle = opts.avgCycle || 29;
  const avgPeriod = opts.avgPeriod || 6;
  const daysSinceLastStart = opts.daysSinceLastStart != null ? opts.daysSinceLastStart : 8;
  const remindBeforeDays = opts.remindBeforeDays != null ? opts.remindBeforeDays : 2;

  const records = {};

  // 生成过去 N 个周期的经期开始日，从最早往今天推
  const latestStart = addDays(today, -daysSinceLastStart);
  const cycleStarts = [];
  for (let i = 0; i < cycles; i++) {
    // 最新一次严格锚定 latestStart（方便演示精准命中），其它周期允许 ±2 天抖动
    const jitter = i === 0 ? 0 : (hashSeed('cs' + i) % 5) - 2;
    const offset = i * avgCycle + jitter;
    cycleStarts.unshift(addDays(latestStart, -offset));
  }

  // 为每个周期写 start / end 两条经期记录
  cycleStarts.forEach((startDate, idx) => {
    const startKey = formatDate(startDate);
    const periodLen = avgPeriod + (hashSeed('pl' + idx) % 3) - 1; // 5~7 天
    const endDate = addDays(startDate, periodLen - 1);
    const endKey = formatDate(endDate);

    records[startKey] = {
      date: startKey,
      periodPhase: 'start',
      isPeriod: true,
      isPeriodStart: true,
      isPeriodEnd: false,
      symptoms: [],
      sports: [],
      sportsDetail: []
    };
    if (endKey !== startKey) {
      records[endKey] = {
        date: endKey,
        periodPhase: 'end',
        isPeriod: true,
        isPeriodStart: false,
        isPeriodEnd: true,
        symptoms: [],
        sports: [],
        sportsDetail: []
      };
    }
  });

  // 从最早一个周期开始日到今天，每天 ~40% 概率安排 1 次运动，10% 概率 2 次
  const rangeStart = cycleStarts[0];
  const dayCount = Math.max(1, Math.round((today - rangeStart) / 86400000));
  for (let d = 0; d <= dayCount; d++) {
    const date = addDays(rangeStart, d);
    const key = formatDate(date);
    if (!chance('sp' + key, 45)) continue;

    const sports = [pickSport('sp1-' + key)];
    if (chance('sp2-' + key, 25)) {
      const second = pickSport('sp2-' + key);
      if (second.type !== sports[0].type) sports.push(second);
    }
    const normalized = normalizeSportsDetail(sports);
    const prev = records[key] || {
      date: key,
      periodPhase: '',
      isPeriod: false,
      isPeriodStart: false,
      isPeriodEnd: false,
      symptoms: [],
      sports: []
    };
    records[key] = { ...prev, sportsDetail: normalized };
  }

  // 生成的最新一次经期开始日就是 settings.lastPeriodStart
  const lastPeriodStart = formatDate(cycleStarts[cycleStarts.length - 1]);

  return {
    settings: {
      lastPeriodStart,
      avgCycleDays: avgCycle,
      avgPeriodDays: avgPeriod,
      remindBeforeDays,
      reminderTime: '21:00',
      silentMode: true,
      quietStart: '22:30',
      quietEnd: '07:30',
      sportsPreference: ['run', 'yoga', 'swim', 'walk']
    },
    records
  };
}

module.exports = { buildSeed };
