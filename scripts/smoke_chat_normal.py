'''临时冒烟脚本：以普通账户（非管理员）身份验证聊天接口的数据边界。

对 8098 端口的后端（ADMIN_OPENIDS 为空启动）用真实 openid 调用：
1. /chat/quota 应返回 accountType=normal、quotaMode=quota、5 次/月
2. 问照片 → 不得返回 images，不得含 mmbiz 链接，应说明没有可查照片记录
3. 问经期 → 应能用自己的记录回答（证明数据访问保留）
4. 问公众号文章 → 不得返回文章工具数据，不得编造
5. 额度随调用扣减；测完还原 chat_quota 行，不污染真实额度

用法：.venv\\Scripts\\python.exe -X utf8 scripts\\smoke_chat_normal.py
会消耗数次真实 LLM 调用，仅用于联调验证。
'''

from __future__ import annotations

import json
import re
import sys
import urllib.request

import pymysql
from dotenv import load_dotenv

import os

from app.api.auth import sign_token

BASE = os.getenv('SMOKE_BASE', 'http://127.0.0.1:8098')


def main() -> int:
    load_dotenv('.env')
    openid = os.environ['WECHAT_HISTORY_OPENID'].strip()
    token = sign_token(openid)
    results: list[tuple[str, bool, str]] = []

    db = pymysql.connect(
        host=os.getenv('MYSQL_HOST', '127.0.0.1'),
        port=int(os.getenv('MYSQL_PORT', '3306')),
        user=os.environ['MYSQL_USER'],
        password=os.environ['MYSQL_PASSWORD'],
        database=os.environ['MYSQL_DATABASE'],
    )
    period = __import__('datetime').datetime.now(
        __import__('app.dates', fromlist=['SHANGHAI_TIMEZONE']).SHANGHAI_TIMEZONE
    ).strftime('%Y-%m')
    with db.cursor() as cursor:
        cursor.execute(
            'SELECT used, limit_ FROM chat_quota WHERE _openid=%s AND period=%s',
            (openid, period),
        )
        snapshot = cursor.fetchall()
    print(f'额度快照: {snapshot}')

    def call(path: str, payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode('utf-8') if payload is not None else None
        request = urllib.request.Request(
            BASE + path,
            data=data,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {token}',
            },
            method='POST' if payload is not None else 'GET',
        )
        with urllib.request.urlopen(request, timeout=150) as response:
            return json.loads(response.read().decode('utf-8'))

    quota = call('/chat/quota')
    quota_mode = quota.get('quota', {}).get('quotaMode')
    ok = quota.get('accountType') == 'normal' and quota_mode in ('quota', 'ownkey')
    results.append(('quota 返回普通账户（配了自带 Key 则 ownkey）', ok, json.dumps(quota, ensure_ascii=False)))
    remaining0 = int(quota.get('quota', {}).get('remaining', -1))

    photo = call('/chat', {'question': '上周天拍了啥照片'})
    answer = photo.get('answer', '')
    event_leak = any(word in answer for word in ('白浮泉', '烤匠', '麻将', '掼蛋', '鸽子汤', '隔壁老樊'))
    ok = photo.get('images', []) == [] and 'mmbiz.qpic.cn' not in answer and not event_leak
    results.append(('照片问题：无 images、无链接、无事件泄漏', ok, f'images={photo.get("images")} | {answer[:120]}'))
    print(f'--- 照片问题回答 ---\n{answer}\n')

    period_q = call('/chat', {'question': '我上次月经是什么时候？'})
    answer2 = period_q.get('answer', '')
    ok = bool(re.search(r'11[-月]17|2026-11-17|11 月 17', answer2))
    results.append(('经期问题：给出真实锚点日期', ok, answer2[:120]))
    print(f'--- 经期问题回答 ---\n{answer2}\n')

    articles = call('/chat', {'question': '我发过哪些公众号文章？'})
    answer3 = articles.get('answer', '')
    fabricated = any(title in answer3 for title in ('白浮泉', '烤匠', '隔壁老樊', '掼蛋', '鸽子汤', '《'))
    ok = articles.get('images', []) == [] and not fabricated
    results.append(('文章问题：无文章数据、不编造', ok, answer3[:150]))
    print(f'--- 文章问题回答 ---\n{answer3}\n')

    quota2 = call('/chat/quota')
    remaining1 = int(quota2.get('quota', {}).get('remaining', -1))
    if quota_mode == 'quota':
        ok = remaining1 == remaining0 - 3
        results.append(('额度扣减：3 次调用 = 剩余 -3', ok, f'before={remaining0} after={remaining1}'))
    else:
        results.append(('额度扣减：ownkey 模式不计额度（跳过）', True, f'quotaMode={quota_mode}'))

    with db.cursor() as cursor:
        cursor.execute('DELETE FROM chat_quota WHERE _openid=%s AND period=%s', (openid, period))
        if snapshot:
            cursor.executemany(
                'INSERT INTO chat_quota (_openid, period, used, limit_, updatedAt)'
                ' VALUES (%s, %s, %s, %s, NOW())',
                [(openid, period, int(u), int(l)) for u, l in snapshot],
            )
    db.commit()
    db.close()
    print(f'额度行已还原为 {snapshot}')

    print('\n=== 结果 ===')
    failed = 0
    for name, ok, evidence in results:
        print(f'{"PASS" if ok else "FAIL"}  {name}  | {evidence}')
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
