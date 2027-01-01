"""Create a gzip-compressed, integrity-checked PostgreSQL backup using pg_dump.

Usage:
    DATABASE_URL=postgres://... python backend/backup_postgres.py

Restore example:
    gunzip -c backups/campus-YYYYMMDD-HHMMSS.sql.gz | psql "$DATABASE_URL"
"""

import gzip
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path


def run_backup(dest_dir, retain_days=14):
    db_url = os.getenv("DATABASE_URL", "")
    if not db_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection string.")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(mode=0o700, exist_ok=True)
    out_file = dest_dir / datetime.now().strftime("campus-%Y%m%d-%H%M%S.sql.gz")
    tmp_file = out_file.with_suffix(".sql.gz.part")
    proc = subprocess.run(
        ["pg_dump", "--no-owner", "--no-acl", db_url],
        capture_output=True,
        check=True,
    )
    if not proc.stdout:
        raise RuntimeError("pg_dump returned empty output.")
    with gzip.open(tmp_file, "wb") as gz:
        gz.write(proc.stdout)
    # Verify archive reads cleanly end-to-end before promoting.
    with gzip.open(tmp_file, "rb") as gz:
        while gz.read(65536):
            pass
    tmp_file.replace(out_file)
    cutoff = datetime.now() - timedelta(days=retain_days)
    for old in dest_dir.glob("campus-*.sql.gz"):
        if datetime.fromtimestamp(old.stat().st_mtime) < cutoff:
            old.unlink(missing_ok=True)
    return out_file


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent / "backups"
    try:
        path = run_backup(folder, int(os.getenv("BACKUP_RETAIN_DAYS", "14")))
    except Exception as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        sys.exit(1)
    print("Keep this copy private:", path)
