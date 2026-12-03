'''仓库脱敏守卫：口令、密钥、私钥不得写进仓库（开源前扫出的 bad case 回归）。'''

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 依赖、数据、缓存与测试临时目录不参与扫描
_SKIP_DIR_NAMES = {
    '.git',
    '.venv',
    '__pycache__',
    'node_modules',
    'data',
    '.pytest_cache',
    'build',
    'dist',
}
_SKIP_DIR_PREFIXES = ('.pytest-tmp', '.pytest-blocker-tmp')
_MAX_BYTES = 200_000
# 守卫测试自身会引用这些字面量，扫描时跳过自己
_SELF = Path(__file__).resolve()


def _iter_text_files():
    '''遍历仓库里的文本文件，跳过依赖/数据/缓存和二进制。'''
    for path in ROOT.rglob('*'):
        if not path.is_file() or path.resolve() == _SELF:
            continue
        rel = path.relative_to(ROOT)
        if any(part in _SKIP_DIR_NAMES for part in rel.parts):
            continue
        if any(part.startswith(_SKIP_DIR_PREFIXES) for part in rel.parts):
            continue
        if rel.name in {'.env', '.env.local'}:
            continue
        try:
            if path.stat().st_size > _MAX_BYTES:
                continue
            yield rel, path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue


def test_no_known_leaked_credentials():
    '''2026-12-03 扫描到的真实口令/密钥不得再出现在仓库任何文件里。'''
    # 拆开写，避免守卫测试自己命中自己
    leaked = ('yima-' + 'admin-2026', 'uf7GI' + 'wqtpswYyKGPT0wL')
    hits = [
        f'{rel}'
        for rel, text in _iter_text_files()
        for value in leaked
        if value in text
    ]
    assert hits == [], f'仓库里仍有真实口令：{sorted(set(hits))}'


def test_sql_password_is_placeholder():
    '''建库脚本里的 MySQL 口令必须是占位符。'''
    pattern = re.compile(r"IDENTIFIED BY\s+'([^']*)'")
    for rel, text in _iter_text_files():
        if rel.suffix != '.sql':
            continue
        for value in pattern.findall(text):
            assert value.startswith(('${', '<')), f'{rel} 里的 MySQL 口令不是占位符'


def test_admin_cloud_function_reads_key_from_env():
    '''运营后台云函数的管理口令只能来自环境变量。'''
    code = (ROOT / 'miniprogram/cloudfunctions/adminApi/index.js').read_text(encoding='utf-8')
    assert 'process.env.ADMIN_KEY' in code
    assert not re.search(r"ADMIN_KEY\s*=\s*'", code), 'adminApi 里仍有硬编码口令'


def test_chat_tests_read_mysql_password_from_env():
    '''真库测试的 MySQL 口令只能从环境变量读。'''
    source = (ROOT / 'tests/api/test_chat_api.py').read_text(encoding='utf-8')
    assert "os.getenv('MYSQL_PASSWORD'" in source
    assert "'password': 'weichat_articles'" not in source


def test_env_file_is_gitignored():
    '''.env 必须被 git 忽略。'''
    ignored = {
        line.strip()
        for line in (ROOT / '.gitignore').read_text(encoding='utf-8').splitlines()
    }
    assert '.env' in ignored


def test_no_private_key_material():
    '''仓库里不得出现私钥。'''
    markers = (
        'BEGIN RSA ' + 'PRIVATE KEY',
        'BEGIN OPENSSH ' + 'PRIVATE KEY',
        'BEGIN EC ' + 'PRIVATE KEY',
    )
    hits = [str(rel) for rel, text in _iter_text_files() if any(m in text for m in markers)]
    assert hits == [], f'发现私钥：{hits}'
