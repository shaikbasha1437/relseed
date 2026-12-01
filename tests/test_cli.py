from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from relseed.cli import main


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "relseed 0.1.0" in capsys.readouterr().out


def test_generate_to_dir_and_check(tmp_path: Path, shop_schema_path: Path):
    dest = tmp_path / "out"
    code = main(
        [
            "generate",
            str(shop_schema_path),
            "-o",
            str(dest),
            "-f",
            "csv",
            "--seed",
            "42",
            "--check",
        ]
    )
    assert code == 0
    assert (dest / "customers.csv").exists()
    with (dest / "customers.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 8
    assert rows[0]["email"].rsplit("@", 1)[1] in {"example.com", "example.org", "example.net"}


def test_generate_stdout_jsonl(capsys, tmp_path: Path):
    schema = tmp_path / "one.yaml"
    schema.write_text(
        "tables:\n  t:\n    rows: 2\n    fields:\n"
        "      id: {type: id}\n      email: {type: email}\n"
    )
    assert main(["generate", str(schema), "--seed", "1"]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(lines) == 2
    row = json.loads(lines[0])
    assert row["id"] == 1


def test_generate_rows_override(tmp_path: Path, capsys, shop_schema_path: Path):
    dest = tmp_path / "data"
    assert (
        main(
            [
                "generate",
                str(shop_schema_path),
                "-o",
                str(dest),
                "-n",
                "3",
                "-n",
                "orders=5",
            ]
        )
        == 0
    )
    with (dest / "customers.csv").open(newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 3
    with (dest / "orders.csv").open(newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 5


def test_generate_sql(tmp_path: Path, shop_schema_path: Path):
    dest = tmp_path / "sql"
    code = main(["generate", str(shop_schema_path), "-o", str(dest), "-f", "sql", "--seed", "1"])
    assert code == 0
    text = (dest / "customers.sql").read_text()
    assert 'INSERT INTO "customers"' in text


def test_profile_and_check_roundtrip(tmp_path: Path, shop_schema_path: Path):
    source_dir = tmp_path / "src"
    assert main(["generate", str(shop_schema_path), "-o", str(source_dir), "--seed", "1"]) == 0
    schema_out = tmp_path / "inferred.yaml"
    assert main(["profile", str(source_dir), "-o", str(schema_out), "-n", "6"]) == 0
    text = schema_out.read_text()
    assert "type: email" in text
    assert "type: fk" in text
    gen_dir = tmp_path / "gen"
    assert main(["generate", str(schema_out), "-o", str(gen_dir), "--seed", "2"]) == 0
    assert main(["check", str(gen_dir), "--against", str(source_dir)]) == 0


def test_check_fails_on_real_email(tmp_path: Path, capsys):
    path = tmp_path / "bad.csv"
    path.write_text("email\nada@gmail.com\n")
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "gmail.com" in out


def test_check_json_pass(tmp_path: Path, capsys):
    path = tmp_path / "ok.jsonl"
    path.write_text('{"email": "user@example.com"}\n')
    assert main(["check", str(path), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True


def test_missing_schema_is_error(capsys, tmp_path: Path):
    assert main(["generate", str(tmp_path / "missing.yaml")]) == 1
    assert "not found" in capsys.readouterr().err


def test_profile_stdout(tmp_path: Path, capsys):
    csv_path = tmp_path / "t.csv"
    csv_path.write_text("id,status\n1,open\n2,closed\n")
    assert main(["profile", str(csv_path)]) == 0
    out = capsys.readouterr().out
    assert "status:" in out
    assert "enum" in out
