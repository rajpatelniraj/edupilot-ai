"""Create an integrity-checked snapshot of the regular local SQLite workspace."""

import sqlite3
from datetime import datetime
from pathlib import Path
from contextlib import closing


def snapshot(root):
    source = root / "db.sqlite3"
    if not source.is_file():
        raise FileNotFoundError("Start the regular workspace first.")
    folder = root / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    dest = folder / datetime.now().strftime("campus-%Y%m%d-%H%M%S-%f.sqlite3")
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(dest)) as dst,
    ):
        src.backup(dst)
        if dst.execute("pragma integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Backup failed validation.")
    return dest


if __name__ == "__main__":
    print("Keep this copy private:", snapshot(Path(__file__).resolve().parent))
