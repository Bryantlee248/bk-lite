"""
P2-17: 密码哈希生成约定回归测试。

约定：服务端一律使用 django.contrib.auth.hashers.make_password 生成密码哈希，
禁止直接调用 PBKDF2PasswordHasher().encode() 手工拼哈希。

说明：原缺陷记录称手动 encode 产出「无法通过校验」，实测不成立——两者都能通过
check_password；真实风险是哈希格式不一致与绕过 Django 算法升级透明性。
"""

import re
from pathlib import Path

from django.contrib.auth.hashers import PBKDF2PasswordHasher, check_password, make_password

SERVER_APPS = Path(__file__).resolve().parents[2]

HASH_SHAPE = re.compile(r"^pbkdf2_sha256\$\d+\$[A-Za-z0-9]+\$[A-Za-z0-9+/=]+$")
FORBIDDEN_PATTERNS = (
    re.compile(r"PBKDF2PasswordHasher"),
    re.compile(r"\.encode\(\s*[^)]*salt", re.IGNORECASE),
)


def test_make_password_output_shape():
    """make_password 产出标准 Django 哈希串，且 check_password 可通过。"""
    raw = "PocTest#2026"
    stored = make_password(raw)

    assert stored.startswith("pbkdf2_sha256$")
    assert HASH_SHAPE.match(stored), stored
    assert check_password(raw, stored) is True
    assert check_password("wrong-password", stored) is False


def test_manual_hasher_encode_is_verifiable():
    """固化事实：手动 PBKDF2PasswordHasher().encode() 的产出同样可通过校验。

    原缺陷描述「产出 78 字符无法通过校验」不成立；差异只在 salt 长度（22 vs 6）。
    """
    hasher = PBKDF2PasswordHasher()
    raw = "PocTest#2026"
    manual = hasher.encode(raw, "abc123")

    assert manual.startswith("pbkdf2_sha256$")
    assert check_password(raw, manual) is True
    # 手动指定短 salt 后长度短于 make_password 的默认产物
    assert len(manual) < len(make_password(raw))


def test_no_direct_hasher_encode_in_apps():
    """静态约束：server/apps 生产代码（排除 tests/migrations）不得手工哈希密码。"""
    offenders = []
    for path in SERVER_APPS.rglob("*.py"):
        parts = set(path.parts)
        if "tests" in parts or "migrations" in parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "PBKDF2PasswordHasher" in text:
            offenders.append(str(path.relative_to(SERVER_APPS)))
    assert offenders == [], f"禁止直接使用 PBKDF2PasswordHasher，请改用 make_password(): {offenders}"
