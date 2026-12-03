const { createHash, timingSafeEqual } = require('node:crypto');

const PAGE_SIZE = 100;
const PERIOD_FIELDS = { date: true, periodPhase: true, isPeriodStart: true, isPeriodEnd: true };
const EXERCISE_FIELDS = { date: true, sportsDetail: true };
const START_PHASES = new Set(['start', '开始']);
const END_PHASES = new Set(['end', '结束']);
// Match the mini program's lib/sports.js catalog and distance rules.
const SPORTS = new Map([
  ['run', '跑步'], ['walk', '走路'], ['cycle', '骑行'], ['hike', '徒步'],
  ['swim', '游泳'], ['yoga', '瑜伽'], ['dance', '跳舞'], ['gym', '力量'],
  ['ball', '球类'], ['travel', '旅行'],
]);
const DISTANCE_SPORTS = new Set(['run', 'walk', 'cycle', 'hike']);
const shanghaiDate = new Intl.DateTimeFormat('en', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
});

function todayKey() {
  const parts = Object.fromEntries(shanghaiDate.formatToParts().map(({ type, value }) => [type, value]));
  return [parts.year, parts.month, parts.day].join('-');
}

function isDate(value) {
  if (typeof value !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value)) return false;
  const date = new Date(value + 'T00:00:00.000Z');
  return value.slice(0, 4) !== '0000' && Number.isFinite(date.getTime())
    && date.toISOString().slice(0, 10) === value;
}

function httpResponse(statusCode, data) {
  return {
    statusCode,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    body: JSON.stringify(data),
  };
}

function isAuthorized(headers, digest) {
  const header = Object.entries(headers || {}).find(([name]) => name.toLowerCase() === 'authorization');
  const value = header && header[1];
  if (typeof value !== 'string' || !/^Bearer [A-Za-z0-9_-]{43}$/.test(value)) return false;
  const hash = createHash('sha256').update(value.slice(7)).digest();
  return timingSafeEqual(hash, digest);
}

async function* ownerRecords(db, openid, { start, end, order, fields }) {
  const _ = db.command;
  let cursor;
  while (true) {
    let date = _.gte(start).and(_.lte(end));
    if (cursor !== undefined) {
      date = date.and(order === 'asc' ? _.gt(cursor) : _.lt(cursor));
    }
    const page = await db.collection('yima_records')
      .where({ _openid: openid, date })
      .field(fields)
      .orderBy('date', order)
      .limit(PAGE_SIZE)
      .get();
    for (const record of page.data) yield record;
    if (page.data.length < PAGE_SIZE) return;
    // The mini program uses a unique (_openid, date) index.
    cursor = page.data[page.data.length - 1].date;
  }
}

async function latestPeriod(db, openid, end) {
  let endDate = null;
  for await (const record of ownerRecords(db, openid, {
    start: '0001-01-01', end, order: 'desc', fields: PERIOD_FIELDS,
  })) {
    if (!isDate(record.date)) continue;
    if (record.isPeriodEnd === true || END_PHASES.has(record.periodPhase)) {
      endDate = record.date;
    }
    if (record.isPeriodStart === true || START_PHASES.has(record.periodPhase)) {
      return { start_date: record.date, end_date: endDate, source_id: 'wechat-period:' + record.date, actual: true };
    }
  }
  return null;
}

async function exercises(db, openid, start, end) {
  const result = [];
  for await (const record of ownerRecords(db, openid, {
    start, end, order: 'asc', fields: EXERCISE_FIELDS,
  })) {
    if (!isDate(record.date) || !Array.isArray(record.sportsDetail)) continue;
    for (const [index, entry] of record.sportsDetail.entries()) {
      if (!entry || !SPORTS.has(entry.type)) continue;
      const duration = Math.round(Number(entry.minutes));
      if (!Number.isFinite(duration) || duration <= 0) continue;
      const km = DISTANCE_SPORTS.has(entry.type) ? Number(entry.distance) : NaN;
      const distance = Number.isFinite(km) && km > 0 ? Math.round(km * 10) / 10 : null;
      const travel = entry.type === 'travel';
      const item = {
        date: record.date,
        type: SPORTS.get(entry.type),
        minutes: travel ? null : duration,
        distance,
        source_id: ['wechat-exercise', record.date, index + 1].join(':'),
      };
      if (travel) item.days = duration;
      result.push(item);
    }
  }
  return result;
}

function createHandler(db, { openid, tokenHash }) {
  const digest = typeof tokenHash === 'string' && /^[a-f0-9]{64}$/i.test(tokenHash)
    ? Buffer.from(tokenHash, 'hex') : null;
  return async (event = {}) => {
    if (event.httpMethod !== 'POST') {
      return httpResponse(405, { ok: false, error: 'method_not_allowed' });
    }
    if (typeof openid !== 'string' || !openid.trim() || !digest) {
      return httpResponse(503, { ok: false, error: 'not_configured' });
    }
    if (!isAuthorized(event.headers, digest)) {
      return httpResponse(401, { ok: false, error: 'unauthorized' });
    }

    let input;
    try {
      input = JSON.parse(event.body);
    } catch {
      return httpResponse(400, { ok: false, error: 'invalid_arguments' });
    }
    if (!input || typeof input !== 'object' || Array.isArray(input)) {
      return httpResponse(400, { ok: false, error: 'invalid_arguments' });
    }

    try {
      const keys = Object.keys(input);
      if (input.action === 'get_latest_period' && keys.length === 1) {
        return httpResponse(200, { ok: true, data: await latestPeriod(db, openid, todayKey()) });
      }
      if (input.action === 'get_exercises' && keys.length === 3
        && isDate(input.start_date) && isDate(input.end_date) && input.start_date <= input.end_date) {
        return httpResponse(200, {
          ok: true, data: await exercises(db, openid, input.start_date, input.end_date),
        });
      }
      return httpResponse(400, { ok: false, error: 'invalid_arguments' });
    } catch {
      return httpResponse(502, { ok: false, error: 'query_failed' });
    }
  };
}

module.exports = { createHandler };
