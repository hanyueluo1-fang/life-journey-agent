'''临时：验证额度修复——DB limit_=100 时第 6 次聊天应 200（此前硬编码 5 会 429）。'''
import json
import os
import urllib.request

import pymysql
from dotenv import load_dotenv

TOKEN = (
    'eyJvcGVuaWQiOiJsNC10ZXN0LXVzZXIiLCJleHAiOjE3OTg4MDczODN9.'
    '7PRGI09uE3YrluSIhkztkrtbs8TEY5UUbRvBJUVIjSc'
)
BASE = 'http://127.0.0.1:8099'

load_dotenv('.env')
db = pymysql.connect(
    host='127.0.0.1', port=3307, user=os.environ['MYSQL_USER'],
    password=os.environ['MYSQL_PASSWORD'], database=os.environ['MYSQL_DATABASE'],
    autocommit=True,
)
cur = db.cursor()
cur.execute("DELETE FROM chat_quota WHERE _openid='l4-test-user'")
cur.execute(
    "INSERT INTO chat_quota (_openid, period, used, limit_, updatedAt)"
    " VALUES ('l4-test-user', '2026-12', 0, 100, NOW())"
)
print('quota row: limit_=100, used=0')


def chat(question: str) -> tuple[int, dict]:
    req = urllib.request.Request(
        BASE + '/chat',
        data=json.dumps({'question': question}).encode(),
        headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {TOKEN}'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


for i in range(1, 7):
    status, body = chat('你好')
    quota = body.get('quota', {})
    print(f'第 {i} 条: HTTP {status} quota={quota.get("used")}/{quota.get("limit")} remaining={quota.get("remaining")}')

cur.execute("SELECT used, limit_ FROM chat_quota WHERE _openid='l4-test-user'")
print('DB 最终:', cur.fetchone())
cur.execute("DELETE FROM chat_quota WHERE _openid='l4-test-user'")
cur.execute("DELETE FROM chat_log WHERE _openid='l4-test-user'")
db.close()
