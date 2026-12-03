// 运动类型元数据：所有涉及运动的页面（setup/record/insights）共用这份配置

// unit 缺省为 'minute'（按分钟计时）；旅行按「天」计，用 unit: 'day'
const SPORT_CATALOG = [
  { type: 'run', label: '跑步', icon: '🏃', needsDistance: true },
  { type: 'walk', label: '走路', icon: '🚶', needsDistance: true },
  { type: 'cycle', label: '骑行', icon: '🚴', needsDistance: true },
  { type: 'hike', label: '徒步', icon: '🥾', needsDistance: true },
  { type: 'swim', label: '游泳', icon: '🏊', needsDistance: false },
  { type: 'yoga', label: '瑜伽', icon: '🧘', needsDistance: false },
  { type: 'dance', label: '跳舞', icon: '💃', needsDistance: false },
  { type: 'gym', label: '力量', icon: '🏋️', needsDistance: false },
  { type: 'ball', label: '球类', icon: '⛹️', needsDistance: false },
  { type: 'travel', label: '旅行', icon: '🧳', needsDistance: false, unit: 'day' }
];

const SPORT_UNIT_LABELS = { minute: '分钟', day: '天' };

const SPORT_MAP = SPORT_CATALOG.reduce((acc, item) => {
  acc[item.type] = item;
  return acc;
}, {});

function getSportMeta(type) {
  return SPORT_MAP[type] || null;
}

function needsDistance(type) {
  const meta = SPORT_MAP[type];
  return Boolean(meta && meta.needsDistance);
}

// 运动计量单位：默认按分钟，旅行按天
function getSportUnit(type) {
  const meta = SPORT_MAP[type];
  return (meta && meta.unit) || 'minute';
}

function getSportUnitLabel(type) {
  return SPORT_UNIT_LABELS[getSportUnit(type)] || SPORT_UNIT_LABELS.minute;
}

// 把 settings 里保存的用户偏好（type 数组）展开成带元数据的列表
function expandPreference(preference = []) {
  if (!Array.isArray(preference)) {
    return [];
  }
  return preference
    .map((type) => SPORT_MAP[type])
    .filter(Boolean);
}

// 归一化一条运动记录：过滤非法项，保证 minutes 是正整数、distance 是正数
function normalizeSportDetail(entry) {
  if (!entry || !entry.type || !SPORT_MAP[entry.type]) {
    return null;
  }
  const minutes = Number(entry.minutes);
  if (!minutes || minutes <= 0) {
    return null;
  }
  const record = {
    type: entry.type,
    minutes: Math.round(minutes)
  };
  if (SPORT_MAP[entry.type].needsDistance) {
    const distance = Number(entry.distance);
    if (distance && distance > 0) {
      record.distance = Math.round(distance * 10) / 10;
    }
  }
  return record;
}

function normalizeSportsDetail(list = []) {
  if (!Array.isArray(list)) {
    return [];
  }
  return list.map(normalizeSportDetail).filter(Boolean);
}

module.exports = {
  SPORT_CATALOG,
  SPORT_MAP,
  SPORT_UNIT_LABELS,
  getSportMeta,
  getSportUnit,
  getSportUnitLabel,
  needsDistance,
  expandPreference,
  normalizeSportDetail,
  normalizeSportsDetail
};
