const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { test } = require('node:test');
const { createHandler } = require('../queryAgentHistory/history');

const token = 'x'.repeat(43);
const settings = { openid: 'owner', tokenHash: createHash('sha256').update(token).digest('hex') };

function comparison(predicate) {
  return { predicate, and: (other) => comparison((value) => predicate(value) && other.predicate(value)) };
}

function fakeDb(records) {
  const queries = [];
  const db = {
    queries,
    command: {
      gte: (left) => comparison((right) => right >= left),
      lte: (left) => comparison((right) => right <= left),
      gt: (left) => comparison((right) => right > left),
      lt: (left) => comparison((right) => right < left),
    },
    collection(name) {
      assert.equal(name, 'yima_records');
      return {
        where(filter) {
          queries.push(filter);
          return this;
        },
        field(fields) {
          this.fields = fields;
          return this;
        },
        orderBy(field, direction) {
          assert.equal(field, 'date');
          this.direction = direction;
          return this;
        },
        limit(count) {
          this.count = count;
          return this;
        },
        async get() {
          const filter = queries.at(-1);
          const selected = records
            .filter((row) => filter._openid === row._openid && filter.date.predicate(row.date))
            .sort((a, b) => a.date.localeCompare(b.date) * (this.direction === 'asc' ? 1 : -1));
          return {
            data: selected.slice(0, this.count)
              .map((row) => Object.fromEntries(Object.keys(this.fields).map((key) => [key, row[key]]))),
          };
        },
      };
    },
  };
  return db;
}

function invoke(handler, body, accessToken = token) {
  return handler({
    httpMethod: 'POST',
    headers: { Authorization: 'Bearer ' + accessToken },
    body: JSON.stringify(body),
  });
}

test('latest period pairs the newest explicit start to the first explicit end', async () => {
  const db = fakeDb([
    { _openid: 'owner', date: '2023-01-01', isPeriodStart: true },
    { _openid: 'owner', date: '2023-02-02', periodPhase: '开始' },
    { _openid: 'owner', date: '2023-02-05', periodPhase: 'ongoing', isPeriod: true },
    { _openid: 'owner', date: '2023-02-06', periodPhase: '结束' },
    { _openid: 'owner', date: '2023-02-08', isPeriodEnd: true },
    { _openid: 'owner', date: '2023-03-01', isPredicted: true },
    { _openid: 'owner', date: '9999-12-31', isPeriodStart: true },
    { _openid: 'someone-else', date: '2023-03-10', isPeriodStart: true },
  ]);
  const response = await invoke(createHandler(db, settings), { action: 'get_latest_period' });
  assert.equal(response.statusCode, 200);
  assert.equal(response.headers['Cache-Control'], 'no-store');
  assert.deepEqual(JSON.parse(response.body).data, {
    start_date: '2023-02-02', end_date: '2023-02-06', source_id: 'wechat-period:2023-02-02', actual: true,
  });
  assert.ok(db.queries.every((query) => query._openid === 'owner'));
});

test('open period has no inferred end and orphan end does not create a start', async () => {
  const action = { action: 'get_latest_period' };
  const oldEnd = { _openid: 'owner', date: '2023-02-05', isPeriodEnd: true };
  const start = { _openid: 'owner', date: '2023-03-05', isPeriodStart: true };
  const open = await invoke(createHandler(fakeDb([oldEnd, start]), settings), action);
  assert.equal(JSON.parse(open.body).data.end_date, null);
  const missing = await invoke(createHandler(fakeDb([oldEnd]), settings), action);
  assert.equal(JSON.parse(missing.body).data, null);

  const sameDay = await invoke(
    createHandler(fakeDb([{ ...start, isPeriodEnd: true }]), settings), action,
  );
  assert.equal(JSON.parse(sameDay.body).data.end_date, start.date);
});

