from pathlib import Path

from alembic import op

SQL_DIR = Path(__file__).parent / "sql"


def run_sql_file(name: str) -> None:
    """Execute a multi-statement SQL script (extracted from the specification)."""
    op.get_bind().exec_driver_sql((SQL_DIR / name).read_text(encoding="utf-8"))
