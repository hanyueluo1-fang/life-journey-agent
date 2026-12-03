'''临时冒烟：保存时校验的拒绝路径（只测拒绝，不覆盖现有 key）。'''
import json
import os
import urllib.request

import pymysql
from dotenv import load_dotenv

from app.api.auth import sign_token

load_dotenv('.env')
openid = os.environ['WECHAT_HISTORY_OPENID'].strip()
token = sign_token(openid)

req = urllib.request.Request(
    'http://127.0.0.1:8099/chat/key',
    data=json.dumps({'provider': 'deepseek', 'apiKey': 'sk-明显无效的key'}).encode('utf-8'),
    headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        print('意外 200:', resp.read().decode('utf-8')[:200])
except urllib.error.HTTPError as e:
    print(f'保存无效 key → HTTP {e.code}: {e.read().decode("utf-8", "replace")[:200]}')

db = pymysql.connect(
    host=os.getenv('MYSQL_HOST', '127.0.0.1'),
    port=int(os.getenv('MYSQL_PORT', '3306')),
    user=os.environ['MYSQL_USER'],
    password=os.environ['MYSQL_PASSWORD'],
    database=os.environ['MYSQL_DATABASE'],
)
with db.cursor() as cursor:
    cursor.execute('SELECT provider, updatedAt FROM chat_api_key WHERE _openid=%s', (openid,))
    print('库存 key 未受影响:', cursor.fetchone())
db.close()
