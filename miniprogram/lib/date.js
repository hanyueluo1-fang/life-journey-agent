function pad2(value) {
  return String(value).padStart(2, '0');
}

function toDate(input) {
  if (!input) {
    return new Date();
  }
  if (input instanceof Date) {
    return new Date(input.getTime());
  }
  if (typeof input === 'string') {
    if (/^\d{4}-\d{2}-\d{2}$/.test(input)) {
      return new Date(`${input}T00:00:00`);
    }
    if (/^\d{4}-\d{2}$/.test(input)) {
      return new Date(`${input}-01T00:00:00`);
    }
  }
  return new Date(input);
}

function startOfDay(input) {
  const date = toDate(input);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function addDays(input, days) {
  const date = startOfDay(input);
  date.setDate(date.getDate() + days);
  return date;
}

function addMonths(input, months) {
  const date = startOfDay(input);
  date.setMonth(date.getMonth() + months);
  return date;
}

function diffDays(left, right) {
  const ms = startOfDay(left).getTime() - startOfDay(right).getTime();
  return Math.round(ms / 86400000);
}

function formatDate(input) {
  const date = toDate(input);
  return [
    date.getFullYear(),
    pad2(date.getMonth() + 1),
    pad2(date.getDate())
  ].join('-');
}

function formatMonthKey(input) {
  const date = toDate(input);
  return [date.getFullYear(), pad2(date.getMonth() + 1)].join('-');
}

function formatMonthLabel(input) {
  const date = toDate(input);
  return `${date.getMonth() + 1}月`;
}

function formatLongDate(input) {
  const date = toDate(input);
  return `${date.getMonth() + 1}月${date.getDate()}日`;
}

function startOfMonth(input) {
  const date = toDate(input);
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function endOfMonth(input) {
  const date = toDate(input);
  return new Date(date.getFullYear(), date.getMonth() + 1, 0);
}

function isSameDate(left, right) {
  return formatDate(left) === formatDate(right);
}

function buildMonthGrid(input) {
  const monthDate = toDate(input);
  const firstDay = startOfMonth(monthDate);
  const startWeekday = firstDay.getDay();
  const gridStart = addDays(firstDay, -startWeekday);
  const todayKey = formatDate(new Date());
  const monthKey = formatMonthKey(monthDate);
  const weekLabels = ['日', '一', '二', '三', '四', '五', '六'];

  // 按当月实际需要的周数生成格子，避免固定 6 行时最后多出一整行空白
  const daysInMonth = endOfMonth(monthDate).getDate();
  const totalCells = Math.ceil((startWeekday + daysInMonth) / 7) * 7;

  const cells = [];
  for (let index = 0; index < totalCells; index += 1) {
    const date = addDays(gridStart, index);
    const key = formatDate(date);
    cells.push({
      date,
      dateKey: key,
      day: date.getDate(),
      weekDay: date.getDay(),
      inMonth: formatMonthKey(date) === monthKey,
      isToday: key === todayKey
    });
  }

  return {
    monthKey,
    monthLabel: formatMonthLabel(monthDate),
    monthName: `${monthDate.getFullYear()}年${monthDate.getMonth() + 1}月`,
    weekLabels,
    cells,
    firstDay,
    lastDay: endOfMonth(monthDate)
  };
}

module.exports = {
  addDays,
  addMonths,
  buildMonthGrid,
  diffDays,
  endOfMonth,
  formatDate,
  formatLongDate,
  formatMonthKey,
  formatMonthLabel,
  isSameDate,
  startOfDay,
  startOfMonth,
  toDate
};
