# P2-17 密码哈希生成约定（统一入口）

> 记录日期：2026-12-21 ｜ 对应缺陷：P2-17（密码哈希长度不统一，78 vs 88 字符）

## 一、结论

**服务端密码哈希一律使用 `django.contrib.auth.hashers.make_password(plain)` 生成**，
禁止在业务代码中直接调用 `PBKDF2PasswordHasher().encode(raw, salt)`。

## 二、事实核对（修正原缺陷描述）

原缺陷记录称「`PBKDF2PasswordHasher().encode()` 产出 78 字符（截断），无法通过校验」。
本轮实测（Django 5.x，默认 `pbkdf2_sha256`）：

| 生成方式 | 示例长度 | `check_password()` 结果 |
| --- | --- | --- |
| `make_password("PocTest#2026")` | 88 字符（salt 22 位随机串） | `True` |
| `PBKDF2PasswordHasher().encode("PocTest#2026", "abc123")` | 72 字符（salt 6 位） | `True` |

- 两者均为合法哈希串，`check_password()` 都能校验通过；
- 长度差异只来自 salt 长度（Django 默认 `salt_entropy=128` 位 → 22 字符），
  **不存在「无法通过校验」的情况**；
- 真实风险是「绕过 `make_password()` 手动拼哈希」会跳过 Django 的算法选择、
  升级透明性（`preferred` 算法）与迭代次数默认值，导致同一库内哈希格式不一致。

## 三、约定

1. 生成：`make_password(plain)`（或 `make_password(None)` 表示不可用密码）。
2. 校验：`check_password(plain, stored)`；禁止手写比较。
3. 批量导入/同步/初始化密码等所有入口统一走 `make_password`，
   现有实现（`create_user.py`、`user_viewset.py`、`password_init_service.py`、
   `user_sync_service.py` 等）已符合。
4. 禁止直接调用 `PBKDF2PasswordHasher().encode(...)`；若确需自定义，
   须在评审中说明理由并补充回归测试。

## 四、回归测试

`server/apps/system_mgmt/tests/test_password_hash_convention.py`

- `test_make_password_output_shape`：`make_password` 产出 `pbkdf2_sha256$<iters>$<salt>$<hash>` 且可校验；
- `test_manual_hasher_encode_is_verifiable`：固化「手动 encode 也能通过校验」这一事实，
  防止后续误判为「无法校验」；
- `test_no_direct_hasher_encode_in_apps`：静态扫描 `server/apps` 生产代码（排除 tests/migrations），
  禁止出现 `PBKDF2PasswordHasher` 或 `.encode(` 形式的手工哈希调用。
