"""Write generated tables to CSV, JSON Lines, Parquet or SQL inserts."""

from __future__ import annotations

import csv
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from relseed.errors import RelSeedError
from relseed.schema import Table, is_ident

FORMATS = ("csv", "jsonl", "parquet", "sql")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def write_tables(
    tables: dict[str, list[dict[str, Any]]],
    dest: str | Path,
    fmt: str,
    columns: dict[str, list[str]] | None = None,
) -> list[Path]:
    """Write each table to dest.

    * If dest is a directory (or has no suffix), files are named ``{table}.{ext}``.
    * If dest is a file, the schema must contain exactly one table.
    """
    fmt = fmt.lower().lstrip(".")
    if fmt == "json":
        fmt = "jsonl"
    if fmt not in FORMATS:
        raise RelSeedError(f"unknown format {fmt!r}; choose {', '.join(FORMATS)}")

    dest = Path(dest)
    names = list(tables)
    if not names:
        raise RelSeedError("no tables to write")

    paths: list[Path] = []
    if _is_directory_target(dest, names):
        dest.mkdir(parents=True, exist_ok=True)
        for name in names:
            path = dest / f"{name}.{_extension(fmt)}"
            _write_one(path, name, tables[name], fmt, (columns or {}).get(name))
            paths.append(path)
        return paths

    if len(names) != 1:
        raise RelSeedError(
            f"refusing to write {len(names)} tables to a single file {dest}; "
            "pass a directory with -o"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    name = names[0]
    _write_one(dest, name, tables[name], fmt, (columns or {}).get(name))
    return [dest]


def _is_directory_target(dest: Path, names: list[str]) -> bool:
    if dest.exists() and dest.is_dir():
        return True
    if dest.suffix == "":
        return True
    if len(names) > 1:
        # A suffix was given but several tables exist — still require a directory.
        return False
    return False


def _extension(fmt: str) -> str:
    return {"jsonl": "jsonl", "csv": "csv", "parquet": "parquet", "sql": "sql"}[fmt]


def _write_one(
    path: Path,
    table: str,
    rows: list[dict[str, Any]],
    fmt: str,
    columns: list[str] | None,
) -> None:
    cols = columns or (list(rows[0].keys()) if rows else [])
    if fmt == "csv":
        write_csv(path, rows, cols)
    elif fmt == "jsonl":
        write_jsonl(path, rows, cols)
    elif fmt == "sql":
        write_sql(path, table, rows, cols)
    else:
        write_parquet(path, rows, cols)


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_cell(row.get(col)) for col in columns])


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def write_jsonl(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            record = {col: _json_cell(row.get(col)) for col in columns}
            handle.write(json.dumps(record, ensure_ascii=False, default=_json_default))
            handle.write("\n")


def _json_cell(value: Any) -> Any:
    if isinstance(value, Decimal):
        return _json_default(value)
    return value


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        # Keep integer-valued decimals as numbers, otherwise as strings to
        # preserve exact precision.
        if value == value.to_integral():
            return int(value)
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"cannot serialize {type(value)}")


def write_sql(
    path: Path,
    table: str,
    rows: list[dict[str, Any]],
    columns: list[str],
    batch: int = 100,
) -> None:
    if not is_ident(table) or not _IDENT.match(table):
        raise RelSeedError(f"cannot emit SQL for table name {table!r}")
    for col in columns:
        if not is_ident(col):
            raise RelSeedError(f"cannot emit SQL for column name {col!r}")
    quoted_table = f'"{table}"'
    quoted_cols = ", ".join(f'"{c}"' for c in columns)
    lines: list[str] = [f"-- relseed data for {table}", ""]
    if not rows:
        lines.append(f"-- table {table} is empty")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    for start in range(0, len(rows), batch):
        chunk = rows[start : start + batch]
        values = ",\n  ".join(_sql_tuple(row, columns) for row in chunk)
        lines.append(f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES")
        lines.append(f"  {values};")
        lines.append("")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _sql_tuple(row: dict[str, Any], columns: list[str]) -> str:
    return "(" + ", ".join(_sql_literal(row.get(col)) for col in columns) + ")"


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    text = str(value).replace("'", "''")
    return f"'{text}'"


def write_parquet(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RelSeedError(
            "Parquet output requires pyarrow. Install with: pip install 'relseed[parquet]'"
        ) from exc
    payload = {col: [_arrow_cell(row.get(col)) for row in rows] for col in columns}
    table = pa.table(payload)
    pq.write_table(table, path)


def _arrow_cell(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def columns_from_schema(tables: Iterable[Table]) -> dict[str, list[str]]:
    return {table.name: [fld.name for fld in table.fields] for table in tables}
