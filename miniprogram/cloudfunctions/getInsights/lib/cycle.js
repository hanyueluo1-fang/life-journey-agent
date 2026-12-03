const {
  addDays,
  buildMonthGrid,
  diffDays,
  formatDate,
  formatLongDate,
  startOfDay,
  toDate
} = require('./date');
const {
  SPORT_MAP,
  getSportUnitLabel,
  normalizeSportsDetail
} = require('./sports');

const DEFAULT_SETTINGS = {
  lastPeriodStart: '',
  avgCycleDays: 29,
  avgPeriodDays: 6,
  remindBeforeDays: 2,
  reminderTime: '21:00',
  silentMode: true,
  quietStart: '22:30',
  quietEnd: '07:30',
  sportsPreference: ['run', 'yoga', 'swim', 'walk']
};

const STATE_LABELS = {
  period: '经期',
  ovulation: '排卵期',
  predicted: '预测经期',
  normal: '普通日'
};

const PERIOD_PHASES = new Set(['start', 'ongoing', 'end', '开始', '进行中', '结束']);
const PERIOD_START_PHASES = new Set(['start', '开始']);
const PERIOD_END_PHASES = new Set(['end', '结束']);

function normalizeSettings(raw = {}) {
  // raw 可能是 null（云函数首次拉取 / 朋友圈单页模式尚未登录时），
  // 用空对象兜底，避免 `{...null}` 在老版本 JSCore 上抛 TypeError。
  const source = raw && typeof raw === 'object' ? raw : {};
  const merged = {
    ...DEFAULT_SETTINGS,
    ...source
  };
  if (!Array.isArray(merged.sportsPreference)) {
    merged.sportsPreference = DEFAULT_SETTINGS.sportsPreference.slice();
  } else {
    // 只保留合法运动类型
    merged.sportsPreference = merged.sportsPreference.filter((type) => SPORT_MAP[type]);
    if (!merged.sportsPreference.length) {
      merged.sportsPreference = DEFAULT_SETTINGS.sportsPreference.slice();
    }
  }
  return merged;
}

function normalizeRecord(raw = {}) {
  if (!raw) {
    return null;
  }
  const record = { ...raw };
  if (Array.isArray(record.symptoms)) {
    record.symptoms = record.symptoms.filter(Boolean);
  }
  if (Array.isArray(record.sportsDetail)) {
    record.sportsDetail = normalizeSportsDetail(record.sportsDetail);
  } else {
    record.sportsDetail = [];
  }
  return record;
}

function recordsToMap(records = []) {
  return records.reduce((acc, item) => {
    if (item && item.date) {
      acc[item.date] = normalizeRecord(item);
    }
    return acc;
  }, {});
}

function isPeriodStartRecord(record) {
  return Boolean(record && (record.isPeriodStart || PERIOD_START_PHASES.has(record.periodPhase)));
}

function isPeriodEndRecord(record) {
  return Boolean(record && (record.isPeriodEnd || PERIOD_END_PHASES.has(record.periodPhase)));
}

function isPeriodRecord(record) {
  return Boolean(record && (record.isPeriod || PERIOD_PHASES.has(record.periodPhase)));
}

function sortRecordsByDate(records) {
  return records
    .filter((record) => record && record.date)
    .sort((left, right) => {
      if (left.date === right.date) {
        return 0;
      }
      return left.date < right.date ? -1 : 1;
    });
}

function findLatestPeriodStart(recordsMap = {}) {
  return sortRecordsByDate(Object.values(recordsMap))
    .filter(isPeriodStartRecord)
    .slice(-1)[0] || null;
}

function getAnchorDate(settings, recordsMap) {
  const startRecord = findLatestPeriodStart(recordsMap);

  if (startRecord && startRecord.date) {
    return toDate(startRecord.date);
  }

  if (settings.lastPeriodStart) {
    return toDate(settings.lastPeriodStart);
  }

  return toDate(new Date());
}

