from __future__ import annotations

import csv
from pathlib import Path

from relseed.generate import generate
from relseed.profile import profile_csv, profile_path
from relseed.schema import dump_schema


def _write_csv(path: Path, header: list[str], rows: list[list[object]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
    return path


def test_profile_infers_types_and_ranges(tmp_path: Path):
    path = _write_csv(
        tmp_path / "events.csv",
        ["id", "status", "amount", "created", "active"],
        [
            [1, "open", "10.50", "2024-01-01", "true"],
            [2, "open", "11.00", "2024-01-02", "false"],
            [3, "closed", "20.25", "2024-06-15", "true"],
            [4, "open", "8.00", "2024-12-31", "true"],
        ],
    )
    schema = profile_csv(path)
    fields = schema.tables[0].field_map()
    assert fields["id"].type == "id"
    assert fields["status"].type == "enum"
    assert set(fields["status"].values) == {"open", "closed"}
    assert fields["amount"].type == "decimal"
    assert fields["amount"].min == 8
    assert fields["amount"].max == 20.25
    assert fields["created"].type == "date"
    assert fields["created"].min == "2024-01-01"
    assert fields["created"].max == "2024-12-31"
    assert fields["active"].type == "bool"
    assert 0.7 <= fields["active"].p_true <= 0.8


def test_profile_does_not_copy_pii(tmp_path: Path):
    # Invented source values used only to test that they are not copied.
    source_email = "ada.okoye@gmail.com"
    source_phone = "212-414-1000"
    source_name = "Ada Okoye"
    path = _write_csv(
        tmp_path / "customers.csv",
        ["id", "name", "email", "phone", "city"],
        [
            [1, source_name, source_email, source_phone, "Cedarbrook"],
            [2, "Chen Wei", "chen.wei@yahoo.com", "646-555-0199", "Cedarbrook"],
            [3, "Omar Ali", "omar.ali@hotmail.com", "917-221-3344", "Maplehaven"],
        ],
    )
    schema = profile_csv(path)
    text = dump_schema(schema)
    assert source_email not in text
    assert "gmail.com" not in text
    assert "yahoo.com" not in text
    assert "hotmail.com" not in text
    assert source_phone not in text
    assert "214-414-1000" not in text
    assert source_name not in text
    assert "Chen Wei" not in text
    fields = schema.tables[0].field_map()
    assert fields["email"].type == "email"
    assert fields["phone"].type == "phone"
    assert fields["name"].type == "name"

    rows = generate(schema, seed=3)["customers"]
    reserved = {"example.com", "example.org", "example.net"}
    assert all(r["email"].rsplit("@", 1)[1] in reserved for r in rows)
    assert all(str(r["name"]) != source_name for r in rows)


def test_profile_directory_infers_fk(tmp_path: Path):
    _write_csv(
        tmp_path / "customers.csv",
        ["id", "email"],
        [[1, "a@example.com"], [2, "b@example.com"]],
    )
    _write_csv(
        tmp_path / "orders.csv",
        ["id", "customer_id", "total"],
        [[10, 1, "4.00"], [11, 1, "8.50"], [12, 2, "1.25"]],
    )
    schema = profile_path(tmp_path)
    names = {t.name for t in schema.tables}
    assert names == {"customers", "orders"}
    fk = schema.table_map()["orders"].field_map()["customer_id"]
    assert fk.type == "fk"
    assert fk.table == "customers"
    assert fk.field == "id"
    tables = generate(schema, seed=4)
    ids = {r["id"] for r in tables["customers"]}
    assert all(r["customer_id"] in ids for r in tables["orders"])


def test_profile_null_rate(tmp_path: Path):
    path = _write_csv(
        tmp_path / "t.csv",
        ["id", "note"],
        [[1, "alpha"], [2, ""], [3, "beta"], [4, ""]],
    )
    field = profile_csv(path).tables[0].field_map()["note"]
    assert field.nullable == 0.5