test('sports preserve date boundaries, km and travel days with minimum fields', async () => {
  const db = fakeDb([
    { _openid: 'owner', date: '2023-11-30', note: 'private', sportsDetail: [
      { type: 'run', minutes: 20, distance: 3.5 },
      { type: 'travel', minutes: 2, distance: 7 },
    ] },
    { _openid: 'owner', date: '2023-12-01', sportsDetail: [
      { type: 'yoga', minutes: 10 },
      { type: 'fake-type', minutes: 30 },
      { type: 'walk', minutes: 0 },
    ] },
    { _openid: 'owner', date: '2023-12-02', sportsDetail: [{ type: 'run', minutes: 25 }] },
    { _openid: 'someone-else', date: '2023-12-01', sportsDetail: [{ type: 'walk', minutes: 25 }] },
  ]);
  const handler = createHandler(db, settings);
  const response = await invoke(handler, {
    action: 'get_exercises', start_date: '2023-11-30', end_date: '2023-12-01',
  });
  assert.equal(response.statusCode, 200);
  assert.deepEqual(JSON.parse(response.body).data, [
    { date: '2023-11-30', type: '跑步', minutes: 20, distance: 3.5, source_id: 'wechat-exercise:2023-11-30:1' },
    { date: '2023-11-30', type: '旅行', minutes: null, distance: null, days: 2, source_id: 'wechat-exercise:2023-11-30:2' },
    { date: '2023-12-01', type: '瑜伽', minutes: 10, distance: null, source_id: 'wechat-exercise:2023-12-01:1' },
  ]);
  const empty = await invoke(handler, {
    action: 'get_exercises', start_date: '2023-12-03', end_date: '2023-12-04',
  });
  assert.deepEqual(JSON.parse(empty.body), { ok: true, data: [] });
});

test('pagination traverses both date orders without duplicating dates', async () => {
  const records = Array.from({ length: 130 }, (_, index) => ({
    _openid: 'owner',
    date: new Date(Date.UTC(2023, 0, index + 1)).toISOString().slice(0, 10),
    isPeriodStart: index === 4,
    isPeriodEnd: index === 9,
    sportsDetail: [{ type: 'run', minutes: 20 }],
  }));
  const db = fakeDb(records);
  const handler = createHandler(db, settings);
  const exercises = await invoke(handler, {
    action: 'get_exercises', start_date: records[0].date, end_date: records.at(-1).date,
  });
  assert.deepEqual(JSON.parse(exercises.body).data.map((row) => row.date), records.map((row) => row.date));
  assert.equal(db.queries.length, 2);

  const period = await invoke(handler, { action: 'get_latest_period' });
  assert.equal(JSON.parse(period.body).data.start_date, records[4].date);
  assert.equal(JSON.parse(period.body).data.end_date, records[9].date);
  assert.equal(db.queries.length, 4);
});

test('wrong token, forged identity, invalid dates and unset config never access DB', async () => {
  const db = fakeDb([]);
  const handler = createHandler(db, settings);
  const request = { action: 'get_latest_period' };
  assert.equal((await invoke(handler, request, 'y'.repeat(43))).statusCode, 401);
  assert.equal((await invoke(handler, { ...request, _openid: 'someone-else' })).statusCode, 400);
  assert.equal((await invoke(handler, { action: 'resetRecords' })).statusCode, 400);
  assert.equal((await invoke(handler, {
    action: 'get_exercises', start_date: '2023-02-29', end_date: '2023-03-01',
  })).statusCode, 400);
  assert.equal((await invoke(createHandler(db, {}), request)).statusCode, 503);
  assert.equal(db.queries.length, 0);
});

test('database failure returns a sanitized upstream error', async () => {
  const db = fakeDb([]);
  db.collection = () => { throw new Error('private diagnostics'); };
  const response = await invoke(createHandler(db, settings), { action: 'get_latest_period' });
  assert.equal(response.statusCode, 502);
  assert.deepEqual(JSON.parse(response.body), { ok: false, error: 'query_failed' });
});