function buildPeriodRanges(recordsMap = {}, settings = {}) {
  const todayKey = formatDate(new Date());
  const normalizedSettings = normalizeSettings(settings);
  const periodLength = Number(normalizedSettings.avgPeriodDays) || DEFAULT_SETTINGS.avgPeriodDays;
  const ranges = [];
  let openRange = null;

  sortRecordsByDate(Object.values(recordsMap)).forEach((record) => {
    if (isPeriodStartRecord(record)) {
      if (openRange) {
        const cappedEndKey = formatDate(addDays(openRange.startKey, periodLength - 1));
        const untilNext = formatDate(addDays(record.date, -1));
        const boundedEndKey = cappedEndKey < untilNext ? cappedEndKey : untilNext;
        ranges.push({
          ...openRange,
          endKey: todayKey < boundedEndKey ? todayKey : boundedEndKey,
          open: true
        });
      }
      openRange = {
        startKey: record.date,
        endKey: '',
        open: true
      };
    }

    if (isPeriodEndRecord(record)) {
      if (openRange) {
        ranges.push({
          ...openRange,
          endKey: record.date,
          open: false
        });
        openRange = null;
      } else {
        ranges.push({
          startKey: record.date,
          endKey: record.date,
          open: false
        });
      }
    }
  });

  if (openRange) {
    if (openRange.startKey > todayKey) {
      ranges.push({
        ...openRange,
        endKey: openRange.startKey,
        open: true
      });
    } else {
      const cappedEndKey = formatDate(addDays(openRange.startKey, periodLength - 1));
      ranges.push({
        ...openRange,
        endKey: todayKey < cappedEndKey ? todayKey : cappedEndKey,
        open: true
      });
    }
  }

  return ranges;
}

function findRangeForDate(dateKey, ranges = []) {
  return ranges.find((range) => dateKey >= range.startKey && dateKey <= range.endKey) || null;
}

function findLatestRange(ranges = []) {
  return ranges.length ? ranges[ranges.length - 1] : null;
}

function getCycleState(dateInput, settings = {}, recordsMap = {}, periodRanges) {
  const normalizedSettings = normalizeSettings(settings);
  const date = startOfDay(dateInput);
  const dateKey = formatDate(date);
  const record = recordsMap[dateKey];
  const actualRanges = periodRanges || buildPeriodRanges(recordsMap, normalizedSettings);
  const actualPeriodRange = findRangeForDate(dateKey, actualRanges);

  let state = 'normal';
  let periodBoundary = '';
  let predictedRange = null;

  if (actualPeriodRange) {
    state = 'period';
    if (dateKey === actualPeriodRange.startKey) {
      periodBoundary = 'start';
    }
    if (dateKey === actualPeriodRange.endKey && !actualPeriodRange.open) {
      periodBoundary = periodBoundary ? 'both' : 'end';
    }
  } else if (record) {
    if (isPeriodRecord(record)) {
      state = 'period';
      if (isPeriodStartRecord(record)) {
        periodBoundary = 'start';
      }
      if (isPeriodEndRecord(record)) {
        periodBoundary = periodBoundary ? 'both' : 'end';
      }
    } else if (record.isOvulation) {
      state = 'ovulation';
    } else if (record.isPredicted) {
      state = 'predicted';
    }
  }

  const anchorDate = getAnchorDate(normalizedSettings, recordsMap);
  const cycleLength = Number(normalizedSettings.avgCycleDays) || DEFAULT_SETTINGS.avgCycleDays;
  const periodLength = Number(normalizedSettings.avgPeriodDays) || DEFAULT_SETTINGS.avgPeriodDays;
  const offset = diffDays(date, anchorDate);
  const cycleIndex = ((offset % cycleLength) + cycleLength) % cycleLength;
  const cycleDay = offset >= 0 ? cycleIndex + 1 : null;

  // 预测（predicted / ovulation）按最新周期长度从锚点向后铺；
  // 真实经期已经被上面的 actualPeriodRange 分支挑走，不会被覆盖。
  if (state === 'normal' && offset >= 0) {
    if (cycleIndex < periodLength) {
      const startKey = formatDate(addDays(date, -cycleIndex));
      // 如果这一天所在 cycle 的真实经期已闭合（用户已标记结束），
      // 说明这次经期实际长度以用户数据为准，闭合日之后不应再显示预测经期色。
      const cycleRange = actualRanges.find((r) => r && r.startKey === startKey);
      const cycleClosed = Boolean(cycleRange && !cycleRange.open);
      if (!cycleClosed) {
        state = 'predicted';
        predictedRange = {
          startKey,
          endKey: formatDate(addDays(startKey, periodLength - 1))
        };
      }
    } else {
      const ovulationDay = cycleLength - 14;
      if (cycleIndex >= ovulationDay - 1 && cycleIndex <= ovulationDay + 1) {
        state = 'ovulation';
      }
    }
  }

  return {
    dateKey,
    state,
    stateLabel: STATE_LABELS[state] || STATE_LABELS.normal,
    cycleDay,
    record,
    actualPeriodRange,
    predictedRange,
    periodBoundary,
    settings: normalizedSettings
  };
}

