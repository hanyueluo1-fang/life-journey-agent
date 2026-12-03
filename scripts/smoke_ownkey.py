'''临时冒烟：ownkey 模式（kimi 自带 Key）端到端验证。

对 8098 临时实例（修复后的 provider 配置）发一次 /chat：
- chat_api_key 里有 kimi key → 走 ownkey 模式，不计额度
- 期望：200 + 正常回答（证明解密 + api.kimi.com/coding/v1 链路通）
'''
import json
import os
import urllib.request

from dotenv import load_dotenv

from app.api.auth import sign_token

load_dotenv('.env')
openid = os.environ['WECHAT_HISTORY_OPENID'].strip()
token = sign_token(openid)

req = urllib.request.Request(
    'http://127.0.0.1:8098/chat',
    data=json.dumps({'question': '我上次月经是什么时候？'}).encode('utf-8'),
    headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=150) as resp:
        body = json.loads(resp.read().decode('utf-8'))
    print('=== 200 OK ===')
    print('answer:', body.get('answer', '')[:200])
    print('quotaMode:', body.get('quota', {}).get('quotaMode'))
    print('quota:', {k: v for k, v in body.get('quota', {}).items() if k != 'quotaMode'})
except urllib.error.HTTPError as e:
    print(f'=== HTTP {e.code} ===')
    print(e.read().decode('utf-8', 'replace')[:300])
