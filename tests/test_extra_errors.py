from __future__ import annotations

import random
import runpy
import sys
from pathlib import Path

import pytest

from relseed.check import leak_check
from relseed.errors import RelSeedError
from relseed.generate import generate
from relseed.profile import profile_csv, profile_path
from relseed.schema import Field
from relseed.types import DrawContext, generate_value
from relseed.writers import write_sql


def test_int_min_greater_than_max():
    with pytest.raises(RelSeedError, match="greater than max"):
        generate(
            {"tables": {"t": {"rows": 1, "fields": {"n": {"type": "int", "min": 9, "max": 1}}}}}
        )


def test_date_min_after_max():
    ctx = DrawContext(
        rng=random.Random(1),
        row_index=0,
        field=Field(name="d", type="date", min="2026-01-01", max="2020-01-01"),
        parents={},
    )
    with pytest.raises(RelSeedError, match="after max"):
        generate_value(ctx)


def test_empty_parent_fk():
    with pytest.raises(RelSeedError, match="empty"):
        generate(
            {
                "tables": {
                    "parent": {"rows": 0, "fields": {"id": "id"}},
                    "child": {
                        "rows": 1,
                        "fields": {
                            "id": "id",
                            "parent_id": {"type": "fk", "table": "parent", "field": "id"},
                        },
                    },
                }
            }
        )


def test_profile_missing_and_no_csv(tmp_path: Path):
    with pytest.raises(RelSeedError, match="not found"):
        profile_path(tmp_path / "missing.csv")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RelSeedError, match="no CSV"):
        profile_path(empty)
    other = tmp_path / "notes.txt"
    other.write_text("x")
    with pytest.raises(RelSeedError, match="expected a .csv"):
        profile_path(other)


def test_profile_no_header(tmp_path: Path):
    path = tmp_path / "t.csv"
    path.write_text("")
    with pytest.raises(RelSeedError, match="header"):
        profile_csv(path)


def test_check_missing_and_unsupported(tmp_path: Path):
    with pytest.raises(RelSeedError, match="not found"):
        leak_check(tmp_path / "nope.csv")
    weird = tmp_path / "data.xlsx"
    weird.write_text("x")
    with pytest.raises(RelSeedError, match="unsupported"):
        leak_check(weird)
    empty = tmp_path / "edir"
    empty.mkdir()
    with pytest.raises(RelSeedError, match="no CSV"):
        leak_check(empty)


def test_write_sql_empty_and_bad_name(tmp_path: Path):
    path = tmp_path / "empty.sql"
    write_sql(path, "t", [], ["id"])
    assert "empty" in path.read_text()
    with pytest.raises(RelSeedError, match="column name"):
        write_sql(tmp_path / "bad.sql", "t", [{"a-b": 1}], ["a-b"])


def test_unknown_generate_rows_negative():
    with pytest.raises(RelSeedError, match="negative"):
        generate({"tables": {"t": {"rows": 1, "fields": {"id": "id"}}}}, rows=-1)


def test_module_entrypoint_version(capsys):
    with pytest.raises(SystemExit) as exc:
        sys.argv = ["relseed", "--version"]
        runpy.run_module("relseed", run_name="__main__")
    assert exc.value.code == 0
    assert "0.1.0" in capsys.readouterr().out