function summarizeRecord(record) {
  if (!record) {
    return {
      flow: '未记录',
      pain: '未记录',
      note: '还没有记录内容',
      temperature: '未记录',
      mood: '未记录',
      symptoms: []
    };
  }

  const hasPain = record.pain !== undefined && record.pain !== null && record.pain !== '';
  const sportsDetail = Array.isArray(record.sportsDetail) ? record.sportsDetail : [];
  // 只统计按分钟计的运动分钟数，旅行（按天）不并入
  const totalMinutes = sportsDetail.reduce((sum, entry) => {
    const meta = SPORT_MAP[entry.type];
    if (meta && meta.unit === 'day') {
      return sum;
    }
    return sum + (Number(entry.minutes) || 0);
  }, 0);

  return {
    flow: record.flowLevel ? `流量 ${record.flowLevel}` : '流量 未填',
    pain: hasPain ? `痛感 ${record.pain}/5` : '痛感 未填',
    note: record.note || '还没有备注',
    temperature: record.temperature ? `${record.temperature}℃` : '未测量',
    mood: record.moodLabel || record.mood || '未记录',
    symptoms: Array.isArray(record.symptoms) ? record.symptoms : [],
    sportsDetail,
    sportText: sportsDetail.length ? `运动 ${sportsDetail.length} 项 · 共${totalMinutes}分钟` : ''
  };
}

function buildMonthModel(monthInput, settings = {}, records = [], selectedDateKey) {
  const normalizedSettings = normalizeSettings(settings);
  const recordsMap = recordsToMap(records);
  const periodRanges = buildPeriodRanges(recordsMap, normalizedSettings);
  const latestPeriodRange = findLatestRange(periodRanges);
  const monthGrid = buildMonthGrid(monthInput);
  const selectedDate = selectedDateKey || formatDate(new Date());

  const cells = monthGrid.cells.map((cell) => {
    const stateInfo = getCycleState(cell.date, normalizedSettings, recordsMap, periodRanges);
    const selected = cell.dateKey === selectedDate;
    const today = cell.isToday;
    const cellRecord = stateInfo.record || null;
    const sportsDetail = Array.isArray(cellRecord && cellRecord.sportsDetail) ? cellRecord.sportsDetail : [];
    const firstSportMeta = sportsDetail.length ? SPORT_MAP[sportsDetail[0].type] : null;
    const hasPain = cellRecord && cellRecord.pain !== undefined && cellRecord.pain !== null && cellRecord.pain !== '';
    return {
      ...cell,
      state: stateInfo.state,
      stateLabel: stateInfo.stateLabel,
      selected,
      hasRecord: Boolean(stateInfo.record),
      hasFlowPainRecord: Boolean(cellRecord && (cellRecord.flowLevel || hasPain)),
      hasSports: sportsDetail.length > 0,
      firstSportIcon: firstSportMeta ? firstSportMeta.icon : '',
      record: cellRecord,
      periodBoundary: stateInfo.periodBoundary,
      today
    };
  });

  const selectedRecord = recordsMap[selectedDate] || null;
  const selectedState = getCycleState(selectedDate, normalizedSettings, recordsMap, periodRanges);
  const summary = summarizeRecord(selectedRecord);
  const todayKey = formatDate(new Date());
  const todayState = getCycleState(todayKey, normalizedSettings, recordsMap, periodRanges);
  const todayRecord = recordsMap[todayKey] || null;
  const todaySummary = summarizeRecord(todayRecord);

  const selectedRange = selectedState.actualPeriodRange || selectedState.predictedRange;
  const expectedEndText = buildExpectedEndText(selectedState, selectedRange);

  return {
    monthKey: monthGrid.monthKey,
    monthLabel: monthGrid.monthLabel,
    monthName: monthGrid.monthName,
    weekLabels: monthGrid.weekLabels,
    cells,
    settings: normalizedSettings,
    periodRanges,
    latestPeriodRange,
    selectedDate,
    selectedState,
    selectedRecord,
    selectedSummary: summary,
    todayKey,
    todayState,
    todaySummary,
    todayLabel: todayState.state === 'period' ? '今天 · 经期中' : `${formatLongDate(todayKey)} · ${todayState.stateLabel}`,
    selectedLabel: selectedDate === todayKey ? '今天' : formatLongDate(selectedDate),
    selectedCycleDayLabel: selectedState.cycleDay ? `周期第 ${selectedState.cycleDay} 天` : '周期天数待校准',
    cycleDayLabel: todayState.cycleDay ? `当前第 ${todayState.cycleDay} 天` : '周期天数待校准',
    expectedEndText,
    detailLine: buildDetailLine(selectedRecord, selectedDate)
  };
}

