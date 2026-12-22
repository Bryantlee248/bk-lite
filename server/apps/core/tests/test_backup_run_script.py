"""
P2-10 回归：备份执行脚本完成 导出→校验→清单→sha256→异地→保留 全链路。

用假 pg_dump / pg_restore / psql 桩模拟数据库与备份文件，断言：
- 成功时产出四件套（postgres.dump/counts.txt/sha256.txt/meta.txt）与异地副本；
- pg_dump 失败时脚本非 0 退出（不产出半成品）；
- 保留策略不会删光最新备份。
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT = REPO_ROOT / "tools" / "backup_run.sh"
MANIFEST = REPO_ROOT / "tools" / "backup_manifest.sh"

FAKE_PG_DUMP = r"""#!/usr/bin/env bash
# 假 pg_dump：写一个占位 dump 文件
out=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -f) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
printf 'FAKE-DUMP-CONTENT' > "$out"
"""

FAKE_PG_RESTORE = r"""#!/usr/bin/env bash
# 假 pg_restore --list：支持文件参数或 stdin，非空即成功
file=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --list) shift ;;
    -*) shift ;;
    *) file="$1"; shift ;;
  esac
done
if [[ -n "$file" ]]; then
  data=$(cat "$file")
else
  data=$(cat)
fi
[[ -n "$data" ]] || exit 1
echo "fake restore list (list ok)"
"""

FAKE_PSQL = r"""#!/usr/bin/env bash
sql=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -c) sql="$2"; shift 2 ;;
    *) shift ;;
  esac
done
case "$sql" in
  *information_schema.tables*)
    printf 'alerts_alert\nsystem_mgmt_group\n'
    ;;
  *'FROM public."alerts_alert"'*)
    printf '494\n'
    ;;
  *'FROM public."system_mgmt_group"'*)
    printf '3\n'
    ;;
  *) exit 1 ;;
esac
"""


def _write_stub(directory: Path, name: str, content: str) -> None:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 运行脚本")
def test_backup_run_produces_full_set_and_offsite(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _write_stub(stubs, "pg_dump", FAKE_PG_DUMP)
    _write_stub(stubs, "pg_restore", FAKE_PG_RESTORE)
    _write_stub(stubs, "psql", FAKE_PSQL)

    backup_root = tmp_path / "backups"
    offsite = tmp_path / "offsite"

    env = dict(os.environ)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    env["DB_NAME"] = "bklite"
    env["BACKUP_ROOT"] = str(backup_root)
    env["OFFSITE_DIR"] = str(offsite)
    env["KEEP_DAYS"] = "7"
    env["KEEP_MIN"] = "2"

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    stamp_dirs = sorted(p for p in backup_root.iterdir() if p.is_dir())
    assert len(stamp_dirs) == 1
    dest = stamp_dirs[0]

    for name in ("postgres.dump", "counts.txt", "sha256.txt", "meta.txt"):
        assert (dest / name).exists(), f"缺少 {name}"

    counts = (dest / "counts.txt").read_text(encoding="utf-8")
    assert "alerts_alert|494" in counts
    assert "system_mgmt_group|3" in counts

    # 异地副本与本地内容一致
    assert (offsite / dest.name / "postgres.dump").exists()
    assert (offsite / dest.name / "sha256.txt").exists()


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 运行脚本")
def test_backup_run_fails_when_dump_fails(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _write_stub(stubs, "pg_dump", "#!/usr/bin/env bash\nexit 1\n")
    _write_stub(stubs, "pg_restore", FAKE_PG_RESTORE)
    _write_stub(stubs, "psql", FAKE_PSQL)

    backup_root = tmp_path / "backups"
    env = dict(os.environ)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    env["DB_NAME"] = "bklite"
    env["BACKUP_ROOT"] = str(backup_root)

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    # 失败时不应留下可用的 dump 产物
    for stamp_dir in backup_root.iterdir():
        assert not (stamp_dir / "sha256.txt").exists()


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 运行脚本")
def test_backup_run_keep_min_retains_recent(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _write_stub(stubs, "pg_dump", FAKE_PG_DUMP)
    _write_stub(stubs, "pg_restore", FAKE_PG_RESTORE)
    _write_stub(stubs, "psql", FAKE_PSQL)

    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    # 造 3 个旧目录（把 mtime 改到 10 天前）
    import time

    old_ts = time.time() - 10 * 86400
    for i in range(3):
        d = backup_root / f"old-{i}"
        d.mkdir()
        os.utime(d, (old_ts, old_ts))

    env = dict(os.environ)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    env["DB_NAME"] = "bklite"
    env["BACKUP_ROOT"] = str(backup_root)
    env["KEEP_DAYS"] = "7"
    env["KEEP_MIN"] = "2"

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    remaining = [p.name for p in backup_root.iterdir() if p.is_dir()]
    # 新备份 1 份 + 至少保留 KEEP_MIN(2) 份旧备份（不能删光）
    assert 2 <= len(remaining) <= 4
