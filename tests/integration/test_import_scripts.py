# tests/integration/test_import_scripts.py
"""CLI-импорт в отдельную SQLite-базу: запуск и повторная идемпотентность."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(script: str, db_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    env["DEBUG"] = "false"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "import" / script), *args],
        cwd=ROOT,
        check=False,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def _count(db_path: Path, table: str) -> int:
    connection = sqlite3.connect(db_path)
    try:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        connection.close()


class TestGlossaryCli:
    def test_import_and_second_run_is_idempotent(self, tmp_path):
        db_path = tmp_path / "glossary.db"

        first = _run("add_glossary.py", db_path, "--builtin", "core")
        assert first.returncode == 0, first.stderr
        assert "Inserted 67 / 67 entries" in first.stdout
        assert _count(db_path, "triz_terms") == 67

        second = _run("add_glossary.py", db_path, "--builtin", "core")
        assert second.returncode == 0, second.stderr
        assert "Inserted 0 / 67 entries" in second.stdout
        assert "skipped 67 duplicates" in second.stdout
        assert _count(db_path, "triz_terms") == 67


class TestCasesCli:
    def test_import_and_second_run_is_idempotent(self, tmp_path):
        db_path = tmp_path / "cases.db"

        first = _run("add_cases.py", db_path, "--builtin", "standards_67")
        assert first.returncode == 0, first.stderr
        assert "Inserted 67 / 67 entries" in first.stdout
        assert _count(db_path, "solution_cases") == 67

        second = _run("add_cases.py", db_path, "--builtin", "standards_67")
        assert second.returncode == 0, second.stderr
        assert "Inserted 0 / 67 entries" in second.stdout
        assert _count(db_path, "solution_cases") == 67