function buildExpectedEndText(selectedState, range) {
  if (!range) {
    return '预计结束时间待校准';
  }
  if (selectedState.state === 'period') {
    if (range.open) {
      return '本次经期待标记结束';
    }
    return `实际结束 ${formatLongDate(range.endKey)}`;
  }
  if (selectedState.state === 'predicted') {
    return `预测结束 ${formatLongDate(range.endKey)}`;
  }
  return '预计结束时间待校准';
}

function buildDetailLine(record, dateKey) {
  const summary = summarizeRecord(record);
  const pieces = [
    formatLongDate(dateKey),
    summary.flow,
    summary.pain
  ];

  if (summary.note && summary.note !== '还没有备注') {
    pieces.push(`备注：${summary.note}`);
  }
  if (summary.sportText) {
    pieces.push(summary.sportText);
  }

  return pieces.join('  ');
}

function buildInsightsSummary(records = [], settings = {}) {
  const normalizedSettings = normalizeSettings(settings);
  const recordsMap = recordsToMap(records);
  const list = Object.values(recordsMap).sort((left, right) => {
    if (left.date === right.date) {
      return 0;
    }
    return left.date < right.date ? -1 : 1;
  });

  const totalRecords = list.length;

  // 用真实经期区间算平均周期 / 平均经期，找不到就退回到设置里的默认值
  const ranges = buildPeriodRanges(recordsMap, normalizedSettings)
    .slice()
    .sort((left, right) => (left.startKey < right.startKey ? -1 : 1));

  const cycleDaysList = [];
  for (let i = 1; i < ranges.length; i += 1) {
    const prev = ranges[i - 1];
    const curr = ranges[i];
    if (prev && curr && prev.startKey && curr.startKey) {
      cycleDaysList.push(diffDays(toDateFromKey(curr.startKey), toDateFromKey(prev.startKey)));
    }
  }

  const closedPeriodDaysList = ranges
    .filter((range) => range && range.startKey && range.endKey && !range.open)
    .map((range) => diffDays(toDateFromKey(range.endKey), toDateFromKey(range.startKey)) + 1);

  const avgCycleDays = cycleDaysList.length
    ? Math.round(cycleDaysList.reduce((sum, day) => sum + day, 0) / cycleDaysList.length)
    : normalizedSettings.avgCycleDays;

  const avgPeriodDays = closedPeriodDaysList.length
    ? Math.round(closedPeriodDaysList.reduce((sum, day) => sum + day, 0) / closedPeriodDaysList.length)
    : normalizedSettings.avgPeriodDays;

  const sportsStats = buildSportsStats(list);

  return {
    totalRecords,
    avgCycleDays,
    avgPeriodDays,
    reminderTime: normalizedSettings.reminderTime,
    remindBeforeDays: normalizedSettings.remindBeforeDays,
    silentMode: normalizedSettings.silentMode,
    quietStart: normalizedSettings.quietStart,
    quietEnd: normalizedSettings.quietEnd,
    recentCycles: buildRecentCycles(list, normalizedSettings),
    sportsStats
  };
}

// 按月/年聚合运动记录，返回 { yearBuckets: [...], monthBuckets: [...] }
// 每个 bucket 形如 { key: '2026', label: '2026 年', rows: [{ type, label, icon, count, minutes, distance? }] }
function buildSportsStats(records = []) {
  const yearMap = {};
  const monthMap = {};

  records.forEach((record) => {
    if (!record || !record.date) {
      return;
    }
    const detail = Array.isArray(record.sportsDetail) ? record.sportsDetail : [];
    if (!detail.length) {
      return;
    }
    const yearKey = record.date.slice(0, 4);
    const monthKey = record.date.slice(0, 7);
    detail.forEach((entry) => {
      if (!entry || !entry.type || !SPORT_MAP[entry.type]) {
        return;
      }
      accumulateSport(yearMap, yearKey, entry);
      accumulateSport(monthMap, monthKey, entry);
    });
  });

  return {
    yearBuckets: bucketsToList(yearMap, formatYearLabel),
    monthBuckets: bucketsToList(monthMap, formatMonthBucketLabel)
  };
}

