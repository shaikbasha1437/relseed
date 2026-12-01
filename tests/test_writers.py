from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from relseed.errors import RelSeedError
from relseed.generate import generate
from relseed.writers import write_tables

SCHEMA = {
    "tables": {
        "people": {
            "rows": 2,
            "fields": {
                "id": "id",
                "email": "email",
                "note": {"type": "string", "nullable": 1.0},
                "active": {"type": "const", "value": True},
            },
        }
    }
}


def test_write_csv_and_jsonl(tmp_path: Path):
    tables = generate(SCHEMA, seed=1)
    paths = write_tables(tables, tmp_path, "csv")
    assert paths[0].name == "people.csv"
    with paths[0].open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["id"] == "1"
    assert rows[0]["email"].endswith("example.com") or "example." in rows[0]["email"]
    assert rows[0]["note"] == ""
    assert rows[0]["active"] == "true"

    jsonl = write_tables(tables, tmp_path, "jsonl")[0]
    records = [json.loads(line) for line in jsonl.read_text().splitlines()]
    assert records[0]["id"] == 1
    assert records[0]["note"] is None


def test_write_sql_escaping(tmp_path: Path):
    tables = {
        "notes": [
            {"id": 1, "body": "O'Hara", "n": 3, "ok": False, "missing": None},
        ]
    }
    path = write_tables(tables, tmp_path / "notes.sql", "sql")[0]
    text = path.read_text()
    assert 'INSERT INTO "notes"' in text
    assert "'O''Hara'" in text
    assert "FALSE" in text
    assert "NULL" in text
    assert ", 3," in text or " 3," in text


def test_write_parquet(tmp_path: Path):
    pytest.importorskip("pyarrow")
    tables = generate(SCHEMA, seed=2)
    path = write_tables(tables, tmp_path, "parquet")[0]
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    assert table.num_rows == 2
    assert "email" in table.column_names


def test_single_file_and_multi_table_error(tmp_path: Path):
    tables = generate(SCHEMA, seed=1)
    dest = tmp_path / "out.csv"
    write_tables(tables, dest, "csv")
    assert dest.is_file()

    multi = generate(
        {
            "tables": {
                "a": {"rows": 1, "fields": {"id": "id"}},
                "b": {"rows": 1, "fields": {"id": "id"}},
            }
        },
        seed=1,
    )
    with pytest.raises(RelSeedError, match="directory"):
        write_tables(multi, tmp_path / "both.csv", "csv")


def test_unknown_format(tmp_path: Path):
    with pytest.raises(RelSeedError, match="unknown format"):
        write_tables({"t": [{"id": 1}]}, tmp_path, "xlsx")
