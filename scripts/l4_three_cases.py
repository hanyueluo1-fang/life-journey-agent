'''临时：L4 三条必做用例的 API 级验证（测试号 l4-test-user，不碰真实用户数据）。

A. 标记经期开始：records.isPeriodStart + settings.lastPeriodStart 两表同步
B. 同一天二次编辑：records 该日只有一行，后写覆盖
C. 清空数据只删自己：测试号数据清空，真实用户行数不变
'''
from __future__ import annotations

import json
import os
import urllib.request

import pymysql
from dotenv import load_dotenv

BASE = 'http://127.0.0.1:8099'
TEST_OPENID = 'l4-test-user'
TEST_TOKEN = (
    'eyJvcGVuaWQiOiJsNC10ZXN0LXVzZXIiLCJleHAiOjE3OTg4MDczODN9.'
    '7PRGI09uE3YrluSIhkztkrtbs8TEY5UUbRvBJUVIjSc'
)
DATE = '2026-12-02'


def call(path: str, payload: dict | None = None, token: str = TEST_TOKEN) -> dict:
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    request = urllib.request.Request(
        BASE + path,
        data=data,
        headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'},
        method='POST' if payload is not None else 'GET',
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode('utf-8'))


def main() -> int:
    load_dotenv('.env')
    real_openid = os.environ['WECHAT_HISTORY_OPENID'].strip()
    db = pymysql.connect(
        host='127.0.0.1', port=3307,
        user=os.environ['MYSQL_USER'], password=os.environ['MYSQL_PASSWORD'],
        database=os.environ['MYSQL_DATABASE'], autocommit=True,
    )
    cur = db.cursor()
    results: list[tuple[str, bool, str]] = []

    def count(openid: str) -> int:
        cur.execute('SELECT COUNT(*) FROM records WHERE _openid=%s', (openid,))
        return int(cur.fetchone()[0])

    real_baseline = count(real_openid)

    # 清理测试号残留
    cur.execute('DELETE FROM records WHERE _openid=%s', (TEST_OPENID,))
    cur.execute('DELETE FROM settings WHERE _openid=%s', (TEST_OPENID,))
    db.commit()

    # A. 标记经期开始
    resp_a = call('/records', {'date': DATE, 'isPeriodStart': True})
    cur.execute(
        "SELECT isPeriodStart FROM records WHERE _openid=%s AND date=%s", (TEST_OPENID, DATE)
    )
    row_a = cur.fetchone()
    cur.execute("SELECT lastPeriodStart FROM settings WHERE _openid=%s", (TEST_OPENID,))
    row_s = cur.fetchone()
    ok_a = bool(row_a) and int(row_a[0]) == 1 and row_s is not None and str(row_s[0]) == DATE
    results.append((
        'A 标记经期开始（跨两表）', ok_a,
        f'records.isPeriodStart={row_a} settings.lastPeriodStart={row_s}',
    ))

    # B. 同一天二次编辑
    call('/records', {'date': DATE, 'sportsDetail': [{'type': 'walk', 'minutes': 10}]})
    call('/records', {'date': DATE, 'sportsDetail': [{'type': 'walk', 'minutes': 20}]})
    cur.execute(
        'SELECT COUNT(*) FROM records WHERE _openid=%s AND date=%s', (TEST_OPENID, DATE)
    )
    cnt = int(cur.fetchone()[0])
    cur.execute(
        'SELECT sportsDetail FROM records WHERE _openid=%s AND date=%s', (TEST_OPENID, DATE)
    )
    detail = json.loads(cur.fetchone()[0])
    ok_b = cnt == 1 and detail[0]['minutes'] == 20
    results.append(('B 同一天二次编辑（upsert 不重复）', ok_b, f'rows={cnt} detail={detail}'))

    # C. 清空数据只删自己
    call('/records', {'date': '2026-12-01', 'sportsDetail': [{'type': 'walk', 'minutes': 5}]})
    cur.execute('SELECT COUNT(*) FROM records WHERE _openid=%s', (TEST_OPENID,))
    test_before = int(cur.fetchone()[0])
    cur.execute(
        'INSERT INTO records'
        ' (_openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,'
        ' sports, sportsDetail, symptoms, createdAt, updatedAt)'
        ' VALUES (%s, %s, 0, 0, 0, %s, %s, %s, %s, NOW(6), NOW(6))',
        (
            TEST_OPENID, '2026-11-30', '',
            json.dumps([]), json.dumps([{'type': 'run', 'minutes': 3}], ensure_ascii=False),
            json.dumps([]),
        ),
    )
    db.commit()
    resp_c = call('/records/reset', {})
    cur.execute('SELECT COUNT(*) FROM records WHERE _openid=%s', (TEST_OPENID,))
    test_after = int(cur.fetchone()[0])
    real_after = count(real_openid)
    ok_c = test_after == 0 and real_after == real_baseline
    results.append(('C 清空数据只删自己', ok_c, f'test {test_before}->{test_after}, real {real_baseline}->{real_after}'))

    # 清理测试号残留
    cur.execute('DELETE FROM records WHERE _openid=%s', (TEST_OPENID,))
    cur.execute('DELETE FROM settings WHERE _openid=%s', (TEST_OPENID,))
    db.commit()
    db.close()

    print('=== L4 三条用例（API 级降级验证，测试号隔离）===')
    failed = 0
    for name, ok, evidence in results:
        print(f'{"PASS" if ok else "FAIL"}  {name}  | {evidence}')
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
