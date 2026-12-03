'''临时冒烟脚本：对本地 8099 后端发一次真实 /chat，验证图片链接被剥离。

用法：.venv\\Scripts\\python.exe -X utf8 scripts\\smoke_chat_images.py "问题"
会消耗一次真实 LLM 调用，仅用于联调验证。
'''

from __future__ import annotations

import json
import sys
import urllib.request

from app.api.auth import sign_token
from app.config import Settings


def main() -> int:
    question = sys.argv[1] if len(sys.argv) > 1 else '上周我拍了什么照片？'
    settings = Settings.from_env()
    openid = sorted(settings.admin_openids)[0]
    token = sign_token(openid)
    request = urllib.request.Request(
        'http://127.0.0.1:8099/chat',
        data=json.dumps({'question': question}).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {token}',
        },
        method='POST',
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        body = json.loads(response.read().decode('utf-8'))

    answer = body.get('answer', '')
    images = body.get('images', [])
    print('=== answer ===')
    print(answer)
    print('=== images ===')
    print(json.dumps(images, indent=2, ensure_ascii=False))
    has_link = 'mmbiz.qpic.cn' in answer or 'http' in answer
    print('=== verdict ===')
    print(f'answer 残留链接: {has_link}; 图片数: {len(images)}')
    return 1 if has_link else 0


if __name__ == '__main__':
    raise SystemExit(main())