function accumulateSport(map, bucketKey, entry) {
  if (!map[bucketKey]) {
    map[bucketKey] = {};
  }
  const bucket = map[bucketKey];
  const meta = SPORT_MAP[entry.type];
  if (!bucket[entry.type]) {
    bucket[entry.type] = {
      type: entry.type,
      label: meta.label,
      icon: meta.icon,
      needsDistance: Boolean(meta.needsDistance),
      unit: meta.unit || 'minute',
      unitLabel: getSportUnitLabel(entry.type),
      count: 0,
      minutes: 0,
      distance: 0
    };
  }
  const row = bucket[entry.type];
  row.count += 1;
  row.minutes += Number(entry.minutes) || 0;
  if (meta.needsDistance && entry.distance) {
    row.distance += Number(entry.distance) || 0;
  }
}

function bucketsToList(map, labelFn) {
  return Object.keys(map)
    .sort((left, right) => (left < right ? 1 : -1))
    .map((key) => {
      const rows = Object.values(map[key])
        .sort((left, right) => right.count - left.count)
        .map((row) => ({
          ...row,
          minutes: Math.round(row.minutes),
          distance: row.needsDistance ? Math.round(row.distance * 10) / 10 : 0
        }));
      const totalCount = rows.reduce((sum, row) => sum + row.count, 0);
      // 只累加按分钟计的运动，旅行（按天）不并入分钟总数
      const totalMinutes = rows
        .filter((row) => (row.unit || 'minute') === 'minute')
        .reduce((sum, row) => sum + row.minutes, 0);
      return {
        key,
        label: labelFn(key),
        rows,
        totalCount,
        totalMinutes
      };
    });
}

function formatYearLabel(key) {
  return `${key} 年`;
}

function formatMonthBucketLabel(key) {
  const [year, month] = key.split('-');
  return `${year} 年 ${Number(month)} 月`;
}

function buildRecentCycles(records = [], settings = {}, limit = 6) {
  const normalizedSettings = normalizeSettings(settings);
  const recordsMap = recordsToMap(records);
  const ranges = buildPeriodRanges(recordsMap, normalizedSettings)
    .slice()
    .sort((left, right) => (left.startKey < right.startKey ? -1 : 1));

  const today = startOfDay(new Date());

  const items = ranges.map((range, index) => {
    if (!range || !range.startKey) {
      return null;
    }
    const startDate = toDateFromKey(range.startKey);
    const nextRange = ranges[index + 1];
    let cycleDays = 0;
    let cycleOngoing = false;
    if (nextRange && nextRange.startKey) {
      cycleDays = diffDays(toDateFromKey(nextRange.startKey), startDate);
    } else {
      // 最新一次周期还未到下一次经期，用"距今已过的天数"作为进行中的周期长度
      const elapsed = diffDays(today, startDate);
      if (elapsed > 0) {
        cycleDays = elapsed;
        cycleOngoing = true;
      }
    }
    const periodDays = range.endKey
      ? diffDays(toDateFromKey(range.endKey), startDate) + 1
      : 0;
    const dateLabel = `${startDate.getMonth() + 1}/${startDate.getDate()}`;
    return {
      startKey: range.startKey,
      dateLabel,
      cycleDays,
      cycleOngoing,
      periodDays
    };
  }).filter(Boolean);

  const trimmed = items.slice(-limit);
  // 用两组数据的共同最大值做归一化，保证周期柱和经期柱的比例一致
  const sharedMax = trimmed.reduce((max, item) => {
    const local = Math.max(item.cycleDays || 0, item.periodDays || 0);
    return local > max ? local : max;
  }, 0);

  const CHART_MAX_RPX = 200;
  const MIN_BAR_RPX = 10;

  return trimmed.map((item) => {
    const cyclePx = sharedMax > 0 && item.cycleDays > 0
      ? Math.max(MIN_BAR_RPX, Math.round((item.cycleDays / sharedMax) * CHART_MAX_RPX))
      : 0;
    const periodPx = sharedMax > 0 && item.periodDays > 0
      ? Math.max(MIN_BAR_RPX, Math.round((item.periodDays / sharedMax) * CHART_MAX_RPX))
      : 0;
    return {
      ...item,
      cycleLabel: item.cycleDays > 0 ? (item.cycleOngoing ? `${item.cycleDays}+` : `${item.cycleDays}`) : '-',
      periodLabel: item.periodDays > 0 ? `${item.periodDays}` : '-',
      cyclePx,
      periodPx
    };
  });
}

function toDateFromKey(dateKey) {
  const [year, month, day] = dateKey.split('-').map(Number);
  return new Date(year, month - 1, day);
}

module.exports = {
  DEFAULT_SETTINGS,
  buildInsightsSummary,
  buildMonthModel,
  getCycleState,
  normalizeSettings,
  summarizeRecord
};
